-- report.txt's numbers: what the run holds, and how its latest batch went. No number holds a record's value.
-- reporting.py sets them out as a page. O(N·F) for the fields' fill, and O(C) over the batch's pairs.
--
-- Reads: records, this_batch, set_aside, entities, decisions, candidates, batch_pairs, blocks, chosen_keys and gated.
-- Values: @look_fields and @looks (each field, and the regex that its values look like: config.toml's [report.looks]),
--   @edges (the points at which each band starts), @floor (the review floor), @keep_from and @oversized (pairs.sql),
--   @sample_records and @patterns_shown ([report]).
-- Writes report, one row that reporting.py reads: counts, one struct, and the lists fields, scores, patterns, kinds and
--   sizes. It is one statement, as BigQuery waits over a second before each one.
CREATE OR REPLACE TEMP TABLE report AS
WITH
filled AS (  -- each field's first value in each record
  SELECT r.id, f.field, f.v
  FROM records AS r, UNNEST([
    STRUCT('person_name' AS field, r.person_name AS v), STRUCT('given_name', r.given_name),
    STRUCT('company_name', r.company_name), STRUCT('address', r.addresses[SAFE_OFFSET(0)]),
    STRUCT('address_code', r.address_codes[SAFE_OFFSET(0)]), STRUCT('postal_code', r.postal_codes[SAFE_OFFSET(0)]),
    STRUCT('phone', r.phones[SAFE_OFFSET(0)]), STRUCT('customer_number', r.customer_numbers[SAFE_OFFSET(0)]),
    STRUCT('birth_date', r.birth_date)
  ]) AS f
),
counts AS (
  SELECT
    (SELECT COUNT(*) FROM records) AS records,
    (SELECT COUNT(*) FROM records WHERE batch = (SELECT batch FROM this_batch)) AS added,
    (SELECT batch FROM this_batch) AS batch, (SELECT COUNT(*) FROM set_aside) AS set_aside,
    (SELECT COUNT(*) FROM candidates) AS candidates, (SELECT COUNT(*) FROM batch_pairs) AS kept,
    (SELECT COUNT(*) FROM batch_pairs WHERE rule IS NOT NULL) AS ruled,
    (SELECT COUNT(DISTINCT entity) FROM entities) AS entities,
    (SELECT MAX(n) FROM (SELECT COUNT(*) AS n FROM entities GROUP BY entity)) AS largest,
    (SELECT COALESCE(SUM(n), 0) FROM (SELECT COUNT(*) AS n FROM entities GROUP BY entity) WHERE n > 1) AS joined,
    (SELECT COUNT(*) FROM decisions WHERE latest) AS decided,
    (SELECT COUNT(*) FROM gated WHERE verdict = 'listed') AS big_listed,
    (SELECT COUNT(*) FROM gated WHERE verdict <> 'listed') AS big_skipped
),
-- fields describes each field: how many records fill it, and on a sample by hash the share of its values that match its
-- look, that its commonest value holds, and that hold no letter or digit, with the values' mean and longest length.
sampled AS (
  SELECT field, v, look, COUNT(*) OVER (PARTITION BY field, v) AS same
  FROM filled JOIN (SELECT id FROM records ORDER BY er_hash(id) LIMIT @sample_records) USING (id)
  JOIN (SELECT name AS field, @looks[OFFSET(i)] AS look FROM UNNEST(@look_fields) AS name WITH OFFSET AS i)
    USING (field)
  WHERE v IS NOT NULL
),
fields AS (
  SELECT f.field, f.filled, s.* EXCEPT (field)
  FROM (SELECT field, COUNT(v) AS filled FROM filled GROUP BY field) AS f
  LEFT JOIN (SELECT field, AVG(CAST(REGEXP_CONTAINS(v, look) AS INT64)) AS looks_right,
                    MAX(same) / COUNT(*) AS top_value,
                    AVG(CAST(NOT REGEXP_CONTAINS(v, r'[\pL\pN]') AS INT64)) AS no_letters, AVG(LENGTH(v)) AS length,
                    MAX(LENGTH(v)) AS longest
             FROM sampled GROUP BY field) AS s USING (field)
),
-- scores counts the batch's pairs by band: a pair is in band k if k of @edges are at or below its points. Band -1 holds
-- the pairs below @keep_from.
scores AS (
  SELECT band, COUNT(*) AS pairs
  FROM (SELECT ARRAY_LENGTH(ARRAY(SELECT e FROM UNNEST(@edges) AS e WHERE e <= points)) AS band
        FROM batch_pairs WHERE points >= @keep_from)
  GROUP BY band
  UNION ALL
  SELECT -1, (SELECT COUNT(*) FROM candidates)
             + (SELECT COUNT(CASE WHEN found_by IS NULL THEN 1 END) - COUNT(CASE WHEN points >= @keep_from THEN 1 END)
                FROM batch_pairs)
),
-- patterns holds the commonest agreements below the review floor and from it up, with the pairs and mean points of
-- each.
patterns AS (
  SELECT * FROM (
    SELECT *, SUM(n) OVER (PARTITION BY up) AS total, COUNT(*) OVER (PARTITION BY up) AS patterns,
           ROW_NUMBER() OVER (PARTITION BY up ORDER BY n DESC, mean_points DESC, TO_JSON_STRING(agreement)) AS nth
    FROM (SELECT points >= @floor AS up, agreement, COUNT(*) AS n, AVG(points) AS mean_points
          FROM batch_pairs WHERE points >= @keep_from GROUP BY up, agreement)
  ) WHERE nth <= @patterns_shown
),
-- kinds describes each kind of key: the pairs it lists, its largest block and its big blocks.
kinds AS (
  SELECT i AS kind, name, COALESCE(p.pairs, 0) AS pairs, COALESCE(b.largest, 0) AS largest, COALESCE(b.big, 0) AS big
  FROM UNNEST(key_kinds()) AS name WITH OFFSET AS i
  LEFT JOIN (SELECT name, COUNT(*) AS pairs FROM candidates, UNNEST(SPLIT(found_by, ', ')) AS name GROUP BY name) AS p
    USING (name)
  LEFT JOIN (SELECT kind, MAX(n) AS largest, COUNT(DISTINCT CASE WHEN n >= @oversized THEN key END) AS big
             FROM blocks WHERE kind < 100 GROUP BY kind) AS b ON b.kind = i
  WHERE i IN (SELECT kind FROM chosen_keys) OR (SELECT batch FROM this_batch) = 0
),
sizes AS (SELECT n AS size, COUNT(*) AS entities FROM (SELECT COUNT(*) AS n FROM entities GROUP BY entity) GROUP BY n)
SELECT
  (SELECT t FROM counts AS t) AS counts, (SELECT ARRAY_AGG(t) FROM fields AS t) AS fields,
  (SELECT ARRAY_AGG(t) FROM scores AS t) AS scores, (SELECT ARRAY_AGG(t) FROM patterns AS t) AS patterns,
  (SELECT ARRAY_AGG(t) FROM kinds AS t) AS kinds, (SELECT ARRAY_AGG(t) FROM sizes AS t) AS sizes;
