-- Stage 3, score: find the pairs worth comparing, and give each one its points. Nothing merges here: the pairs kept
-- are the ones a match job can offer people.
--
-- A job pairs the records of its batch with all the run's records. In a build, every record is the batch's. A lookup
-- runs this file on temporary tables that hold only its record's blocks (lookup.py).
--
-- The steps, each under its heading below:
--   0. The batch        which records this job pairs
--   1. The rules        the pairs that share a rule's key: near certain, kept whatever their points
--   2. The keys         each record's keys, and the blocks (the records that share a key) the batch is in
--   3. The points       what a pair's levels of agreement are worth
--   4. The key plan     the cheapest keys that find every pair worth keeping, and the pairs those keys list
--   5. The gate         a big block is listed only if a sample of its pairs holds a good one
--   6. The candidates   every pair the keys list
--   7. The scores       each candidate's and rule pair's levels and points
--
-- Reads: records, this_batch and redone (records.sql), compared, model and fit (fit.sql), block_size (a lookup's).
-- Writes, for later jobs:
--   rule_keys, every_key   every record's keys: the index that updates and lookups read by key
--   planned_keys           the generators whose keys the index holds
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
-- WHERE clause reads a name l as DuckDB's column but BigQuery's table). A statement under a `-- when: <condition>`
-- line runs only if the condition holds. this_batch's batch is 0 in a build.
-- It costs O(Δ·(b + L)) for Δ records of the batch, b the pairs a record's keys list and L a value's length, a scan of
-- the index, and O(C·K·L²) to score C candidates on K comparisons (6). On BigQuery a DELETE bills its table whole, so
-- each runs only if there is a record to delete.


-- ==================== 0. The batch ====================
-- batch_records holds the records this job pairs (in_batch, below): the batch's own, and the run's records that
-- records.sql made again (redone), whose pairs are scored again with their values as they are now.
CREATE OR REPLACE TEMP TABLE batch_records AS
SELECT id FROM records WHERE batch = (SELECT batch FROM this_batch) UNION ALL SELECT id FROM redone;


-- ==================== 1. The rules ====================
-- A rule pairs the records that share its key. An X rule is exact: its key is enough. An F rule is fuzzy: it also
-- tests the fields marked ~ in its name (step 7). A key that @oversized records or more hold can't be one person's,
-- so a rule leaves it out; the model can still match those records.
-- rules lists them in order: if several find a pair, the first names it. To run without a rule, delete its name here.
CREATE OR REPLACE TEMP TABLE rules AS
SELECT i, rule FROM UNNEST([
  'X1_CIF_FULL_NAME', 'X2_CIF_COMPANY_NAME', 'X3_CIF_PHONE', 'X4_FULL_NAME_ADDRCD_PHONE',
  'X5_COMPANY_NAME_ADDRCD_PHONE', 'F1_NAME~_ADDRCD_PHONE', 'F2_NAME~_ADDRESS~_PHONE', 'F3_NAME~_CIF',
  'F4_NAME_ADDRCD_PHONE~', 'F5_COMPANY~_PHONE_POSTAL', 'F6_COMPANY~_ADDRCD_PHONE', 'X6_GIVEN_ADDRCD_PHONE'
]) AS rule WITH OFFSET AS i;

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
) JOIN rules USING (rule)
WHERE key IS NOT NULL;

-- rule_keys is the index: every record's rule keys. A record made again gets its new keys in place of its old ones.
CREATE TABLE IF NOT EXISTS rule_keys CLUSTER BY key AS SELECT i, key, id FROM made_rule_keys WHERE FALSE;

-- when: EXISTS (SELECT 1 FROM redone)
DELETE FROM rule_keys WHERE id IN (SELECT id FROM redone);

INSERT INTO rule_keys SELECT i, key, id FROM made_rule_keys;

