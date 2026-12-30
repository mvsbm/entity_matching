-- This file reads the columns of the source as the fields of a record. A deployment may keep its own mapping, in the
-- same form. nayose reads only the columns below, and a column that a file lacks is read as missing (config.toml's
-- [input]).
--
-- Every column is read through read_value (definitions.sql), which reads damaged values and null tokens as missing. Its
-- second argument is TRUE for a column of numbers: 12345.0 is then read as 12345. A column that isn't text is cast
-- first. A list column holds one item for each of the record's rows in the related table, so item n of each address
-- column is one address. An item is taken by SAFE_OFFSET, which counts from 0. A bare list[1] is refused, as BigQuery
-- reads it as the second item.
--
-- mapped has one row for each item of a record's lists: row `item` holds that item of each list, and every other column
-- whole. records.sql gathers a record's rows again.
CREATE OR REPLACE TEMP TABLE mapped AS
WITH measured AS (
  SELECT *,
    GREATEST(1, COALESCE(ARRAY_LENGTH(STD_ADDRESS), 0), COALESCE(ARRAY_LENGTH(ORIGINAL_ADDRESS), 0),
             COALESCE(ARRAY_LENGTH(SOURCE_ADDR_CD), 0), COALESCE(ARRAY_LENGTH(POST_CD), 0),
             COALESCE(ARRAY_LENGTH(POST_CD_KANA), 0), COALESCE(ARRAY_LENGTH(PHONE_NUM), 0),
             COALESCE(ARRAY_LENGTH(PHONE_NUM_4), 0), COALESCE(ARRAY_LENGTH(CIF_ID), 0)) AS items,
    EXISTS (SELECT 1 FROM UNNEST(PHONE_NUM) AS p WHERE read_value(CAST(p AS STRING), TRUE, @nulls) IS NOT NULL)
      AS holds_number
  FROM input
),
source AS (
  SELECT
    read_value(CONT_ID, TRUE, @nulls) AS id, item, items, holds_number,
    TRIM(nfkc(read_value(PERSON_ORG_CODE, TRUE, @nulls))) AS code,  -- ２ and 2 alike
    read_value(FULL_NAME_KANA, FALSE, @nulls) AS full_name,
    read_value(O_PERSON_NAME_KANA, FALSE, @nulls) AS o_person_name,
    read_value(LAST_NAME_KANA, FALSE, @nulls) || read_value(GIVEN_NAME_KANA, FALSE, @nulls) AS joined_name,
    read_value(GIVEN_NAME_KANA, FALSE, @nulls) AS given_name,
    read_value(NYS_CNV_P_NAME_KANA, FALSE, @nulls) AS converted_person,
    read_value(NYS_CNV_O_NAME_KANA, FALSE, @nulls) AS converted_organization,
    read_value(ORG_NAME_KANA, FALSE, @nulls) AS organization,
    read_value(CAST(STD_ADDRESS[SAFE_OFFSET(item)] AS STRING), FALSE, @nulls) AS standard_address,
    read_value(CAST(ORIGINAL_ADDRESS[SAFE_OFFSET(item)] AS STRING), FALSE, @nulls) AS original_address,
    read_value(CAST(SOURCE_ADDR_CD[SAFE_OFFSET(item)] AS STRING), TRUE, @nulls) AS address_code,
    read_value(CAST(POST_CD[SAFE_OFFSET(item)] AS STRING), TRUE, @nulls) AS postal_code,
    read_value(CAST(POST_CD_KANA[SAFE_OFFSET(item)] AS STRING), TRUE, @nulls) AS postal_code_kana,
    read_value(CAST(PHONE_NUM[SAFE_OFFSET(item)] AS STRING), TRUE, @nulls) AS phone,
    read_value(CAST(PHONE_NUM_4[SAFE_OFFSET(item)] AS STRING), TRUE, @nulls) AS last_four_digits,
    read_value(CAST(CIF_ID[SAFE_OFFSET(item)] AS STRING), TRUE, @nulls) AS customer_number,
    read_value(BIRTH_DT, TRUE, @nulls) AS birth_date
  FROM measured, UNNEST(GENERATE_ARRAY(0, items - 1)) AS item
)
-- The code says whose record it is: 1 a person's, 2 an organization's.
-- - A person's record holds no company name. A name in its organization columns is the person's own, or someone else's,
--   as an employer's: it is read only where no person column holds one.
-- - An organization's record holds no person name. Its name, whichever column holds it, is the company's.
-- - A record without a code is read by its columns. The converted person's name is a company's only where no other
--   person column is filled, and records.sql then keeps it once.
SELECT
  id, item, items,
  CASE code
    WHEN '2' THEN NULL
    WHEN '1' THEN COALESCE(full_name, o_person_name, joined_name, converted_person, converted_organization,
                           organization)
    ELSE COALESCE(full_name, o_person_name, joined_name, converted_person)
  END AS person_name,
  IF(code = '2', NULL, given_name) AS given_name,
  CASE code
    WHEN '1' THEN NULL
    WHEN '2' THEN COALESCE(converted_organization, organization, full_name, converted_person, o_person_name)
    ELSE COALESCE(IF(COALESCE(full_name, o_person_name, joined_name) IS NULL, converted_person, NULL),
                  converted_organization, organization)
  END AS company_name,
  COALESCE(standard_address, original_address) AS address, address_code,
  COALESCE(postal_code, postal_code_kana) AS postal_code,
  -- the last four digits stand in only for a record without a whole number, as many customers share them
  COALESCE(phone, IF(holds_number, NULL, last_four_digits)) AS phone, customer_number, birth_date
FROM source;
