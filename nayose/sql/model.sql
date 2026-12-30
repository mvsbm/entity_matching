-- Stage 2, model: learn what each level of agreement is worth, without known answers.
--
-- The model is Fellegi–Sunter's, learned as Splink 5.0 learns it (fit_model.py), from three sorts of number:
--   λ   how likely two random records are one customer
--   m   how often the two records of one customer reach a level
--   u   how often two different customers reach it by chance
-- A level's bits are log2(m / u), and a pair's points add them up. This file only counts: λ from the pairs equal on a
-- name and a birth date, or a name and a phone; m from the pairs of a sample that share a value; and u from pairs that
-- are counted exactly or sampled. u is counted on the sample, which the model is learned with, and on the whole file,
-- which the scores use: in a bigger file, two strangers share a phone less often. Every count is an exact integer.
--
-- A build runs this stage, and an update scores with the model that the build left. A build given a model (@refit is
-- FALSE, scripts/benchmark.py's) learns none: its sample is empty, and only its u is counted.
-- O(n + P·K) on the sample of n records and its P pairs, and O(N + max_pairs·K) on the file of N records.
--
-- Reads: records. Values: config.toml's [model], as @fit_records (the sample's size), @seed, @fit_u_max_pairs and
-- @u_max_pairs (about how
--   many pairs u samples on the sample and on the file) and @settings (all of [model] as JSON). @given_fit is the model
--   given, or an empty text. A value that @oversized records hold is no one customer's.
-- Writes: compared (a view), model (each level with its m, u and bits) and fit (one row: λ, the prior and the notes).


-- compared holds the columns that the comparisons read, so that BigQuery bills these alone.
CREATE OR REPLACE VIEW compared AS
SELECT id, person_name, name_folded, name_reading, name_one_byte, name_letters_lo, name_letters_hi, given_name_folded,
       company_folded, address_codes, streets, postal_codes, phones, customer_numbers, birth_date
FROM records;

-- The sample takes whole postal areas (else names) by hash, so a household's records stay together, and cuts the last.
CREATE OR REPLACE TEMP TABLE fit_sample AS
SELECT compared.* FROM compared
JOIN (SELECT id FROM records WHERE @refit
      ORDER BY er_hash(COALESCE(SUBSTR(postal_codes[SAFE_OFFSET(0)], 1, 3), name_folded, company_folded)), er_hash(id)
      LIMIT @fit_records)
  USING (id);


-- ==================== 1. u, counted exactly ====================
-- An agreement rarer than one pair in a billion would be missed by a sample of pairs. So the equal levels at the top of
-- a comparison are counted from how many records hold each value, never pair by pair, and so is the level one typo off.

-- u_outside counts the pairs that a comparison can compare: every pair less those where one side lacks the value. A
-- record's mask has a bit for each column of the comparison that it fills, and two records can't be compared if their
-- masks share no bit. filled is how many records fill the comparison's fullest column.
CREATE OR REPLACE TEMP TABLE u_outside AS
WITH u_records AS (SELECT 'sample' AS scope, * FROM fit_sample UNION ALL SELECT 'file', * FROM compared),
masks AS (
  SELECT scope, f.comparison, f.mask, COUNT(*) AS n
  FROM u_records, UNNEST([
    STRUCT('name' AS comparison, IF(person_name IS NULL, 0, 1) AS mask),
    STRUCT('company', IF(company_folded IS NULL, 0, 1)),
    STRUCT('address', IF(ARRAY_LENGTH(address_codes) = 0, 0, 1) + IF(ARRAY_LENGTH(streets) = 0, 0, 2)
                      + IF(ARRAY_LENGTH(postal_codes) = 0, 0, 4)),
    STRUCT('phone', IF(ARRAY_LENGTH(phones) = 0, 0, 1)),
    STRUCT('customer number', IF(ARRAY_LENGTH(customer_numbers) = 0, 0, 1)),
    STRUCT('birth date', IF(birth_date IS NULL, 0, 1))
  ]) AS f
  GROUP BY scope, f.comparison, f.mask
),
missing AS (
  SELECT a.scope, a.comparison, SUM(IF(a.mask = b.mask, pairs_of(a.n), a.n * b.n)) AS pairs
  FROM masks AS a JOIN masks AS b
    ON a.scope = b.scope AND a.comparison = b.comparison AND a.mask <= b.mask AND (a.mask & b.mask) = 0
  GROUP BY a.scope, a.comparison
)
SELECT c.scope, c.comparison, c.records, c.filled, pairs_of(c.records) - COALESCE(missing.pairs, 0) AS pairs
FROM (SELECT scope, comparison, CAST(SUM(n) AS INT64) AS records,
             GREATEST(SUM(IF(mask & 1 > 0, n, 0)), SUM(IF(mask & 2 > 0, n, 0)), SUM(IF(mask & 4 > 0, n, 0))) AS filled
      FROM masks GROUP BY scope, comparison) AS c
