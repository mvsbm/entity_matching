-- The match job. It makes one table of pairs for people to decide on. The table holds every pair the run scored at
-- @threshold points or more, except the pairs whose latest decision is no_match and the pairs whose two records are
-- one entity already (gold): people's match decisions joined them, directly or through other records, so deciding such
-- a pair again changes no entity. To part records an entity joined, give the decide job no_match for the pair whose
-- match joined them (decisions). The table is not sorted: BigQuery's guide says that a sort of millions of rows with
-- no LIMIT can fail with "Resources exceeded". Whatever reads the table sorts it, best first: the job's file, and
-- run.sql with a LIMIT.
-- Each row holds:
--   an empty decision, for people to fill in with match or no_match, and an empty why, for a reason if they like;
--   the pair, its points and its probability;
--   the rule that also joins the pair, if one does, and the generators whose keys listed it;
--   whether a name was compared (named), and whether the pair may be two people of one household;
--   both records' fields side by side, and each comparison's level with the bits it earned.
-- People give the filled table back to the decide job (decide.sql).
-- O(C) to scan scored, plus O(P·F) to join the P pairs kept to their records' F fields.
--
-- Reads: scored (score.sql), records, model (each level's label and bits), decisions and gold (decide.sql).
-- Values: @threshold, in points. The job refuses a threshold below [score] keep_from, because the run keeps no pair
-- below that.
-- Writes: matched.


-- household marks a pair that may be two people of one household. Its records share an address code, an address or
-- a phone, and they differ in their given name (two edits or more), in the last three characters of their name's
-- reading (three edits or more) or in their birth date (two edits or more). A difference counts only if both sides
-- are filled. household is a label only, and it changes no score.
-- Each test has its own CASE branch, as functions.sql's gamma_birth does, so the edit distance (JavaScript on
-- BigQuery from a threshold of 2) is computed only where the shared fields, the equalities and may_be_one_edit leave
-- the answer open.
-- two_edits_apart is TRUE if a and b are both filled and two edits apart or more.
CREATE OR REPLACE TEMP FUNCTION two_edits_apart(a STRING, b STRING) AS (
  CASE WHEN a IS NULL OR b IS NULL OR a = b THEN FALSE
       WHEN NOT may_be_one_edit(a, b) THEN TRUE
       ELSE cl_damerau_levenshtein_cut(a, b, 1) > 1 END
);

CREATE OR REPLACE TEMP FUNCTION household(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN NOT (shares(x.address_codes, y.address_codes) OR shares(x.addresses__address, y.addresses__address)
              OR shares(x.phones, y.phones)) THEN FALSE
    WHEN two_edits_apart(x.given_name__kana_fold, y.given_name__kana_fold) THEN TRUE
    WHEN two_edits_apart(x.birth_date, y.birth_date) THEN TRUE
    WHEN x.person_name__kana_fold_long_vowel_last3 IS NULL OR y.person_name__kana_fold_long_vowel_last3 IS NULL
         OR x.person_name__kana_fold_long_vowel_last3 = y.person_name__kana_fold_long_vowel_last3 THEN FALSE
    ELSE cl_damerau_levenshtein_cut(x.person_name__kana_fold_long_vowel_last3,
                                    y.person_name__kana_fold_long_vowel_last3, 2) > 2
  END
);

-- shown gives each comparison's levels as people read them, each with its label and its bits rounded to two places.
-- A missing side is level -1, labelled missing, with 0 bits. lookup.sql's shown uses the same labels.
CREATE OR REPLACE TEMP TABLE shown AS
SELECT comparison, gamma, label, ROUND(bits, 2) AS bits FROM model
UNION ALL SELECT DISTINCT comparison, -1, 'missing', CAST(0 AS FLOAT64) FROM model;

-- pair_records holds each record's entity, and only the columns the table shows and household reads, because a row
-- passed to a function is billed whole.
CREATE OR REPLACE TABLE matched AS
WITH pair_records AS (
  SELECT id, person_name, given_name, company_name, address_codes, addresses, postal_codes, phones, customer_ids,
         birth_date, addresses__address, given_name__kana_fold, person_name__kana_fold_long_vowel_last3, entity
  FROM records JOIN gold USING (id)
)
SELECT
  CAST(NULL AS STRING) AS decision, CAST(NULL AS STRING) AS why,
  s.id_l, s.id_r, s.points, s.match_probability, s.rule, s.named,
  household(x, y) AS household, s.generators,
  x.person_name AS person_name_l, y.person_name AS person_name_r,
  x.given_name AS given_name_l, y.given_name AS given_name_r,
  x.company_name AS company_name_l, y.company_name AS company_name_r,
  shown_list(x.address_codes) AS address_code_l, shown_list(y.address_codes) AS address_code_r,
  shown_list(x.addresses) AS address_l, shown_list(y.addresses) AS address_r,
  shown_list(x.postal_codes) AS postal_code_l, shown_list(y.postal_codes) AS postal_code_r,
  shown_list(x.phones) AS phone_l, shown_list(y.phones) AS phone_r,
  shown_list(x.customer_ids) AS customer_id_l, shown_list(y.customer_ids) AS customer_id_r,
  x.birth_date AS birth_date_l, y.birth_date AS birth_date_r,
  nm.label AS name, nm.bits AS name_bits, c.label AS company, c.bits AS company_bits,
  -- the weaker of a phone and an address that count once (functions.sql's home_bits) is shown with 0 bits
  a.label AS address,
  a.bits - IF(a.bits < p.bits, home_bits(s.gamma_name, s.gamma_company, a.bits, p.bits), 0) AS address_bits,
  p.label AS phone,
  p.bits - IF(a.bits < p.bits, 0, home_bits(s.gamma_name, s.gamma_company, a.bits, p.bits)) AS phone_bits,
  i.label AS cif, i.bits AS cif_bits, b.label AS birth, b.bits AS birth_bits
FROM scored AS s
JOIN pair_records AS x ON x.id = s.id_l JOIN pair_records AS y ON y.id = s.id_r
JOIN shown AS nm ON nm.comparison = 'name' AND nm.gamma = s.gamma_name
JOIN shown AS c ON c.comparison = 'company' AND c.gamma = s.gamma_company
JOIN shown AS a ON a.comparison = 'address' AND a.gamma = s.gamma_address
JOIN shown AS p ON p.comparison = 'phone' AND p.gamma = s.gamma_phone
JOIN shown AS i ON i.comparison = 'cif' AND i.gamma = s.gamma_cif
JOIN shown AS b ON b.comparison = 'birth' AND b.gamma = s.gamma_birth
WHERE s.points >= @threshold
  AND x.entity <> y.entity
  AND NOT EXISTS (SELECT 1 FROM decisions AS d
                  WHERE d.id_l = s.id_l AND d.id_r = s.id_r AND d.latest AND d.decision = 'no_match');
