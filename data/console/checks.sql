-- The checks of a finished run. Each lists what is wrong, so a good run answers every one with no rows. They read the
-- run and change nothing. In the BigQuery console: paste it all, and click Run, after run.sql. In Dataform
-- (docs/dataform.md) each is an assertion of its name.
-- deploy/deploy.py --write writes this file from nayose/config.toml: change that, then run it again.
-- A check starts with its name, a colon and what must hold, and ends at its first semicolon.

-- check_run_holds_pairs: the run has records, and pairs it kept. An empty run would pass every other check.
SELECT records, pairs
FROM (SELECT COUNT(*) AS records FROM `aig-sonpo-data-x.cif_dm_masked_data`.records),
     (SELECT COUNT(*) AS pairs FROM `aig-sonpo-data-x.cif_dm_masked_data`.scored_pairs)
WHERE records = 0 OR pairs = 0;

-- check_no_record_is_lost: every ID of input_records is a record of the run, or set aside with its reason.
SELECT given, kept, set_aside
FROM (SELECT COUNT(DISTINCT CONT_ID) AS given FROM `aig-sonpo-data-x.cif_dm_masked_data`.input_records),
     (SELECT COUNT(*) AS kept FROM `aig-sonpo-data-x.cif_dm_masked_data`.records),
     (SELECT COUNT(DISTINCT CONT_ID) AS set_aside FROM `aig-sonpo-data-x.cif_dm_masked_data`.set_aside)
WHERE given > kept + set_aside;

-- check_every_field_is_filled: each field the model compares has a value in some record. One with none was read from
-- the wrong column, or its table's rows joined no record, and the run matched without it.
SELECT f.field
FROM `aig-sonpo-data-x.cif_dm_masked_data`.records AS r,
     UNNEST([STRUCT('person_name' AS field, r.person_name IS NOT NULL AS filled),
             STRUCT('company_name', r.company_name IS NOT NULL), STRUCT('address', ARRAY_LENGTH(r.addresses) > 0),
             STRUCT('phone', ARRAY_LENGTH(r.phones) > 0),
             STRUCT('customer_number', ARRAY_LENGTH(r.customer_numbers) > 0),
             STRUCT('birth_date', r.birth_date IS NOT NULL)]) AS f
GROUP BY f.field
HAVING NOT LOGICAL_OR(f.filled);

-- check_equal_values_add_points: for each field compared, two equal values make a match likelier. Where they add
-- nothing, the model saw no evidence for the field (a few hundred records are too few). Where they take points off, it
-- learned the field wrongly. Either way, high points no longer mean the same customer as surely.
SELECT comparison, words, bits
FROM `aig-sonpo-data-x.cif_dm_masked_data`.model
WHERE TRUE
QUALIFY level = MAX(level) OVER (PARTITION BY comparison) AND NOT COALESCE(bits > 0, FALSE);

-- check_every_score_is_sound: each pair kept has points, a finite number, and reaches the lowest points kept
-- (config.toml's keep_from) unless a rule keeps it.
SELECT id_l, id_r, points, rule
FROM `aig-sonpo-data-x.cif_dm_masked_data`.scored_pairs
WHERE NOT COALESCE(NOT IS_NAN(points) AND NOT IS_INF(points) AND (points >= 4 OR rule IS NOT NULL), FALSE);

-- check_every_pair_is_two_records_once: each pair kept is two different records of the run, the smaller ID first, and
-- is there once.
SELECT s.id_l, s.id_r, COUNT(*) AS times
FROM `aig-sonpo-data-x.cif_dm_masked_data`.scored_pairs AS s
LEFT JOIN `aig-sonpo-data-x.cif_dm_masked_data`.records AS x ON x.id = s.id_l
LEFT JOIN `aig-sonpo-data-x.cif_dm_masked_data`.records AS y ON y.id = s.id_r
GROUP BY s.id_l, s.id_r
HAVING COUNT(*) > 1 OR COUNT(x.id) = 0 OR COUNT(y.id) = 0 OR NOT COALESCE(s.id_l < s.id_r, FALSE);

-- check_every_record_has_one_entity: each record is in entities once, entities holds no other record, and each entity
-- is named by its smallest ID.
SELECT id, COUNT(r) AS in_records, COUNT(g) AS in_entities, MAX(e) AS entity
FROM (SELECT id, 1 AS r, NULL AS g, NULL AS e, NULL AS smallest FROM `aig-sonpo-data-x.cif_dm_masked_data`.records
      UNION ALL
      SELECT id, NULL, 1, entity, MIN(id) OVER (PARTITION BY entity) FROM `aig-sonpo-data-x.cif_dm_masked_data`.entities)
GROUP BY id
HAVING COUNT(r) <> 1 OR COUNT(g) <> 1 OR NOT COALESCE(MAX(e) = MAX(smallest), FALSE);

-- check_decided_matches_are_one_entity: two records that people's latest decision calls a match are one entity.
SELECT d.id_l, d.id_r
FROM `aig-sonpo-data-x.cif_dm_masked_data`.decisions AS d
JOIN `aig-sonpo-data-x.cif_dm_masked_data`.entities AS x ON x.id = d.id_l
JOIN `aig-sonpo-data-x.cif_dm_masked_data`.entities AS y ON y.id = d.id_r
WHERE d.latest AND d.decision = 'match' AND x.entity <> y.entity;

-- check_every_pair_is_listed: open_pairs lists each pair kept from the lowest points up, but the pairs people said are
-- no match and the pairs already one entity. After a match at more points than the lowest, the pairs under it show
-- here.
SELECT s.id_l, s.id_r, s.points
FROM `aig-sonpo-data-x.cif_dm_masked_data`.scored_pairs AS s
JOIN `aig-sonpo-data-x.cif_dm_masked_data`.entities AS x ON x.id = s.id_l
JOIN `aig-sonpo-data-x.cif_dm_masked_data`.entities AS y ON y.id = s.id_r
LEFT JOIN `aig-sonpo-data-x.cif_dm_masked_data`.open_pairs AS m ON m.id_l = s.id_l AND m.id_r = s.id_r
LEFT JOIN `aig-sonpo-data-x.cif_dm_masked_data`.decisions AS d
  ON d.id_l = s.id_l AND d.id_r = s.id_r AND d.latest AND d.decision = 'no_match'
WHERE s.points >= 4 AND x.entity <> y.entity AND m.id_l IS NULL AND d.id_l IS NULL;