LEFT JOIN missing USING (scope, comparison);

-- u_counted counts the pairs at each equal level. The pairs equal on a value that n records hold are n(n − 1)/2 (sums).
-- A level counts only the pairs that no level above it holds (terms: sign adds or takes away a sum). The names equal as
-- written are among those equal once folded, and these among those that read alike. The level 'the same address' counts
-- the pairs equal on the code or on the street, so it takes away those equal on both. A pair that shares several values
-- of a list is counted at each. counted_again joins the records that hold several, and takes the extra counts away: a
-- pair that shares c codes and s streets was counted c + s − c·s times. shortcut: a value that @oversized of those
-- records or more hold is left out there, so its pairs may stay counted twice.
CREATE OR REPLACE TEMP TABLE u_counted AS
WITH u_records AS (SELECT 'sample' AS scope, * FROM fit_sample UNION ALL SELECT 'file', * FROM compared),
held AS (
  SELECT scope, f.equal_on, value
  FROM u_records, UNNEST([
    STRUCT('name' AS equal_on, [person_name] AS items), STRUCT('folded', [name_folded]),
    STRUCT('reading', [name_reading]), STRUCT('company', [company_folded]), STRUCT('birth date', [birth_date]),
    STRUCT('code', address_codes), STRUCT('street', streets), STRUCT('phone', phones),
    STRUCT('customer number', customer_numbers)
  ]) AS f, UNNEST(f.items) AS value
  WHERE value IS NOT NULL
  UNION ALL
  SELECT scope, 'code and street', code || CHR(31) || street
  FROM u_records, UNNEST(address_codes) AS code, UNNEST(streets) AS street
),
sums AS (
  SELECT scope, equal_on, SUM(pairs_of(n)) AS pairs
  FROM (SELECT scope, equal_on, value, COUNT(*) AS n FROM held GROUP BY scope, equal_on, value)
  GROUP BY scope, equal_on
),
terms AS (
  SELECT * FROM UNNEST([
    STRUCT('name' AS comparison, 6 AS level, 'name' AS equal_on, 1 AS sign),
    STRUCT('name', 5, 'folded', 1), STRUCT('name', 5, 'name', -1),
    STRUCT('name', 4, 'reading', 1), STRUCT('name', 4, 'folded', -1),
    STRUCT('company', 2, 'company', 1),
    STRUCT('address', 3, 'code', 1), STRUCT('address', 3, 'street', 1), STRUCT('address', 3, 'code and street', -1),
    STRUCT('phone', 2, 'phone', 1), STRUCT('customer number', 2, 'customer number', 1),
    STRUCT('birth date', 2, 'birth date', 1)
  ])
),
several AS (  -- the values of the records that hold several
  SELECT scope, f.comparison, f.level, f.street, value, id
  FROM u_records, UNNEST([
    STRUCT('address' AS comparison, 3 AS level, 0 AS street, address_codes AS items,
           ARRAY_LENGTH(address_codes) > 1 OR ARRAY_LENGTH(streets) > 1 AS several),
    STRUCT('address', 3, 1, streets, ARRAY_LENGTH(address_codes) > 1 OR ARRAY_LENGTH(streets) > 1),
    STRUCT('phone', 2, 0, phones, ARRAY_LENGTH(phones) > 1),
    STRUCT('customer number', 2, 0, customer_numbers, ARRAY_LENGTH(customer_numbers) > 1)
  ]) AS f, UNNEST(f.items) AS value
  WHERE f.several
  QUALIFY COUNT(*) OVER (PARTITION BY scope, f.comparison, f.street, value) < @oversized
),
counted_again AS (
  SELECT scope, comparison, level, SUM(codes + streets - codes * streets - 1) AS pairs
  FROM (
    SELECT a.scope, a.comparison, a.level, SUM(1 - a.street) AS codes, SUM(a.street) AS streets
    FROM several AS a JOIN several AS b
      ON b.scope = a.scope AND b.comparison = a.comparison AND b.street = a.street AND b.value = a.value AND a.id < b.id
    GROUP BY a.scope, a.comparison, a.level, a.id, b.id
  )
  GROUP BY scope, comparison, level
)
SELECT scope, comparison, level, SUM(pairs) AS pairs
FROM (SELECT scope, comparison, level, sign * pairs AS pairs FROM sums JOIN terms USING (equal_on)
      UNION ALL SELECT scope, comparison, level, -pairs FROM counted_again)
