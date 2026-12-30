-- Stage 1, records: read a batch of input records, and add them to the run's records.
--
-- A record is a set of facts: a name, a phone, an address and so on. This file sets aside the rows that it can't tell
-- apart, writes each fact in one form, reads dummy values as missing, and gathers each record's facts into one row.
-- A build is a run's first batch. O(Δ·L) for a batch of Δ records whose values are L long, plus O(N) to count dummy
-- values over all N records of the run.
--
-- A statement under a `-- when: <condition>` line runs only if the condition holds.
--
-- Reads: mapped (mapping.sql), input (only if a row is set aside), and the run's records and dummy_values. Values:
-- config.toml's [records], the regexes that method.py builds from its lists, and @nulls. With @lookup, the batch
--   is the record asked about (lookup.py), and none of its values becomes a dummy value.
-- Writes: set_aside, dummy_values and records. For the job's later stages, this_batch (the batch's number) and
--   batch_records (the records this job writes, with their batch).


CREATE TABLE IF NOT EXISTS records (
  id STRING, person_name STRING, given_name STRING, company_name STRING, birth_date STRING,
  addresses ARRAY<STRING>, address_codes ARRAY<STRING>, postal_codes ARRAY<STRING>, phones ARRAY<STRING>,
  customer_numbers ARRAY<STRING>, streets ARRAY<STRING>, address_starts ARRAY<STRING>,
  name_folded STRING, name_reading STRING, name_one_byte STRING, name_letters_lo INT64, name_letters_hi INT64,
  given_name_folded STRING, company_folded STRING, customer STRING, batch INT64
) CLUSTER BY id;  -- On BigQuery, a lookup by ID then reads only the blocks that hold those IDs.

CREATE TABLE IF NOT EXISTS dummy_values (field STRING, value STRING, n INT64, batch INT64);

CREATE OR REPLACE TEMP TABLE this_batch AS SELECT COALESCE(MAX(batch) + 1, 0) AS batch FROM records;


-- ==================== 1. The rows set aside ====================
-- A row is set aside if it has no ID, if its ID is in the run already, or if another row gives its ID with other
-- values: the run can't tell which row is right. So a batch given twice adds nothing the second time. flagged holds
-- each such ID with the reason. A missing ID is CHR(31) there, which no value holds (read_value).
CREATE OR REPLACE TEMP TABLE flagged AS
WITH mapped_once AS (SELECT DISTINCT * FROM mapped),
twice AS (SELECT id FROM mapped_once WHERE id IS NOT NULL GROUP BY id, item HAVING COUNT(*) > 1)
SELECT DISTINCT COALESCE(id, CHR(31)) AS id,
  CASE WHEN id IS NULL OR blank(id) THEN 'no ID'
       WHEN id IN (SELECT id FROM records) THEN 'already in the run'
       ELSE 'the same ID with different content' END AS reason
FROM mapped_once
WHERE id IS NULL OR blank(id) OR id IN (SELECT id FROM records) OR id IN (SELECT id FROM twice);

-- set_aside holds those rows as the input gives them. It reads input only if there is one, as BigQuery bills a scan of
-- a table whole.
-- when: EXISTS (SELECT 1 FROM flagged)
CREATE OR REPLACE TABLE set_aside AS
SELECT given_row.*, flagged.reason
FROM input AS given_row JOIN flagged ON COALESCE(read_value(given_row.CONT_ID, TRUE, @nulls), CHR(31)) = flagged.id
WHERE TRUE QUALIFY ROW_NUMBER() OVER (PARTITION BY row_hash(given_row)) = 1;

-- when: NOT EXISTS (SELECT 1 FROM flagged)
CREATE OR REPLACE TABLE set_aside AS
SELECT given_row.*, CAST(NULL AS STRING) AS reason FROM input AS given_row WHERE FALSE;


