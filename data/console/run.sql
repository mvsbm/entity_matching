-- nayose's run on BigQuery: the CONT_IDs of the CIF_DM tables, matched from end to end. As it is, it is a smoke run,
-- of the first 100,000. For every CONT_ID, delete the line of statement 2 that says so.
-- Before it: deploy.sql (nayose installed in cif_dm_masked_data). The build learns its model here, unless the dataset
-- holds a PC's model (given_model, which a PC's bigquery_model.sql makes). docs/console.md says more.
-- In the BigQuery console: replace every YOUR_PROJECT with your project ID (Replace all), paste it all, click Run.
-- Each statement's result is under Results: click View results on it.
-- It bills about 1.5 GB for the build and match of 100,000 records, and about 10 GB for 1.27 million (docs/performance.md,
-- on generated records shaped as yours), plus statement 2's read of the columns it names of the whole external tables.

-- 1. Every column this file reads is in the table it reads it from. Else it stops here, naming each column missing
--    and the ext_tbl_ tables that hold it.
WITH wanted AS (
  SELECT t AS table_name, c AS column_name
  FROM UNNEST([
    STRUCT('ext_tbl_contact' AS t, ['CONT_ID'] AS cs),
    STRUCT('ext_tbl_contactstd', ['CONT_ID', 'FULL_NAME_KANA', 'O_PERSON_NAME_KANA', 'LAST_NAME_KANA',
                                  'GIVEN_NAME_KANA', 'NYS_CNV_P_NAME_KANA', 'NYS_CNV_O_NAME_KANA', 'ORG_NAME_KANA',
                                  'BIRTH_DT', 'PERSON_ORG_CODE']),
    STRUCT('ext_tbl_address', ['CONT_ID', 'ADDRESS_ID', 'STD_ADDRESS', 'ORIGINAL_ADDRESS', 'SOURCE_ADDR_CD', 'POST_CD',
                               'POST_CD_KANA', 'ADDRESS_ONE', 'ADDR_CD', 'ADDRESS_TWO']),
    STRUCT('ext_tbl_contactmethod', ['CONT_ID', 'CONTACT_METHOD_ID']),
    STRUCT('ext_tbl_phone', ['CONTACT_METHOD_ID', 'PHONE_ID', 'PHONE_NUM']),
    STRUCT('ext_tbl_identifier', ['CONT_ID', 'IDENTIFIER_ID', 'CIF_ID'])
  ]), UNNEST(cs) AS c
),
found AS (
  SELECT LOWER(table_name) AS table_name, UPPER(column_name) AS column_name
  FROM `YOUR_PROJECT.cif_dm_masked_data`.INFORMATION_SCHEMA.COLUMNS
  WHERE STARTS_WITH(LOWER(table_name), 'ext_tbl_')  -- not nayose's own tables, which hold some of these names too
),
holders AS (
  SELECT column_name, STRING_AGG(table_name, ', ' ORDER BY table_name) AS tables FROM found GROUP BY column_name
),
missing AS (
  SELECT CONCAT(w.table_name, '.', w.column_name, ' (in ', COALESCE(h.tables, 'no table'), ')') AS what
  FROM wanted AS w
  LEFT JOIN found AS f ON f.table_name = w.table_name AND f.column_name = w.column_name
  LEFT JOIN holders AS h ON h.column_name = w.column_name
  WHERE f.column_name IS NULL
)
SELECT IF(COUNT(*) = 0, 'every column is where this file reads it',
          ERROR(CONCAT('not found: ', STRING_AGG(what, '; ')))) AS columns
FROM missing;