GROUP BY scope, comparison, level;

-- u_one_typo counts the pairs one typo off, for the phone, the customer number and the birth date. It counts by keys
-- made from each distinct value (u_values), whose values are held by n records each.
--   changed   two values of one length that differ in one character share one key: the value without its i-th
--             character, with i. The key makes ((Σn)² − Σn²) / 2 pairs of records whose values differ.
--   swapped   two neighbours swapped are one typo too, but not in a phone, which counts changed digits alone. Two such
--             values share the value with those two characters put in order, with i.
--   shorter   a value one character longer than another holds it with one character left out: its key is itself less
--             one character, and the other's key is itself (whole). A phone loses its last character alone. In a run of
--             equal characters any gives the same value, so only the first is left out.
-- own_pairs takes away the records that hold two such values themselves.
CREATE OR REPLACE TEMP TABLE u_values AS
WITH u_records AS (SELECT 'sample' AS scope, * FROM fit_sample UNION ALL SELECT 'file', * FROM compared)
SELECT scope, f.comparison, x, COUNT(*) AS n, LENGTH(x) AS len
FROM u_records, UNNEST([STRUCT('phone' AS comparison, phones AS items), STRUCT('customer number', customer_numbers),
                        STRUCT('birth date', [birth_date])]) AS f, UNNEST(f.items) AS x
WHERE x IS NOT NULL GROUP BY scope, f.comparison, x;

CREATE OR REPLACE TEMP TABLE u_one_typo AS
WITH places AS (SELECT scope, comparison, x, n, len, i FROM u_values, UNNEST(GENERATE_ARRAY(1, len)) AS i),
changed AS (
  SELECT scope, comparison, DIV(SUM(n) * SUM(n) - SUM(n * n), 2) AS pairs
  FROM places GROUP BY scope, comparison, len, i, SUBSTR(x, 1, i - 1) || SUBSTR(x, i + 1)
),
swapped AS (
  SELECT scope, comparison, DIV(SUM(n) * SUM(n) - SUM(n * n), 2) AS pairs
  FROM places
  WHERE comparison <> 'phone' AND i < len AND SUBSTR(x, i, 1) <> SUBSTR(x, i + 1, 1)
  GROUP BY scope, comparison, len, i,
           SUBSTR(x, 1, i - 1) || LEAST(SUBSTR(x, i, 1), SUBSTR(x, i + 1, 1))
           || GREATEST(SUBSTR(x, i, 1), SUBSTR(x, i + 1, 1)) || SUBSTR(x, i + 2)
),
shorter AS (
  SELECT scope, comparison, SUM(IF(whole, 0, n)) * SUM(IF(whole, n, 0)) AS pairs
  FROM (
    SELECT scope, comparison, SUBSTR(x, 1, i - 1) || SUBSTR(x, i + 1) AS key, n, FALSE AS whole
    FROM places
    WHERE IF(comparison = 'phone', i = len, i = 1 OR SUBSTR(x, i - 1, 1) <> SUBSTR(x, i, 1))
      AND EXISTS (SELECT 1 FROM (SELECT DISTINCT scope, comparison, len FROM u_values) AS v
                  WHERE v.scope = places.scope AND v.comparison = places.comparison AND v.len = places.len - 1)
    UNION ALL SELECT scope, comparison, x, n, TRUE FROM u_values
  )
  GROUP BY scope, comparison, key
),
own_pairs AS (
  SELECT scope, f.comparison, -COUNT(*) AS pairs
  FROM (SELECT 'sample' AS scope, * FROM fit_sample UNION ALL SELECT 'file', * FROM compared),
    UNNEST([STRUCT('phone' AS comparison, phones AS items), STRUCT('customer number', customer_numbers)]) AS f,
    UNNEST(f.items) AS a, UNNEST(f.items) AS b
  WHERE a < b AND CASE WHEN NOT may_be_one_edit(a, b) THEN FALSE
                       WHEN f.comparison = 'phone' THEN cl_hamming_cut(a, b, 1) <= 1
                       ELSE one_typo(a, b) END
  GROUP BY scope, f.comparison
)
SELECT scope, comparison, 1 AS level, SUM(pairs) AS pairs
FROM (SELECT * FROM changed UNION ALL SELECT * FROM swapped
      UNION ALL SELECT * FROM shorter UNION ALL SELECT * FROM own_pairs)
