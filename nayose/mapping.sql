-- This file maps the input's columns to the fields that records.sql reads. It reads two inputs, each column a file
-- lacks read as missing:
-- - the real file: a wide table whose related tables' columns are lists (STD_ADDRESS_ADDRESS, PHONE_NUM_PHONE,
--   CIF_ID_IDENTIFIER, …), whose name columns hold a person's name or an organization's alike (NYS_CNV_P_NAME_KANA
--   among them), with an organization's also in NYS_CNV_O_NAME_KANA or ORG_NAME_KANA, its phones whole numbers and
--   its birth date BIRTH_DT;
-- - the generated data, whose plain columns scripts/generate.py writes (STD_ADDRESS, PHONE_NUM_4, CIF_ID, …).
-- A field takes the real file's columns first. A deployment may keep its own mapping, in the same form, in Secret
-- Manager.
--
-- Every column is read through read_value (functions.sql). It reads damaged values and null tokens (@nulls, from
-- config.toml's [input] nulls) as missing, takes the first filled item of a list written as text, and removes control
-- characters. If its second argument is TRUE, for a column of numbers, it also reads 12345.0 as 12345 and a number cut
-- short in E notation as missing.
-- A column that isn't text is cast to text first. A float column of codes, for example, is cast as
-- CAST(CAST(x AS INT64) AS STRING). A list column (config.toml's [input] lists: an array) gives its first item that
-- isn't NULL, as text, through first_item: each engine's own (on DuckDB vectorized, where a subquery a row would hold
-- every row's columns once for each list). A bare list[1] is refused, as BigQuery reads it as OFFSET(1), the second
-- item.
-- Each field takes the first of its sources, in order, whose columns are all filled. A source of two columns joins
-- them, as LAST_NAME_KANA || GIVEN_NAME_KANA does.
-- config.toml's [input] columns lists every column read here, and its id the column a record's ID is read from, as
-- read_value(<id>, TRUE, @nulls): records.sql reads it so to find the rows it sets aside.

-- firsts takes each list's first item, in a step of its own: read_value reads its argument in several places. It
-- also takes PHONE_NUM_PHONE's last (other_phone), as a phone list often holds two numbers.
-- shortcut: a list's middle numbers are not read; take them as well if lists of three numbers are common.
CREATE OR REPLACE TEMP TABLE mapped AS
WITH firsts AS (
  SELECT * REPLACE (
    first_item(STD_ADDRESS_ADDRESS) AS STD_ADDRESS_ADDRESS,
    first_item(ORIGINAL_ADDRESS_ADDRESS) AS ORIGINAL_ADDRESS_ADDRESS,
    first_item(SOURCE_ADDR_CD_ADDRESS) AS SOURCE_ADDR_CD_ADDRESS,
    first_item(POST_CD_ADDRESS) AS POST_CD_ADDRESS,
    first_item(POST_CD_KANA_ADDRESS) AS POST_CD_KANA_ADDRESS,
    first_item(ADDRESS_ONE_ADDRESS) AS ADDRESS_ONE_ADDRESS,
    first_item(ADDR_CD_ADDRESS) AS ADDR_CD_ADDRESS,
    first_item(ADDRESS_TWO_ADDRESS) AS ADDRESS_TWO_ADDRESS,
    first_item(PHONE_NUM_PHONE) AS PHONE_NUM_PHONE,
    first_item(CIF_ID_IDENTIFIER) AS CIF_ID_IDENTIFIER
  ),
  first_item(ARRAY_REVERSE(PHONE_NUM_PHONE)) AS PHONE_NUM_PHONE_LAST
  FROM input
),
source AS (
  SELECT
    read_value(CONT_ID, TRUE, @nulls)              AS id,
    read_value(FULL_NAME_KANA, FALSE, @nulls)      AS FULL_NAME_KANA,
    read_value(O_PERSON_NAME_KANA, FALSE, @nulls)  AS O_PERSON_NAME_KANA,
    read_value(LAST_NAME_KANA, FALSE, @nulls)      AS LAST_NAME_KANA,
    read_value(GIVEN_NAME_KANA, FALSE, @nulls)     AS GIVEN_NAME_KANA,
    read_value(NYS_CNV_P_NAME_KANA, FALSE, @nulls) AS NYS_CNV_P_NAME_KANA,  -- a person's (P)
    read_value(NYS_CNV_O_NAME_KANA, FALSE, @nulls) AS NYS_CNV_O_NAME_KANA,  -- an organization's (O)
    read_value(ORG_NAME_KANA, FALSE, @nulls)       AS ORG_NAME_KANA,
    -- the real file's lists, each its first item (firsts)
    read_value(STD_ADDRESS_ADDRESS, FALSE, @nulls)        AS STD_ADDRESS_ADDRESS,
    read_value(ORIGINAL_ADDRESS_ADDRESS, FALSE, @nulls)   AS ORIGINAL_ADDRESS_ADDRESS,
    read_value(SOURCE_ADDR_CD_ADDRESS, TRUE, @nulls)     AS SOURCE_ADDR_CD_ADDRESS,
    read_value(POST_CD_ADDRESS, TRUE, @nulls)            AS POST_CD_ADDRESS,
    read_value(POST_CD_KANA_ADDRESS, TRUE, @nulls)       AS POST_CD_KANA_ADDRESS,
    read_value(ADDRESS_ONE_ADDRESS, FALSE, @nulls)        AS ADDRESS_ONE_ADDRESS,
    read_value(ADDR_CD_ADDRESS, TRUE, @nulls)            AS ADDR_CD_ADDRESS,
    read_value(ADDRESS_TWO_ADDRESS, FALSE, @nulls)        AS ADDRESS_TWO_ADDRESS,
    read_value(PHONE_NUM_PHONE, TRUE, @nulls)            AS PHONE_NUM_PHONE,
    read_value(PHONE_NUM_PHONE_LAST, TRUE, @nulls)       AS PHONE_NUM_PHONE_LAST,
    read_value(CIF_ID_IDENTIFIER, TRUE, @nulls)          AS CIF_ID_IDENTIFIER,
    read_value(BIRTH_DT, TRUE, @nulls)             AS BIRTH_DT,
    -- the generated data's
    read_value(STD_ADDRESS, FALSE, @nulls)         AS STD_ADDRESS,
    read_value(ORIGINAL_ADDRESS, FALSE, @nulls)    AS ORIGINAL_ADDRESS,
    read_value(SOURCE_ADDR_CD, TRUE, @nulls)       AS SOURCE_ADDR_CD,
    read_value(POST_CD, TRUE, @nulls)              AS POST_CD,
    read_value(POST_CD_KANA, TRUE, @nulls)         AS POST_CD_KANA,
    read_value(ADDRESS_ONE, FALSE, @nulls)         AS ADDRESS_ONE,
    read_value(ADDR_CD, TRUE, @nulls)              AS ADDR_CD,
    read_value(ADDRESS_TWO, FALSE, @nulls)         AS ADDRESS_TWO,
    read_value(PHONE_NUM_4, TRUE, @nulls)          AS PHONE_NUM_4,
    read_value(CIF_ID, TRUE, @nulls)               AS CIF_ID,
    read_value(BIRTH_DATE, TRUE, @nulls)           AS BIRTH_DATE,
    TRIM(nfkc(read_value(PERSON_ORG_CODE, TRUE, @nulls))) AS PERSON_ORG_CODE  -- ２ and 2 alike
  FROM firsts
)
-- PERSON_ORG_CODE says whose record it is (the user, 2026-12-10): 1 a person's, 2 an organization's.
-- - A person's record holds no company name. A name in its organization columns (NYS_CNV_O_NAME_KANA, ORG_NAME_KANA)
--   is the person's own, written another way, or someone else's, as a policyholder's or an employer's: it is read as
--   the person's name only where no person column holds one.
-- - An organization's record holds no person name: its name, whichever column holds it, is the company's.
-- - A record with neither code is read by its columns alone: a name only NYS_CNV_P_NAME_KANA holds is the person's or
--   the company's, and records.sql keeps it in the company field if it holds a written legal form. Where a person's
--   columns are filled, it is their name again, written its own way, and is not read as a company's.
SELECT
  id,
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
  COALESCE(STD_ADDRESS_ADDRESS, ORIGINAL_ADDRESS_ADDRESS, STD_ADDRESS, ORIGINAL_ADDRESS) AS address,
  COALESCE(SOURCE_ADDR_CD_ADDRESS, SOURCE_ADDR_CD) AS address_code,
  COALESCE(POST_CD_ADDRESS, POST_CD_KANA_ADDRESS, POST_CD, POST_CD_KANA) AS postal_code,
  COALESCE(ADDRESS_ONE_ADDRESS, ADDRESS_ONE) AS prefecture,
  COALESCE(ADDR_CD_ADDRESS, ADDR_CD) AS town_code,
  COALESCE(ADDRESS_TWO_ADDRESS, ADDRESS_TWO) AS city,
  COALESCE(PHONE_NUM_PHONE, PHONE_NUM_4) AS phone,  -- the whole number (the real file), else its last four digits
  PHONE_NUM_PHONE_LAST AS other_phone,  -- records.sql keeps it if it isn't phone
  COALESCE(CIF_ID_IDENTIFIER, CIF_ID) AS customer_id,
  COALESCE(BIRTH_DT, BIRTH_DATE) AS birth_date
FROM source;
