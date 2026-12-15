-- The run on BigQuery: the records of the source tables, matched from end to end. As it is, it is a smoke run, of the
-- first 100,000. For every record, delete the line of statement 2 that says so.
-- deploy/deploy.py --write writes this file from nayose/config.toml: change that, then run it again.
-- Before it: deploy.sql, which makes the procedures in the same dataset. docs/console.md says more.
-- In the BigQuery console: paste it all, and click Run.
-- Each statement's result is under Results: click View results on it.

-- 1. Every column this file reads is in the table it reads it from. Else it stops here, naming each column missing
--    and the source tables that hold it.
WITH wanted AS (
  SELECT t AS table_name, c AS column_name
  FROM UNNEST([
    STRUCT('ext_tbl_contact' AS t, ['CONT_ID'] AS cs),
    STRUCT('ext_tbl_contactstd', ['CONT_ID', 'FULL_NAME_KANA', 'O_PERSON_NAME_KANA', 'LAST_NAME_KANA',
                                  'GIVEN_NAME_KANA', 'NYS_CNV_P_NAME_KANA', 'NYS_CNV_O_NAME_KANA', 'ORG_NAME_KANA',
                                  'BIRTH_DT', 'PERSON_ORG_CODE']),
    STRUCT('ext_tbl_address', ['CONT_ID', 'ADDRESS_ID', 'STD_ADDRESS', 'ORIGINAL_ADDRESS', 'SOURCE_ADDR_CD',
                               'POST_CD', 'POST_CD_KANA', 'ADDRESS_ONE', 'ADDR_CD', 'ADDRESS_TWO']),
    STRUCT('ext_tbl_contactmethod', ['CONT_ID', 'CONTACT_METHOD_ID']),
    STRUCT('ext_tbl_phone', ['CONTACT_METHOD_ID', 'PHONE_ID', 'PHONE_NUM']),
    STRUCT('ext_tbl_identifier', ['CONT_ID', 'IDENTIFIER_ID', 'CIF_ID'])
  ]), UNNEST(cs) AS c
),
found AS (
  SELECT LOWER(table_name) AS table_name, UPPER(column_name) AS column_name
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.INFORMATION_SCHEMA.COLUMNS
  WHERE LOWER(table_name) IN (  -- the source tables: the run's own hold some of these names too
    'ext_tbl_contact', 'ext_tbl_contactstd', 'ext_tbl_address', 'ext_tbl_contactmethod', 'ext_tbl_phone',
    'ext_tbl_identifier'
  )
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

-- 2. input_records, the table the build reads: one row per record. A source table that holds one row per record gives
--    plain columns. Each other one gives lists (COLUMN_SUFFIX), each in the order that config.toml names.
CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data.input_records` AS
WITH ids AS (
  SELECT DISTINCT CONT_ID FROM `aig-sonpo-data-x.cif_dm_masked_data.ext_tbl_contact`
  ORDER BY CONT_ID LIMIT 100000  -- the smoke run: delete this line for every record
),
address AS (
  SELECT x.CONT_ID,
    ARRAY_AGG(CAST(x.STD_ADDRESS AS STRING) IGNORE NULLS ORDER BY x.ADDRESS_ID) AS STD_ADDRESS_ADDRESS,
    ARRAY_AGG(CAST(x.ORIGINAL_ADDRESS AS STRING) IGNORE NULLS ORDER BY x.ADDRESS_ID) AS ORIGINAL_ADDRESS_ADDRESS,
    ARRAY_AGG(CAST(x.SOURCE_ADDR_CD AS STRING) IGNORE NULLS ORDER BY x.ADDRESS_ID) AS SOURCE_ADDR_CD_ADDRESS,
    ARRAY_AGG(CAST(x.POST_CD AS STRING) IGNORE NULLS ORDER BY x.ADDRESS_ID) AS POST_CD_ADDRESS,
    ARRAY_AGG(CAST(x.POST_CD_KANA AS STRING) IGNORE NULLS ORDER BY x.ADDRESS_ID) AS POST_CD_KANA_ADDRESS,
    ARRAY_AGG(CAST(x.ADDRESS_ONE AS STRING) IGNORE NULLS ORDER BY x.ADDRESS_ID) AS ADDRESS_ONE_ADDRESS,
    ARRAY_AGG(CAST(x.ADDR_CD AS STRING) IGNORE NULLS ORDER BY x.ADDRESS_ID) AS ADDR_CD_ADDRESS,
    ARRAY_AGG(CAST(x.ADDRESS_TWO AS STRING) IGNORE NULLS ORDER BY x.ADDRESS_ID) AS ADDRESS_TWO_ADDRESS
  FROM `aig-sonpo-data-x.cif_dm_masked_data.ext_tbl_address` AS x JOIN ids USING (CONT_ID)
  GROUP BY x.CONT_ID
),
phone AS (
  SELECT v.CONT_ID,
    ARRAY_AGG(CAST(x.PHONE_NUM AS STRING) IGNORE NULLS ORDER BY x.PHONE_ID) AS PHONE_NUM_PHONE
  FROM `aig-sonpo-data-x.cif_dm_masked_data.ext_tbl_contactmethod` AS v JOIN ids USING (CONT_ID)
  JOIN `aig-sonpo-data-x.cif_dm_masked_data.ext_tbl_phone` AS x
    ON x.CONTACT_METHOD_ID = v.CONTACT_METHOD_ID
  GROUP BY v.CONT_ID
),
identifier AS (
  SELECT x.CONT_ID,
    ARRAY_AGG(CAST(x.CIF_ID AS STRING) IGNORE NULLS ORDER BY x.IDENTIFIER_ID) AS CIF_ID_IDENTIFIER
  FROM `aig-sonpo-data-x.cif_dm_masked_data.ext_tbl_identifier` AS x JOIN ids USING (CONT_ID)
  GROUP BY x.CONT_ID
)
SELECT
  CAST(c.CONT_ID AS STRING) AS CONT_ID,
  CAST(s1.FULL_NAME_KANA AS STRING) AS FULL_NAME_KANA,
  CAST(s1.O_PERSON_NAME_KANA AS STRING) AS O_PERSON_NAME_KANA,
  CAST(s1.LAST_NAME_KANA AS STRING) AS LAST_NAME_KANA,
  CAST(s1.GIVEN_NAME_KANA AS STRING) AS GIVEN_NAME_KANA,
  CAST(s1.NYS_CNV_P_NAME_KANA AS STRING) AS NYS_CNV_P_NAME_KANA,
  CAST(s1.NYS_CNV_O_NAME_KANA AS STRING) AS NYS_CNV_O_NAME_KANA,
  CAST(s1.ORG_NAME_KANA AS STRING) AS ORG_NAME_KANA,
  SUBSTR(CAST(s1.BIRTH_DT AS STRING), 1, 10) AS BIRTH_DT,
  CAST(s1.PERSON_ORG_CODE AS STRING) AS PERSON_ORG_CODE,
  address.STD_ADDRESS_ADDRESS, address.ORIGINAL_ADDRESS_ADDRESS, address.SOURCE_ADDR_CD_ADDRESS,
  address.POST_CD_ADDRESS, address.POST_CD_KANA_ADDRESS, address.ADDRESS_ONE_ADDRESS, address.ADDR_CD_ADDRESS,
  address.ADDRESS_TWO_ADDRESS,
  phone.PHONE_NUM_PHONE,
  identifier.CIF_ID_IDENTIFIER,
  -- the columns that the mapping reads and no source table gives: empty here
  CAST(NULL AS STRING) AS STD_ADDRESS, CAST(NULL AS STRING) AS ORIGINAL_ADDRESS,
  CAST(NULL AS STRING) AS SOURCE_ADDR_CD, CAST(NULL AS STRING) AS POST_CD, CAST(NULL AS STRING) AS POST_CD_KANA,
  CAST(NULL AS STRING) AS ADDRESS_ONE, CAST(NULL AS STRING) AS ADDR_CD, CAST(NULL AS STRING) AS ADDRESS_TWO,
  CAST(NULL AS STRING) AS PHONE_NUM_4, CAST(NULL AS STRING) AS CIF_ID, CAST(NULL AS STRING) AS BIRTH_DATE
FROM `aig-sonpo-data-x.cif_dm_masked_data.ext_tbl_contact` AS c JOIN ids USING (CONT_ID)
LEFT JOIN `aig-sonpo-data-x.cif_dm_masked_data.ext_tbl_contactstd` AS s1 USING (CONT_ID)
LEFT JOIN address USING (CONT_ID)
LEFT JOIN phone USING (CONT_ID)
LEFT JOIN identifier USING (CONT_ID);

-- 3. The build: the matching job, a new run from input_records. It cleans and compares the records, learns the
--    model, makes the records' keys, scores the pairs and makes the entities.
CALL `aig-sonpo-data-x.cif_dm_masked_data`.build(TRUE);

-- 4. The run's counts: records, pairs, entities.
SELECT * FROM report_counts;

-- 5. How many records the build's model was learned on (fit_records), of how many.
SELECT records, fit_records FROM `aig-sonpo-data-x.cif_dm_masked_data`.fit;

-- 6. Every pair the run kept, from -7 points up (config.toml's keep_from), in the table matched: both
--    records' values side by side, their customer IDs (customer_id_l, customer_id_r) among them. To list fewer, give
--    match a higher number: it lists the pairs from that many points up.
--    shortcut: the 100,000 pairs with the most points are shown here; the table matched holds every one.
CALL `aig-sonpo-data-x.cif_dm_masked_data`.match(-7.0);
SELECT * FROM `aig-sonpo-data-x.cif_dm_masked_data`.matched
ORDER BY points DESC, id_l, id_r
LIMIT 100000;