GROUP BY scope, comparison;


-- ==================== 2. u, sampled ====================
-- The other levels' u comes from random pairs, drawn as Splink draws them. k records make k(k − 1)/2 pairs, so about
-- max_pairs pairs take (√(8 · max_pairs + 1) + 1) / 2 records. A record is drawn if its hash falls under its scope's
-- share, read in billionths. It leaves out what is counted whole above.
CREATE OR REPLACE TEMP TABLE u_drawn AS
WITH u_records AS (SELECT 'sample' AS scope, * FROM fit_sample UNION ALL SELECT 'file', * FROM compared),
shares_drawn AS (
  SELECT scope, CAST(0.5 AS FLOAT64) * (SQRT(8 * max_pairs + 1) + 1) / GREATEST(records, 1) AS share
  FROM (SELECT 'sample' AS scope, @fit_u_max_pairs AS max_pairs, (SELECT COUNT(*) FROM fit_sample) AS records
        UNION ALL SELECT 'file', @u_max_pairs, (SELECT COUNT(*) FROM records))
)
SELECT * REPLACE (ARRAY<STRING>[] AS phones, ARRAY<STRING>[] AS customer_numbers, CAST(NULL AS STRING) AS birth_date)
FROM u_records JOIN shares_drawn USING (scope)
WHERE share >= 1 OR MOD(er_hash(id || '_' || @seed), 1000000000) < GREATEST(1, ROUND(share * 1000000000));

-- u_sampled counts the drawn pairs at each level. drawn_pairs groups the IDs before they are compared: u_drawn is
-- small, so BigQuery would otherwise compare all its pairs on one worker.
CREATE OR REPLACE TEMP TABLE u_sampled AS
WITH drawn_pairs AS (
  SELECT x.scope, x.id AS l, y.id AS r
  FROM u_drawn AS x JOIN u_drawn AS y ON x.scope = y.scope AND x.id < y.id GROUP BY x.scope, x.id, y.id
),
patterns AS (
  SELECT scope, agreement, COUNT(*) AS pairs
  FROM (SELECT p.scope, agreement_of(x, y) AS agreement
        FROM drawn_pairs AS p JOIN u_drawn AS x ON x.scope = p.scope AND x.id = p.l
        JOIN u_drawn AS y ON y.scope = p.scope AND y.id = p.r)
  GROUP BY scope, agreement
)
SELECT scope, comparisons()[SAFE_OFFSET(place)] AS comparison, level, SUM(pairs) AS pairs
FROM patterns, UNNEST(agreement) AS level WITH OFFSET AS place WHERE level >= 0 GROUP BY scope, comparison, level;


