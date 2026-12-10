-- This is stage 1, records. It adds a batch of input records to the run's records. It sets aside the rows it can't
-- resolve, standardizes each field, keeps each name in one field and reads placeholders as missing. Then it writes
-- each record with the copies of its fields that the keys and comparisons read. A build is a run's first batch.
-- It costs O(Δ·L) for a batch of Δ records whose values are L characters long, plus O(N) to count placeholders over
-- all N of the run's records.
--
-- A statement that follows a `-- when: <condition>` line runs only if the condition holds: run_file checks it locally,
-- and the deployed procedure wraps the statement in IF … END IF.
--
-- Reads:
--   mapped, the batch as mapping.sql maps it, and input, the batch as given, only if a row is set aside;
--   the run's records and placeholders, which are empty before the run's first batch.
-- Values: config.toml's [records], and the regexes that nayose builds from its lists (legal_regex,
--   prefecture_regex); @nulls, as mapping.sql reads it. In set_aside, CONT_ID stands for config.toml's [input] id,
--   which nayose writes in its place (stage_text). With @lookup, the batch holds the records asked about
--   (nayose.lookup). They are prepared as the run's own records are, but none of their values becomes a placeholder,
--   and every table is written as a temporary table.
-- Writes:
--   set_aside, the batch's rows that are set aside, each with its reason;
--   placeholders, the run's placeholders and the new ones this batch brings;
--   records, one row per record with its fields, its copies, its customer and its batch;
--   written, a temporary table of the rows this job adds to records, which score.sql makes their keys from.


-- 0. The run's records and placeholders start empty. This batch's number is one more than the last batch's, or 0 for
--    the run's first.
CREATE TABLE IF NOT EXISTS records (
  id STRING, given_name STRING, any_name STRING, address STRING, address_code STRING, postal_code STRING,
  prefecture STRING, town_code STRING, city STRING, phone STRING, other_phone STRING, customer_id STRING,
  birth_date STRING,
  full_name STRING, person_name STRING,
  company_name STRING, person_name__kana_fold STRING, company_name__nfkc_strip_legal_form_kana_fold STRING,
  address__address STRING, postal_code__first3 STRING, any_name__initial STRING, given_name__kana_fold STRING,
  address__address_first3 STRING,
  person_name__kana_fold_long_vowel STRING, person_name__kana_fold_one_byte STRING,
  company_name__nfkc_strip_legal_form_kana_fold_one_byte STRING, address__address_one_byte_hash STRING,
  person_name__kana_fold_long_vowel_last3 STRING, person_name__kana_fold_letters_lo INT64,
  person_name__kana_fold_letters_hi INT64, customer STRING, batch INT64
) CLUSTER BY id;  -- On BigQuery, a lookup by ID then reads only the blocks that hold those IDs.

CREATE TABLE IF NOT EXISTS placeholders (field STRING, value STRING, n INT64);

CREATE OR REPLACE TEMP TABLE this_batch AS SELECT COALESCE(MAX(batch) + 1, 0) AS batch FROM records;


-- 1. This section sets aside the rows that can't be resolved. A row is set aside if it has no ID, if its ID is already
--    in the run, or if another row gives its ID with different fields. An ID that is empty or whitespace alone, as
--    Python counts whitespace, is no ID. Rows are compared as mapped: two rows of an ID that differ only in columns
--    the mapping doesn't read are one record. Since an ID already in the run is set aside, a batch given twice adds
--    no record the second time. Every row of an ID with different fields is set aside, because the run can't tell
--    which row is right.
--    flagged holds each ID set aside, with its reason. A missing ID is CHR(31), which read_value removes from a value.
CREATE OR REPLACE TEMP TABLE flagged AS
WITH mapped_once AS (SELECT DISTINCT * FROM mapped),  -- each record once
twice AS (SELECT id FROM mapped_once WHERE id IS NOT NULL GROUP BY id HAVING COUNT(*) > 1)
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
--    padded writes a one-digit part between separators with a leading zero, so 1990/1/2 reads as 1990/01/02, and
--    1990/1/12 and 1990/11/2 stay apart once the separators go (birth_date).
--    strip_legal_form removes a legal form (@legal_regex).
--    kana_fold writes voiced kana as unvoiced, small kana as large, and ー as ウ (@kana_fold_from to @kana_fold_to).