-- ==================== 2. Each fact in one form ====================
-- The same fact written in two ways must compare equal. So a name loses its spaces, and its hiragana becomes katakana.
-- A number loses what people write between digits: spaces, hyphens, dashes, slashes, dots, brackets and 〒. A birth date
-- loses its time of day, and 1990/1/2 becomes 19900102. nfkc makes full-width and half-width characters equal.
CREATE OR REPLACE TEMP TABLE standardized AS
SELECT
  id, item,
  NULLIF(REGEXP_REPLACE(TRANSLATE(nfkc(person_name), @hiragana, @katakana), r'[\s\x{3000}]+', ''), '') AS person_name,
  NULLIF(REGEXP_REPLACE(TRANSLATE(nfkc(given_name), @hiragana, @katakana), r'[\s\x{3000}]+', ''), '') AS given_name,
  NULLIF(REGEXP_REPLACE(TRANSLATE(nfkc(company_name), @hiragana, @katakana), r'[\s\x{3000}]+', ''), '') AS company_name,
  NULLIF(address, '') AS address, NULLIF(address_code, '') AS address_code,
  NULLIF(digits_of(postal_code), '') AS postal_code, NULLIF(digits_of(phone), '') AS phone,
  NULLIF(digits_of(customer_number), '') AS customer_number,
  NULLIF(digits_of(padded(padded(REGEXP_REPLACE(nfkc(birth_date), r'[ T][0-9]{1,2}:[0-9]{2}.*$', '')))), '')
    AS birth_date
FROM (SELECT DISTINCT * FROM mapped)
WHERE id IS NOT NULL AND NOT blank(id) AND id NOT IN (SELECT id FROM flagged);

-- facts holds each fact of the batch once: a record, a field, a value, and the value's place in the record's list.
-- A name counts once, even if it is in two fields: a person field and the company field hold the same name if one of
-- them begins the other, both folded and without a legal form such as 株式会社. It is the company's if it holds a written
-- legal form there, else the person's, the longer of the two.
CREATE OR REPLACE TEMP TABLE facts AS
WITH folded AS (
  SELECT id, person_name, given_name, company_name, birth_date,
    COALESCE(REGEXP_CONTAINS(company_name, @legal_regex), FALSE) AS written,
    NULLIF(TRANSLATE(REGEXP_REPLACE(person_name, @legal_regex, ''), @kana_fold_from, @kana_fold_to), '') AS p,
    NULLIF(TRANSLATE(REGEXP_REPLACE(company_name, @legal_regex, ''), @kana_fold_from, @kana_fold_to), '') AS c
  FROM standardized WHERE item = 0
),
named AS (SELECT *, COALESCE(STARTS_WITH(p, c) OR STARTS_WITH(c, p), FALSE) AS same FROM folded)
SELECT id, f.field, f.value, 0 AS place
FROM named, UNNEST([
  STRUCT('person_name' AS field,
         IF(same AND written, NULL, IF(same AND LENGTH(c) >= LENGTH(p), company_name, person_name)) AS value),
  STRUCT('given_name', given_name), STRUCT('company_name', IF(same AND NOT written, NULL, company_name)),
  STRUCT('birth_date', birth_date)
]) AS f
WHERE f.value IS NOT NULL
UNION ALL
SELECT id, f.field, f.value, MIN(item)
FROM standardized, UNNEST([
  STRUCT('address' AS field, address AS value), STRUCT('address_code', address_code), STRUCT('postal_code', postal_code),
  STRUCT('phone', phone), STRUCT('customer_number', customer_number)
]) AS f
WHERE f.value IS NOT NULL GROUP BY id, f.field, f.value;

-- batch_records holds each record of the batch. customer says whose it is as far as its own values tell: its first
-- customer number, else the record itself. Dummy values are counted by it.
CREATE OR REPLACE TEMP TABLE batch_records AS
SELECT r.id, COALESCE('c' || n.first_number, 'r' || r.id) AS customer, (SELECT batch FROM this_batch) AS batch
FROM (SELECT DISTINCT id FROM standardized) AS r
LEFT JOIN (SELECT id, MIN_BY(value, place) AS first_number FROM facts WHERE field = 'customer_number' GROUP BY id) AS n
  USING (id);

-- run_facts reads the facts of the run's records from their rows.
CREATE OR REPLACE VIEW run_facts AS
SELECT r.id, f.field, value, place, r.customer
FROM records AS r, UNNEST([
  STRUCT('person_name' AS field, [r.person_name] AS items), STRUCT('given_name', [r.given_name]),
  STRUCT('company_name', [r.company_name]), STRUCT('birth_date', [r.birth_date]), STRUCT('address', r.addresses),
  STRUCT('address_code', r.address_codes), STRUCT('postal_code', r.postal_codes), STRUCT('phone', r.phones),
  STRUCT('customer_number', r.customer_numbers)
]) AS f, UNNEST(f.items) AS value WITH OFFSET AS place
WHERE value IS NOT NULL;


