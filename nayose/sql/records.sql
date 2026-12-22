-- This is stage 1, records. It adds a batch of input records to the run's records. It sets aside the rows it can't
-- resolve, standardizes each field, keeps each name in one field and reads placeholders as missing. Then it writes
-- each record with the copies of its fields that the keys and comparisons read. A build is a run's first batch.
-- It costs O(Δ·L) for a batch of Δ records whose values are L characters long, plus O(N) to count placeholders over
-- all N of the run's records.
--
-- A statement that follows a `-- when: <condition>` line runs only if the condition holds: a local run checks it,
-- and the deployed procedure wraps the statement in IF … END IF.
--
-- Reads:
--   mapped, the batch as mapping.sql maps it, and input, the batch as given, only if a row is set aside;
--   the run's records and placeholders, which are empty before the run's first batch.
-- Values: config.toml's [records], and the regexes that method.py builds from its lists (legal_regex,
--   prefecture_regex); @nulls, as mapping.sql reads it. In set_aside, given_row's column stands for config.toml's
--   [input] id, which method.py writes in its place. With @lookup, the batch holds the records asked about
--   (lookup.py). They are prepared as the run's own records are, but none of their values becomes a placeholder,
--   and every table is written as a temporary table.
-- Writes:
--   set_aside, the batch's rows that are set aside, each with its reason;
--   placeholders, the run's placeholders and the new ones this batch brings;
--   records, one row per record with its fields, its copies, its customer and its batch;
--   for the job's later stages, this_batch (this batch's number) and batch_records (the records this job writes).


-- 0. The run's records and placeholders start empty. This batch's number is one more than the last batch's, or 0 for
--    the run's first.
CREATE TABLE IF NOT EXISTS records (
  id STRING, given_name STRING, any_name STRING, address STRING, address_code STRING, postal_code STRING,
  prefecture STRING, town_code STRING, city STRING, phone STRING, customer_id STRING, birth_date STRING,
  full_name STRING, person_name STRING, company_name STRING,
  phones ARRAY<STRING>, customer_ids ARRAY<STRING>, address_codes ARRAY<STRING>, addresses ARRAY<STRING>,
  postal_codes ARRAY<STRING>, prefectures ARRAY<STRING>, addresses__address ARRAY<STRING>,
  addresses__address_first3 ARRAY<STRING>, postal_codes__first3 ARRAY<STRING>,
  person_name__kana_fold STRING, company_name__nfkc_strip_legal_form_kana_fold STRING,
  any_name__initial STRING, given_name__kana_fold STRING,
  person_name__kana_fold_long_vowel STRING, person_name__kana_fold_one_byte STRING,
  person_name__kana_fold_long_vowel_last3 STRING, person_name__kana_fold_letters_lo INT64,
  person_name__kana_fold_letters_hi INT64, customer STRING, batch INT64
) CLUSTER BY id;  -- On BigQuery, a lookup by ID then reads only the blocks that hold those IDs.

CREATE TABLE IF NOT EXISTS placeholders (field STRING, value STRING, n INT64, batch INT64);

CREATE OR REPLACE TEMP TABLE this_batch AS SELECT COALESCE(MAX(batch) + 1, 0) AS batch FROM records;


-- 1. This section sets aside the rows that can't be resolved. A row is set aside if it has no ID, if its ID is already
--    in the run, or if another row gives its ID with different fields. An ID that is empty or whitespace alone, as
--    Python counts whitespace, is no ID. Rows are compared as mapped: two rows of an ID that differ only in columns
--    the mapping doesn't read are one record. A record has a row for each item of its lists (mapping.sql), so two of
--    an ID's rows differ if they give one item differently, or a different number of items. Since an ID already in
--    the run is set aside, a batch given twice adds no record the second time. Every row of an ID with different
--    fields is set aside, because the run can't tell which row is right.
--    flagged holds each ID set aside, with its reason. A missing ID is CHR(31), which read_value removes from a value.
CREATE OR REPLACE TEMP TABLE flagged AS
WITH mapped_once AS (SELECT DISTINCT * FROM mapped),  -- each record once
twice AS (SELECT id FROM mapped_once WHERE id IS NOT NULL GROUP BY id, item HAVING COUNT(*) > 1)
SELECT DISTINCT COALESCE(id, CHR(31)) AS id,
  CASE WHEN id IS NULL OR blank(id) THEN 'no ID'
       WHEN id IN (SELECT id FROM records) THEN 'already in the run'
       ELSE 'the same ID with different content' END AS reason
