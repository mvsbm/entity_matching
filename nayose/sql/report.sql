-- This file computes report.txt's numbers, which tell what the run holds and how its latest batch went. No number
-- holds a record's value. reporting.py sets them out as report.txt. O(N·F) for the fields' fill, and O(C) over the
-- batch's pairs.
--
-- Reads: records, this_batch, set_aside, gold, decisions, cands, batch_scored (score.sql), key_blocks, planned_keys and
-- gated. reporting.report_text reads placeholders, model, fit and key_plan (score.sql) itself.
-- Values:
--   @looks      as JSON, the regular expression that each field's values look like (config.toml [report.looks],
--               and for company_name the legal forms)
--   @edges      the points at which each score band starts
--   @floor      the review floor, in points
--   @keep_from  the points from which the run keeps a pair ([score] keep_from)
--   @oversized  how many records make a block oversized
--   @sample_records, @patterns_shown   the records FIELDS samples, and the patterns each band shows (config.toml
--               [report])
-- Writes report, one row that reporting.report_text reads, here or after a BigQuery procedure: counts, one struct, and
-- the lists fields, scores, patterns, generators and entities, each of a struct per row. They are one statement, as
-- BigQuery computes the parts of a statement side by side, and waits over a second before each statement.


CREATE OR REPLACE TEMP TABLE report AS
WITH
-- counts holds one row of counts about the run, its latest batch, its entities, its oversized blocks, and each field's
-- filled records.
counts AS (
SELECT
  (SELECT COUNT(*) FROM records) AS records,
  (SELECT COUNT(*) FROM records WHERE batch = (SELECT batch FROM this_batch)) AS added,
  (SELECT batch FROM this_batch) AS batch,
  (SELECT COUNT(*) FROM set_aside) AS set_aside,
  (SELECT COUNT(*) FROM cands) AS candidates,
  (SELECT COUNT(*) FROM batch_scored) AS scored,
  (SELECT COUNT(*) FROM batch_scored WHERE rule IS NOT NULL) AS ruled,
  (SELECT COUNT(DISTINCT entity) FROM gold) AS entities,
  (SELECT COUNT(*) FROM gold WHERE resolved_by = 'review') AS by_people,
  (SELECT MAX(n) FROM (SELECT COUNT(*) AS n FROM gold GROUP BY entity)) AS largest,
  (SELECT COUNT(*) FROM decisions WHERE latest) AS decided,
  (SELECT COUNT(*) FROM gated WHERE verdict = 'listed') AS oversized_listed,
  (SELECT COUNT(*) FROM gated WHERE verdict <> 'listed') AS oversized_skipped,
  COUNT(full_name) AS full_name, COUNT(person_name) AS person_name, COUNT(given_name) AS given_name,
  COUNT(company_name) AS company_name, COUNT(any_name) AS any_name, COUNT(address) AS address,
  COUNT(address_code) AS address_code, COUNT(postal_code) AS postal_code, COUNT(prefecture) AS prefecture,
  COUNT(town_code) AS town_code, COUNT(city) AS city, COUNT(phone) AS phone, COUNT(customer_id) AS customer_id,
  COUNT(birth_date) AS birth_date
FROM records
),

-- fields describes each field on a sample of @sample_records records, chosen by hash so that the sample is the
-- same whatever the rows' order. It gives the share of a field's filled values that match its look, a regex
-- (looks_right), the share that its most common value holds (top_value), the share with no letter or digit
-- (no_letters), and the values' mean and longest length.
sample AS (SELECT * FROM records ORDER BY er_hash(id) LIMIT @sample_records),
sampled_values AS (  -- each sampled record's value (v) of each field, with the field's look
  SELECT f.field, f.v, f.look FROM sample, UNNEST([
    STRUCT('full_name' AS field, full_name AS v, JSON_VALUE(@looks, '$.full_name') AS look),
    STRUCT('person_name', person_name, JSON_VALUE(@looks, '$.person_name')),
    STRUCT('given_name', given_name, JSON_VALUE(@looks, '$.given_name')),
    STRUCT('company_name', company_name, JSON_VALUE(@looks, '$.company_name')),
    STRUCT('any_name', any_name, JSON_VALUE(@looks, '$.any_name')),
    STRUCT('address', address, JSON_VALUE(@looks, '$.address')),
    STRUCT('address_code', address_code, JSON_VALUE(@looks, '$.address_code')),
    STRUCT('postal_code', postal_code, JSON_VALUE(@looks, '$.postal_code')),
    STRUCT('prefecture', prefecture, JSON_VALUE(@looks, '$.prefecture')),
    STRUCT('town_code', town_code, JSON_VALUE(@looks, '$.town_code')),
    STRUCT('city', city, JSON_VALUE(@looks, '$.city')),
    STRUCT('phone', phone, JSON_VALUE(@looks, '$.phone')),
    STRUCT('customer_id', customer_id, JSON_VALUE(@looks, '$.customer_id')),
    STRUCT('birth_date', birth_date, JSON_VALUE(@looks, '$.birth_date'))
  ]) AS f
),
top AS (
  SELECT field, MAX(n) / SUM(n) AS top_value
  FROM (SELECT field, v, COUNT(*) AS n FROM sampled_values WHERE v IS NOT NULL GROUP BY field, v)
  GROUP BY field
),
fields AS (
SELECT
  field, AVG(CAST(REGEXP_CONTAINS(v, look) AS INT64)) AS looks_right,
  ANY_VALUE(top.top_value) AS top_value, AVG(CAST(NOT REGEXP_CONTAINS(v, r'[\pL\pN]') AS INT64)) AS no_letters,
  AVG(LENGTH(v)) AS length, MAX(LENGTH(v)) AS longest
FROM sampled_values LEFT JOIN top USING (field)
GROUP BY field
),

