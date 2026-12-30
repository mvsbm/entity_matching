-- The decide job: store people's decisions on pairs, and make the entities from them.
--
-- An entity is the records that match decisions connect, directly or through other records, and its ID is its smallest
-- record ID. Nothing merges by itself, so a record that no decision joins is an entity alone. A later no_match on a
-- pair parts what only that pair joined. A build and an update run this file without @given, from the decisions that
-- the run holds: they skip sections 1 and 2. O(R·D + N) for D decisions and R passes of section 3.
--
-- Reads: new_decisions (id_l, id_r, decision and why: the job's table, with @given alone), and records. Writes:
-- decisions (each decision that changed its pair's standing, with its round, and each pair's latest flagged) and
--   entities (each record's entity). A round is one call of this job.

CREATE TABLE IF NOT EXISTS decisions (id_l STRING, id_r STRING, decision STRING, why STRING, round INT64, latest BOOL);


-- ==================== 1. What people said ====================
-- given_text reads each value as text. A blank value is missing. An ID that lost its leading zeros (151 for 0000000151)
-- names no record, and the check below refuses it. said holds each decided pair once, with the lower ID first.
-- when: @given
CREATE OR REPLACE TEMP TABLE given_text AS
SELECT IF(blank(l), NULL, l) AS id_l, IF(blank(r), NULL, r) AS id_r,
       NULLIF(LOWER(trimmed(d)), '') AS decision, NULLIF(trimmed(why), '') AS why
FROM (SELECT CAST(id_l AS STRING) AS l, CAST(id_r AS STRING) AS r, CAST(decision AS STRING) AS d,
             CAST(why AS STRING) AS why
      FROM new_decisions);

-- when: @given
CREATE OR REPLACE TEMP TABLE said AS
SELECT LEAST(id_l, id_r) AS id_l, GREATEST(id_l, id_r) AS id_r, decision, MIN(why) AS why
FROM given_text WHERE decision IS NOT NULL GROUP BY 1, 2, 3;

-- The check refuses the table and says what to do, for the first fault that it finds. It is one statement, as BigQuery
-- spends about a second on each.
-- when: @given
SELECT CASE
  WHEN lacking > 0 THEN ERROR(CONCAT('new_decisions: ', CAST(lacking AS STRING), ' decided rows lack an ID; fill in both IDs of each decided row, or clear its decision'))
  WHEN given_rows > 0 AND decided = 0 THEN ERROR('new_decisions: no row has a decision; write match or no_match in the decision column')
  WHEN other_decisions IS NOT NULL THEN ERROR(CONCAT('new_decisions: a decision is match or no_match, not ', other_decisions,
                                                     '; correct those rows, or leave them empty'))
  WHEN both_ways > 0 THEN ERROR(CONCAT('new_decisions: ', CAST(both_ways AS STRING), ' pairs decided both ways, as ', both_l, ' and ', both_r,
                                       '; keep one decision per pair'))
  WHEN unknown > 0 THEN ERROR(CONCAT('new_decisions: ', CAST(unknown AS STRING), ' IDs name no record of the run, as ', unknown_id,
                                     '; give each ID as the run wrote it, with its leading zeros: 0000000151, not 151'))
  ELSE 0 END
FROM (SELECT COUNT(CASE WHEN decision IS NOT NULL AND (id_l IS NULL OR id_r IS NULL) THEN 1 END) AS lacking,
             COUNT(*) AS given_rows, COUNT(decision) AS decided FROM given_text),
     (SELECT STRING_AGG(DISTINCT decision, ', ') AS other_decisions FROM said WHERE decision NOT IN ('match', 'no_match')),
     (SELECT COUNT(*) AS both_ways, MIN(id_l) AS both_l, MIN(id_r) AS both_r
      FROM (SELECT id_l, id_r FROM said GROUP BY id_l, id_r HAVING COUNT(*) > 1)),
     (SELECT COUNT(*) AS unknown, MIN(id) AS unknown_id
      FROM (SELECT id_l AS id FROM said UNION DISTINCT SELECT id_r FROM said) WHERE id NOT IN (SELECT id FROM records));


-- ==================== 2. The decisions ====================
-- Each new decision that changes its pair's standing is added, so a table given twice adds nothing.
-- when: @given
CREATE OR REPLACE TABLE decisions AS
WITH stored_and_said AS (
  SELECT id_l, id_r, decision, why, round FROM decisions
  UNION ALL
  SELECT s.id_l, s.id_r, s.decision, s.why, (SELECT COALESCE(MAX(round), -1) + 1 FROM decisions)
  FROM said AS s
  WHERE NOT EXISTS (SELECT 1 FROM decisions AS d
                    WHERE d.latest AND d.id_l = s.id_l AND d.id_r = s.id_r AND d.decision = s.decision)
)
SELECT *, ROW_NUMBER() OVER (PARTITION BY id_l, id_r ORDER BY round DESC) = 1 AS latest FROM stored_and_said;


-- ==================== 3. The entities ====================
-- joined holds each record that a match names, with the records it is matched with (neighbours). It starts as its own
-- entity. A decision kept from an earlier run may name records that the run no longer holds: those join nothing.
CREATE OR REPLACE TEMP TABLE joined AS
SELECT id, id AS entity, TRUE AS moved, ARRAY_AGG(other) AS neighbours
FROM (
  SELECT IF(way, d.id_l, d.id_r) AS id, IF(way, d.id_r, d.id_l) AS other
  FROM decisions AS d, UNNEST([TRUE, FALSE]) AS way
  WHERE d.latest AND d.decision = 'match'
    AND d.id_l IN (SELECT id FROM records) AND d.id_r IN (SELECT id FROM records)
)
GROUP BY id;

-- In each pass, a record takes the smallest entity among its own and its neighbours', and then the entity that the
-- record of that ID held, which shortens a long chain. The passes stop when no entity moves, and each record then holds
-- the smallest ID of all that it is connected to.
-- while: EXISTS (SELECT 1 FROM joined WHERE moved)
CREATE OR REPLACE TEMP TABLE joined AS
WITH pairs AS (SELECT id, other FROM joined, UNNEST(neighbours) AS other),
nearest AS (SELECT p.id, MIN(n.entity) AS entity FROM pairs AS p JOIN joined AS n ON p.other = n.id GROUP BY p.id),
hooked AS (
  SELECT o.id, o.neighbours, o.entity AS was, LEAST(o.entity, m.entity) AS entity
  FROM joined AS o JOIN nearest AS m ON o.id = m.id
)
SELECT h.id, LEAST(h.entity, j.entity) AS entity, LEAST(h.entity, j.entity) < h.was AS moved, h.neighbours
FROM hooked AS h JOIN joined AS j ON h.entity = j.id;

CREATE OR REPLACE TABLE entities CLUSTER BY id AS  -- a lookup reads the entities by their records' IDs
SELECT r.id, COALESCE(j.entity, r.id) AS entity FROM records AS r LEFT JOIN joined AS j USING (id);