-- rule_blocks holds every record of each rule key the batch holds, and n, how many records hold the key.
CREATE OR REPLACE TEMP TABLE rule_blocks AS
SELECT i, key, id, id IN (SELECT id FROM batch_records) AS in_batch, COUNT(*) OVER (PARTITION BY i, key) AS n
FROM rule_keys
JOIN (SELECT DISTINCT i, key FROM made_rule_keys WHERE id IN (SELECT id FROM batch_records)) USING (i, key);


-- ==================== 2. The keys ====================
-- A generator makes a key from one or more fields, and the records that share the key form a block. Every pair of a
-- block is worth a look, so together the generators must reach every pair that could score @keep_from.

-- planned_keys holds the generators that the build's key plan keeps (step 4): the index holds only their keys, and
-- every later job makes only theirs. A build makes every generator's keys first, so until its plan this holds them all.
-- when: NOT @lookup AND EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
CREATE OR REPLACE TABLE planned_keys AS SELECT g FROM UNNEST(GENERATE_ARRAY(0, 63)) AS g;

-- generators lists the generators. To run without one, delete its line here. To add one, give it a number of its own
-- (g: its bit in a pair's mask, an INT64, so 62 at most), and make its key in made_keys below.
-- shares says what two records with the same key share, for the key plan: fields equal and filled on both, or one
-- deletion apart (…_del1: some character deleted from each, or none, gives the same value). Two entries mean one or
-- the other. A field that no comparison reads counts too (prefecture, a name's initial or its last three characters).
CREATE OR REPLACE TEMP TABLE generators AS
SELECT CAST(k.g AS INT64) AS g, k.name, k.shares, k.g IN (SELECT g FROM planned_keys) AS used FROM UNNEST([
  STRUCT(0 AS g, 'customer_id' AS name, ['cif'] AS shares),
  STRUCT(1, 'phone_prefecture', ['phone+prefecture']),
  STRUCT(2, 'phone_postal_area', ['phone+postal_area']),
  STRUCT(3, 'phone_name_initial', ['phone+name_initial']),
  STRUCT(4, 'person_name', ['name_fold']),
  STRUCT(5, 'company_name', ['company']),
  STRUCT(6, 'company_name_deletions', ['company_del1']),
  STRUCT(7, 'person_name_deletions_postal_area', ['name_fold_del1+postal_area']),
  STRUCT(8, 'given_name_postal', ['given+postal']),
  STRUCT(9, 'address_phone', ['address+phone']),
  STRUCT(10, 'address_code_phone', ['address_code+phone']),
  STRUCT(11, 'address_name_initial', ['address+name_initial']),
  STRUCT(12, 'address_code_name_initial', ['address_code+name_initial']),
  STRUCT(13, 'given_name_address_code', ['given+address_code']),
  STRUCT(14, 'customer_id_deletions', ['cif_del1']),
  STRUCT(15, 'birth_date', ['birth']),
  STRUCT(16, 'given_name_phone', ['given+phone']),
  STRUCT(17, 'birth_date_deletions_prefecture', ['birth_del1+prefecture']),
  STRUCT(18, 'name_reading', ['name_reading']),
  STRUCT(19, 'phone_name_tail', ['phone+name_last3']),
  STRUCT(20, 'postal_name_tail', ['postal+name_last3']),
  STRUCT(21, 'postal_area_name_tail', ['postal_area+name_last3']),
  STRUCT(22, 'name_birth_date_deletions', ['name_fold+birth_del1', 'name_fold_del1+birth']),
  STRUCT(23, 'given_name_birth_date', ['given+birth']),
  STRUCT(24, 'phone', ['phone']),
  STRUCT(25, 'birth_postal', ['birth+postal']),
  STRUCT(26, 'birth_address_code', ['birth+address_code']),
  STRUCT(27, 'birth_address', ['birth+address']),
  STRUCT(28, 'phone_deletions', ['phone_del1'])
]) AS k;

-- made_keys makes the keys of the batch's records (in a lookup, of every record). As in made_rule_keys, a record has
-- a key for each of its phones, addresses and customer IDs. So two records that share any of them share a key. A
-- deletion generator makes a key of its value whole, and one with each character deleted in turn, so that two values
-- one typo apart share a key. Its other field, if it has one, comes first (start). In a run of equal characters any
-- deletion gives the same value, so only the first is made.
-- shortcut: two values of one record that are one typo apart share a deletion key, so that record stands in their block
-- twice, and n counts it twice; make the keys DISTINCT if many records hold such values.
CREATE OR REPLACE TEMP TABLE made_keys AS
WITH keyed AS (SELECT * FROM records WHERE @lookup OR id IN (SELECT id FROM batch_records)),
typed AS (  -- the values (x) a deletion generator deletes from, and what comes before each (start)
  SELECT 'company_name_deletions' AS name, '' AS start, company_name__nfkc_strip_legal_form_kana_fold AS x, id FROM keyed
  UNION ALL SELECT 'person_name_deletions_postal_area', area || CHR(31), person_name__kana_fold, id
    FROM keyed, UNNEST(postal_codes__first3) AS area
  UNION ALL SELECT 'customer_id_deletions', '', cif, id FROM keyed, UNNEST(customer_ids) AS cif
  UNION ALL SELECT 'birth_date_deletions_prefecture', pref || CHR(31), birth_date, id
    FROM keyed, UNNEST(prefectures) AS pref
  UNION ALL SELECT 'name_birth_date_deletions', '', person_name__kana_fold || CHR(31) || birth_date, id FROM keyed
  UNION ALL SELECT 'phone_deletions', '', p, id FROM keyed, UNNEST(phones) AS p
),
keys AS (
  SELECT 'customer_id' AS name, cif AS key, id
    FROM keyed, UNNEST(customer_ids) AS cif
  UNION ALL SELECT 'phone_prefecture', p || CHR(31) || pref, id
    FROM keyed, UNNEST(phones) AS p, UNNEST(prefectures) AS pref
  UNION ALL SELECT 'phone_postal_area', p || CHR(31) || area, id
    FROM keyed, UNNEST(phones) AS p, UNNEST(postal_codes__first3) AS area
  UNION ALL SELECT 'phone_name_initial', p || CHR(31) || any_name__initial, id
    FROM keyed, UNNEST(phones) AS p
  UNION ALL SELECT 'person_name', person_name__kana_fold, id FROM keyed
  UNION ALL SELECT 'company_name', company_name__nfkc_strip_legal_form_kana_fold, id FROM keyed
  UNION ALL SELECT 'given_name_postal', given_name__kana_fold || CHR(31) || postal, id
    FROM keyed, UNNEST(postal_codes) AS postal
  UNION ALL SELECT 'address_phone', addr || CHR(31) || p, id
    FROM keyed, UNNEST(addresses__address) AS addr, UNNEST(phones) AS p
  UNION ALL SELECT 'address_code_phone', code || CHR(31) || p, id
    FROM keyed, UNNEST(address_codes) AS code, UNNEST(phones) AS p
  UNION ALL SELECT 'address_name_initial', addr || CHR(31) || any_name__initial, id
    FROM keyed, UNNEST(addresses__address) AS addr
  UNION ALL SELECT 'address_code_name_initial', code || CHR(31) || any_name__initial, id
    FROM keyed, UNNEST(address_codes) AS code
  UNION ALL SELECT 'given_name_address_code', given_name__kana_fold || CHR(31) || code, id
    FROM keyed, UNNEST(address_codes) AS code
  UNION ALL SELECT 'birth_date', birth_date, id FROM keyed
  UNION ALL SELECT 'given_name_phone', given_name__kana_fold || CHR(31) || p, id
    FROM keyed, UNNEST(phones) AS p
  UNION ALL SELECT 'name_reading', person_name__kana_fold_long_vowel, id FROM keyed
  UNION ALL SELECT 'phone_name_tail', p || CHR(31) || person_name__kana_fold_long_vowel_last3, id
    FROM keyed, UNNEST(phones) AS p
  UNION ALL SELECT 'postal_name_tail', postal || CHR(31) || person_name__kana_fold_long_vowel_last3, id
    FROM keyed, UNNEST(postal_codes) AS postal
  UNION ALL SELECT 'postal_area_name_tail', area || CHR(31) || person_name__kana_fold_long_vowel_last3, id
    FROM keyed, UNNEST(postal_codes__first3) AS area
  UNION ALL SELECT 'given_name_birth_date', given_name__kana_fold || CHR(31) || birth_date, id FROM keyed
  UNION ALL SELECT 'phone', p, id
    FROM keyed, UNNEST(phones) AS p
  UNION ALL SELECT 'birth_postal', birth_date || CHR(31) || postal, id
    FROM keyed, UNNEST(postal_codes) AS postal
  UNION ALL SELECT 'birth_address_code', birth_date || CHR(31) || code, id
    FROM keyed, UNNEST(address_codes) AS code
  UNION ALL SELECT 'birth_address', birth_date || CHR(31) || addr, id
    FROM keyed, UNNEST(addresses__address) AS addr
  UNION ALL SELECT name, start || SUBSTR(x, 1, i - 1) || SUBSTR(x, i + 1), id
  FROM typed, UNNEST(GENERATE_ARRAY(1, LENGTH(x) + 1)) AS i
  WHERE i = 1 OR i > LENGTH(x) OR SUBSTR(x, i - 1, 1) <> SUBSTR(x, i, 1)
)
-- A key is kept as er_hash of its text, an INT64, because every join and GROUP BY below moves the keys, and an INT64
-- is smaller than most texts. Two texts with the same hash put their two blocks together. That block lists more pairs
-- for the model to score, and if it reaches @oversized records, the gate treats it as it treats any such block.
SELECT generators.g, er_hash(key) AS key, id FROM keys JOIN generators USING (name)
WHERE key IS NOT NULL AND generators.used;

-- every_key is the index: every record's keys. An update writes its batch's here. The build does once it has its plan
-- (step 4).
CREATE TABLE IF NOT EXISTS every_key CLUSTER BY key AS SELECT g, key, id FROM made_keys WHERE FALSE;

-- when: EXISTS (SELECT 1 FROM redone)
DELETE FROM every_key WHERE id IN (SELECT id FROM redone);

-- when: @lookup OR NOT EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
INSERT INTO every_key SELECT g, key, id FROM made_keys;

-- block_size gives the whole size of a block that a lookup read only a part of. In any other job it is empty.
CREATE TEMP TABLE IF NOT EXISTS block_size (g INT64, key INT64, n INT64);

-- key_blocks holds every record of each block that the batch is in, and n, the block's size in the run. A block of one
-- makes no pair, so it is left out, but a lookup keeps its own record's. The build makes this in step 4.
-- when: @lookup OR NOT EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
CREATE OR REPLACE TEMP TABLE key_blocks AS
WITH touched AS (  -- held: the block's records in records, all of them but in a lookup
  SELECT e.g, e.key, e.id, COUNT(*) OVER (PARTITION BY e.g, e.key) AS held
  FROM every_key AS e
  JOIN (SELECT DISTINCT g, key FROM made_keys WHERE id IN (SELECT id FROM batch_records)) USING (g, key)
)
SELECT t.g, t.key, t.id, t.id IN (SELECT id FROM batch_records) AS in_batch, COALESCE(u.n, t.held) AS n
FROM touched AS t LEFT JOIN block_size AS u USING (g, key)
WHERE (t.held > 1 OR @lookup)
  AND (COALESCE(u.n, t.held) > 1 OR t.id IN (SELECT id FROM batch_records));


-- ==================== 3. The points ====================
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
);

-- probability_of turns points into a probability, 1 / (1 + 2^-points), in two forms so that POWER never overflows.
CREATE OR REPLACE TEMP FUNCTION probability_of(points FLOAT64) AS (
  CASE WHEN points >= 0 THEN CAST(1 AS FLOAT64) / (CAST(1 AS FLOAT64) + POWER(CAST(2 AS FLOAT64), -points))
       ELSE POWER(CAST(2 AS FLOAT64), points) / (CAST(1 AS FLOAT64) + POWER(CAST(2 AS FLOAT64), points))
  END
);


-- ==================== 4. The key plan ====================
-- Listing the pairs of every generator would list most pairs many times. The plan (plan_keys.py) takes each pattern of
-- levels, one a comparison, that reaches @keep_from at the run's size, and keeps the cheapest generator whose keys
-- surely list its pairs, else the cheapest that likely does. A generator's cost is the pairs its blocks hold with the
-- batch. The others list nothing: whatever they would find at @keep_from, a kept one finds.
--   - A bigger run has a lower prior, so fewer patterns reach @keep_from. A later job plans again, among the build's.
--   - A comparison whose agreement weighs nothing (m = u) counts for no key: in a file whose IDs were handed out in
--     sequence, a deletion key on the ID lists neighbours by chance.
--   - A lookup plans nothing: it lists with every generator the build kept, as those keys are what it reports.
--   - shortcut: a pair at a pattern that no key surely lists is lost if it doesn't share the key that likely does.
--     report.txt's COVERAGE names those patterns.

-- level_atoms says what the pairs at a level share, as functions.sql tests the level: all of them (sure) or nearly all
-- (likely). generators' shares uses the same words. A level that shares nothing has no row.
--   name      equal names also read alike, and end alike. The initial is any_name's, so it is only likely. Names with
--             a high Jaro–Winkler (level 3) are nearly always one deletion apart.
--   address   the same address (level 3) is an equal code or an equal address: two variants.
--   phone, cif, birth   one digit off (level 1) is one deletion apart.
-- city, town_code and name_letters are read only by the report's trial keys (reporting.py's TRIALS).
CREATE OR REPLACE TEMP TABLE level_atoms AS
SELECT * FROM UNNEST([
  STRUCT('name' AS comparison, 6 AS gamma, 0 AS variant,
         ['name_fold', 'name_fold_del1', 'name_reading', 'name_last3', 'name_letters', 'name_initial'] AS sure,
         ARRAY<STRING>[] AS likely),
  STRUCT('name', 5, 0, ['name_fold', 'name_fold_del1', 'name_reading', 'name_last3', 'name_letters'], ['name_initial']),
  STRUCT('name', 4, 0, ['name_reading', 'name_last3', 'name_letters'], ['name_initial']),
  STRUCT('name', 3, 0, ARRAY<STRING>[], ['name_fold_del1', 'name_initial']),
  STRUCT('name', 2, 0, ['given'], ARRAY<STRING>[]),
  STRUCT('company', 2, 0, ['company', 'company_del1'], ['name_initial']),
  STRUCT('address', 3, 0, ['address_code'], ['postal', 'postal_area', 'prefecture', 'city', 'town_code']),
  STRUCT('address', 3, 1, ['address'], ['postal', 'postal_area', 'prefecture', 'city', 'town_code']),
  STRUCT('address', 2, 0, ARRAY<STRING>[], ['prefecture', 'city', 'town_code']),
  STRUCT('address', 1, 0, ['postal', 'postal_area'], ['prefecture', 'city', 'town_code']),
  STRUCT('phone', 2, 0, ['phone', 'phone_del1'], ARRAY<STRING>[]),
  STRUCT('phone', 1, 0, ['phone_del1'], ARRAY<STRING>[]),
  STRUCT('cif', 2, 0, ['cif', 'cif_del1'], ARRAY<STRING>[]), STRUCT('cif', 1, 0, ['cif_del1'], ARRAY<STRING>[]),
  STRUCT('birth', 2, 0, ['birth', 'birth_del1'], ARRAY<STRING>[]), STRUCT('birth', 1, 0, ['birth_del1'], ARRAY<STRING>[])
]);

