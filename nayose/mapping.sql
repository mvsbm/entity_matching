-- This file maps the input's columns to the fields that records.sql reads. Its columns have the names that the source
-- tables give them, and a column that a file lacks is read as missing. It reads two inputs alike:
-- - a wide file, whose related tables' columns are lists (config.toml's [input] lists). A person's name columns may
--   hold an organization's name too, which also has columns of its own;
-- - the generated data, which scripts/generate.py writes. Its columns are plain, and a plain value of a list column is
--   read as a list of that one item.
-- A deployment may keep its own mapping, in the same form, in Secret Manager.
--
-- Every column is read through read_value (functions.sql). It reads damaged values and null tokens (@nulls, from
-- config.toml's [input] nulls) as missing, takes the first filled item of a list written as text, and removes control
-- characters. If its second argument is TRUE, for a column of numbers, it also reads 12345.0 as 12345 and a number cut
-- short in E notation as missing.
-- A column that isn't text is cast to text first. A float column of codes, for example, is cast as CAST(CAST(x AS
-- INT64) AS STRING). A list column (config.toml's [input] lists: an array) holds one item for each of the record's
-- rows in the related table, so item n of each address column is one address. An item is taken by SAFE_OFFSET, which
-- counts from 0. A bare list[1] is refused, as BigQuery reads it as OFFSET(1), the second item.
-- Each field takes the first of its sources, in order, whose columns are all filled. A source of two columns joins
-- them, as a family name and a given name.
-- config.toml's [input] columns lists every column read here, and its id the column a record's ID is read from, as
-- read_value(<id>, TRUE, @nulls): records.sql reads it so to find the rows it sets aside.

-- mapped holds one row for each item of a record's lists: row `item`, counted from 0, holds item `item` of each list,
-- and every other column whole. items is the record's number of rows, its longest list's length, or 1 if every list
-- is empty. records.sql gathers a record's rows again.
CREATE OR REPLACE TEMP TABLE mapped AS
WITH measured AS (
  SELECT *,
    GREATEST(
      1,
      COALESCE(ARRAY_LENGTH(STD_ADDRESS), 0),
      COALESCE(ARRAY_LENGTH(ORIGINAL_ADDRESS), 0),
      COALESCE(ARRAY_LENGTH(SOURCE_ADDR_CD), 0),
      COALESCE(ARRAY_LENGTH(POST_CD), 0),
      COALESCE(ARRAY_LENGTH(POST_CD_KANA), 0),
      COALESCE(ARRAY_LENGTH(ADDRESS_ONE), 0),
      COALESCE(ARRAY_LENGTH(ADDR_CD), 0),
      COALESCE(ARRAY_LENGTH(ADDRESS_TWO), 0),
      COALESCE(ARRAY_LENGTH(PHONE_NUM), 0),
      COALESCE(ARRAY_LENGTH(PHONE_NUM_4), 0),
      COALESCE(ARRAY_LENGTH(CIF_ID), 0)
    ) AS items,
    EXISTS (SELECT 1 FROM UNNEST(PHONE_NUM) AS p WHERE read_value(CAST(p AS STRING), TRUE, @nulls) IS NOT NULL)
      AS holds_number
  FROM input
),
itemized AS (
  SELECT * REPLACE (
    CAST(STD_ADDRESS[SAFE_OFFSET(item)] AS STRING) AS STD_ADDRESS,
    CAST(ORIGINAL_ADDRESS[SAFE_OFFSET(item)] AS STRING) AS ORIGINAL_ADDRESS,
    CAST(SOURCE_ADDR_CD[SAFE_OFFSET(item)] AS STRING) AS SOURCE_ADDR_CD,
    CAST(POST_CD[SAFE_OFFSET(item)] AS STRING) AS POST_CD,
    CAST(POST_CD_KANA[SAFE_OFFSET(item)] AS STRING) AS POST_CD_KANA,
    CAST(ADDRESS_ONE[SAFE_OFFSET(item)] AS STRING) AS ADDRESS_ONE,
    CAST(ADDR_CD[SAFE_OFFSET(item)] AS STRING) AS ADDR_CD,
    CAST(ADDRESS_TWO[SAFE_OFFSET(item)] AS STRING) AS ADDRESS_TWO,
    CAST(PHONE_NUM[SAFE_OFFSET(item)] AS STRING) AS PHONE_NUM,
    CAST(PHONE_NUM_4[SAFE_OFFSET(item)] AS STRING) AS PHONE_NUM_4,
    CAST(CIF_ID[SAFE_OFFSET(item)] AS STRING) AS CIF_ID
  )
  FROM measured, UNNEST(GENERATE_ARRAY(0, items - 1)) AS item
),
source AS (
  SELECT
    read_value(CONT_ID, TRUE, @nulls) AS id, item, items, holds_number,
    read_value(FULL_NAME_KANA, FALSE, @nulls) AS FULL_NAME_KANA,
    read_value(O_PERSON_NAME_KANA, FALSE, @nulls) AS O_PERSON_NAME_KANA,
    read_value(LAST_NAME_KANA, FALSE, @nulls) AS LAST_NAME_KANA,
    read_value(GIVEN_NAME_KANA, FALSE, @nulls) AS GIVEN_NAME_KANA,
    read_value(NYS_CNV_P_NAME_KANA, FALSE, @nulls) AS NYS_CNV_P_NAME_KANA,  -- a person's (P)
    read_value(NYS_CNV_O_NAME_KANA, FALSE, @nulls) AS NYS_CNV_O_NAME_KANA,  -- an organization's (O)
    read_value(ORG_NAME_KANA, FALSE, @nulls) AS ORG_NAME_KANA,
    read_value(STD_ADDRESS, FALSE, @nulls) AS STD_ADDRESS,
    read_value(ORIGINAL_ADDRESS, FALSE, @nulls) AS ORIGINAL_ADDRESS,
    read_value(SOURCE_ADDR_CD, TRUE, @nulls) AS SOURCE_ADDR_CD,
    read_value(POST_CD, TRUE, @nulls) AS POST_CD,
    read_value(POST_CD_KANA, TRUE, @nulls) AS POST_CD_KANA,
    read_value(ADDRESS_ONE, FALSE, @nulls) AS ADDRESS_ONE,
    read_value(ADDR_CD, TRUE, @nulls) AS ADDR_CD,
    read_value(ADDRESS_TWO, FALSE, @nulls) AS ADDRESS_TWO,
    read_value(PHONE_NUM, TRUE, @nulls) AS PHONE_NUM,
    read_value(PHONE_NUM_4, TRUE, @nulls) AS PHONE_NUM_4,
    read_value(CIF_ID, TRUE, @nulls) AS CIF_ID,
    read_value(BIRTH_DT, TRUE, @nulls) AS BIRTH_DT,
    read_value(BIRTH_DATE, TRUE, @nulls) AS BIRTH_DATE,  -- the generated data's
    TRIM(nfkc(read_value(PERSON_ORG_CODE, TRUE, @nulls))) AS PERSON_ORG_CODE  -- ２ and 2 alike
  FROM itemized
)
-- The record's code says whose it is: 1 a person's, 2 an organization's.
-- - A person's record holds no company name. A name in its organization columns is the person's own, written another
--   way, or someone else's, as an employer's: it is read as the person's name only where no person column holds one.
-- - An organization's record holds no person name: its name, whichever column holds it, is the company's.
-- - A record with neither code is read by its columns alone: a name held only by the column of a person's converted
--   name is the person's or the company's, and records.sql keeps it in the company field if it holds a written legal
--   form. Where a person's columns are filled, it is their name again, written its own way, and is not read as a
--   company's.
SELECT
  id, item, items,
  IF(PERSON_ORG_CODE = '2', NULL, FULL_NAME_KANA) AS full_name,
  CASE PERSON_ORG_CODE
    WHEN '2' THEN NULL
    WHEN '1' THEN COALESCE(FULL_NAME_KANA, O_PERSON_NAME_KANA, LAST_NAME_KANA || GIVEN_NAME_KANA, NYS_CNV_P_NAME_KANA,
                           NYS_CNV_O_NAME_KANA, ORG_NAME_KANA)
    ELSE COALESCE(FULL_NAME_KANA, O_PERSON_NAME_KANA, LAST_NAME_KANA || GIVEN_NAME_KANA, NYS_CNV_P_NAME_KANA)
  END AS person_name,
  IF(PERSON_ORG_CODE = '2', NULL, GIVEN_NAME_KANA) AS given_name,
  CASE PERSON_ORG_CODE
    WHEN '1' THEN NULL
    WHEN '2' THEN COALESCE(NYS_CNV_O_NAME_KANA, ORG_NAME_KANA, FULL_NAME_KANA, NYS_CNV_P_NAME_KANA, O_PERSON_NAME_KANA)
    ELSE COALESCE(IF(COALESCE(FULL_NAME_KANA, O_PERSON_NAME_KANA, LAST_NAME_KANA || GIVEN_NAME_KANA) IS NULL,
                     NYS_CNV_P_NAME_KANA, NULL), NYS_CNV_O_NAME_KANA, ORG_NAME_KANA)
  END AS company_name,
  COALESCE(FULL_NAME_KANA, O_PERSON_NAME_KANA, LAST_NAME_KANA || GIVEN_NAME_KANA, NYS_CNV_P_NAME_KANA,
           NYS_CNV_O_NAME_KANA, ORG_NAME_KANA) AS any_name,
  COALESCE(STD_ADDRESS, ORIGINAL_ADDRESS) AS address,
  SOURCE_ADDR_CD AS address_code,
  COALESCE(POST_CD, POST_CD_KANA) AS postal_code,
  ADDRESS_ONE AS prefecture,
  ADDR_CD AS town_code,
  ADDRESS_TWO AS city,
  -- the whole number. The last four digits stand in only for a record without one, as many customers share them.
  COALESCE(PHONE_NUM, IF(holds_number, NULL, PHONE_NUM_4)) AS phone,
  CIF_ID AS customer_id,
  COALESCE(BIRTH_DT, BIRTH_DATE) AS birth_date
FROM source;
