-- The lookup job: the entities that a record asked about would be compared with, best first, as an update of that
-- record alone would find them. records.sql and pairs.sql have already run on the record, in temporary tables named
-- like the run's that hold only the records of its blocks (lookup.py). So a lookup writes nothing. O(b + C·K·L²): b the
-- pairs that the record's keys list, C its candidates, K the comparisons and L a value's length.
--
-- Reads: batch_records (the record asked about), batch_pairs, entities, records, level_words (review.sql), chosen_keys,
--   blocks and gated.
-- Values: an entity with @at_least points or more is shown, or one that a strict rule joins. A pair with @likely_from
--   points or more, whose names were compared, is likely. @oversized is as in pairs.sql, and @stored is TRUE if the
--   record asked about is a stored one, looked up as if it were new.
-- Writes (temporary, read by the job): found, one row per record found, and checked, one per kind of key.

CREATE OR REPLACE TEMP TABLE found AS
SELECT
  x.id, e.entity, p.points, p.rule, p.found_by,
  SUBSTR(ARRAY_TO_STRING(at_levels(p.agreement, w.words), ''), 4) AS evidence,
  p.rule IS NOT NULL
    OR (p.points >= @likely_from AND (p.agreement[OFFSET(0)] >= 0 OR p.agreement[OFFSET(1)] >= 0)) AS likely,
  ROW_NUMBER() OVER (PARTITION BY e.entity ORDER BY p.points DESC, x.id) AS nth,
  COUNT(*) OVER (PARTITION BY e.entity) AS records, MIN(p.rule) OVER (PARTITION BY e.entity) AS any_rule,
  x.person_name, x.company_name, shown_list(x.addresses) AS address, shown_list(x.postal_codes) AS postal_code,
  shown_list(x.phones) AS phone, shown_list(x.customer_numbers) AS customer_number, x.birth_date
FROM batch_pairs AS p JOIN batch_records AS a ON a.id = p.id_l OR a.id = p.id_r
JOIN records AS x ON x.id = IF(p.id_l = a.id, p.id_r, p.id_l) JOIN entities AS e ON e.id = x.id
CROSS JOIN level_words AS w;

-- checked says what each kind of key found: how many records the record's blocks hold (in_blocks), whether the record
-- lacks the key, and its big blocks with the gate's verdict. A strict rule is here only if its key is on so many
-- records that it isn't trusted (untrusted says how many). A stored record asked about isn't counted.
CREATE OR REPLACE TEMP TABLE checked AS
WITH mine AS (SELECT kind, key, n FROM blocks WHERE id IN (SELECT id FROM batch_records)),
small AS (
  SELECT m.kind, COUNT(DISTINCT b.id) - IF(@stored, 0, 1) AS in_blocks
  FROM mine AS m JOIN blocks AS b USING (kind, key) WHERE m.n < @oversized GROUP BY m.kind
),
big AS (
  SELECT m.kind, ARRAY_AGG(STRUCT(m.n AS records, z.sampled, z.best, z.verdict) ORDER BY m.key) AS found_blocks
  FROM mine AS m JOIN gated AS z ON z.kind = m.kind AND z.key = m.key GROUP BY m.kind
)
SELECT i AS kind, name, COALESCE(s.in_blocks, 0) AS in_blocks, i NOT IN (SELECT kind FROM mine) AS lacks,
       CAST(NULL AS INT64) AS untrusted, b.found_blocks AS oversized
FROM UNNEST(key_kinds()) AS name WITH OFFSET AS i LEFT JOIN small AS s ON s.kind = i LEFT JOIN big AS b ON b.kind = i
WHERE i IN (SELECT kind FROM chosen_keys)
UNION ALL
SELECT kind, CONCAT('strict rule ', strict_rules()[SAFE_OFFSET(kind - 100)]), 0, FALSE, n, NULL
FROM mine WHERE kind >= 100 AND n >= @oversized;
