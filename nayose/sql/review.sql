-- The match job: list the open pairs, for people to decide.
--
-- An open pair has @threshold points or more, its records are not one entity yet, and its latest decision is not
-- no_match. Each row holds an empty decision and an empty why for people to fill in, the pair with its points, the
-- evidence for them in words, and both records side by side. People give the filled table back to the decide job
-- (entities.sql). It is not sorted, as BigQuery can fail to sort millions of rows: whoever reads the table sorts it.
-- O(C) to scan the C scored pairs, plus O(P·F) to join the P open ones to their records' F fields.
--
-- Reads: scored_pairs, records, model, decisions and entities.
-- Values: @threshold, in points. The job refuses one below [pairs] keep_from, as the run keeps no pair below that.
-- Writes: open_pairs.

-- level_words holds, in one row, what the evidence says of each level: ' · birth date: the same +12.1'. The dot joins
-- it to the level before it. A missing side says nothing: it is an empty text, as BigQuery stores no NULL in a list.
-- The points are written from whole tenths, as BigQuery would write 9.0 as 9.
CREATE OR REPLACE TEMP TABLE level_words AS
SELECT ARRAY(
  SELECT IF(m.level IS NULL, '',
            CONCAT(' · ', m.comparison, ': ', m.words, ' ', IF(m.bits < 0, '−', '+'),
                   CAST(DIV(m.tenths, 10) AS STRING), '.', CAST(MOD(m.tenths, 10) AS STRING)))
  FROM UNNEST(GENERATE_ARRAY(0, 10 * ARRAY_LENGTH(comparisons()) - 1)) AS place
  LEFT JOIN (SELECT *, CAST(ROUND(ABS(bits) * 10) AS INT64) AS tenths FROM model) AS m
    ON m.comparison = comparisons()[SAFE_OFFSET(DIV(place, 10))] AND m.level = MOD(place, 10) - 1
  ORDER BY place) AS words;

-- in_one_home is TRUE for a pair that may be two people of one home: they share an address or a phone, and they differ
-- by more than a typo in their birth date or their given name, or by more than two in the last three letters of their
-- names. A difference counts only if both records hold the value. It is a hint, and it changes no points.
CREATE OR REPLACE TEMP FUNCTION in_one_home(agreement ANY TYPE, x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN agreement[OFFSET(2)] < 3 AND agreement[OFFSET(3)] < 2 THEN FALSE
    WHEN agreement[OFFSET(5)] = 0 THEN TRUE
    WHEN NOT (x.given_name_folded = y.given_name_folded OR one_typo(x.given_name_folded, y.given_name_folded)) THEN TRUE
    WHEN x.name_reading IS NULL OR y.name_reading IS NULL THEN FALSE
    ELSE cl_damerau_levenshtein_cut(RIGHT(x.name_reading, 3), RIGHT(y.name_reading, 3), 2) > 2
  END
);

CREATE OR REPLACE TABLE open_pairs AS
WITH shown AS (
  SELECT id, entity, given_name_folded, name_reading,
         person_name, given_name, company_name, birth_date, shown_list(addresses) AS address,
         shown_list(address_codes) AS address_code, shown_list(postal_codes) AS postal_code,
         shown_list(phones) AS phone, shown_list(customer_numbers) AS customer_number
  FROM records JOIN entities USING (id)
)
SELECT
  CAST(NULL AS STRING) AS decision, CAST(NULL AS STRING) AS why, s.id_l, s.id_r, s.points,
  SUBSTR(ARRAY_TO_STRING(at_levels(s.agreement, w.words), ''), 4) AS evidence, s.rule,
  in_one_home(s.agreement, x, y) AS maybe_household,
  x.person_name AS person_name_l, y.person_name AS person_name_r,
  x.given_name AS given_name_l, y.given_name AS given_name_r,
  x.company_name AS company_name_l, y.company_name AS company_name_r, x.address AS address_l, y.address AS address_r,
  x.address_code AS address_code_l, y.address_code AS address_code_r,
  x.postal_code AS postal_code_l, y.postal_code AS postal_code_r, x.phone AS phone_l, y.phone AS phone_r,
  x.customer_number AS customer_number_l, y.customer_number AS customer_number_r,
  x.birth_date AS birth_date_l, y.birth_date AS birth_date_r
FROM scored_pairs AS s JOIN shown AS x ON x.id = s.id_l JOIN shown AS y ON y.id = s.id_r CROSS JOIN level_words AS w
WHERE s.points >= @threshold AND x.entity <> y.entity
  AND NOT EXISTS (SELECT 1 FROM decisions AS d
                  WHERE d.id_l = s.id_l AND d.id_r = s.id_r AND d.latest AND d.decision = 'no_match');