-- ==================== 3. The dummy values ====================
-- A dummy value is held by so many records that it can't be one customer's, so it says nothing. A value is crowded if
-- @dummy_min records hold it, or @spread times the field's records per value if that is more, and at least @crowd
-- customers do. A crowded value is a dummy value if its own pairs outnumber the pairs of all the field's values that
-- aren't crowded. A customer number needs only the first test. With n a value's records, its pairs are n(n − 1)/2.
-- The run's dummy values stay, each with the records that hold it and the batch that brought it. Their records were
-- stored without them, so they count by their n. So an update finds what a build of the same records would.
CREATE OR REPLACE TABLE dummy_values AS
WITH held AS (
  SELECT field, value, customer FROM run_facts WHERE NOT @lookup
  UNION ALL SELECT f.field, f.value, b.customer FROM facts AS f JOIN batch_records AS b USING (id)
),
counted AS (
  SELECT field, value, COUNT(*) AS n, COUNT(DISTINCT customer) AS customers
  FROM held WHERE field NOT IN ('given_name', 'postal_code') GROUP BY field, value
),
valued AS (  -- every value, and every dummy value of the run (known), with its records now
  SELECT COALESCE(c.field, d.field) AS field, COALESCE(c.value, d.value) AS value, c.customers,
         IF(d.field IS NULL, c.n, d.n + IF(@lookup, 0, COALESCE(c.n, 0))) AS n, d.field IS NOT NULL AS known, d.batch
  FROM counted AS c FULL JOIN dummy_values AS d ON d.field = c.field AND d.value = c.value
),
barred AS (  -- each value with its field's bar, and the pairs that all the field's values make
  SELECT *, GREATEST(@dummy_min, CEIL(@spread * SUM(n) OVER (PARTITION BY field)
                                            / COUNT(*) OVER (PARTITION BY field))) AS bar,
         SUM(pairs_of(n)) OVER (PARTITION BY field) AS all_pairs
  FROM valued
),
flagged_values AS (
  SELECT *, n >= bar AND (field = 'customer_number' OR known OR customers >= @crowd) AS crowded FROM barred
),
others AS (
  SELECT *, all_pairs - SUM(IF(crowded, pairs_of(n), 0)) OVER (PARTITION BY field) AS other_pairs FROM flagged_values
)
SELECT field, value, n, IF(known, batch, (SELECT batch FROM this_batch)) AS batch
FROM others
WHERE known OR (NOT @lookup AND crowded AND (field = 'customer_number' OR pairs_of(n) > other_pairs));

-- A record of the run that holds a dummy value found now is made again without it: it joins the batch's records, and
-- its earlier batch tells it from them.
-- when: NOT EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
INSERT INTO batch_records (id, customer, batch)
SELECT id, customer, batch FROM records
WHERE id IN (SELECT f.id FROM run_facts AS f JOIN dummy_values AS d ON d.field = f.field AND d.value = f.value
             WHERE d.batch = (SELECT batch FROM this_batch));

-- when: EXISTS (SELECT 1 FROM batch_records WHERE batch < (SELECT batch FROM this_batch))
INSERT INTO facts (id, field, value, place)
SELECT id, field, value, place FROM run_facts WHERE id IN (SELECT id FROM batch_records);

-- when: EXISTS (SELECT 1 FROM batch_records WHERE batch < (SELECT batch FROM this_batch))
DELETE FROM records WHERE id IN (SELECT id FROM batch_records);