-- key_costs gives each generator its cost. The build counts it from the keys made, as the index is still empty: every
-- record is the batch's, so a block of n holds n·(n - 1) pairs, each counted from both ends, as key_blocks' rows are.
-- when: NOT @lookup AND EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
CREATE OR REPLACE TEMP TABLE key_costs AS
SELECT g, SUM(n * (n - 1)) AS cost FROM (SELECT g, key, COUNT(*) AS n FROM made_keys GROUP BY g, key) GROUP BY g;

-- when: NOT @lookup AND NOT EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
CREATE OR REPLACE TEMP TABLE key_costs AS SELECT g, SUM(n - 1) AS cost FROM key_blocks WHERE in_batch GROUP BY g;

-- when: NOT @lookup
CREATE OR REPLACE TEMP TABLE key_plan AS
SELECT plan_keys(TO_JSON_STRING(STRUCT(
  (SELECT ARRAY_AGG(STRUCT(comparison, gamma, label,  -- the same name at its most, as two records hold it
                            IF(comparison = 'name' AND gamma = 6, (SELECT name_most FROM level_bits), bits) AS bits))
   FROM model) AS model,
  (SELECT prior_bits FROM level_bits) AS prior_bits, @keep_from AS floor,
  (SELECT ARRAY_AGG(STRUCT(gen.g AS g, gen.name AS name, gen.shares AS shares, COALESCE(costs.cost, 0) AS cost))
   FROM generators AS gen LEFT JOIN key_costs AS costs USING (g) WHERE gen.used) AS generators,
  (SELECT ARRAY_AGG(t) FROM level_atoms AS t) AS levels
))) AS plan;

