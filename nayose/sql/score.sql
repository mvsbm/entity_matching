-- Stage 3, score: find the pairs worth comparing, and give each one its points. Nothing merges here: the pairs kept
-- are the ones a match job can offer people.
--
-- A job pairs the records of its batch with all the run's records. In a build, every record is the batch's. A lookup
-- runs this file on temporary tables that hold only its record's blocks (lookup.py).
--
-- The steps, each under its heading below:
--   1. The rules        the pairs that share a rule's key: near certain, kept whatever their points
--   2. The points       what a pair's levels of agreement are worth
--   3. The keys         each record's keys, and the blocks (the records that share a key) the batch is in
--   4. The key plan     the cheapest set of keys that finds every pair worth keeping, and the pairs those keys list
--   5. The gate         a big block is listed only if a sample of its pairs holds a good one
--   6. The candidates   every pair the keys list
--   7. The scores       each candidate's and rule pair's levels and points
--
-- Reads: records, this_batch and batch_records (records.sql), compared, model and fit (fit.sql), block_size (a
-- lookup's).
-- Writes, for later jobs:
--   rule_keys, every_key   every record's keys: the index that updates and lookups read by key
--   planned_keys           the generators whose keys the index holds, and whether they list pairs
--   name_counts            how many records hold each name
--   cands                  the batch's candidate pairs, each with the generators that listed it
--   scored                 every pair kept, of every batch
-- Values (config.toml [score]):
--   @keep_from        a pair with this many points or more is kept
--   @search_floor     a big block is listed if a sampled pair of it has this many points or more
--   @oversized        a block of this many records or more is big; the gate samples as many of its records
--   @largest_listed   a block of more records than this is never listed
--   @lookup           true in a lookup: every key of its record is kept, so that lookup.sql can report it
--   @outside          how many of the run's records a lookup didn't read; 0 in any other job
--
-- In every step: x and y are a pair's two records, and l and r their IDs, the lower first (never the records too: a
-- WHERE clause reads a name l as DuckDB's column but BigQuery's table). in_batch says that a record is one of
-- batch_records: the batch's own, and the run's records that records.sql made again, whose pairs are scored again with
-- their values as they are now. A statement under a `-- when: <condition>` line runs only if the condition holds.
-- this_batch's batch is 0 in a build.
-- It costs O(Δ·(b + L)) for Δ records of the batch, b the pairs a record's keys list and L a value's length, a scan of
-- the index, and O(C·K·L²) to score C candidates on K comparisons (6). On BigQuery a DELETE bills its table whole, so
-- each runs only if there is a record to delete.


-- ==================== 1. The rules ====================
-- A rule pairs the records that share its key. An X rule is exact: its key is enough. An F rule is fuzzy: it also
-- tests the fields marked ~ in its name (step 7). A key that @oversized records or more hold can't be one person's,
-- so a rule leaves it out; the model can still match those records.
-- rule_names lists them in order (a rule's place is its i): if several find a pair, the first names it. To run without
-- a rule, delete its name here.
CREATE OR REPLACE TEMP FUNCTION rule_names() AS ([
  'X1_CIF_FULL_NAME', 'X2_CIF_COMPANY_NAME', 'X3_CIF_PHONE', 'X4_FULL_NAME_ADDRCD_PHONE',
  'X5_COMPANY_NAME_ADDRCD_PHONE', 'F1_NAME~_ADDRCD_PHONE', 'F2_NAME~_ADDRESS~_PHONE', 'F3_NAME~_CIF',
  'F4_NAME_ADDRCD_PHONE~', 'F5_COMPANY~_PHONE_POSTAL', 'F6_COMPANY~_ADDRCD_PHONE', 'X6_GIVEN_ADDRCD_PHONE'
]);

-- made_rule_keys makes the batch's rule keys (in a lookup, every record's, as its index starts empty). A record has a
-- key for each of its phones, addresses and customer IDs, and for each two of them that a rule joins. CHR(31) joins a
-- key's fields: no field holds it (functions.sql's read_value), so two lists of values never make the same key.
CREATE OR REPLACE TEMP TABLE made_rule_keys AS
WITH keyed AS (SELECT * FROM records WHERE @lookup OR id IN (SELECT id FROM batch_records))
SELECT rules.i, key, id FROM (
  SELECT 'X1_CIF_FULL_NAME' AS rule, cif || CHR(31) || full_name AS key, id
    FROM keyed, UNNEST(customer_ids) AS cif
  UNION ALL SELECT 'X2_CIF_COMPANY_NAME', cif || CHR(31) || company_name, id
    FROM keyed, UNNEST(customer_ids) AS cif
  UNION ALL SELECT 'X3_CIF_PHONE', cif || CHR(31) || p, id
    FROM keyed, UNNEST(customer_ids) AS cif, UNNEST(phones) AS p
  UNION ALL SELECT 'X4_FULL_NAME_ADDRCD_PHONE', full_name || CHR(31) || code || CHR(31) || p, id
    FROM keyed, UNNEST(address_codes) AS code, UNNEST(phones) AS p
  UNION ALL SELECT 'X5_COMPANY_NAME_ADDRCD_PHONE', company_name || CHR(31) || code || CHR(31) || p, id
    FROM keyed, UNNEST(address_codes) AS code, UNNEST(phones) AS p
  UNION ALL SELECT 'F1_NAME~_ADDRCD_PHONE', code || CHR(31) || p, id
    FROM keyed, UNNEST(address_codes) AS code, UNNEST(phones) AS p
  UNION ALL SELECT 'F2_NAME~_ADDRESS~_PHONE', p || CHR(31) || start, id
    FROM keyed, UNNEST(phones) AS p, UNNEST(addresses__address_first3) AS start
  UNION ALL SELECT 'F3_NAME~_CIF', cif, id
    FROM keyed, UNNEST(customer_ids) AS cif
  UNION ALL SELECT 'F4_NAME_ADDRCD_PHONE~', person_name || CHR(31) || code, id
    FROM keyed, UNNEST(address_codes) AS code
  UNION ALL SELECT 'F5_COMPANY~_PHONE_POSTAL', p || CHR(31) || postal, id
    FROM keyed, UNNEST(phones) AS p, UNNEST(postal_codes) AS postal
  UNION ALL SELECT 'F6_COMPANY~_ADDRCD_PHONE', code || CHR(31) || p, id
    FROM keyed, UNNEST(address_codes) AS code, UNNEST(phones) AS p
  UNION ALL SELECT 'X6_GIVEN_ADDRCD_PHONE', given_name || CHR(31) || code || CHR(31) || p, id
    FROM keyed, UNNEST(address_codes) AS code, UNNEST(phones) AS p
) JOIN (SELECT rule, i FROM UNNEST(rule_names()) AS rule WITH OFFSET AS i) AS rules USING (rule)
WHERE key IS NOT NULL;