FROM mapped_once
WHERE id IS NULL OR blank(id) OR id IN (SELECT id FROM records) OR id IN (SELECT id FROM twice);

-- set_aside holds the rows set aside as the input gives them, rows identical in every column once. It reads input
-- whole, so it reads it only if a row is set aside: BigQuery bills a scan of a table whole whatever a join keeps,
-- and nothing for a table made WHERE FALSE.
-- when: EXISTS (SELECT 1 FROM flagged)
CREATE OR REPLACE TABLE set_aside AS
SELECT given_row.*, flagged.reason
FROM input AS given_row JOIN flagged ON COALESCE(read_value(given_row.CONT_ID, TRUE, @nulls), CHR(31)) = flagged.id
WHERE TRUE QUALIFY ROW_NUMBER() OVER (PARTITION BY row_hash(given_row)) = 1;

-- when: NOT EXISTS (SELECT 1 FROM flagged)
CREATE OR REPLACE TABLE set_aside AS
SELECT given_row.*, CAST(NULL AS STRING) AS reason FROM input AS given_row WHERE FALSE;


-- 2. Each field is standardized by its chain of steps, in order. A value that its chain leaves empty is missing.
--    nfkc applies Unicode NFKC normalization.
--    katakana writes hiragana as katakana (@hiragana to @katakana).
--    strip_spaces removes every space, of any width.
--    strip_separators removes what people write between digits, as in 03-1234-5678 or (03) 1234-5678. These are
--    spaces, hyphens, dashes, minus signs, the long-vowel mark ー, slashes, dots, parentheses and 〒.
--    dated removes a time of day after a date, so 1990-01-02 00:00:00 reads as 1990-01-02 (birth_date).
--    padded writes a one-digit part between separators with a leading zero, so 1990/1/2 reads as 1990/01/02, and
--    1990/1/12 and 1990/11/2 stay apart once the separators go (birth_date).
--    strip_legal_form removes a legal form (@legal_regex).
--    kana_fold writes voiced kana as unvoiced, small kana as large, and ー as ウ (@kana_fold_from to @kana_fold_to).

CREATE OR REPLACE TEMP TABLE standardized AS
WITH admitted AS (  -- Each item of a record that isn't set aside is admitted once.
  SELECT DISTINCT m.*
  FROM mapped AS m
  WHERE m.id IS NOT NULL
    AND NOT blank(m.id)
    AND m.id NOT IN (SELECT id FROM flagged)
)
SELECT
  id, item,
  NULLIF(REGEXP_REPLACE(TRANSLATE(nfkc(full_name), @hiragana, @katakana), r'[\s\x{3000}]+', ''), '') AS full_name,
  NULLIF(REGEXP_REPLACE(TRANSLATE(nfkc(person_name), @hiragana, @katakana), r'[\s\x{3000}]+', ''), '') AS person_name,
  NULLIF(REGEXP_REPLACE(TRANSLATE(nfkc(given_name), @hiragana, @katakana), r'[\s\x{3000}]+', ''), '') AS given_name,
  NULLIF(REGEXP_REPLACE(TRANSLATE(nfkc(company_name), @hiragana, @katakana), r'[\s\x{3000}]+', ''), '') AS company_name,
  NULLIF(TRANSLATE(REGEXP_REPLACE(TRANSLATE(REGEXP_REPLACE(nfkc(any_name), r'[\s\x{3000}]+', ''), @hiragana, @katakana),
                                  @legal_regex, ''), @kana_fold_from, @kana_fold_to), '') AS any_name,
  NULLIF(address, '') AS address,
  NULLIF(address_code, '') AS address_code,
  NULLIF(REGEXP_REPLACE(nfkc(postal_code), r'[\s\x{3000}\-\x{2010}-\x{2015}\x{2212}\x{30fc}/.()〒]', ''), '') AS postal_code,
  NULLIF(prefecture, '') AS prefecture,
  NULLIF(town_code, '') AS town_code,
  NULLIF(city, '') AS city,
  NULLIF(REGEXP_REPLACE(nfkc(phone), r'[\s\x{3000}\-\x{2010}-\x{2015}\x{2212}\x{30fc}/.()〒]', ''), '') AS phone,
  NULLIF(REGEXP_REPLACE(nfkc(customer_id), r'[\s\x{3000}\-\x{2010}-\x{2015}\x{2212}\x{30fc}/.()〒]', ''), '') AS customer_id,
  -- dated, then padded: twice, as one pass leaves a part whose separator before it the last match took
  NULLIF(REGEXP_REPLACE(REGEXP_REPLACE(REGEXP_REPLACE(REGEXP_REPLACE(nfkc(birth_date), r'[ T][0-9]{1,2}:[0-9]{2}.*$', ''),
                                                      r'([^0-9])([0-9])([^0-9]|$)', r'\10\2\3'),
                                       r'([^0-9])([0-9])([^0-9]|$)', r'\10\2\3'),
                        r'[\s\x{3000}\-\x{2010}-\x{2015}\x{2212}\x{30fc}/.()〒]', ''), '') AS birth_date