-- when: @lookup
CREATE OR REPLACE TEMP TABLE key_plan AS
SELECT TO_JSON_STRING(STRUCT(ARRAY_AGG(STRUCT(g, name)) AS kept)) AS plan FROM generators WHERE used;

-- listing holds the generators that list pairs in this job. A build's become the run's, and only now does it write
-- their keys to the index and make their blocks.
CREATE OR REPLACE TEMP TABLE listing AS
SELECT CAST(JSON_VALUE(k, '$.g') AS INT64) AS g FROM key_plan, UNNEST(JSON_QUERY_ARRAY(plan, '$.kept')) AS k;

-- when: NOT @lookup AND EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
CREATE OR REPLACE TABLE planned_keys AS SELECT g FROM listing;

-- when: NOT @lookup AND EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
INSERT INTO every_key SELECT g, key, id FROM made_keys WHERE g IN (SELECT g FROM listing);

-- when: NOT @lookup AND EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
CREATE OR REPLACE TEMP TABLE key_blocks AS
SELECT g, key, id, TRUE AS in_batch, n FROM (SELECT g, key, id, COUNT(*) OVER (PARTITION BY g, key) AS n FROM every_key)
WHERE n > 1;

-- big_blocks holds the blocks of @oversized records or more, for steps 5 and 6. It is a table of its own because
-- BigQuery bills a scan of key_blocks whole, whatever its WHERE keeps.
CREATE OR REPLACE TEMP TABLE big_blocks AS SELECT * FROM key_blocks WHERE n >= @oversized;