-- ==================== 4. The records ====================
-- Each record's facts, less the dummy values, become one row. It also gets the forms that keys and comparisons read:
--   streets          each address up to the first space after its street number, so without the building and the room,
--                    in one form: 東京都千代田区丸の内1丁目2番3号 ABCビル5F becomes 千代田区丸の内1-2-3
--   address_starts   the first three characters of each street
--   …_folded         voiced kana as unvoiced, small kana as large, and ー as ウ. A company also loses its legal form
--   name_reading     a long vowel written one way, so サトウ, サトオ and サトー read alike
--   name_one_byte    each katakana as a one-byte character of its own, so that DuckDB's own distance, which counts
--                    bytes, compares it. It is NULL unless the name is katakana alone
--   name_letters_…   the katakana that the name holds, as two bit masks (definitions.sql's name_most)
INSERT INTO records
WITH kept AS (
  SELECT f.id, f.field, f.value, f.place
  FROM facts AS f LEFT JOIN dummy_values AS d ON d.field = f.field AND d.value = f.value WHERE d.value IS NULL
),
shortened AS (  -- each address as its street
  SELECT id, place,
    NULLIF(REGEXP_REPLACE(REPLACE(REGEXP_REPLACE(trimmed(
      REGEXP_REPLACE(REGEXP_REPLACE(REGEXP_REPLACE(nfkc(value), r'(\d+)丁目', r'\1-'), r'(\d+)番地?', r'\1-'), r'(\d+)号', r'\1')),
      r'^(.*?[0-9][^ ]*) .*$', r'\1'), ' ', ''), @prefecture_regex, ''), '') AS value
  FROM kept WHERE field = 'address'
),
gathered AS (
  SELECT id, MAX(IF(field = 'person_name', value, NULL)) AS person_name,
    MAX(IF(field = 'given_name', value, NULL)) AS given_name,
    MAX(IF(field = 'company_name', value, NULL)) AS company_name,
    MAX(IF(field = 'birth_date', value, NULL)) AS birth_date,
    ARRAY_AGG(IF(field = 'address', value, NULL) IGNORE NULLS ORDER BY place) AS addresses,
    ARRAY_AGG(IF(field = 'address_code', value, NULL) IGNORE NULLS ORDER BY place) AS address_codes,
    ARRAY_AGG(IF(field = 'postal_code', value, NULL) IGNORE NULLS ORDER BY place) AS postal_codes,
    ARRAY_AGG(IF(field = 'phone', value, NULL) IGNORE NULLS ORDER BY place) AS phones,
    ARRAY_AGG(IF(field = 'customer_number', value, NULL) IGNORE NULLS ORDER BY place) AS customer_numbers,
    ARRAY_AGG(IF(field = 'street', value, NULL) IGNORE NULLS ORDER BY place) AS streets,
    ARRAY_AGG(IF(field = 'address_start', value, NULL) IGNORE NULLS ORDER BY place) AS address_starts
  FROM (
    SELECT id, field, value, place FROM kept
    UNION ALL SELECT id, 'street', value, MIN(place) FROM shortened GROUP BY id, value
    UNION ALL SELECT id, 'address_start', SUBSTR(value, 1, 3), MIN(place) FROM shortened
              GROUP BY id, SUBSTR(value, 1, 3)
  )
  GROUP BY id
),
folded AS (
  SELECT *,
    NULLIF(TRANSLATE(person_name, @kana_fold_from, @kana_fold_to), '') AS name_folded,
    NULLIF(TRANSLATE(given_name, @kana_fold_from, @kana_fold_to), '') AS given_name_folded,
    NULLIF(TRANSLATE(REGEXP_REPLACE(nfkc(company_name), @legal_regex, ''), @kana_fold_from, @kana_fold_to), '')
      AS company_folded
  FROM gathered
),
read AS (
  SELECT *,
    NULLIF(REGEXP_REPLACE(REGEXP_REPLACE(name_folded, r'([オコソトノホモヨロ])[ウオ]', r'\1ウ'),
                          r'([エケセテネヘメレ])[イエ]', r'\1イ'), '') AS name_reading,
    IF(REGEXP_CONTAINS(name_folded, r'^[\x{30a0}-\x{30ff}]+$'), TRANSLATE(name_folded, @katakana_block, @one_byte), NULL)
      AS name_one_byte
  FROM folded
),
lettered AS (
  SELECT *, (SELECT STRUCT(BIT_OR(IF(UNICODE(c) < 64, CAST(1 AS INT64) << (UNICODE(c) - 1), 0)) AS lo,
                           BIT_OR(IF(UNICODE(c) >= 64, CAST(1 AS INT64) << (UNICODE(c) - 64), 0)) AS hi)
             FROM UNNEST(SPLIT(name_one_byte, '')) AS c) AS letters
  FROM read
)
SELECT
  b.id, person_name, given_name, company_name, birth_date,
  COALESCE(addresses, ARRAY<STRING>[]) AS addresses, COALESCE(address_codes, ARRAY<STRING>[]) AS address_codes,
  COALESCE(postal_codes, ARRAY<STRING>[]) AS postal_codes, COALESCE(phones, ARRAY<STRING>[]) AS phones,
  COALESCE(customer_numbers, ARRAY<STRING>[]) AS customer_numbers, COALESCE(streets, ARRAY<STRING>[]) AS streets,
  COALESCE(address_starts, ARRAY<STRING>[]) AS address_starts,
  name_folded, name_reading, name_one_byte, IF(name_one_byte IS NULL, NULL, letters.lo) AS name_letters_lo,
  IF(name_one_byte IS NULL, NULL, letters.hi) AS name_letters_hi, given_name_folded, company_folded, b.customer, b.batch
FROM batch_records AS b LEFT JOIN lettered USING (id);
