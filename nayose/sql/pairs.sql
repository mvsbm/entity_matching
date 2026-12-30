-- Stage 3, pairs: find the pairs worth comparing, and give each one its points. Nothing merges here: the pairs kept are
-- the ones that people can review.
--
--   1. The points       what a pair's agreement is worth
--   2. The keys         what two records must share to be compared
--   3. The key plan     the cheapest kinds of key that find every pair worth keeping
--   4. The gate         a big block is listed only if a sample of its pairs holds a good one
--   5. The scores       each pair found, with its agreement and its points
--
-- The pairs are those of the batch's records with all the run's records. In a build, every record is the batch's. A
-- lookup runs this file on temporary tables that hold only its record's blocks (lookup.py).
--
-- Reads: records, this_batch and batch_records (records.sql), compared, model and fit (model.sql), block_size (a
--   lookup's).
-- Values (config.toml's [pairs]): a pair with @keep_from points or more is kept. A block of @oversized records or more
--   is big. It is listed if a sampled pair has @search_floor points, and never if it holds more than @largest_listed
--   records. @lookup is TRUE in a lookup, and @outside is how many of the run's records it didn't read.
-- Writes, for later jobs: blocking_keys (every record's keys: the index), chosen_keys (the kinds of key in it),
--   name_counts (how many records hold each name) and scored_pairs (every pair kept, of every batch).
--
-- x and y are a pair's two records, and l and r their IDs, the lower first. in_batch says that a record is one of
-- batch_records. A strict rule is a key too: its number is 100 and its place in strict_rules().
-- O(Δ·(b + L)) for Δ records of the batch and b the pairs of a record's keys, plus O(C·K·L²) to score C pairs.


-- ==================== 1. The points ====================
-- A pair's points are its log2 odds of being one customer: the prior, plus the bits of its level in each comparison.
-- Two things make them more exact:
--   - The same name weighs by how rare it is. Two records share a name that n of the run's named records hold by chance
--     (n − 1)/(named − 1) of the time. That is the name's own u, in place of the level's.
--   - Two people who share a home share its phone and its address. So where the names differ or are only similar, the
--     two are one piece of evidence, and the weaker one is taken off again.

-- when: NOT @lookup
CREATE OR REPLACE TABLE name_counts CLUSTER BY person_name AS
SELECT person_name, COUNT(*) AS n FROM records WHERE person_name IS NOT NULL GROUP BY person_name;

-- weights holds the model in one row. bits has ten places for each comparison: level's bits are at 10 · the
-- comparison's place + level + 1, so a missing side (-1) weighs 0. name_most is what a name that only two records hold
-- is worth.
CREATE OR REPLACE TEMP TABLE weights AS
WITH size AS (SELECT COUNT(*) + @outside AS records, (SELECT SUM(n) FROM name_counts) AS named FROM records),
rate AS (  -- λ is a rate per pair, so it is rescaled to the run's size, and held under 1 (fit_model.py's fitted)
  SELECT LEAST(f.probability * (f.fit_records - 1) / GREATEST(size.records - 1, 1),
               1 - CAST(0.000000001 AS FLOAT64)) AS rate
  FROM fit AS f, size
)
SELECT
  IF(f.records = size.records, f.prior_bits, LOG(rate.rate / (1 - rate.rate), 2)) AS prior_bits,
  ARRAY(SELECT COALESCE(m.bits, 0)
        FROM UNNEST(GENERATE_ARRAY(0, 10 * ARRAY_LENGTH(comparisons()) - 1)) AS place
        LEFT JOIN model AS m
          ON m.comparison = comparisons()[SAFE_OFFSET(DIV(place, 10))] AND m.level = MOD(place, 10) - 1
        ORDER BY place) AS bits,
  (SELECT m.bits + LOG(m.file_u * GREATEST(size.named - 1, 1), 2) FROM model AS m, size
   WHERE m.comparison = 'name' AND m.level = 6) AS name_most
FROM fit AS f, size, rate;

-- home_bits is what a phone and an address count twice. name, company, address and phone stand at 0 to 3.
CREATE OR REPLACE TEMP FUNCTION home_bits(agreement ANY TYPE, bits ANY TYPE) AS (
  IF(agreement[OFFSET(0)] IN (0, 1) OR agreement[OFFSET(1)] IN (0, 1),
     GREATEST(LEAST(bits[OFFSET(agreement[OFFSET(2)] + 21)], bits[OFFSET(agreement[OFFSET(3)] + 31)]), 0), 0)
);

-- rarity_bits is what a shared name is worth beyond its level's bits, by the records that hold it (2 at least).
CREATE OR REPLACE TEMP FUNCTION rarity_bits(agreement ANY TYPE, held INT64, w ANY TYPE) AS (
  IF(agreement[OFFSET(0)] = 6, w.name_most - LOG(GREATEST(COALESCE(held, 2), 2) - 1, 2) - w.bits[OFFSET(7)], 0)
);

CREATE OR REPLACE TEMP FUNCTION points_of(agreement ANY TYPE, held INT64, w ANY TYPE) AS (
  w.prior_bits + total(at_levels(agreement, w.bits)) + rarity_bits(agreement, held, w) - home_bits(agreement, w.bits)
);


-- ==================== 2. The keys ====================
-- The records that share a key form a block, and the pairs of a block are worth a look.

-- chosen_keys holds the kinds of key in the index. lists is TRUE for those that the build's plan keeps (section 3). The
-- others are there for a lookup, which may be asked for a name or a phone alone. Until a build's plan, it holds none.
-- when: NOT @lookup AND EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
CREATE OR REPLACE TABLE chosen_keys (kind INT64, lists BOOL);

-- made_keys makes the keys of the batch's records (in a lookup, of every record) from their parts. A record has a part
-- for each of its phones, addresses and customer numbers. The parts:
--   name_first, name_last    the first and the last letter of the name's reading
--   rare_name                a name that so few records hold that it reaches @keep_from with nothing else
--   …_typo                   the value whole, and the value with each character left out in turn, so that two values
--                            one typo apart share one. In a run of equal characters only the first is left out
--   …_if_address             the field of a record that holds an address
-- The letters and the given name are made only for a record that holds more than a name. A customer number makes keys
-- only if the model gives its agreement some weight: numbers handed out in sequence are typos of each other by chance.
-- same is how many keys two records with the same values share, on one of those keys, and NULL on the others: the key
-- plan counts such a pair once.
CREATE OR REPLACE TEMP TABLE made_keys AS
WITH keyed AS (
  SELECT r.*, ARRAY_LENGTH(address_codes) + ARRAY_LENGTH(streets) + ARRAY_LENGTH(postal_codes) > 0 AS has_address,
         NOT @lookup AND w.prior_bits + w.bits[OFFSET(7)]
           + rarity_bits([6], n.n, w) >= @keep_from AS is_rare
  FROM records AS r LEFT JOIN name_counts AS n USING (person_name) CROSS JOIN weights AS w
  WHERE @lookup OR id IN (SELECT id FROM batch_records)
),
plain AS (
  SELECT id, p.part, v
  FROM (SELECT *, has_address OR birth_date IS NOT NULL OR ARRAY_LENGTH(phones) > 0 AS has_more FROM keyed) AS k,
    UNNEST([
      STRUCT('name' AS part, [name_reading] AS items), STRUCT('rare_name', [IF(is_rare, person_name, NULL)]),
      STRUCT('name_first', [IF(has_more, SUBSTR(name_reading, 1, 1), NULL)]),
      STRUCT('name_last', [IF(has_more, SUBSTR(name_reading, -1), NULL)]),
      STRUCT('given_name', [IF(has_more, given_name_folded, NULL)]), STRUCT('company', [company_folded]),
      STRUCT('birth_date', [birth_date]), STRUCT('name_if_address', [IF(has_address, name_reading, NULL)]),
      STRUCT('given_name_if_address', [IF(has_address, given_name_folded, NULL)]),
      STRUCT('company_if_address', [IF(has_address, company_folded, NULL)]),
      STRUCT('birth_date_if_address', [IF(has_address, birth_date, NULL)]),
      STRUCT('phone', phones), STRUCT('postal_code', postal_codes), STRUCT('address_code', address_codes),
      STRUCT('address', streets), STRUCT('address_start', address_starts), STRUCT('customer_number', customer_numbers)
    ]) AS p, UNNEST(p.items) AS v
  WHERE v IS NOT NULL
),
typos AS (
  SELECT id, part, i > LENGTH(v) AS whole, SUBSTR(v, 1, i - 1) || SUBSTR(v, i + 1) AS v, ARRAY_LENGTH(cuts) AS made
  FROM (SELECT id, part || '_typo' AS part, v,  -- cuts: the places left out, and one past the end for the whole value
               ARRAY(SELECT i FROM UNNEST(GENERATE_ARRAY(1, LENGTH(v) + 1)) AS i
                     WHERE i = 1 OR i > LENGTH(v) OR SUBSTR(v, i - 1, 1) <> SUBSTR(v, i, 1)) AS cuts
        FROM (SELECT id, part, v FROM plain WHERE part IN ('birth_date', 'phone', 'customer_number')
              UNION ALL SELECT id, 'name', name_folded FROM keyed WHERE has_address AND name_folded IS NOT NULL)),
    UNNEST(cuts) AS i
),
parts AS (SELECT id, part, v, 1 AS same FROM plain UNION ALL SELECT id, part, v, IF(whole, made, NULL) FROM typos),
kinds AS (  -- the kinds that this job makes: every one until a build's plan, else the index's
  SELECT kind, SPLIT(name, ' + ')[OFFSET(0)] AS part_a, SPLIT(name, ' + ')[SAFE_OFFSET(1)] AS part_b,
         SPLIT(name, ' + ')[SAFE_OFFSET(2)] AS part_c
  FROM (SELECT kind, name FROM UNNEST(key_kinds()) AS name WITH OFFSET AS kind
        WHERE (kind IN (SELECT kind FROM chosen_keys) OR NOT EXISTS (SELECT 1 FROM chosen_keys))
          AND (name NOT LIKE 'customer_number%'
               OR EXISTS (SELECT 1 FROM model WHERE comparison = 'customer number' AND bits > 0))
        UNION ALL SELECT 100 + i, SPLIT(rule, ' ~ ')[OFFSET(0)] FROM UNNEST(strict_rules()) AS rule WITH OFFSET AS i)
)
-- A key is kept as the hash of its text, an INT64, as every join below moves it. Two texts with one hash put their
-- blocks together, which lists more pairs for the model to score.
SELECT k.kind, key_hash(a.v || COALESCE(CHR(31) || b.v, '') || COALESCE(CHR(31) || c.v, '')) AS key, a.id,
       a.same * IF(k.part_b IS NULL, 1, b.same) * IF(k.part_c IS NULL, 1, c.same) AS same
FROM kinds AS k JOIN parts AS a ON a.part = k.part_a
LEFT JOIN parts AS b ON b.part = k.part_b AND b.id = a.id LEFT JOIN parts AS c ON c.part = k.part_c AND c.id = a.id
WHERE (k.part_b IS NULL OR b.id IS NOT NULL) AND (k.part_c IS NULL OR c.id IS NOT NULL);

-- blocking_keys is the index: every record's keys. An update writes its batch's here, and a build does once it has its
-- plan.
CREATE TABLE IF NOT EXISTS blocking_keys CLUSTER BY key AS SELECT kind, key, id FROM made_keys WHERE FALSE;

-- when: EXISTS (SELECT 1 FROM batch_records WHERE batch < (SELECT batch FROM this_batch))
DELETE FROM blocking_keys WHERE id IN (SELECT id FROM batch_records);

-- when: @lookup OR NOT EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
INSERT INTO blocking_keys SELECT kind, key, id FROM made_keys;

-- block_size gives the whole size of a block that a lookup read only a part of. In an update it is empty.
-- when: @lookup OR NOT EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
CREATE TEMP TABLE IF NOT EXISTS block_size (kind INT64, key INT64, n INT64);

-- blocks holds every record of each block that the batch is in, and n, the block's size in the run. A block of one
-- makes no pair, so it is left out, but a lookup keeps its own record's. again, which only a build's plan needs, is how
-- many of the record's pairs in the block it would count again, as they share the kind's other keys too.
-- when: @lookup OR NOT EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
CREATE OR REPLACE TEMP TABLE blocks AS
WITH touched AS (
  SELECT e.kind, e.key, e.id, COUNT(*) OVER (PARTITION BY e.kind, e.key) AS held
  FROM blocking_keys AS e
  JOIN (SELECT DISTINCT kind, key FROM made_keys WHERE id IN (SELECT id FROM batch_records)) USING (kind, key)
  WHERE @lookup OR e.kind >= 100 OR e.kind IN (SELECT kind FROM chosen_keys WHERE lists)
)
SELECT t.kind, t.key, t.id, t.id IN (SELECT id FROM batch_records) AS in_batch, COALESCE(u.n, t.held) AS n, 0 AS again
FROM touched AS t LEFT JOIN block_size AS u USING (kind, key)
WHERE (t.held > 1 OR @lookup)
  AND (COALESCE(u.n, t.held) > 1 OR t.id IN (SELECT id FROM batch_records));

-- when: NOT @lookup AND EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
CREATE OR REPLACE TEMP TABLE blocks AS
SELECT kind, key, id, TRUE AS in_batch, n, IF(same > 1, (alike - 1) * (same - 1), 0) AS again
FROM (SELECT kind, key, id, same, COUNT(*) OVER (PARTITION BY kind, key) AS n,
             COUNT(same) OVER (PARTITION BY kind, key) AS alike FROM made_keys)
WHERE n > 1;


-- ==================== 3. The key plan ====================
-- Every kind of key would list most pairs many times. So plan_keys (plan_keys.py) takes each agreement that reaches
-- @keep_from, and the kinds of key that its pairs surely share (levels()). It keeps the cheapest kinds that together
-- list them all. A kind costs the pairs of its blocks. An agreement counts only if two records hold its fields together
-- (held). The gate may skip a big block, so a kind without one goes first. An update lists with the build's kinds: a
-- bigger run has a lower prior, so fewer agreements reach @keep_from. A lookup lists with every kind of the index.
-- shortcut: a batch that brings the first records to hold two fields together may make pairs that share no key, and an
-- agreement that no key surely lists loses the pairs without the key that it likely shares. report.txt's KEY PLAN names
-- those agreements.
-- when: NOT @lookup AND EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
CREATE OR REPLACE TEMP TABLE key_plan AS
WITH costs AS (SELECT kind, SUM(n - 1 - again) AS cost, MAX(n) >= @oversized AS gated FROM blocks GROUP BY kind),
held AS (  -- which comparisons a record can be compared in: its agreement with itself says it
  SELECT agreement, COUNT(*) AS n FROM (SELECT agreement_of(x, x) AS agreement FROM compared AS x) GROUP BY agreement
),
planned AS (  -- it reads no table itself: BigQuery would then refuse the join of a list with a table in a subquery
  SELECT plan_keys(TO_JSON_STRING(STRUCT(
    comparisons() AS comparisons, (SELECT ARRAY_AGG(t) FROM UNNEST(levels()) AS t) AS levels,
    (SELECT bits FROM weights) AS bits, (SELECT name_most FROM weights) AS name_most,
    (SELECT prior_bits FROM weights) AS prior_bits, @keep_from AS floor, (SELECT ARRAY_AGG(t) FROM held AS t) AS held,
    (SELECT ARRAY_AGG(STRUCT(k AS name, i AS kind, COALESCE(c.cost, 0) AS cost, COALESCE(c.gated, FALSE) AS gated)
                      ORDER BY i)
     FROM UNNEST(key_kinds()) AS k WITH OFFSET AS i LEFT JOIN costs AS c ON c.kind = i) AS kinds
  ))) AS answer
)
SELECT plan, ARRAY(SELECT CAST(k AS INT64) FROM UNNEST(JSON_VALUE_ARRAY(plan, '$.kept')) AS k) AS kept
FROM (SELECT ANY_VALUE(answer) AS plan FROM planned);

-- when: @lookup OR NOT EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
CREATE OR REPLACE TEMP TABLE key_plan AS
SELECT CAST(NULL AS STRING) AS plan, ARRAY_AGG(kind) AS kept FROM chosen_keys WHERE lists OR @lookup;

-- when: NOT @lookup AND EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
CREATE OR REPLACE TABLE chosen_keys AS
SELECT kind, kind IN UNNEST(p.kept) AS lists FROM key_plan AS p, UNNEST(key_kinds()) AS name WITH OFFSET AS kind
WHERE kind IN UNNEST(p.kept) OR name IN ('name', 'company', 'birth_date', 'phone');

-- when: NOT @lookup AND EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
INSERT INTO blocking_keys
SELECT kind, key, id FROM made_keys WHERE kind >= 100 OR kind IN (SELECT kind FROM chosen_keys);

-- big_blocks is a table of its own, as BigQuery bills a scan of blocks whole, whatever its WHERE keeps.
CREATE OR REPLACE TEMP TABLE big_blocks AS
SELECT b.*, b.kind IN UNNEST((SELECT kept FROM key_plan)) AS lists
FROM blocks AS b WHERE b.n >= @oversized AND b.kind IN (SELECT kind FROM chosen_keys);

-- listed holds every pair of the smaller blocks that the batch is in. mask has a bit for each kind of key that lists
-- it.
CREATE OR REPLACE TEMP TABLE listed AS
SELECT LEAST(a.id, b.id) AS l, GREATEST(a.id, b.id) AS r, BIT_OR(CAST(1 AS INT64) << a.kind) AS mask
FROM (SELECT kind, key, id FROM blocks
      WHERE in_batch AND n < @oversized AND kind IN (SELECT kind FROM key_plan, UNNEST(kept) AS kind)) AS a
JOIN blocks AS b ON a.kind = b.kind AND a.key = b.key AND a.id <> b.id AND (NOT b.in_batch OR a.id < b.id)
GROUP BY l, r;


-- ==================== 4. The gate ====================
-- A block of @oversized records or more is a common value, such as a big family's name. Few of its pairs are matches,
-- and they grow with the square of its size. So the gate scores a sample first: the block's first @oversized records of
-- the batch by hash, with its first @oversized records, less the pairs already listed. shortcut: a block of more than
-- @largest_listed records is never listed, and a pair that only it holds is lost.
CREATE OR REPLACE TEMP TABLE gated AS
WITH ranked AS (
  SELECT kind, key, id, ROW_NUMBER() OVER (PARTITION BY kind, key ORDER BY er_hash(id)) AS nth_in_block,
         IF(in_batch, ROW_NUMBER() OVER (PARTITION BY kind, key, in_batch ORDER BY er_hash(id)), NULL) AS nth_in_batch
  FROM big_blocks WHERE lists AND n <= @largest_listed
),
sampled AS (
  SELECT DISTINCT a.kind, a.key, LEAST(a.id, b.id) AS l, GREATEST(a.id, b.id) AS r
  FROM ranked AS a JOIN ranked AS b ON a.kind = b.kind AND a.key = b.key AND a.id <> b.id
  WHERE a.nth_in_batch <= @oversized AND b.nth_in_block <= @oversized
    AND NOT EXISTS (SELECT 1 FROM listed AS seen WHERE seen.l = LEAST(a.id, b.id) AND seen.r = GREATEST(a.id, b.id))
),
scored AS (
  SELECT p.l, p.r, points_of(agreement_of(x, y), n.n, w) AS points
  FROM (SELECT DISTINCT l, r FROM sampled) AS p JOIN compared AS x ON x.id = p.l JOIN compared AS y ON y.id = p.r
  LEFT JOIN name_counts AS n ON n.person_name = x.person_name CROSS JOIN weights AS w
),
stats AS (
  SELECT kind, key, COUNT(*) AS sampled, MAX(points) AS best FROM sampled JOIN scored USING (l, r) GROUP BY kind, key
)
SELECT z.kind, z.key, z.n AS records, COALESCE(s.sampled, 0) AS sampled, s.best,
       CASE WHEN NOT z.lists THEN 'skipped: a cheaper key lists its pairs'
            WHEN z.n > @largest_listed THEN 'skipped: too big to list whole'
            WHEN s.best >= @search_floor THEN 'listed'
            WHEN s.best IS NULL THEN 'skipped: other keys list its sampled pairs'
            ELSE 'skipped: no sampled pair reaches the floor' END AS verdict
FROM (SELECT DISTINCT kind, key, n, lists FROM big_blocks) AS z LEFT JOIN stats AS s USING (kind, key);


-- ==================== 5. The scores ====================
-- candidates holds each pair once, with the names of the kinds of key that list it.
CREATE OR REPLACE TEMP TABLE candidates AS
WITH pairs AS (
  SELECT l, r, BIT_OR(mask) AS mask
  FROM (SELECT l, r, mask FROM listed
        UNION ALL
        SELECT LEAST(a.id, b.id), GREATEST(a.id, b.id), CAST(1 AS INT64) << a.kind
        FROM big_blocks AS a
        JOIN big_blocks AS b ON a.kind = b.kind AND a.key = b.key AND a.id <> b.id AND (NOT b.in_batch OR a.id < b.id)
        JOIN gated AS z ON z.kind = a.kind AND z.key = a.key
        WHERE a.in_batch AND z.verdict = 'listed')
  GROUP BY l, r
),
named AS (
  SELECT m.mask, STRING_AGG(name, ', ' ORDER BY kind) AS found_by
  FROM (SELECT DISTINCT mask FROM pairs) AS m JOIN UNNEST(key_kinds()) AS name WITH OFFSET AS kind
    ON (m.mask >> kind) & 1 = 1
  GROUP BY m.mask
)
SELECT l, r, found_by FROM pairs JOIN named USING (mask);

-- batch_pairs gives each candidate, and each pair that a strict rule finds, its agreement and its points. It keeps the
-- pair if it has @keep_from points or a rule. A key that @oversized records or more hold can't be one customer's, so a
-- rule leaves it out.
CREATE OR REPLACE TEMP TABLE batch_pairs AS
WITH ruled AS (
  SELECT LEAST(a.id, b.id) AS l, GREATEST(a.id, b.id) AS r, MIN(a.kind) AS rule
  FROM blocks AS a
  JOIN blocks AS b ON a.kind = b.kind AND a.key = b.key AND a.id <> b.id AND (NOT b.in_batch OR a.id < b.id)
  JOIN compared AS x ON x.id = a.id JOIN compared AS y ON y.id = b.id
  WHERE a.kind >= 100 AND a.in_batch AND a.n < @oversized
    AND is_close(strict_rules()[SAFE_OFFSET(a.kind - 100)], x, y)
  GROUP BY l, r
),
compared_pairs AS (
  SELECT p.l, p.r, p.found_by, strict_rules()[SAFE_OFFSET(p.rule - 100)] AS rule,
         agreement_of(x, y) AS agreement, n.n AS held
  FROM (SELECT l, r, c.found_by, ruled.rule FROM candidates AS c FULL JOIN ruled USING (l, r)) AS p
  JOIN compared AS x ON x.id = p.l JOIN compared AS y ON y.id = p.r
  LEFT JOIN name_counts AS n ON n.person_name = x.person_name
)
SELECT id_l, id_r, points, agreement, found_by, rule
FROM (SELECT l AS id_l, r AS id_r, points_of(agreement, held, w) AS points, agreement, found_by, rule
      FROM compared_pairs CROSS JOIN weights AS w)
WHERE points >= @keep_from OR rule IS NOT NULL;

-- scored_pairs holds every batch's pairs. A pair of a record that was made again is scored again, in place of what was
-- there.
CREATE TABLE IF NOT EXISTS scored_pairs AS SELECT * FROM batch_pairs WHERE FALSE;

-- when: EXISTS (SELECT 1 FROM batch_records WHERE batch < (SELECT batch FROM this_batch))
DELETE FROM scored_pairs
WHERE id_l IN (SELECT id FROM batch_records) OR id_r IN (SELECT id FROM batch_records);

INSERT INTO scored_pairs SELECT * FROM batch_pairs;