-- twins finds the big blocks of two generators that hold the same records, such as a name's and its reading's. The
-- first generator's is the head: it alone is sampled and lists the pairs, with every twin's bit in mask.
-- shortcut: two blocks are taken as the same if their sizes, least and greatest IDs and XORed ID hashes are equal; two
-- others would be so 2^-60 of the time. Smaller twins aren't looked for: their pairs are listed twice and kept once.
CREATE OR REPLACE TEMP TABLE twins AS
WITH prints AS (
  SELECT g, key, n, BIT_XOR(er_hash(id)) AS print, MIN(id) AS lo, MAX(id) AS hi
  FROM big_blocks WHERE g IN (SELECT g FROM listing) GROUP BY g, key, n
),
sets AS (SELECT n, print, lo, hi, MIN(g) AS head_g, BIT_OR(1 << g) AS mask FROM prints GROUP BY n, print, lo, hi),
heads AS (  -- the first generator's least key: its other blocks of the same records head themselves
  SELECT s.n, s.print, s.lo, s.hi, MIN(p.key) AS head_key
  FROM sets AS s JOIN prints AS p ON p.n = s.n AND p.print = s.print AND p.lo = s.lo AND p.hi = s.hi AND p.g = s.head_g
  GROUP BY s.n, s.print, s.lo, s.hi
)
SELECT p.g, p.key, IF(p.g = s.head_g, p.g, s.head_g) AS head_g, IF(p.g = s.head_g, p.key, h.head_key) AS head_key,
       s.mask