-- rule_keys is the index: every record's rule keys. A record made again gets its new keys in place of its old ones.
CREATE TABLE IF NOT EXISTS rule_keys CLUSTER BY key AS SELECT i, key, id FROM made_rule_keys WHERE FALSE;

-- when: EXISTS (SELECT 1 FROM batch_records WHERE batch < (SELECT batch FROM this_batch))
DELETE FROM rule_keys WHERE id IN (SELECT id FROM batch_records);

INSERT INTO rule_keys SELECT i, key, id FROM made_rule_keys;

-- rule_blocks holds every record of each rule key the batch holds, and n, how many records hold the key. In a build,
-- every record is the batch's.
-- when: NOT @lookup AND EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
CREATE OR REPLACE TEMP TABLE rule_blocks AS
SELECT i, key, id, TRUE AS in_batch, COUNT(*) OVER (PARTITION BY i, key) AS n FROM rule_keys;

-- when: @lookup OR NOT EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
CREATE OR REPLACE TEMP TABLE rule_blocks AS
SELECT i, key, id, id IN (SELECT id FROM batch_records) AS in_batch, COUNT(*) OVER (PARTITION BY i, key) AS n
FROM rule_keys
JOIN (SELECT DISTINCT i, key FROM made_rule_keys WHERE id IN (SELECT id FROM batch_records)) USING (i, key);


-- ==================== 2. The points ====================
-- A pair's points are its log2 odds of being one person: the prior, plus each comparison's bits at the pair's level,
-- added in the model's order, so that the sum is Splink's to the last bit.
-- The same name (level 6) weighs by how rare it is. Two records share a name that n of the run's named records hold
-- by chance (n − 1)/(named − 1) of the time. That is the name's own u, in place of the level's, so its bits are
-- name_most − log2(n − 1), where name_most is what a name that only two records hold is worth. Averaged over the
-- records, the names' u is the level's.

-- name_counts holds how many of the run's records hold each name. A lookup reads the run's.
-- shortcut: counted again in each job, a scan of every name; keep it by batch should an update's bytes call for it. A
-- pair keeps the points its name's count gave when it was scored.
-- when: NOT @lookup
CREATE OR REPLACE TABLE name_counts CLUSTER BY person_name AS
SELECT person_name, COUNT(*) AS n FROM records WHERE person_name IS NOT NULL GROUP BY person_name;