-- ==================== 3. λ, m and the model ====================
-- fit_model learns from all these counts at once and returns the model as one JSON text. BigQuery may call a function
-- again wherever its answer is named, but it computes an aggregate once, so fit takes its columns from an aggregate.
CREATE OR REPLACE TABLE fit AS
WITH
-- λ comes from anchors, counted on the whole file: the pairs equal on the name and the birth date, and those equal on
-- the name and a phone. Two different people rarely share both, so the pairs beyond what chance gives are matches. A
-- pair that shares a name and several phones counts once: the records that hold several tell how often it was counted.
phone_anchors AS (
  SELECT person_name, phone, id, ARRAY_LENGTH(phones) > 1 AS several
  FROM compared, UNNEST(phones) AS phone WHERE @refit AND person_name IS NOT NULL
),
prior AS (
  SELECT
    (SELECT COUNT(*) FROM fit_sample) AS records, COUNT(*) AS file_records,
    COUNT(CASE WHEN person_name IS NOT NULL AND birth_date IS NOT NULL THEN 1 END) AS birth_date_anchored,
    (SELECT COALESCE(SUM(pairs_of(n)), 0) FROM (SELECT COUNT(*) AS n FROM compared
       WHERE @refit AND person_name IS NOT NULL AND birth_date IS NOT NULL GROUP BY person_name, birth_date))
      AS birth_date_pairs,
    COUNT(CASE WHEN person_name IS NOT NULL AND ARRAY_LENGTH(phones) > 0 THEN 1 END) AS phone_anchored,
    (SELECT COALESCE(SUM(pairs_of(n)), 0) FROM (SELECT COUNT(*) AS n FROM phone_anchors GROUP BY person_name, phone))
    - (SELECT COALESCE(SUM(shared - 1), 0)
       FROM (SELECT COUNT(*) AS shared
             FROM phone_anchors AS a JOIN phone_anchors AS b
               ON b.person_name = a.person_name AND b.phone = a.phone AND a.id < b.id
             WHERE a.several AND b.several GROUP BY a.id, b.id)) AS phone_pairs
  FROM compared WHERE @refit
),
-- m is learned in sessions (config.toml's em_sessions). Each session takes the sample's pairs that share a value, or
-- two, and learns every comparison but those that chose its pairs, as all its pairs agree on them. A value that
-- @oversized sampled records or more hold is left out.
em_values AS (
  SELECT f.session, value, x.id
  FROM fit_sample AS x,
    UNNEST([STRUCT('phone' AS session, x.phones AS items), STRUCT('address', x.streets),
            STRUCT('birth date', [x.birth_date]), STRUCT('name', [x.person_name]),
            STRUCT('name + birth date', [x.person_name || CHR(31) || x.birth_date]),
            STRUCT('name + phone', ARRAY(SELECT x.person_name || CHR(31) || p FROM UNNEST(x.phones) AS p)),
            STRUCT('phone + birth date', ARRAY(SELECT p || CHR(31) || x.birth_date FROM UNNEST(x.phones) AS p))
           ]) AS f, UNNEST(f.items) AS value
  WHERE value IS NOT NULL
  QUALIFY COUNT(*) OVER (PARTITION BY f.session, value) < @oversized
),
patterns AS (
  SELECT session, agreement, COUNT(*) AS pairs
  FROM (SELECT p.session, agreement_of(x, y) AS agreement
        FROM (SELECT DISTINCT a.session, a.id AS l, b.id AS r
              FROM em_values AS a JOIN em_values AS b
                ON a.session = b.session AND a.value = b.value AND a.id < b.id) AS p
        JOIN fit_sample AS x ON x.id = p.l JOIN fit_sample AS y ON y.id = p.r)
  GROUP BY session, agreement
),
learned AS (
  SELECT fit_model(TO_JSON_STRING(STRUCT(
    comparisons() AS comparisons, (SELECT ARRAY_AGG(t) FROM UNNEST(levels()) AS t) AS levels,
    (SELECT ARRAY_AGG(t) FROM prior AS t) AS prior, (SELECT ARRAY_AGG(t) FROM patterns AS t) AS patterns,
    (SELECT ARRAY_AGG(t) FROM u_outside AS t) AS outside, (SELECT ARRAY_AGG(t) FROM u_sampled AS t) AS sampled,
    (SELECT ARRAY_AGG(t) FROM (SELECT * FROM u_counted UNION ALL SELECT * FROM u_one_typo) AS t) AS counted
  )), @settings, @given_fit) AS answer
)
SELECT CAST(JSON_VALUE(fitted, '$.probability') AS FLOAT64) AS probability,
       CAST(JSON_VALUE(fitted, '$.fit_records') AS INT64) AS fit_records,
       CAST(JSON_VALUE(fitted, '$.records') AS INT64) AS records,
       CAST(JSON_VALUE(fitted, '$.prior_bits') AS FLOAT64) AS prior_bits, JSON_QUERY(fitted, '$.notes') AS notes, fitted
FROM (SELECT ANY_VALUE(answer) AS fitted FROM learned);

CREATE OR REPLACE TABLE model AS
SELECT
  JSON_VALUE(lv, '$.comparison') AS comparison, CAST(JSON_VALUE(lv, '$.level') AS INT64) AS level,
  JSON_VALUE(lv, '$.kind') AS kind, JSON_VALUE(lv, '$.words') AS words,
  CAST(JSON_VALUE(lv, '$.m') AS FLOAT64) AS m, CAST(JSON_VALUE(lv, '$.u') AS FLOAT64) AS u,
  CAST(JSON_VALUE(lv, '$.file_m') AS FLOAT64) AS file_m, CAST(JSON_VALUE(lv, '$.file_u') AS FLOAT64) AS file_u,
  CAST(JSON_VALUE(lv, '$.bits') AS FLOAT64) AS bits
FROM fit, UNNEST(JSON_QUERY_ARRAY(fitted, '$.levels')) AS lv;