FROM prints AS p
JOIN sets AS s ON s.n = p.n AND s.print = p.print AND s.lo = p.lo AND s.hi = p.hi
JOIN heads AS h ON h.n = p.n AND h.print = p.print AND h.lo = p.lo AND h.hi = p.hi;

-- listed holds every pair of the smaller blocks that the batch is in. mask has a bit for each generator that lists it.
CREATE OR REPLACE TEMP TABLE listed AS
SELECT LEAST(a.id, b.id) AS l, GREATEST(a.id, b.id) AS r, BIT_OR(1 << a.g) AS mask
FROM key_blocks AS a
JOIN key_blocks AS b ON a.g = b.g AND a.key = b.key AND a.id <> b.id AND (NOT b.in_batch OR a.id < b.id)
WHERE a.in_batch AND a.n < @oversized AND a.g IN (SELECT g FROM listing)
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
CREATE OR REPLACE TEMP TABLE gate_pairs AS
WITH ranked AS (  -- nth_in_block is a record's place in its block by hash, and nth_in_batch its place among the batch's
  SELECT g, key, id, in_batch,
         ROW_NUMBER() OVER (PARTITION BY g, key ORDER BY er_hash(id)) AS nth_in_block,
         IF(in_batch, ROW_NUMBER() OVER (PARTITION BY g, key, in_batch ORDER BY er_hash(id)), NULL) AS nth_in_batch
  FROM big_blocks AS k
  WHERE g IN (SELECT g FROM listing) AND n <= @largest_listed  -- and a twin leaves its sample to its head
    AND NOT EXISTS (SELECT 1 FROM twins AS t
                    WHERE t.g = k.g AND t.key = k.key AND (t.head_g <> k.g OR t.head_key <> k.key))
)
SELECT DISTINCT a.g, a.key, LEAST(a.id, b.id) AS l, GREATEST(a.id, b.id) AS r
FROM ranked AS a JOIN ranked AS b ON a.g = b.g AND a.key = b.key AND a.id <> b.id
WHERE a.nth_in_batch <= @oversized AND b.nth_in_block <= @oversized
  AND NOT EXISTS (SELECT 1 FROM listed AS seen WHERE seen.l = LEAST(a.id, b.id) AND seen.r = GREATEST(a.id, b.id));