-- scores counts the batch's pairs by band. A pair scored at @keep_from points or more is in band k if k of @edges are
-- at or below its points. Band -1 counts the rest of the batch's pairs, which scored below @keep_from. The batch's
-- pairs are its candidates, and the rules' pairs that no generator listed.
scores AS (
SELECT band, COUNT(*) AS pairs
FROM (SELECT ARRAY_LENGTH(ARRAY(SELECT e FROM UNNEST(@edges) AS e WHERE e <= points)) AS band
      FROM batch_scored WHERE points >= @keep_from)
GROUP BY band
UNION ALL
SELECT -1, (SELECT COUNT(*) FROM cands)
           + (SELECT COUNT(CASE WHEN generators IS NULL THEN 1 END) - COUNT(CASE WHEN points >= @keep_from THEN 1 END)
              FROM batch_scored)
),

-- patterns splits the batch's pairs at @keep_from points or more into two bands, below the review floor
-- (@floor) and from it up. For each band it keeps the @patterns_shown most common patterns of levels, each with its
-- pairs and their mean points. It also gives the band's total pairs and how many patterns the band holds (patterns).
levels_counted AS (
  SELECT points >= @floor AS up, gamma_name, gamma_company, gamma_address, gamma_phone, gamma_cif, gamma_birth,
         COUNT(*) AS n, AVG(points) AS mean_points
  FROM batch_scored WHERE points >= @keep_from
  GROUP BY up, gamma_name, gamma_company, gamma_address, gamma_phone, gamma_cif, gamma_birth
),
patterns AS (
SELECT * FROM (
  SELECT *, SUM(n) OVER (PARTITION BY up) AS total, COUNT(*) OVER (PARTITION BY up) AS patterns,
         ROW_NUMBER() OVER (PARTITION BY up ORDER BY n DESC, mean_points DESC, gamma_name, gamma_company,
                                                     gamma_address, gamma_phone, gamma_cif, gamma_birth) AS nth
  FROM levels_counted
) WHERE nth <= @patterns_shown
),

-- generators describes each generator that the run uses. pairs counts the candidates its keys listed, each
-- pair once, even if a deletion generator listed the pair through several of its deletions. largest is the size of
-- its largest block that holds a batch record, and oversized counts its blocks of @oversized records or more.
listing AS (SELECT name, COUNT(*) AS pairs FROM cands, UNNEST(SPLIT(generators, '+')) AS name GROUP BY name),
blocks AS (
  SELECT g, MAX(n) AS largest, COUNT(DISTINCT CASE WHEN n >= @oversized THEN key END) AS oversized
  FROM key_blocks WHERE g IN (SELECT g FROM planned_keys) GROUP BY g
),
generators AS (
SELECT gen.g, gen.name, COALESCE(ls.pairs, 0) AS pairs, COALESCE(b.largest, 0) AS largest,
       COALESCE(b.oversized, 0) AS oversized
FROM UNNEST(key_generators()) AS gen LEFT JOIN listing AS ls ON ls.name = gen.name LEFT JOIN blocks AS b ON b.g = gen.g
WHERE gen.g IN (SELECT g FROM planned_keys) OR (SELECT batch FROM this_batch) = 0
),

-- entities counts the entities of each size.
entities AS (SELECT n AS size, COUNT(*) AS entities FROM (SELECT COUNT(*) AS n FROM gold GROUP BY entity) GROUP BY n)
SELECT
  (SELECT t FROM counts AS t) AS counts, (SELECT ARRAY_AGG(t) FROM fields AS t) AS fields,
  (SELECT ARRAY_AGG(t) FROM scores AS t) AS scores, (SELECT ARRAY_AGG(t) FROM patterns AS t) AS patterns,
  (SELECT ARRAY_AGG(t) FROM generators AS t) AS generators, (SELECT ARRAY_AGG(t) FROM entities AS t) AS entities;