FROM admitted;


-- record_values holds each value of the fields that a record can hold several of, once per record, however many of its
-- items give it. place is its first item, and tells the order of a record's values.
CREATE OR REPLACE TEMP TABLE record_values AS
SELECT id, f.field, f.value, MIN(item) AS place
FROM standardized, UNNEST([
  STRUCT('phone' AS field, phone AS value), STRUCT('customer_id', customer_id), STRUCT('address_code', address_code),
  STRUCT('address', address), STRUCT('postal_code', postal_code), STRUCT('prefecture', prefecture)
]) AS f
WHERE f.value IS NOT NULL
GROUP BY id, f.field, f.value;


-- 3. A name counts once, even if it is in two fields. If a person field and the company field hold the same name
--    as the company comparison reads it, without a legal form (@legal_regex) once kana_fold is applied, or one of the
--    two begins the other (a column cut short), the name is one piece of evidence. So it is when one column is mapped
--    to both, or when an organization's record holds its name in the person columns with its legal form and in
--    its own column without. It is kept in the company field if that holds a written legal form, and in the
--    person fields otherwise, there the longer of the two (the company's if neither is), where person_name weighs it
--    by how many records hold it. batch_records holds each record of the batch once, from its first item, with each
--    name in its one field, its customer (its first customer ID, or its own ID if it has none) and its batch.
CREATE OR REPLACE TEMP TABLE batch_records AS
WITH read_as AS (
  SELECT *,
    NULLIF(TRANSLATE(REGEXP_REPLACE(full_name, @legal_regex, ''), @kana_fold_from, @kana_fold_to), '') AS f,
    NULLIF(TRANSLATE(REGEXP_REPLACE(person_name, @legal_regex, ''), @kana_fold_from, @kana_fold_to), '') AS p,
    NULLIF(TRANSLATE(REGEXP_REPLACE(company_name, @legal_regex, ''), @kana_fold_from, @kana_fold_to), '') AS c
  FROM standardized WHERE item = 0
),
same AS (
  SELECT *,
    COALESCE(REGEXP_CONTAINS(company_name, @legal_regex), FALSE) AS written,
    COALESCE(STARTS_WITH(f, c) OR STARTS_WITH(c, f), FALSE) AS same_full,
    COALESCE(STARTS_WITH(p, c) OR STARTS_WITH(c, p), FALSE) AS same_person
  FROM read_as
)
SELECT
  id, given_name, any_name, town_code, city, birth_date,
  IF(same_full AND written, NULL, full_name) AS full_name,
  IF(same_person AND written, NULL, IF(same_person AND LENGTH(c) >= LENGTH(p), company_name, person_name))
    AS person_name,
  IF((same_full OR same_person) AND NOT written, NULL, company_name) AS company_name,
  COALESCE('c' || first_customer_id, 'r' || id) AS customer, (SELECT batch FROM this_batch) AS batch
FROM same LEFT JOIN (SELECT id, MIN_BY(value, place) AS first_customer_id FROM record_values
                     WHERE field = 'customer_id' GROUP BY id) USING (id);


-- 4. A placeholder is a value held by so many records that it can't be one entity's, so it is no evidence. Every
--    placeholder is read as missing.
--    For person_name, company_name, address_code, address, phone and birth_date, a value is crowded if it reaches
--    the field's bar and at least @crowd customers hold it. The bar is @placeholder_min records, or @spread times the
--    field's records per value if that is more. A crowded value is a placeholder if its own pairs outnumber the pairs
--    that all the field's uncrowded values make together. With n a value's records, C(n, 2) = n(n − 1)/2 its pairs,
--    and records / values the field's filled records over its distinct values:
--      placeholder ⇔ n ≥ max(@placeholder_min, ⌈@spread · records / values⌉) ∧ customers ≥ @crowd
--                    ∧ C(n, 2) > Σ C(m, 2) over the field's uncrowded values, m each one's records
--    A customer ID is a placeholder if it reaches its field's bar, n ≥ max(…) alone. Its customers and pairs aren't
--    tested.
--    Blanking one field's placeholder changes no other field's record counts. A person_name placeholder also blanks
--    full_name, given_name and any_name, but those fields aren't counted. A record's customer is its customer ID as
--    read, or its own ID if it has none, and records keeps it (customer), so a customer ID blanked later counts as it
--    did. Every field's placeholders are then found at once, and section 5 blanks them as it writes the records.
--    The run's placeholders stay, and each keeps the batch that brought it and n, the records that hold it, this
--    batch's added. An update counts as a
--    build of the same records would: the run's records are stored with its placeholders blanked, so each run
--    placeholder counts by its n, in its field's records per value and pairs, and as crowded if it reaches the bar.
--    (Its customers only grow, so it holds as many as it did when found.) So a batch given twice changes nothing.
--    A run placeholder stays one even where a build of the run's records would no longer find it. With @lookup, no
--    placeholder is found and no count changes.
--    A record counts once for each different value it holds of a field, so a dummy phone counts wherever a list holds
--    it.
CREATE OR REPLACE TABLE placeholders AS
-- counted holds each value of the run's records and the batch's, with its record's customer ('c' and 'r' keep a
-- customer ID and a record ID apart). The run's records were written with the run's placeholders already blanked; the
-- batch's are as read. Each step below names the one before it once or twice, as BigQuery computes a WITH again where
-- it is named.
WITH counted AS (
  SELECT f.field, f.value, customer
  FROM (SELECT person_name, company_name, birth_date, customer FROM records WHERE NOT @lookup
        UNION ALL SELECT person_name, company_name, birth_date, customer FROM batch_records),
    UNNEST([STRUCT('person_name' AS field, person_name AS value), STRUCT('company_name', company_name),
            STRUCT('birth_date', birth_date)]) AS f
  UNION ALL
  SELECT f.field, value, customer
  FROM records,
    UNNEST([STRUCT('phone' AS field, phones AS items), STRUCT('customer_id', customer_ids),
            STRUCT('address_code', address_codes), STRUCT('address', addresses)]) AS f, UNNEST(f.items) AS value
  WHERE NOT @lookup
  UNION ALL
  SELECT v.field, v.value, batch_records.customer FROM record_values AS v JOIN batch_records USING (id)
  WHERE v.field IN ('phone', 'customer_id', 'address_code', 'address')
),
value_counts AS (  -- Each field's values, with their records (n) and customers.
  SELECT field, value, COUNT(*) AS n, COUNT(DISTINCT customer) AS customers
  FROM counted WHERE value IS NOT NULL GROUP BY field, value
),
-- valued holds every value and every run placeholder (held), n its records now: a run placeholder's before this
-- batch, and the batch's.
valued AS (
  SELECT COALESCE(v.field, k.field) AS field, COALESCE(v.value, k.value) AS value,
         IF(k.field IS NULL, v.n, k.n + IF(@lookup, 0, COALESCE(v.n, 0))) AS n, v.customers,
         k.field IS NOT NULL AS held, k.batch
  FROM value_counts AS v FULL JOIN placeholders AS k ON k.field = v.field AND k.value = v.value
),
-- Each field gets its bar (at_least), from its records per value, and the number of pairs that all its values make
-- together (all_pairs). A value held by n records makes n(n-1)/2 pairs.
field_bars AS (
  SELECT field, GREATEST(@placeholder_min, CAST(CEIL(@spread * SUM(n) / GREATEST(COUNT(*), 1)) AS INT64)) AS at_least,
         SUM(pairs_of(n)) AS all_pairs
  FROM valued GROUP BY field
),
-- A value is crowded if it reaches the bar and enough customers hold it; a customer ID, or a run placeholder, needs
-- only the bar.
flagged AS (
  SELECT v.field, v.value, v.n, v.held, v.batch, b.all_pairs,
         v.n >= b.at_least AND (v.field = 'customer_id' OR v.held OR v.customers >= @crowd) AS crowded
  FROM valued AS v JOIN field_bars AS b USING (field)
),
crowded_pairs AS (SELECT field, SUM(pairs_of(n)) AS pairs FROM flagged WHERE crowded GROUP BY field)
-- Every run placeholder stays. A crowded value is a new placeholder if its own pairs outnumber those of all the
-- field's values that aren't crowded.
SELECT f.field, f.value, f.n, IF(f.held, f.batch, (SELECT batch FROM this_batch)) AS batch
FROM flagged AS f LEFT JOIN crowded_pairs AS p USING (field)
WHERE f.held
   OR (NOT @lookup AND f.crowded AND (f.field = 'customer_id' OR pairs_of(f.n) > f.all_pairs - p.pairs));