CREATE OR REPLACE TEMP TABLE standardized AS
WITH admitted AS (  -- Each record that isn't set aside is admitted once.
  SELECT DISTINCT m.*
  FROM mapped AS m
  WHERE m.id IS NOT NULL
    AND NOT blank(m.id)
    AND m.id NOT IN (SELECT id FROM flagged)
)
SELECT
  id,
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
  NULLIF(REGEXP_REPLACE(nfkc(other_phone), r'[\s\x{3000}\-\x{2010}-\x{2015}\x{2212}\x{30fc}/.()〒]', ''), '') AS other_phone,
  NULLIF(REGEXP_REPLACE(nfkc(customer_id), r'[\s\x{3000}\-\x{2010}-\x{2015}\x{2212}\x{30fc}/.()〒]', ''), '') AS customer_id,
  -- padded: twice, as one pass leaves a part whose separator before it the last match took
  NULLIF(REGEXP_REPLACE(REGEXP_REPLACE(REGEXP_REPLACE(nfkc(birth_date), r'([^0-9])([0-9])([^0-9]|$)', r'\10\2\3'),
                                       r'([^0-9])([0-9])([^0-9]|$)', r'\10\2\3'),
                        r'[\s\x{3000}\-\x{2010}-\x{2015}\x{2212}\x{30fc}/.()〒]', ''), '') AS birth_date
FROM admitted;