-- level_bits holds, in one row, the prior and an array of bits for each comparison: the bits of level γ are at
-- OFFSET(γ + 1), so a missing side (level -1) is at OFFSET(0) and weighs 0. fit.sql's model has every level from 0 up.
CREATE OR REPLACE TEMP TABLE level_bits AS
WITH size AS (SELECT COUNT(*) + @outside AS run_records, (SELECT SUM(n) FROM name_counts) AS named FROM records),
rate AS (  -- λ is a per-pair rate, so it is rescaled to the run's size, as fit_model.py's fitted() does, and held a hair
           -- under 1, so that its log-odds stay finite (fit_model.py's LAMBDA_CAP)
  SELECT LEAST(f.probability * (f.fit_records - 1) / GREATEST(size.run_records - 1, 1),
               1 - CAST(0.000000001 AS FLOAT64)) AS rate
  FROM fit AS f, size
),
prior AS (  -- the prior is fit's own if the run has as many records as when fit ran, else the rescaled λ's bits
  SELECT IF(f.records = size.run_records, f.prior_bits, LOG(rate.rate / (1 - rate.rate), 2)) AS prior_bits
  FROM fit AS f, size, rate
)
SELECT
  (SELECT prior_bits FROM prior) AS prior_bits,
  ARRAY_CONCAT([CAST(0 AS FLOAT64)], ARRAY(SELECT bits FROM model WHERE comparison = 'name' ORDER BY gamma)) AS name,
  ARRAY_CONCAT([CAST(0 AS FLOAT64)], ARRAY(SELECT bits FROM model WHERE comparison = 'company' ORDER BY gamma)) AS company,
  ARRAY_CONCAT([CAST(0 AS FLOAT64)], ARRAY(SELECT bits FROM model WHERE comparison = 'address' ORDER BY gamma)) AS address,
  ARRAY_CONCAT([CAST(0 AS FLOAT64)], ARRAY(SELECT bits FROM model WHERE comparison = 'phone' ORDER BY gamma)) AS phone,
  ARRAY_CONCAT([CAST(0 AS FLOAT64)], ARRAY(SELECT bits FROM model WHERE comparison = 'cif' ORDER BY gamma)) AS cif,
  ARRAY_CONCAT([CAST(0 AS FLOAT64)], ARRAY(SELECT bits FROM model WHERE comparison = 'birth' ORDER BY gamma)) AS birth,
  (SELECT m.bits + LOG(m.file_u * GREATEST(size.named - 1, 1), 2) FROM model AS m, size
   WHERE m.comparison = 'name' AND m.gamma = 6) AS name_most;

-- bits_at gives a level's bits. gamma is ANY TYPE, as DuckDB computes a typed parameter's argument twice, and here the
-- argument is a whole comparison.
CREATE OR REPLACE TEMP FUNCTION bits_at(levels ANY TYPE, gamma ANY TYPE) AS (levels[OFFSET(gamma + 1)]);

-- name_bits gives the name's bits: by held, the records that hold it, if the names are the same (2 at least, as the
-- pair's own two do), else the level's.
CREATE OR REPLACE TEMP FUNCTION name_bits(gamma_name INT64, held INT64, w ANY TYPE) AS (
  IF(gamma_name = 6, w.name_most - LOG(GREATEST(COALESCE(held, 2), 2) - 1, 2), bits_at(w.name, gamma_name))
);

-- points_of gives a pair's points. Its parameters are called gamma_…, as DuckDB would put a parameter called name in
-- place of the field w.name too.
CREATE OR REPLACE TEMP FUNCTION points_of(gamma_name INT64, name_held INT64, gamma_company INT64, gamma_address INT64,
                                          gamma_phone INT64, gamma_cif INT64, gamma_birth INT64, w ANY TYPE) AS (
  w.prior_bits + name_bits(gamma_name, name_held, w) + bits_at(w.company, gamma_company)
  + bits_at(w.address, gamma_address)
  + bits_at(w.phone, gamma_phone) + bits_at(w.cif, gamma_cif) + bits_at(w.birth, gamma_birth)
  - home_bits(gamma_name, gamma_company, bits_at(w.address, gamma_address), bits_at(w.phone, gamma_phone))
);

-- probability_of turns points into a probability, 1 / (1 + 2^-points), in two forms so that POWER never overflows.
CREATE OR REPLACE TEMP FUNCTION probability_of(points FLOAT64) AS (
  CASE WHEN points >= 0 THEN CAST(1 AS FLOAT64) / (CAST(1 AS FLOAT64) + POWER(CAST(2 AS FLOAT64), -points))
       ELSE POWER(CAST(2 AS FLOAT64), points) / (CAST(1 AS FLOAT64) + POWER(CAST(2 AS FLOAT64), points))
  END
);


-- ==================== 3. The keys ====================
-- A generator makes a key from one or more fields, and the records that share the key form a block. Every pair of a
-- block is worth a look, so together the generators must reach every pair that could score @keep_from.

-- planned_keys holds the generators whose keys the index holds. lists is TRUE for those that the build's key plan keeps
-- (step 4): every later job lists pairs by them. The others are there for a lookup, which may be asked for a name, a
-- company, a birth date or a phone alone. A build makes every generator's keys first: until its plan, this holds none.
-- when: NOT @lookup AND EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
CREATE OR REPLACE TABLE planned_keys (g INT64, lists BOOL);

-- key_generators is the menu that the key plan chooses from. A generator's parts say what its key is made of, one part
-- or two, and so what two records with the same key share. To add one, give it a number of its own (g: its bit in a
-- pair's mask, an INT64, so 62 at most). To run without one, delete its line.
CREATE OR REPLACE TEMP FUNCTION key_generators() AS ([
  STRUCT(0 AS g, 'name' AS name, ['name'] AS parts), STRUCT(1, 'rare_name', ['rare_name']),
  STRUCT(2, 'company', ['company']), STRUCT(3, 'birth', ['birth']), STRUCT(4, 'phone', ['phone']),
  STRUCT(5, 'phone_typo', ['phone_typo']), STRUCT(6, 'postal', ['postal']),
  STRUCT(7, 'address_code', ['address_code']), STRUCT(8, 'address', ['address']), STRUCT(9, 'cif', ['cif']),
  STRUCT(10, 'cif_typo', ['cif_typo']),
  -- a field alone, among the records that hold an address: a close address shares no value of its own
  STRUCT(11, 'name_if_address', ['name_if_address']), STRUCT(12, 'given_if_address', ['given_if_address']),
  STRUCT(13, 'company_if_address', ['company_if_address']), STRUCT(14, 'birth_if_address', ['birth_if_address']),
  STRUCT(15, 'name_typo_address_start', ['name_typo', 'address_start']),
  STRUCT(16, 'name_birth', ['name', 'birth_typo']), STRUCT(17, 'given_birth', ['given', 'birth']),
  STRUCT(18, 'first_birth', ['name_first', 'birth']), STRUCT(19, 'last_birth', ['name_last', 'birth']),
  STRUCT(20, 'company_birth', ['company', 'birth_typo']),
  STRUCT(21, 'name_phone', ['name', 'phone_typo']), STRUCT(22, 'given_phone', ['given', 'phone_typo']),
  STRUCT(23, 'first_phone', ['name_first', 'phone_typo']), STRUCT(24, 'last_phone', ['name_last', 'phone_typo']),
  STRUCT(25, 'company_phone', ['company', 'phone_typo']),
  STRUCT(26, 'name_postal', ['name', 'postal']), STRUCT(27, 'given_postal', ['given', 'postal']),
  STRUCT(28, 'first_postal', ['name_first', 'postal']), STRUCT(29, 'last_postal', ['name_last', 'postal']),
  STRUCT(30, 'company_postal', ['company', 'postal']),
  STRUCT(31, 'name_code', ['name', 'address_code']), STRUCT(32, 'given_code', ['given', 'address_code']),
  STRUCT(33, 'first_code', ['name_first', 'address_code']), STRUCT(34, 'last_code', ['name_last', 'address_code']),
  STRUCT(35, 'company_code', ['company', 'address_code']),
  STRUCT(36, 'name_address', ['name', 'address']), STRUCT(37, 'given_address', ['given', 'address']),
  STRUCT(38, 'first_address', ['name_first', 'address']), STRUCT(39, 'last_address', ['name_last', 'address']),
  STRUCT(40, 'company_address', ['company', 'address']),
  -- two parts that each forgive a typo would make a key of each pair of their values: about a hundred for a record
  STRUCT(41, 'birth_phone', ['birth', 'phone_typo']), STRUCT(48, 'birth_typo_phone', ['birth_typo', 'phone']),
  STRUCT(42, 'birth_postal', ['birth_typo', 'postal']),
  STRUCT(43, 'birth_code', ['birth_typo', 'address_code']), STRUCT(44, 'birth_address', ['birth_typo', 'address']),
  STRUCT(45, 'phone_postal', ['phone_typo', 'postal']), STRUCT(46, 'phone_code', ['phone_typo', 'address_code']),
  STRUCT(47, 'phone_address', ['phone_typo', 'address'])
]);

-- made_keys makes the keys of the batch's records (in a lookup, of every record) from their parts, a value each. A
-- record has a part for each of its phones, addresses and customer IDs, so two records that share any of them share a
-- key. The parts:
--   name, name_first, name_last   the name's reading, and its first and its last letter. The letters and the given name
--                 are made only for a record that holds more than a name, as they make keys with another field alone.
--   rare_name     a name that few enough records hold for it to reach @keep_from with nothing else. A record's name can
--                 only become commoner, so an index made when it was rare misses no pair.
--   …_typo        the value whole, and the value with each character left out in turn, so that two values one typo
--                 apart share one. In a run of equal characters any gives the same value, so only the first is made.
--   …_if_address  the field of a record that holds an address, a code or a postal code
-- A customer ID makes parts only if the model gives its agreement some weight. IDs handed out in sequence share their
-- …_typo values by chance, as many as their neighbours make.
-- same is the number of keys that two records with the same values share, on one of those keys, and NULL on the others:
-- the key plan counts such a pair once.
-- shortcut: two values of one record that are one typo apart share a key, so that record stands in their block twice,
-- and n counts it twice; make the keys DISTINCT if many records hold such values.
CREATE OR REPLACE TEMP TABLE made_keys AS
WITH keyed AS (
  SELECT r.*, nc.n AS held, w,
         ARRAY_LENGTH(r.address_codes) + ARRAY_LENGTH(r.addresses__address) + ARRAY_LENGTH(r.postal_codes) > 0
           AS has_address,
         EXISTS (SELECT 1 FROM UNNEST(w.cif) AS weight WHERE weight > 0) AS cif_weighs
  FROM records AS r LEFT JOIN name_counts AS nc ON nc.person_name = r.person_name CROSS JOIN level_bits AS w
  WHERE @lookup OR id IN (SELECT id FROM batch_records)
),
typed AS (  -- the values that …_typo parts are made of
  SELECT id, 'birth_typo' AS part, birth_date AS x FROM keyed WHERE birth_date IS NOT NULL
  UNION ALL SELECT id, 'phone_typo', p FROM keyed, UNNEST(phones) AS p
  UNION ALL SELECT id, 'name_typo', person_name__kana_fold FROM keyed WHERE has_address AND person_name IS NOT NULL
  UNION ALL SELECT id, 'cif_typo', cif FROM keyed, UNNEST(customer_ids) AS cif WHERE cif_weighs
),
typos AS (
  SELECT id, part, i > LENGTH(x) AS whole, SUBSTR(x, 1, i - 1) || SUBSTR(x, i + 1) AS v, ARRAY_LENGTH(cuts) AS made
  FROM (SELECT id, part, x,  -- cuts: the places whose character is left out, and one past the end for the whole value
               ARRAY(SELECT i FROM UNNEST(GENERATE_ARRAY(1, LENGTH(x) + 1)) AS i
                     WHERE i = 1 OR i > LENGTH(x) OR SUBSTR(x, i - 1, 1) <> SUBSTR(x, i, 1)) AS cuts
        FROM typed),
    UNNEST(cuts) AS i
),
parts AS (
  SELECT id, p.part, p.v, 1 AS same
  FROM (SELECT *, has_address OR birth_date IS NOT NULL OR ARRAY_LENGTH(phones) > 0 AS has_more FROM keyed) AS k,
    UNNEST([
      STRUCT('name' AS part, k.person_name__kana_fold_long_vowel AS v),
      STRUCT('rare_name', IF(NOT @lookup AND k.w.prior_bits + name_bits(6, k.held, k.w) >= @keep_from,
                             k.person_name, NULL)),
      STRUCT('name_first', IF(k.has_more, SUBSTR(k.person_name__kana_fold_long_vowel, 1, 1), NULL)),
      STRUCT('name_last', IF(k.has_more, SUBSTR(k.person_name__kana_fold_long_vowel, -1), NULL)),
      STRUCT('given', IF(k.has_more, k.given_name__kana_fold, NULL)),
      STRUCT('company', k.company_name__nfkc_strip_legal_form_kana_fold),
      STRUCT('birth', k.birth_date),
      STRUCT('name_if_address', IF(k.has_address, k.person_name__kana_fold_long_vowel, NULL)),
      STRUCT('given_if_address', IF(k.has_address, k.given_name__kana_fold, NULL)),
      STRUCT('company_if_address', IF(k.has_address, k.company_name__nfkc_strip_legal_form_kana_fold, NULL)),
      STRUCT('birth_if_address', IF(k.has_address, k.birth_date, NULL))
    ]) AS p
  WHERE p.v IS NOT NULL
  UNION ALL SELECT id, 'phone', v, 1 FROM keyed, UNNEST(phones) AS v
  UNION ALL SELECT id, 'postal', v, 1 FROM keyed, UNNEST(postal_codes) AS v
  UNION ALL SELECT id, 'address_code', v, 1 FROM keyed, UNNEST(address_codes) AS v
  UNION ALL SELECT id, 'address', v, 1 FROM keyed, UNNEST(addresses__address) AS v
  UNION ALL SELECT id, 'address_start', v, 1 FROM keyed, UNNEST(addresses__address_first3) AS v
  UNION ALL SELECT id, 'cif', v, 1 FROM keyed, UNNEST(customer_ids) AS v WHERE cif_weighs
  UNION ALL SELECT id, part, v, IF(whole, made, NULL) FROM typos
),
made AS (  -- the generators that this job makes the keys of
  SELECT k.g, k.parts[OFFSET(0)] AS part, k.parts[SAFE_OFFSET(1)] AS other FROM UNNEST(key_generators()) AS k
  WHERE k.g IN (SELECT g FROM planned_keys) OR NOT EXISTS (SELECT 1 FROM planned_keys)
)
-- A key is kept as key_hash of its text, an INT64, because every join and GROUP BY below moves the keys, and an INT64
-- is smaller than most texts. Two texts with the same hash put their two blocks together. That block lists more pairs
-- for the model to score, and if it reaches @oversized records, the gate treats it as it treats any such block.
SELECT made.g, key_hash(a.v) AS key, a.id, a.same
FROM made JOIN parts AS a ON a.part = made.part WHERE made.other IS NULL
UNION ALL
SELECT made.g, key_hash(a.v || CHR(31) || b.v), a.id, a.same * b.same
FROM made JOIN parts AS a ON a.part = made.part JOIN parts AS b ON b.part = made.other AND b.id = a.id;

-- every_key is the index: every record's keys. An update writes its batch's here. The build does once it has its plan
-- (step 4).
CREATE TABLE IF NOT EXISTS every_key CLUSTER BY key AS SELECT g, key, id FROM made_keys WHERE FALSE;

-- when: EXISTS (SELECT 1 FROM batch_records WHERE batch < (SELECT batch FROM this_batch))
DELETE FROM every_key WHERE id IN (SELECT id FROM batch_records);

-- when: @lookup OR NOT EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
INSERT INTO every_key SELECT g, key, id FROM made_keys;

-- block_size gives the whole size of a block that a lookup read only a part of. In an update it is empty.
-- when: @lookup OR NOT EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
CREATE TEMP TABLE IF NOT EXISTS block_size (g INT64, key INT64, n INT64);

-- key_blocks holds every record of each block that the batch is in, and n, the block's size in the run. A block of one
-- makes no pair, so it is left out, but a lookup keeps its own record's. In a build, every record is the batch's, and
-- the index is still empty: its blocks are those of the keys made, every generator's. again, which only a build's
-- plan needs, is how many of the record's pairs in the block it would count again, as they share the generator's other
-- keys too.
-- when: @lookup OR NOT EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
CREATE OR REPLACE TEMP TABLE key_blocks AS
WITH touched AS (  -- held: the block's records in records, all of them but in a lookup
  SELECT e.g, e.key, e.id, COUNT(*) OVER (PARTITION BY e.g, e.key) AS held
  FROM every_key AS e
  JOIN (SELECT DISTINCT g, key FROM made_keys WHERE id IN (SELECT id FROM batch_records)) USING (g, key)
  WHERE @lookup OR e.g IN (SELECT g FROM planned_keys WHERE lists)
)
SELECT t.g, t.key, t.id, t.id IN (SELECT id FROM batch_records) AS in_batch, COALESCE(u.n, t.held) AS n, 0 AS again
FROM touched AS t LEFT JOIN block_size AS u USING (g, key)
WHERE (t.held > 1 OR @lookup)
  AND (COALESCE(u.n, t.held) > 1 OR t.id IN (SELECT id FROM batch_records));

-- when: NOT @lookup AND EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
CREATE OR REPLACE TEMP TABLE key_blocks AS
SELECT g, key, id, TRUE AS in_batch, n, IF(same > 1, (alike - 1) * (same - 1), 0) AS again
FROM (SELECT g, key, id, same, COUNT(*) OVER (PARTITION BY g, key) AS n,
             COUNT(same) OVER (PARTITION BY g, key) AS alike FROM made_keys)
WHERE n > 1;


-- ==================== 4. The key plan ====================
-- Listing the pairs of every generator would list most pairs many times. The plan (plan_keys.py) takes each pattern of
-- levels, one a comparison, that reaches @keep_from at the run's size, and which generators' keys its pairs surely
-- share. It keeps the cheapest set of generators that together list every pattern. So each build chooses its keys from
-- its own model, its own blocks and the fields that its records hold together. A generator's cost is the pairs that its
-- blocks hold.
--   - A pattern compares only fields that two records or more hold together: if no record holds a person's name and a
--     company's, no pair can agree on both.
--   - The gate may skip a block of @oversized records or more (step 5). So where a generator without such a block lists
--     a pattern too, the plan counts on that one.
--   - An update lists with the build's keys. A bigger run has a lower prior, so fewer patterns reach @keep_from.
--   - shortcut: the plan knows only the fields that the build's records hold together. If a batch brings the first
--     records that hold two others together, their pairs may share no key: build again.
--   - A comparison whose agreement weighs nothing (m = u) counts for no key: in a file whose IDs were handed out in
--     sequence, a …_typo key on the ID lists neighbours by chance.
--   - A lookup plans nothing: it lists with every generator of the index, as those keys are what it reports.
--   - shortcut: a pair at a pattern that no key surely lists is lost if it doesn't share the key that likely does.
--     report.txt's COVERAGE names those patterns.

-- level_atoms says what the pairs at a level share, as functions.sql tests the level: all of them (sure) or nearly all
-- (likely). The words are the parts of key_generators. A level that shares nothing has no row.
--   name      equal names also read alike. Two names with a high Jaro–Winkler (level 3) share their first letter or
--             their last, two variants, unless both ends are written wrong. They are nearly always one typo apart.
--   address   the same address (level 3) is an equal code or an equal address: two variants. A close address (level 2)
--             nearly always starts with the same three characters.
--   phone, cif, birth   one digit off (level 1) is one typo apart.
-- plan_keys.py adds two words: rare_name, where nothing but an equal name speaks for the pair, and …_if_address, where
-- both records hold an address.
CREATE OR REPLACE TEMP FUNCTION level_atoms() AS ([
  STRUCT('name' AS comparison, 6 AS gamma, 0 AS variant, ['name', 'name_first', 'name_last', 'name_typo'] AS sure,
         ARRAY<STRING>[] AS likely),
  STRUCT('name', 5, 0, ['name', 'name_first', 'name_last', 'name_typo'], ARRAY<STRING>[]),
  STRUCT('name', 4, 0, ['name', 'name_first', 'name_last'], ['name_typo']),
  STRUCT('name', 3, 0, ['name_first'], ['name_typo']), STRUCT('name', 3, 1, ['name_last'], ['name_typo']),
  STRUCT('name', 2, 0, ['given'], ARRAY<STRING>[]),
  STRUCT('company', 2, 0, ['company'], ARRAY<STRING>[]),
  STRUCT('address', 3, 0, ['address_code'], ['postal', 'address_start']),
  STRUCT('address', 3, 1, ['address', 'address_start'], ['postal']),
  STRUCT('address', 2, 0, ARRAY<STRING>[], ['address_start']),
  STRUCT('address', 1, 0, ['postal'], ARRAY<STRING>[]),
  STRUCT('phone', 2, 0, ['phone', 'phone_typo'], ARRAY<STRING>[]),
  STRUCT('phone', 1, 0, ['phone_typo'], ARRAY<STRING>[]),
  STRUCT('cif', 2, 0, ['cif', 'cif_typo'], ARRAY<STRING>[]), STRUCT('cif', 1, 0, ['cif_typo'], ARRAY<STRING>[]),
  STRUCT('birth', 2, 0, ['birth', 'birth_typo'], ARRAY<STRING>[]),
  STRUCT('birth', 1, 0, ['birth_typo'], ARRAY<STRING>[])
]);

-- key_plan holds the plan, plan_keys' answer (a build's alone), and kept, the generators that list pairs in this job. A
-- generator's cost counts each pair from both ends. Both columns come from
-- an aggregate of the one answer, so that plan_keys runs once (fit.sql, section 3). plan_keys gets its rows in a fixed
-- order, as BigQuery gives them in any, and the plan lists patterns of equal points in the order it met them.
-- when: NOT @lookup AND EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
CREATE OR REPLACE TEMP TABLE key_plan AS
WITH costs AS (SELECT g, SUM(n - 1 - again) AS cost, MAX(n) >= @oversized AS gated FROM key_blocks GROUP BY g),
held AS (  -- the fields that a record holds, by comparison, and how many records hold just those
  SELECT name, company, address, phone, cif, birth, COUNT(*) AS n
  FROM (SELECT person_name IS NOT NULL AS name, company_name__nfkc_strip_legal_form_kana_fold IS NOT NULL AS company,
               ARRAY_LENGTH(address_codes) + ARRAY_LENGTH(addresses__address) + ARRAY_LENGTH(postal_codes) > 0
                 AS address,
               ARRAY_LENGTH(phones) > 0 AS phone, ARRAY_LENGTH(customer_ids) > 0 AS cif, birth_date IS NOT NULL AS birth
        FROM records)
  GROUP BY name, company, address, phone, cif, birth
),
planned AS (
  SELECT plan_keys(TO_JSON_STRING(STRUCT(
    (SELECT ARRAY_AGG(STRUCT(comparison, gamma, label,  -- the same name at its most, as two records hold it
                              IF(comparison = 'name' AND gamma = 6, (SELECT name_most FROM level_bits), bits) AS bits)
                      ORDER BY position DESC, gamma) FROM model) AS model,
    (SELECT prior_bits FROM level_bits) AS prior_bits, @keep_from AS floor,
    (SELECT ARRAY_AGG(STRUCT(gen.g AS g, gen.name AS name, gen.parts AS parts, COALESCE(costs.cost, 0) AS cost,
                             COALESCE(costs.gated, FALSE) AS gated)
                      ORDER BY gen.g)
     FROM UNNEST(key_generators()) AS gen LEFT JOIN costs ON costs.g = gen.g) AS generators,
    (SELECT ARRAY_AGG(t) FROM held AS t) AS held,
    (SELECT ARRAY_AGG(t) FROM UNNEST(level_atoms()) AS t) AS levels
  ))) AS answer
)
SELECT plan, ARRAY(SELECT CAST(JSON_VALUE(k, '$.g') AS INT64) FROM UNNEST(JSON_QUERY_ARRAY(plan, '$.kept')) AS k) AS kept
FROM (SELECT ANY_VALUE(answer) AS plan FROM planned);

-- when: @lookup OR NOT EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
CREATE OR REPLACE TEMP TABLE key_plan AS
SELECT CAST(NULL AS STRING) AS plan, ARRAY_AGG(g) AS kept FROM planned_keys WHERE lists OR @lookup;

-- The generators that a build's plan keeps become the run's, with those that a lookup of one field needs, and only now
-- does the build write their keys to the index.
-- when: NOT @lookup AND EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
CREATE OR REPLACE TABLE planned_keys AS
SELECT gen.g, gen.g IN UNNEST(p.kept) AS lists FROM key_plan AS p, UNNEST(key_generators()) AS gen
WHERE gen.g IN UNNEST(p.kept) OR gen.name IN ('name', 'company', 'birth', 'phone');

-- when: NOT @lookup AND EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
INSERT INTO every_key SELECT g, key, id FROM made_keys WHERE g IN (SELECT g FROM planned_keys);

-- big_blocks holds the blocks of @oversized records or more, for steps 5 and 6, and lists says whether their generator
-- lists pairs in this job. It is a table of its own because BigQuery bills a scan of key_blocks whole, whatever its
-- WHERE keeps.
CREATE OR REPLACE TEMP TABLE big_blocks AS
SELECT b.*, b.g IN UNNEST((SELECT kept FROM key_plan)) AS lists
FROM key_blocks AS b WHERE b.n >= @oversized AND b.g IN (SELECT g FROM planned_keys);

-- listed holds every pair of the smaller blocks that the batch is in. mask has a bit for each generator that lists it.
-- The generators that the plan leaves out go before the join: DuckDB would otherwise make their pairs too, which can be
-- most of all, and drop them after it.
CREATE OR REPLACE TEMP TABLE listed AS
SELECT LEAST(a.id, b.id) AS l, GREATEST(a.id, b.id) AS r, BIT_OR(CAST(1 AS INT64) << a.g) AS mask
FROM (SELECT g, key, id FROM key_blocks
      WHERE in_batch AND n < @oversized AND g IN (SELECT g FROM key_plan, UNNEST(kept) AS g)) AS a
JOIN key_blocks AS b ON a.g = b.g AND a.key = b.key AND a.id <> b.id AND (NOT b.in_batch OR a.id < b.id)
GROUP BY l, r;


-- ==================== 5. The gate ====================
-- A placeholder makes no key (records.sql blanks it), so a block of @oversized records or more is a common value: a
-- big family's name, or a dummy phone that too few customers hold to be blanked. Few of its pairs are matches, and
-- they grow with the square of its size. So the gate scores a sample first, and lists the block only if a sampled pair
-- has @search_floor points or more.
--   - The sample pairs the block's first @oversized batch records by hash with its first @oversized records, less the
--     pairs already listed. Only a twins' head is sampled.
--   - shortcut: a block of more than @largest_listed records is never listed, and a pair that only it holds is lost.
--     The keys that join its field to another find the pairs that could score. The report counts these blocks.
-- gated gives each big block its verdict: listed, or why not. It also names the block's head, and holds the mask of its
-- generator and its twins' (NULL where the block lists no pairs).
CREATE OR REPLACE TEMP TABLE gated AS
WITH
-- twins finds the big blocks of two generators that hold the same records, such as a name's and its reading's. The
-- first generator's is the head: it alone is sampled and lists the pairs, with every twin's bit in mask.
-- shortcut: two blocks are taken as the same if their sizes, least and greatest IDs and XORed ID hashes are equal; two
-- others would be so 2^-60 of the time. Smaller twins aren't looked for: their pairs are listed twice and kept once.
prints AS (
  SELECT g, key, n, BIT_XOR(er_hash(id)) AS print, MIN(id) AS lo, MAX(id) AS hi
  FROM big_blocks WHERE lists GROUP BY g, key, n
),
twins AS (  -- the head is the first generator's least key; its other blocks of the same records head themselves
  SELECT p.g, p.key, s.mask, p.first_g AS head_g, IF(p.g = p.first_g, p.key, p.first_key) AS head_key
  FROM (SELECT g, key, n, print, lo, hi,
               FIRST_VALUE(g) OVER (PARTITION BY n, print, lo, hi ORDER BY g, key) AS first_g,
               FIRST_VALUE(key) OVER (PARTITION BY n, print, lo, hi ORDER BY g, key) AS first_key
        FROM prints) AS p
  JOIN (SELECT n, print, lo, hi, BIT_OR(CAST(1 AS INT64) << g) AS mask FROM prints GROUP BY n, print, lo, hi) AS s
    ON s.n = p.n AND s.print = p.print AND s.lo = p.lo AND s.hi = p.hi
),
ranked AS (  -- nth_in_block is a record's place in its block by hash, and nth_in_batch its place among the batch's
  SELECT k.g, k.key, k.id, k.in_batch,
         ROW_NUMBER() OVER (PARTITION BY k.g, k.key ORDER BY er_hash(k.id)) AS nth_in_block,
         IF(k.in_batch, ROW_NUMBER() OVER (PARTITION BY k.g, k.key, k.in_batch ORDER BY er_hash(k.id)), NULL)
           AS nth_in_batch
  FROM big_blocks AS k JOIN twins AS t ON t.g = k.g AND t.key = k.key
  WHERE k.n <= @largest_listed AND t.head_g = k.g AND t.head_key = k.key  -- a twin leaves its sample to its head
),
gate_pairs AS (
  SELECT DISTINCT a.g, a.key, LEAST(a.id, b.id) AS l, GREATEST(a.id, b.id) AS r
  FROM ranked AS a JOIN ranked AS b ON a.g = b.g AND a.key = b.key AND a.id <> b.id
  WHERE a.nth_in_batch <= @oversized AND b.nth_in_block <= @oversized
    AND NOT EXISTS (SELECT 1 FROM listed AS seen WHERE seen.l = LEAST(a.id, b.id) AND seen.r = GREATEST(a.id, b.id))
),
-- name_score is an argument of name_level, not a part of it, so that it runs once a pair on BigQuery (seen there, not
-- documented).
gate_scored AS (
  SELECT p.l, p.r,
         points_of(name_level(x, y, name_score(x, y)), nc.n, gamma_company(x, y), gamma_address(x, y),
                   gamma_phone(x, y), gamma_cif(x, y), gamma_birth(x, y), w) AS points
  FROM (SELECT DISTINCT l, r FROM gate_pairs) AS p JOIN compared AS x ON x.id = p.l JOIN compared AS y ON y.id = p.r
  LEFT JOIN name_counts AS nc ON nc.person_name = x.person_name CROSS JOIN level_bits AS w
),
stats AS (
  SELECT p.g, p.key, COUNT(*) AS sampled, MAX(s.points) AS best,
         COUNT(CASE WHEN s.points >= @search_floor THEN 1 END) AS hits
  FROM gate_pairs AS p JOIN gate_scored AS s USING (l, r) GROUP BY p.g, p.key
)
SELECT z.g, z.key, z.n AS records, pairs_of(z.n) AS pairs,
       COALESCE(s.sampled, 0) AS sampled, s.best, COALESCE(s.hits, 0) AS hits,
       CASE WHEN NOT z.lists THEN 'skipped: a cheaper key lists its pairs'
            WHEN z.n > @largest_listed THEN 'skipped: too big to list whole'
            WHEN COALESCE(s.hits, 0) > 0 THEN 'listed'
            WHEN COALESCE(s.sampled, 0) = 0 THEN 'skipped: other keys list its sampled pairs'
            ELSE 'skipped: no sampled pair reaches the floor' END AS verdict,
       t.head_g, t.head_key, t.mask
FROM (SELECT DISTINCT g, key, n, lists FROM big_blocks) AS z
LEFT JOIN twins AS t ON t.g = z.g AND t.key = z.key
LEFT JOIN stats AS s ON s.g = t.head_g AND s.key = t.head_key;


-- ==================== 6. The candidates ====================
-- cands holds each pair once: step 4's, and every pair of a big block that the gate lists, from its head. generators
-- names those
-- that listed it, in order, joined by +.
CREATE OR REPLACE TABLE cands AS
WITH listed_or_gated AS (
  SELECT l, r, mask FROM listed
  UNION ALL
  SELECT LEAST(a.id, b.id), GREATEST(a.id, b.id), z.mask
  FROM big_blocks AS a  -- a gated block is a big one
  JOIN big_blocks AS b ON a.g = b.g AND a.key = b.key AND a.id <> b.id AND (NOT b.in_batch OR a.id < b.id)
  JOIN gated AS z ON z.g = a.g AND z.key = a.key
  WHERE a.in_batch AND z.verdict = 'listed' AND z.head_g = a.g AND z.head_key = a.key
),
pairs AS (SELECT l, r, BIT_OR(mask) AS mask FROM listed_or_gated GROUP BY l, r),
generator_names AS (  -- each mask becomes the generators' names, in their order, joined by +
  -- A join, not a subquery: BigQuery runs no subquery that reads a table by its outer row's mask (no equality).
  SELECT m.mask, STRING_AGG(gen.name, '+' ORDER BY gen.g) AS generators
  FROM (SELECT DISTINCT mask FROM pairs) AS m
  JOIN UNNEST(key_generators()) AS gen ON (m.mask >> gen.g) & 1 = 1
  GROUP BY m.mask
)
SELECT pairs.l, pairs.r, generator_names.generators FROM pairs JOIN generator_names USING (mask);


-- ==================== 7. The scores ====================
-- batch_scored gives each pair its levels and points, and keeps it if it has @keep_from points or a rule. Its pairs
-- are the candidates and the rules' pairs, each once, with the first rule that finds it (batch_pairs). The fuzzy rules'
-- tests are here. named is true if a name was compared, a person's or a company's.
CREATE OR REPLACE TEMP TABLE batch_scored AS
WITH rule_hits AS (
  SELECT a.i AS rule_rank, a.rule, LEAST(a.id, b.id) AS l, GREATEST(a.id, b.id) AS r
  FROM (SELECT b.*, rule_names()[SAFE_OFFSET(b.i)] AS rule FROM rule_blocks AS b) AS a
  JOIN rule_blocks AS b ON a.i = b.i AND a.key = b.key AND a.id <> b.id AND (NOT b.in_batch OR a.id < b.id)
  -- A function given a row reads all of its columns, so x and y are rows of compared, which holds only the columns
  -- the comparisons read.
  JOIN compared AS x ON x.id = a.id JOIN compared AS y ON y.id = b.id
  WHERE a.in_batch AND a.n < @oversized
    AND CASE a.rule  -- These are the fuzzy rules' tests. The exact rules (X1-X6) test their keys alone.
          WHEN 'F1_NAME~_ADDRCD_PHONE' THEN near_name(x, y)
          WHEN 'F2_NAME~_ADDRESS~_PHONE' THEN near_name(x, y) AND near_address(x, y)
          WHEN 'F3_NAME~_CIF' THEN near_name(x, y)
          WHEN 'F4_NAME_ADDRCD_PHONE~' THEN near_phone(x, y)
          WHEN 'F5_COMPANY~_PHONE_POSTAL' THEN near_company(x, y)
          WHEN 'F6_COMPANY~_ADDRCD_PHONE' THEN near_company(x, y)
          ELSE TRUE END
),
rule_pairs AS (  -- each pair a rule finds, with the first rule in order that finds it (the least rule_rank)
  SELECT l, r, MIN_BY(rule, rule_rank) AS rule FROM rule_hits GROUP BY l, r
),
batch_pairs AS (SELECT l, r, c.generators, p.rule FROM cands AS c FULL JOIN rule_pairs AS p USING (l, r)),
names_scored AS (  -- names_scored computes the names' Jaro–Winkler (s_name) once a pair
  SELECT p.l, p.r, p.generators, p.rule, x, y, name_score(x, y) AS s_name, nc.n AS name_held
  FROM batch_pairs AS p JOIN compared AS x ON x.id = p.l JOIN compared AS y ON y.id = p.r
  LEFT JOIN name_counts AS nc ON nc.person_name = x.person_name
),
levelled AS (
  SELECT l, r, generators, rule, name_held, name_level(x, y, s_name) AS gamma_name,
         gamma_company(x, y) AS gamma_company,
         gamma_address(x, y) AS gamma_address, gamma_phone(x, y) AS gamma_phone, gamma_cif(x, y) AS gamma_cif,
         gamma_birth(x, y) AS gamma_birth
  FROM names_scored
),
weighed AS (
  SELECT lv.*,
         points_of(gamma_name, name_held, gamma_company, gamma_address, gamma_phone, gamma_cif, gamma_birth,
                   w) AS points
  FROM levelled AS lv CROSS JOIN level_bits AS w
)
SELECT
  l AS id_l, r AS id_r, points,
  probability_of(points) AS match_probability,
  generators, rule, (gamma_name >= 0 OR gamma_company >= 0) AS named,
  gamma_name, gamma_company, gamma_address, gamma_phone, gamma_cif, gamma_birth
FROM weighed
WHERE points >= @keep_from OR rule IS NOT NULL;

-- scored holds every batch's pairs. A pair is scored in the batch that brings its later record. It is scored again,
-- in place of what was there, in a job that makes one of its records again.
CREATE TABLE IF NOT EXISTS scored AS SELECT * FROM batch_scored WHERE FALSE;

-- when: EXISTS (SELECT 1 FROM batch_records WHERE batch < (SELECT batch FROM this_batch))
DELETE FROM scored
WHERE id_l IN (SELECT id FROM batch_records) OR id_r IN (SELECT id FROM batch_records);

INSERT INTO scored SELECT * FROM batch_scored;