-- 5. The records are written with the copies of their fields that the keys and comparisons read. Each copy is a chain
--    of steps from a field, and is named field__steps, as person_name__kana_fold is. The batch's records are
--    written, and so is every run's record that holds a placeholder this batch found. That record is made again with
--    the placeholder read as missing, and so are its copies. It joins the batch's in batch_records and record_values,
--    where its own batch, an earlier one, tells it from them. A run's first batch finds no record to make again.
--    These are the steps section 2 doesn't list:
--    address applies NFKC, writes 丁目, 番 or 番地 after a number as a dash, and drops 号 after a number. It then
--    keeps the address up to the first space after the street number, which drops the building and room. Last, it
--    removes every space and cuts the address's own prefecture off its start. So 東京都千代田区丸の内1丁目2番3号
--    ABCビル5F becomes 千代田区丸の内1-2-3.
--    first3 and last3 keep a value's first or last three characters, and initial keeps its first character.
--    long_vowel writes a long vowel one way, so サトウ, サトオ and サトー read alike (kana_fold has made ー into ウ).

-- when: NOT EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
INSERT INTO batch_records (id, given_name, any_name, town_code, city, birth_date, full_name, person_name, company_name,
                           customer, batch)
WITH found AS (SELECT field, value FROM placeholders WHERE batch = (SELECT batch FROM this_batch))
SELECT id, given_name, any_name, town_code, city, birth_date, full_name, person_name, company_name, customer, batch
FROM records
WHERE person_name IN (SELECT value FROM found WHERE field = 'person_name')
   OR company_name IN (SELECT value FROM found WHERE field = 'company_name')
   OR birth_date IN (SELECT value FROM found WHERE field = 'birth_date')
   OR id IN (
     SELECT v.id
     FROM (SELECT id, f.field, value
           FROM records,
             UNNEST([STRUCT('phone' AS field, phones AS items), STRUCT('customer_id', customer_ids),
                     STRUCT('address_code', address_codes), STRUCT('address', addresses)]) AS f,
             UNNEST(f.items) AS value) AS v
     JOIN found ON found.field = v.field AND found.value = v.value
   );