-- 3. A name counts once, even if it is in two fields. If a person field and the company field hold the same name
--    as the company comparison reads it, without a legal form (@legal_regex) once kana_fold is applied, or one of the
--    two begins the other (a column cut short), the name is one piece of evidence. So it is when one column is mapped
--    to both, or when an organization's record holds its name in the person columns with its legal form and in
--    NYS_CNV_O_NAME_KANA without. It is kept in the company field if that holds a written legal form, and in the
--    person fields otherwise, there the longer of the two (the company's if neither is), where person_name weighs it
--    by how many records hold it. sided holds each record once, with each name in its one field.
CREATE OR REPLACE TEMP TABLE sided AS
WITH read_as AS (
  SELECT *,
    NULLIF(TRANSLATE(REGEXP_REPLACE(full_name, @legal_regex, ''), @kana_fold_from, @kana_fold_to), '') AS f,
    NULLIF(TRANSLATE(REGEXP_REPLACE(person_name, @legal_regex, ''), @kana_fold_from, @kana_fold_to), '') AS p,
    NULLIF(TRANSLATE(REGEXP_REPLACE(company_name, @legal_regex, ''), @kana_fold_from, @kana_fold_to), '') AS c
  FROM standardized
),
same AS (
  SELECT *,
    COALESCE(REGEXP_CONTAINS(company_name, @legal_regex), FALSE) AS written,
    COALESCE(STARTS_WITH(f, c) OR STARTS_WITH(c, f), FALSE) AS same_full,
    COALESCE(STARTS_WITH(p, c) OR STARTS_WITH(c, p), FALSE) AS same_person
  FROM read_as
)
SELECT
  * EXCEPT (full_name, person_name, company_name, written, same_full, same_person, f, p, c),
  IF(same_full AND written, NULL, full_name) AS full_name,
  IF(same_person AND written, NULL, IF(same_person AND LENGTH(c) >= LENGTH(p), company_name, person_name))
    AS person_name,
  IF((same_full OR same_person) AND NOT written, NULL, company_name) AS company_name
FROM same;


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
--    The run's placeholders stay, and each keeps n, the records that hold it, the batch's added. An update counts as a
--    build of the same records would: the run's records are stored with its placeholders blanked, so each run
--    placeholder counts by its n, in its field's records per value and pairs, and as crowded if it reaches the bar.
--    (Its customers only grow, so it holds as many as it did when found.) So a batch given twice changes nothing.
--    A run placeholder stays one even where a build of the run's records would no longer find it. With @lookup, no
--    placeholder is found and no count changes.
--    other_phone, a phone list's other number, is read as missing if it is a phone placeholder or the record's phone.
--    shortcut: other_phone isn't counted, so a number held only as records' other number is never a placeholder;
--    count it with phone if keys come to read it.
-- known keeps the run's placeholders from before this batch, since placeholders is replaced below.
CREATE OR REPLACE TEMP TABLE known AS SELECT * FROM placeholders;

CREATE OR REPLACE TABLE placeholders AS
-- counted holds the run's records and the batch's, each with its customer ('c' and 'r' keep a customer ID and a
-- record ID apart). The run's records were written with the run's placeholders already blanked; the batch's are as
-- read. Each step below names the one before it once or twice, as BigQuery computes a WITH again where it is named.
WITH counted AS (
  SELECT id, person_name, company_name, address_code, address, phone, birth_date, customer_id, customer
  FROM records WHERE NOT @lookup
  UNION ALL
  SELECT id, person_name, company_name, address_code, address, phone, birth_date, customer_id,
         COALESCE('c' || customer_id, 'r' || id)
  FROM sided
),
field_values AS (  -- each record's value of each field, with its customer
  SELECT 'person_name' AS field, person_name AS value, customer FROM counted
  UNION ALL SELECT 'company_name', company_name, customer FROM counted
  UNION ALL SELECT 'address_code', address_code, customer FROM counted
  UNION ALL SELECT 'address', address, customer FROM counted
  UNION ALL SELECT 'phone', phone, customer FROM counted
  UNION ALL SELECT 'birth_date', birth_date, customer FROM counted
  UNION ALL SELECT 'customer_id', customer_id, NULL FROM counted
),
value_counts AS (  -- Each value's records (n) and customers are counted.
  SELECT field, value, COUNT(*) AS n, COUNT(DISTINCT customer) AS customers
  FROM field_values WHERE value IS NOT NULL GROUP BY field, value
),
-- valued holds every value and every run placeholder (held), n its records now: a run placeholder's before this
-- batch, and the batch's.
valued AS (
  SELECT COALESCE(v.field, k.field) AS field, COALESCE(v.value, k.value) AS value,
         IF(k.field IS NULL, v.n, k.n + IF(@lookup, 0, COALESCE(v.n, 0))) AS n, v.customers, k.field IS NOT NULL AS held
  FROM value_counts AS v FULL JOIN known AS k ON k.field = v.field AND k.value = v.value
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
  SELECT v.field, v.value, v.n, v.held, b.all_pairs,
         v.n >= b.at_least AND (v.field = 'customer_id' OR v.held OR v.customers >= @crowd) AS crowded
  FROM valued AS v JOIN field_bars AS b USING (field)
),
crowded_pairs AS (SELECT field, SUM(pairs_of(n)) AS pairs FROM flagged WHERE crowded GROUP BY field)
-- Every run placeholder stays. A crowded value is a new placeholder if its own pairs outnumber those of all the
-- field's values that aren't crowded.
SELECT f.field, f.value, f.n FROM flagged AS f LEFT JOIN crowded_pairs AS p USING (field)
WHERE f.held
   OR (NOT @lookup AND f.crowded AND (f.field = 'customer_id' OR pairs_of(f.n) > f.all_pairs - p.pairs));

-- new_placeholders holds the placeholders this batch found.
CREATE OR REPLACE TEMP TABLE new_placeholders AS
SELECT p.field, p.value, p.n FROM placeholders AS p LEFT JOIN known AS k ON k.field = p.field AND k.value = p.value
WHERE k.field IS NULL;

-- 5. The records are written with the copies of their fields that the keys and comparisons read. Each copy is a chain
--    of steps from a field, and is named field__steps, as person_name__kana_fold is. The batch's records are
--    written, and so is every run's record that holds a placeholder this batch found. That record is made again with
--    the placeholder read as missing, and so are its copies.
--    These are the steps section 2 doesn't list:
--    address applies NFKC, writes 丁目, 番 or 番地 after a number as a dash, and drops 号 after a number. It then
--    keeps the address up to the first space after the street number, which drops the building and room. Last, it
--    removes every space and cuts the address's own prefecture off its start. So 東京都千代田区丸の内1丁目2番3号
--    ABCビル5F becomes 千代田区丸の内1-2-3.
--    first3 and last3 keep a value's first or last three characters, and initial keeps its first character.
--    long_vowel writes a long vowel one way, so サトウ, サトオ and サトー read alike (kana_fold has made ー into ウ).

-- redone holds the run's records that hold a placeholder this batch found: their fields, without their copies.
-- written, below, makes their copies again, with the batch's.
-- when: EXISTS (SELECT 1 FROM new_placeholders)
CREATE OR REPLACE TEMP TABLE redone AS
SELECT id, given_name, any_name, address, address_code, postal_code, prefecture, town_code, city, phone, other_phone,
       customer_id, birth_date, full_name, person_name,
       company_name, customer, batch
FROM records
WHERE person_name IN (SELECT value FROM new_placeholders WHERE field = 'person_name')
   OR company_name IN (SELECT value FROM new_placeholders WHERE field = 'company_name')
   OR address_code IN (SELECT value FROM new_placeholders WHERE field = 'address_code')
   OR address IN (SELECT value FROM new_placeholders WHERE field = 'address')
   OR phone IN (SELECT value FROM new_placeholders WHERE field = 'phone')
   OR other_phone IN (SELECT value FROM new_placeholders WHERE field = 'phone')
   OR birth_date IN (SELECT value FROM new_placeholders WHERE field = 'birth_date')
   OR customer_id IN (SELECT value FROM new_placeholders WHERE field = 'customer_id');

-- If the batch found no placeholder, redone is empty, with the same columns, and no record is made again.
-- when: NOT EXISTS (SELECT 1 FROM new_placeholders)
CREATE OR REPLACE TEMP TABLE redone AS
SELECT id, given_name, any_name, address, address_code, postal_code, prefecture, town_code, city, phone, other_phone,
       customer_id, birth_date, full_name, person_name,
       company_name, customer, batch
FROM records WHERE FALSE;

-- written holds the rows this job writes to records. score.sql reads them here, and not from records, where BigQuery
-- would bill every record of the run.
CREATE OR REPLACE TEMP TABLE written AS
-- made holds the batch's records and the run's records made again, with their fields but not yet their copies.
WITH made AS (
  SELECT id, given_name, any_name, address, address_code, postal_code, prefecture, town_code, city, phone, other_phone,
         customer_id, birth_date, full_name, person_name,
         company_name, COALESCE('c' || customer_id, 'r' || id) AS customer, (SELECT batch FROM this_batch) AS batch
  FROM sided
  UNION ALL
  SELECT id, given_name, any_name, address, address_code, postal_code, prefecture, town_code, city, phone, other_phone,
         customer_id, birth_date, full_name, person_name,
         company_name, customer, batch
  FROM redone
),
-- marked holds the records of made, person_placeholder TRUE if a record's person_name is a placeholder and
-- company_placeholder TRUE if its company_name is.
marked AS (
  SELECT *,
    person_name IN (SELECT value FROM placeholders WHERE field = 'person_name') AS person_placeholder,
    company_name IN (SELECT value FROM placeholders WHERE field = 'company_name') AS company_placeholder
  FROM made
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
    IF(address_code IN (SELECT value FROM placeholders WHERE field = 'address_code'), NULL, address_code) AS address_code,
    IF(address IN (SELECT value FROM placeholders WHERE field = 'address'), NULL, address) AS address,
    IF(phone IN (SELECT value FROM placeholders WHERE field = 'phone'), NULL, phone) AS phone,
    IF(other_phone IN (SELECT value FROM placeholders WHERE field = 'phone') OR other_phone = phone, NULL, other_phone)
      AS other_phone,
    IF(birth_date IN (SELECT value FROM placeholders WHERE field = 'birth_date'), NULL, birth_date) AS birth_date,
    IF(customer_id IN (SELECT value FROM placeholders WHERE field = 'customer_id'), NULL, customer_id) AS customer_id)
  FROM marked
),
copies AS (
  SELECT
    *,
    NULLIF(TRANSLATE(person_name, @kana_fold_from, @kana_fold_to), '') AS person_name__kana_fold,
    NULLIF(TRANSLATE(REGEXP_REPLACE(nfkc(company_name), @legal_regex, ''), @kana_fold_from, @kana_fold_to), '')
      AS company_name__nfkc_strip_legal_form_kana_fold,
    NULLIF(REGEXP_REPLACE(REPLACE(REGEXP_REPLACE(trimmed(
      REGEXP_REPLACE(REGEXP_REPLACE(REGEXP_REPLACE(nfkc(address), r'(\d+)丁目', r'\1-'), r'(\d+)番地?', r'\1-'), r'(\d+)号', r'\1')),
      r'^(.*?[0-9][^ ]*) .*$', r'\1'), ' ', ''), @prefecture_regex, ''), '') AS address__address,
    NULLIF(SUBSTR(postal_code, 1, 3), '') AS postal_code__first3,
    NULLIF(SUBSTR(any_name, 1, 1), '') AS any_name__initial,
    NULLIF(TRANSLATE(given_name, @kana_fold_from, @kana_fold_to), '') AS given_name__kana_fold
  FROM blanked
),
readings AS (
  SELECT
    *,
    NULLIF(SUBSTR(address__address, 1, 3), '') AS address__address_first3,
    NULLIF(REGEXP_REPLACE(REGEXP_REPLACE(person_name__kana_fold, r'([オコソトノホモヨロ])[ウオ]', r'\1ウ'),
                          r'([エケセテネヘメレ])[イエ]', r'\1イ'), '') AS person_name__kana_fold_long_vowel,
    -- one_byte is the copy that a similarity reads. It is NULL unless the value is katakana alone. Each katakana
    -- becomes a one-byte character of its own (@one_byte), so DuckDB's own similarity functions, which count bytes,
    -- compare it character by character. BigQuery's JavaScript functions give the copy the same scores.
    IF(REGEXP_CONTAINS(person_name__kana_fold, r'^[\x{30a0}-\x{30ff}]+$'), TRANSLATE(person_name__kana_fold, @katakana_block, @one_byte), NULL)
      AS person_name__kana_fold_one_byte,
    IF(REGEXP_CONTAINS(company_name__nfkc_strip_legal_form_kana_fold, r'^[\x{30a0}-\x{30ff}]+$'),
       TRANSLATE(company_name__nfkc_strip_legal_form_kana_fold, @katakana_block, @one_byte), NULL)
      AS company_name__nfkc_strip_legal_form_kana_fold_one_byte,
    -- one_byte_hash is the copy that an edit distance reads. It is NULL if the value is ASCII alone, which needs no
    -- copy. Each character becomes one byte, chosen by its code point, and two characters may share a byte. So the
    -- copies are never farther apart than the values, and their distance, which DuckDB computes natively, is a cheap
    -- lower bound on the values' distance (functions.sql).
    IF(REGEXP_CONTAINS(address__address, r'[^\x00-\x7f]'), one_byte_hash(address__address), NULL) AS address__address_one_byte_hash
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
SELECT
  id, given_name, any_name, address, address_code, postal_code, prefecture, town_code, city, phone, other_phone,
  customer_id, birth_date, full_name, person_name, company_name,
  person_name__kana_fold, company_name__nfkc_strip_legal_form_kana_fold, address__address, postal_code__first3,
  any_name__initial, given_name__kana_fold, address__address_first3, person_name__kana_fold_long_vowel,
  person_name__kana_fold_one_byte, company_name__nfkc_strip_legal_form_kana_fold_one_byte,
  address__address_one_byte_hash,
  NULLIF(SUBSTR(person_name__kana_fold_long_vowel, -3), '') AS person_name__kana_fold_long_vowel_last3,
  IF(person_name__kana_fold_one_byte IS NULL, NULL, letters.lo) AS person_name__kana_fold_letters_lo,
  IF(person_name__kana_fold_one_byte IS NULL, NULL, letters.hi) AS person_name__kana_fold_letters_hi,
  customer, batch
FROM lettered;

-- The records made again leave the table here, and come back with the batch's.
-- when: EXISTS (SELECT 1 FROM redone)
DELETE FROM records WHERE id IN (SELECT id FROM redone);

INSERT INTO records SELECT * FROM written;