-- gated gives each big block its verdict: listed, or why not. name_score is an argument of name_level, not a part of
-- it, so that it runs once a pair on BigQuery (seen there, not documented).
CREATE OR REPLACE TEMP TABLE gated AS
WITH gate_scored AS (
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
       CASE WHEN z.g NOT IN (SELECT g FROM listing) THEN 'skipped: a cheaper key lists its pairs'
            WHEN z.n > @largest_listed THEN 'skipped: too big to list whole'
            WHEN COALESCE(s.hits, 0) > 0 THEN 'listed'
            WHEN COALESCE(s.sampled, 0) = 0 THEN 'skipped: other keys list its sampled pairs'
            ELSE 'skipped: no sampled pair reaches the floor' END AS verdict
FROM (SELECT DISTINCT g, key, n FROM big_blocks) AS z
LEFT JOIN twins AS t ON t.g = z.g AND t.key = z.key
LEFT JOIN stats AS s ON s.g = COALESCE(t.head_g, z.g) AND s.key = COALESCE(t.head_key, z.key);


-- ==================== 6. The candidates ====================
-- cands holds each pair once: step 4's, and every pair of a big block that the gate lists. generators names those
-- that listed it, in order, joined by +.
CREATE OR REPLACE TABLE cands AS
WITH listed_or_gated AS (
  SELECT l, r, mask FROM listed
  UNION ALL
  SELECT LEAST(a.id, b.id), GREATEST(a.id, b.id), COALESCE(t.mask, 1 << a.g)
  FROM big_blocks AS a  -- a gated block is a big one
  JOIN big_blocks AS b ON a.g = b.g AND a.key = b.key AND a.id <> b.id AND (NOT b.in_batch OR a.id < b.id)
  JOIN gated AS z ON z.g = a.g AND z.key = a.key
  LEFT JOIN twins AS t ON t.g = a.g AND t.key = a.key
  WHERE a.in_batch AND z.verdict = 'listed' AND (t.g IS NULL OR (t.head_g = a.g AND t.head_key = a.key))
),
pairs AS (SELECT l, r, BIT_OR(mask) AS mask FROM listed_or_gated GROUP BY l, r),
generator_names AS (  -- each mask becomes the generators' names, in their order, joined by +
  -- A join, not a subquery: BigQuery runs no subquery that reads a table by its outer row's mask (no equality).
  SELECT m.mask, STRING_AGG(gen.name, '+' ORDER BY gen.g) AS generators
  FROM (SELECT DISTINCT mask FROM pairs) AS m
  JOIN generators AS gen ON (m.mask >> gen.g) & 1 = 1
  GROUP BY m.mask
)
SELECT pairs.l, pairs.r, generator_names.generators FROM pairs JOIN generator_names USING (mask);


-- ==================== 7. The scores ====================
-- batch_pairs holds the candidates and the rules' pairs, each once, with the first rule that finds it. The fuzzy
-- rules' tests are here.
CREATE OR REPLACE TEMP TABLE batch_pairs AS
WITH rule_hits AS (
  SELECT a.i AS rule_rank, rules.rule, LEAST(a.id, b.id) AS l, GREATEST(a.id, b.id) AS r
  FROM rule_blocks AS a
  JOIN rule_blocks AS b ON a.i = b.i AND a.key = b.key AND a.id <> b.id AND (NOT b.in_batch OR a.id < b.id)
  -- A function given a row reads all of its columns, so x and y are rows of compared, which holds only the columns
  -- the comparisons read.
  JOIN compared AS x ON x.id = a.id JOIN compared AS y ON y.id = b.id
  JOIN rules ON rules.i = a.i
  WHERE a.in_batch AND a.n < @oversized
    AND CASE rules.rule  -- These are the fuzzy rules' tests. The exact rules (X1-X6) test their keys alone.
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
)
SELECT l, r, c.generators, p.rule FROM cands AS c FULL JOIN rule_pairs AS p USING (l, r);

-- batch_scored gives each pair its levels and points, and keeps it if it has @keep_from points or a rule. named is
-- true if a name was compared, a person's or a company's.
CREATE OR REPLACE TEMP TABLE batch_scored AS
WITH names_scored AS (  -- names_scored computes the names' Jaro–Winkler (s_name) once a pair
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

-- when: EXISTS (SELECT 1 FROM redone)
DELETE FROM scored
WHERE id_l IN (SELECT id FROM redone) OR id_r IN (SELECT id FROM redone);

INSERT INTO scored SELECT * FROM batch_scored;