-- when: EXISTS (SELECT 1 FROM batch_records WHERE batch < (SELECT batch FROM this_batch))
INSERT INTO record_values (id, field, value, place)
SELECT id, f.field, value, place
FROM records,
  UNNEST([STRUCT('phone' AS field, phones AS items), STRUCT('customer_id', customer_ids),
          STRUCT('address_code', address_codes), STRUCT('address', addresses),
          STRUCT('postal_code', postal_codes), STRUCT('prefecture', prefectures)]) AS f,
  UNNEST(f.items) AS value WITH OFFSET AS place
WHERE id IN (SELECT id FROM batch_records);

-- The records made again leave the table here, and the INSERT below writes them anew.
-- when: EXISTS (SELECT 1 FROM batch_records WHERE batch < (SELECT batch FROM this_batch))
DELETE FROM records WHERE id IN (SELECT id FROM batch_records);

INSERT INTO records
-- kept_values holds each record's values, less every placeholder. lists gathers them again, each field's as one list in
-- its order. It adds the copies of an address and the first three characters that the keys read, each once per record.
WITH kept_values AS (
  SELECT v.id, v.field, v.value, v.place
  FROM record_values AS v LEFT JOIN placeholders AS p ON p.field = v.field AND p.value = v.value
  WHERE p.value IS NULL
),
address_copies AS (
  SELECT id, place,
    NULLIF(REGEXP_REPLACE(REPLACE(REGEXP_REPLACE(trimmed(
      REGEXP_REPLACE(REGEXP_REPLACE(REGEXP_REPLACE(nfkc(value), r'(\d+)丁目', r'\1-'), r'(\d+)番地?', r'\1-'), r'(\d+)号', r'\1')),
      r'^(.*?[0-9][^ ]*) .*$', r'\1'), ' ', ''), @prefecture_regex, ''), '') AS value
  FROM kept_values WHERE field = 'address'
),
lists AS (
  SELECT id,
    ARRAY_AGG(IF(field = 'phone', value, NULL) IGNORE NULLS ORDER BY place) AS phones,
    ARRAY_AGG(IF(field = 'customer_id', value, NULL) IGNORE NULLS ORDER BY place) AS customer_ids,
    ARRAY_AGG(IF(field = 'address_code', value, NULL) IGNORE NULLS ORDER BY place) AS address_codes,
    ARRAY_AGG(IF(field = 'address', value, NULL) IGNORE NULLS ORDER BY place) AS addresses,
    ARRAY_AGG(IF(field = 'postal_code', value, NULL) IGNORE NULLS ORDER BY place) AS postal_codes,
    ARRAY_AGG(IF(field = 'prefecture', value, NULL) IGNORE NULLS ORDER BY place) AS prefectures,
    ARRAY_AGG(IF(field = 'address__address', value, NULL) IGNORE NULLS ORDER BY place) AS addresses__address,
    ARRAY_AGG(IF(field = 'address__address_first3', value, NULL) IGNORE NULLS ORDER BY place)
      AS addresses__address_first3,
    ARRAY_AGG(IF(field = 'postal_code__first3', value, NULL) IGNORE NULLS ORDER BY place) AS postal_codes__first3
  FROM (
    SELECT id, field, value, place FROM kept_values
    UNION ALL SELECT id, 'address__address', value, MIN(place) FROM address_copies GROUP BY id, value
    UNION ALL SELECT id, 'address__address_first3', SUBSTR(value, 1, 3), MIN(place) FROM address_copies
              GROUP BY id, SUBSTR(value, 1, 3)
    UNION ALL SELECT id, 'postal_code__first3', SUBSTR(value, 1, 3), MIN(place) FROM kept_values
              WHERE field = 'postal_code' GROUP BY id, SUBSTR(value, 1, 3)
  )
  GROUP BY id
),
-- marked holds the batch's records and the run's records made again, with their fields but not yet their copies:
-- person_placeholder is TRUE if a record's person_name is a placeholder, and company_placeholder if its
-- company_name is.
marked AS (
  SELECT *,
    person_name IN (SELECT value FROM placeholders WHERE field = 'person_name') AS person_placeholder,
    company_name IN (SELECT value FROM placeholders WHERE field = 'company_name') AS company_placeholder
  FROM batch_records
),
-- Every placeholder is read as missing. A person_name placeholder also blanks full_name, given_name and any_name,
-- since those fields come from the same columns. A company_name placeholder blanks any_name only where the record
-- has no person_name, as any_name is the person's name where there is one (mapping.sql).
blanked AS (
  SELECT * EXCEPT (person_placeholder, company_placeholder) REPLACE (
    IF(person_placeholder, NULL, full_name) AS full_name,
    IF(person_placeholder, NULL, given_name) AS given_name,
    IF(person_placeholder OR (company_placeholder AND person_name IS NULL), NULL, any_name) AS any_name,
    IF(person_placeholder, NULL, person_name) AS person_name,
    IF(company_placeholder, NULL, company_name) AS company_name,
    IF(birth_date IN (SELECT value FROM placeholders WHERE field = 'birth_date'), NULL, birth_date) AS birth_date)
  FROM marked
),
copies AS (
  SELECT
    *,
    NULLIF(TRANSLATE(person_name, @kana_fold_from, @kana_fold_to), '') AS person_name__kana_fold,
    NULLIF(TRANSLATE(REGEXP_REPLACE(nfkc(company_name), @legal_regex, ''), @kana_fold_from, @kana_fold_to), '')
      AS company_name__nfkc_strip_legal_form_kana_fold,
    NULLIF(SUBSTR(any_name, 1, 1), '') AS any_name__initial,
    NULLIF(TRANSLATE(given_name, @kana_fold_from, @kana_fold_to), '') AS given_name__kana_fold
  FROM blanked
),
readings AS (
  SELECT
    *,
    NULLIF(REGEXP_REPLACE(REGEXP_REPLACE(person_name__kana_fold, r'([オコソトノホモヨロ])[ウオ]', r'\1ウ'),
                          r'([エケセテネヘメレ])[イエ]', r'\1イ'), '') AS person_name__kana_fold_long_vowel,
    -- one_byte is the copy that the letters below and near_name read. It is NULL unless the name is katakana alone.
    -- Each katakana becomes a one-byte character of its own (@one_byte), so DuckDB's own distance, which counts bytes,
    -- compares it character by character. BigQuery's JavaScript functions give the copy the same distance.
    IF(REGEXP_CONTAINS(person_name__kana_fold, r'^[\x{30a0}-\x{30ff}]+$'), TRANSLATE(person_name__kana_fold, @katakana_block, @one_byte), NULL)
      AS person_name__kana_fold_one_byte
  FROM copies
),
lettered AS (
  -- letters is the set of katakana a name holds, as two bit masks over its one-byte copy's codes. lo covers codes
  -- 1–63, and hi covers codes 64–96. One pass over the name makes both. name_jw_most (functions.sql) bounds the
  -- Jaro–Winkler of two names with them.
  SELECT *, (SELECT STRUCT(COALESCE(BIT_OR(IF(UNICODE(c) < 64, CAST(1 AS INT64) << (UNICODE(c) - 1), 0)), 0) AS lo,
                           COALESCE(BIT_OR(IF(UNICODE(c) >= 64, CAST(1 AS INT64) << (UNICODE(c) - 64), 0)), 0) AS hi)
             FROM UNNEST(SPLIT(person_name__kana_fold_one_byte, '')) AS c) AS letters
  FROM readings
)
-- A field of several values has its first beside the list, for people to read.
SELECT
  id, given_name, any_name, first_item(addresses) AS address, first_item(address_codes) AS address_code,
  first_item(postal_codes) AS postal_code, first_item(prefectures) AS prefecture, town_code, city,
  first_item(phones) AS phone, first_item(customer_ids) AS customer_id, birth_date,
  full_name, person_name, company_name,
  COALESCE(phones, ARRAY<STRING>[]) AS phones, COALESCE(customer_ids, ARRAY<STRING>[]) AS customer_ids,
  COALESCE(address_codes, ARRAY<STRING>[]) AS address_codes, COALESCE(addresses, ARRAY<STRING>[]) AS addresses,
  COALESCE(postal_codes, ARRAY<STRING>[]) AS postal_codes, COALESCE(prefectures, ARRAY<STRING>[]) AS prefectures,
  COALESCE(addresses__address, ARRAY<STRING>[]) AS addresses__address,
  COALESCE(addresses__address_first3, ARRAY<STRING>[]) AS addresses__address_first3,
  COALESCE(postal_codes__first3, ARRAY<STRING>[]) AS postal_codes__first3,
  person_name__kana_fold, company_name__nfkc_strip_legal_form_kana_fold,
  any_name__initial, given_name__kana_fold, person_name__kana_fold_long_vowel,
  person_name__kana_fold_one_byte,
  NULLIF(SUBSTR(person_name__kana_fold_long_vowel, -3), '') AS person_name__kana_fold_long_vowel_last3,
  IF(person_name__kana_fold_one_byte IS NULL, NULL, letters.lo) AS person_name__kana_fold_letters_lo,
  IF(person_name__kana_fold_one_byte IS NULL, NULL, letters.hi) AS person_name__kana_fold_letters_hi,
  customer, batch
FROM lettered LEFT JOIN lists USING (id);