-- 2. input_records, the table nayose reads: one row a CONT_ID. CONTACTSTD's names, birth date and
--    PERSON_ORG_CODE as they are (it holds one row a CONT_ID), the other tables' as lists (column_TABLE), each in
--    order of its rows' IDs, as the PC's file holds them.
CREATE OR REPLACE TABLE `YOUR_PROJECT.cif_dm_masked_data.input_records` AS
WITH ids AS (
  SELECT DISTINCT CONT_ID FROM `YOUR_PROJECT.cif_dm_masked_data.ext_tbl_contact`
  ORDER BY CONT_ID LIMIT 100000  -- the smoke run: delete this line for every CONT_ID
),
addresses AS (
  SELECT CONT_ID,
    ARRAY_AGG(CAST(STD_ADDRESS AS STRING) IGNORE NULLS ORDER BY ADDRESS_ID) AS STD_ADDRESS_ADDRESS,
    ARRAY_AGG(CAST(ORIGINAL_ADDRESS AS STRING) IGNORE NULLS ORDER BY ADDRESS_ID) AS ORIGINAL_ADDRESS_ADDRESS,
    ARRAY_AGG(CAST(SOURCE_ADDR_CD AS STRING) IGNORE NULLS ORDER BY ADDRESS_ID) AS SOURCE_ADDR_CD_ADDRESS,
    ARRAY_AGG(CAST(POST_CD AS STRING) IGNORE NULLS ORDER BY ADDRESS_ID) AS POST_CD_ADDRESS,
    ARRAY_AGG(CAST(POST_CD_KANA AS STRING) IGNORE NULLS ORDER BY ADDRESS_ID) AS POST_CD_KANA_ADDRESS,
    ARRAY_AGG(CAST(ADDRESS_ONE AS STRING) IGNORE NULLS ORDER BY ADDRESS_ID) AS ADDRESS_ONE_ADDRESS,
    ARRAY_AGG(CAST(ADDR_CD AS STRING) IGNORE NULLS ORDER BY ADDRESS_ID) AS ADDR_CD_ADDRESS,
    ARRAY_AGG(CAST(ADDRESS_TWO AS STRING) IGNORE NULLS ORDER BY ADDRESS_ID) AS ADDRESS_TWO_ADDRESS
  FROM `YOUR_PROJECT.cif_dm_masked_data.ext_tbl_address` JOIN ids USING (CONT_ID)
  GROUP BY CONT_ID
),
phones AS (
  SELECT m.CONT_ID, ARRAY_AGG(CAST(p.PHONE_NUM AS STRING) IGNORE NULLS ORDER BY p.PHONE_ID) AS PHONE_NUM_PHONE
  FROM `YOUR_PROJECT.cif_dm_masked_data.ext_tbl_contactmethod` AS m JOIN ids USING (CONT_ID)
  JOIN `YOUR_PROJECT.cif_dm_masked_data.ext_tbl_phone` AS p ON p.CONTACT_METHOD_ID = m.CONTACT_METHOD_ID
  GROUP BY m.CONT_ID
),
identifiers AS (
  SELECT CONT_ID, ARRAY_AGG(CAST(CIF_ID AS STRING) IGNORE NULLS ORDER BY IDENTIFIER_ID) AS CIF_ID_IDENTIFIER
  FROM `YOUR_PROJECT.cif_dm_masked_data.ext_tbl_identifier` JOIN ids USING (CONT_ID)
  GROUP BY CONT_ID
)
SELECT
  CAST(c.CONT_ID AS STRING) AS CONT_ID,
  CAST(s.FULL_NAME_KANA AS STRING) AS FULL_NAME_KANA,
  CAST(s.O_PERSON_NAME_KANA AS STRING) AS O_PERSON_NAME_KANA,
  CAST(s.LAST_NAME_KANA AS STRING) AS LAST_NAME_KANA,
  CAST(s.GIVEN_NAME_KANA AS STRING) AS GIVEN_NAME_KANA,
  CAST(s.NYS_CNV_P_NAME_KANA AS STRING) AS NYS_CNV_P_NAME_KANA,
  CAST(s.NYS_CNV_O_NAME_KANA AS STRING) AS NYS_CNV_O_NAME_KANA,
  CAST(s.ORG_NAME_KANA AS STRING) AS ORG_NAME_KANA,
  SUBSTR(CAST(s.BIRTH_DT AS STRING), 1, 10) AS BIRTH_DT,  -- a date, without a time of day
  CAST(s.PERSON_ORG_CODE AS STRING) AS PERSON_ORG_CODE,  -- 1 a person's record, 2 an organization's
  a.* EXCEPT (CONT_ID), p.PHONE_NUM_PHONE, i.CIF_ID_IDENTIFIER,
  -- the generated test data's columns, which the mapping reads too: empty here
  CAST(NULL AS STRING) AS STD_ADDRESS, CAST(NULL AS STRING) AS ORIGINAL_ADDRESS, CAST(NULL AS STRING) AS SOURCE_ADDR_CD,
  CAST(NULL AS STRING) AS POST_CD, CAST(NULL AS STRING) AS POST_CD_KANA, CAST(NULL AS STRING) AS ADDRESS_ONE,
  CAST(NULL AS STRING) AS ADDR_CD, CAST(NULL AS STRING) AS ADDRESS_TWO, CAST(NULL AS STRING) AS PHONE_NUM_4,
  CAST(NULL AS STRING) AS CIF_ID, CAST(NULL AS STRING) AS BIRTH_DATE
FROM `YOUR_PROJECT.cif_dm_masked_data.ext_tbl_contact` AS c JOIN ids USING (CONT_ID)
LEFT JOIN `YOUR_PROJECT.cif_dm_masked_data.ext_tbl_contactstd` AS s USING (CONT_ID)
LEFT JOIN addresses AS a USING (CONT_ID)
LEFT JOIN phones AS p USING (CONT_ID)
LEFT JOIN identifiers AS i USING (CONT_ID);

-- 3. The build: nayose's matching job, a new run from input_records. It cleans and compares the records, learns the
--    model, makes the records' keys, scores the pairs and makes the entities. Where the dataset holds given_model, it
--    keeps that model and learns none.
CALL `YOUR_PROJECT.cif_dm_masked_data`.build(TRUE);

-- 4. The run's counts: records, pairs, entities.
SELECT * FROM report_counts;

-- 5. The model the build scored with, and how many records it was learned on (fit_records).
SELECT records, fit_records,
       IF(EXISTS (SELECT 1 FROM `YOUR_PROJECT.cif_dm_masked_data`.INFORMATION_SCHEMA.TABLES
                  WHERE table_name = 'given_model'),
          'the PC model, from given_model', 'learned here') AS model
FROM `YOUR_PROJECT.cif_dm_masked_data`.fit;

-- 6. Every pair the run kept, from -7 points up (config.toml's keep_from), in the table matched: both records' values
--    side by side, their CIF IDs (customer_id_l, customer_id_r) among them. To list fewer, give match a higher number:
--    it lists the pairs from that many points up.
--    shortcut: the 100,000 pairs with the most points are shown here; the table matched holds every one.
CALL `YOUR_PROJECT.cif_dm_masked_data`.match(-7.0);
SELECT * FROM `YOUR_PROJECT.cif_dm_masked_data`.matched
ORDER BY points DESC, id_l, id_r
LIMIT 100000;
