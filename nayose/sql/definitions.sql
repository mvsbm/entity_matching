-- nayose in one place: what it compares, which records it looks at, and when two values agree. Every job runs this file
-- first, and the other files call its functions by name. docs/domain.md explains the words.
--
--   1. The lists       the comparisons, their levels, the kinds of blocking key and the strict rules
--   2. The agreement   how closely two records agree: their level in each comparison, in the order of comparisons()
--   3. The close tests of the strict rules
--   4. The intake      how a value of the source is read
--   5. The steps that several files share
--
-- To add a comparison, name it in comparisons(), give it its levels in levels() and its function in agreement_of(). Its
-- keys go to key_kinds(), its parts to pairs.sql, and what is counted of it to model.sql.


-- ==================== 1. The lists ====================

-- The comparisons, in the order of a pair's agreement.
CREATE OR REPLACE TEMP FUNCTION comparisons() AS (
  ['name', 'company', 'address', 'phone', 'customer number', 'birth date']
);

-- The levels of each comparison, the closest first.
--   kind     equal (the values are equal in some form), close (they are nearly equal) or different
--   words    how people read the level: on the page, in the report and in open_pairs
--   shares   the parts of a key (pairs.sql) that all pairs at the level have in common. ~ marks a part that nearly all
--            of them have, and | stands between two ways to reach the level
CREATE OR REPLACE TEMP FUNCTION levels() AS ([
  STRUCT('name' AS comparison, 6 AS level, 'equal' AS kind, 'the same' AS words,
         'name name_first name_last name_typo' AS shares),
  STRUCT('name', 5, 'equal', 'the same but for voiced or small kana', 'name name_first name_last name_typo'),
  STRUCT('name', 4, 'equal', 'the same but for long vowels', 'name name_first name_last ~name_typo'),
  STRUCT('name', 3, 'close', 'nearly the same', 'name_first ~name_typo | name_last ~name_typo'),
  STRUCT('name', 2, 'equal', 'the same given name', 'given_name'),
  STRUCT('name', 1, 'close', 'similar', ''),
  STRUCT('name', 0, 'different', 'different', ''),
  STRUCT('company', 2, 'equal', 'the same but for the legal form', 'company'),
  STRUCT('company', 1, 'close', 'similar', ''),
  STRUCT('company', 0, 'different', 'different', ''),
  STRUCT('address', 3, 'equal', 'the same, building aside',
         'address_code ~postal_code ~address_start | address address_start ~postal_code'),
  STRUCT('address', 2, 'close', 'one or two characters apart', '~address_start'),
  STRUCT('address', 1, 'equal', 'the same postal code', 'postal_code'),
  STRUCT('address', 0, 'different', 'different', ''),
  STRUCT('phone', 2, 'equal', 'a number in common', 'phone phone_typo'),
  STRUCT('phone', 1, 'close', 'one digit apart', 'phone_typo'),
  STRUCT('phone', 0, 'different', 'different', ''),
  STRUCT('customer number', 2, 'equal', 'the same', 'customer_number customer_number_typo'),
  STRUCT('customer number', 1, 'close', 'one digit apart', 'customer_number_typo'),
  STRUCT('customer number', 0, 'different', 'different', ''),
  STRUCT('birth date', 2, 'equal', 'the same', 'birth_date birth_date_typo'),
  STRUCT('birth date', 1, 'close', 'one digit apart', 'birth_date_typo'),
  STRUCT('birth date', 0, 'different', 'different', '')
]);

-- The kinds of blocking key: the menu that each build chooses from (plan_keys.py). A kind's name says its parts, and
-- its place in the list, counted from 0, is its number. The list holds 62 kinds at most: a kind is a bit of an INT64.
CREATE OR REPLACE TEMP FUNCTION key_kinds() AS ([
  'name', 'rare_name', 'company', 'birth_date', 'phone', 'phone_typo', 'postal_code', 'address_code', 'address',
  'customer_number', 'customer_number_typo',
  -- a field alone, among the records that hold an address: a close address shares no value of its own
  'name_if_address', 'given_name_if_address', 'company_if_address', 'birth_date_if_address',
  'name_typo + address_start', 'name + birth_date_typo', 'given_name + birth_date', 'name_first + birth_date',
  'name_last + birth_date', 'company + birth_date_typo',
  'name + phone_typo', 'given_name + phone_typo', 'name_first + phone_typo', 'name_last + phone_typo',
  'company + phone_typo',
  'name + postal_code', 'given_name + postal_code', 'name_first + postal_code', 'name_last + postal_code',
  'company + postal_code',
  'name + address_code', 'given_name + address_code', 'name_first + address_code', 'name_last + address_code',
  'company + address_code',
  'name + address', 'given_name + address', 'name_first + address', 'name_last + address', 'company + address',
  -- two parts that each forgive a typo would make a key of each pair of their values: about a hundred for a record
  'birth_date + phone_typo', 'birth_date_typo + phone', 'birth_date_typo + postal_code',
  'birth_date_typo + address_code', 'birth_date_typo + address',
  'phone_typo + postal_code', 'phone_typo + address_code', 'phone_typo + address'
]);

-- The strict rules: the pairs that share the parts of one are kept, whatever their points. After ~ stand the fields
-- that must be close (section 3). If several rules find a pair, the first one names it. A rule with more parts is not
-- needless beside a wider one: a key that many records share is left out (pairs.sql), and the narrower key then still
-- finds its pairs.
CREATE OR REPLACE TEMP FUNCTION strict_rules() AS ([
  'customer_number + name', 'customer_number + company', 'customer_number + phone',
  'name + address_code + phone', 'company + address_code + phone', 'given_name + address_code + phone',
  'customer_number ~ name', 'address_code + phone ~ name', 'address_code + phone ~ company',
  'phone + address_start ~ name ~ address', 'name + address_code ~ phone', 'phone + postal_code ~ company'
]);


-- ==================== 2. The agreement ====================
-- Each function below gives two records' level in one comparison: the first level whose test they pass, or -1 if one of
-- them lacks the value. x and y are the two records. A record can hold several phones, addresses and customer numbers,
-- so the level is the best that any value of one reaches with any value of the other. The cl_*_cut functions measure
-- how alike two texts are, character by character (engines.py). They are the slowest part, so each CASE tries the cheap
-- tests first: equality, then the lengths, then the distance.

-- shares is TRUE if two lists hold a value in common, and both_hold if both hold any.
CREATE OR REPLACE TEMP FUNCTION shares(a ANY TYPE, b ANY TYPE) AS (
  EXISTS (SELECT 1 FROM UNNEST(a) AS v WHERE v IN UNNEST(b))
);
CREATE OR REPLACE TEMP FUNCTION both_hold(a ANY TYPE, b ANY TYPE) AS (ARRAY_LENGTH(a) > 0 AND ARRAY_LENGTH(b) > 0);

-- may_be_one_edit and may_be_two_edits are TRUE if two values may be that many edits apart: an edit changes, adds or
-- drops one character, or swaps two neighbours. One edit leaves the first half or the last half of a value whole, and
-- two edits leave one of its three thirds whole. They use equalities alone, so they are quick.
CREATE OR REPLACE TEMP FUNCTION may_be_one_edit(a STRING, b STRING) AS (
  ABS(LENGTH(a) - LENGTH(b)) <= 1
  AND (LEFT(a, DIV(LEAST(LENGTH(a), LENGTH(b)) - 1, 2)) = LEFT(b, DIV(LEAST(LENGTH(a), LENGTH(b)) - 1, 2))
       OR RIGHT(a, DIV(LEAST(LENGTH(a), LENGTH(b)) - 1, 2)) = RIGHT(b, DIV(LEAST(LENGTH(a), LENGTH(b)) - 1, 2)))
);
CREATE OR REPLACE TEMP FUNCTION may_be_two_edits(a STRING, b STRING) AS (
  ABS(LENGTH(a) - LENGTH(b)) <= 2
  AND (STRPOS(b, LEFT(a, DIV(LENGTH(a), 3))) > 0
       OR STRPOS(b, SUBSTR(a, DIV(LENGTH(a), 3) + 1, DIV(LENGTH(a), 3))) > 0
       OR STRPOS(b, SUBSTR(a, 2 * DIV(LENGTH(a), 3) + 1)) > 0)
);

-- one_typo is TRUE if two values are one edit apart (Damerau–Levenshtein).
CREATE OR REPLACE TEMP FUNCTION one_typo(a STRING, b STRING) AS (
  CASE WHEN NOT may_be_one_edit(a, b) THEN FALSE ELSE cl_damerau_levenshtein_cut(a, b, 1) <= 1 END
);

-- name_most is the most that two names' Jaro–Winkler similarity can be: it never rules out a pair that would pass. Jaro
-- grows with the letters that match, and two names have no more matches than the letters that both hold (the 1s that
-- their masks share, records.sql), plus the smaller one's repeats. A common start of up to 4 letters raises it. A name
-- that isn't katakana alone has no mask, so its bound is 1.
CREATE OR REPLACE TEMP FUNCTION letters_in(x ANY TYPE) AS (
  BIT_COUNT(x.name_letters_lo) + BIT_COUNT(x.name_letters_hi)
);
CREATE OR REPLACE TEMP FUNCTION common_start(a STRING, b STRING) AS (
  CASE WHEN LEFT(a, 4) = LEFT(b, 4) THEN 4 WHEN LEFT(a, 3) = LEFT(b, 3) THEN 3 WHEN LEFT(a, 2) = LEFT(b, 2) THEN 2
       WHEN LEFT(a, 1) = LEFT(b, 1) THEN 1 ELSE 0 END
);
CREATE OR REPLACE TEMP FUNCTION name_most(x ANY TYPE, y ANY TYPE) AS (
  IF(x.name_one_byte IS NULL OR y.name_one_byte IS NULL, 1,
     1 - (1 - (LEAST(BIT_COUNT(x.name_letters_lo & y.name_letters_lo) + BIT_COUNT(x.name_letters_hi & y.name_letters_hi)
                     + LEAST(LENGTH(x.name_one_byte) - letters_in(x), LENGTH(y.name_one_byte) - letters_in(y)),
                     LENGTH(x.name_one_byte), LENGTH(y.name_one_byte))
               * (1 / LENGTH(x.name_one_byte) + 1 / LENGTH(y.name_one_byte)) + 1) / 3)
         * (1 - CAST(0.1 AS FLOAT64) * common_start(x.name_folded, y.name_folded)))
);

-- The name has two functions, as BigQuery measures an argument once per pair. DuckDB measures it at each place that
-- reads it, so the test that most pairs fail comes first. name_similarity is NULL if an equality settles the level, and
-- 0 where name_most rules out 0.75. The bound is tested a hair under, as a score is a float32.
CREATE OR REPLACE TEMP FUNCTION name_similarity(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN x.person_name IS NULL OR y.person_name IS NULL OR x.name_reading = y.name_reading THEN NULL
    WHEN name_most(x, y) < CAST(0.749999 AS FLOAT64) THEN CAST(0 AS FLOAT64)
    ELSE cl_jaro_winkler_cut(IF(y.name_one_byte IS NULL, x.name_folded, COALESCE(x.name_one_byte, x.name_folded)),
                             IF(x.name_one_byte IS NULL, y.name_folded, COALESCE(y.name_one_byte, y.name_folded)),
                             CAST(0.75 AS FLOAT64))
  END
);
CREATE OR REPLACE TEMP FUNCTION name_level(x ANY TYPE, y ANY TYPE, similarity FLOAT64) AS (
  CASE
    WHEN x.person_name IS NULL OR y.person_name IS NULL THEN -1
    WHEN x.person_name = y.person_name THEN 6
    WHEN x.name_folded = y.name_folded THEN 5
    WHEN x.name_reading = y.name_reading THEN 4
    WHEN similarity >= CAST(0.75 AS FLOAT64)
      THEN CASE WHEN similarity >= CAST(0.95 AS FLOAT64) THEN 3
                WHEN x.given_name_folded = y.given_name_folded THEN 2 ELSE 1 END
    WHEN x.given_name_folded = y.given_name_folded THEN 2
    ELSE 0
  END
);

CREATE OR REPLACE TEMP FUNCTION company_level(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN x.company_folded IS NULL OR y.company_folded IS NULL THEN -1
    WHEN x.company_folded = y.company_folded THEN 2
    WHEN cl_jaro_winkler_cut(x.company_folded, y.company_folded, CAST(0.8 AS FLOAT64)) >= CAST(0.8 AS FLOAT64) THEN 1
    ELSE 0
  END
);

CREATE OR REPLACE TEMP FUNCTION address_level(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN NOT both_hold(x.address_codes, y.address_codes) AND NOT both_hold(x.streets, y.streets)
      AND NOT both_hold(x.postal_codes, y.postal_codes) THEN -1
    WHEN shares(x.address_codes, y.address_codes) OR shares(x.streets, y.streets) THEN 3
    WHEN EXISTS (SELECT 1 FROM UNNEST(x.streets) AS p, UNNEST(y.streets) AS q
                 WHERE CASE WHEN NOT may_be_two_edits(p, q) THEN FALSE ELSE cl_levenshtein_cut(p, q, 2) <= 2 END)
      THEN 2
    WHEN shares(x.postal_codes, y.postal_codes) THEN 1
    ELSE 0
  END
);

-- A phone is one digit apart by the Hamming distance, which pads the shorter number at its end.
CREATE OR REPLACE TEMP FUNCTION phone_level(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN NOT both_hold(x.phones, y.phones) THEN -1
    WHEN shares(x.phones, y.phones) THEN 2
    WHEN EXISTS (SELECT 1 FROM UNNEST(x.phones) AS p, UNNEST(y.phones) AS q
                 WHERE CASE WHEN NOT may_be_one_edit(p, q) THEN FALSE ELSE cl_hamming_cut(p, q, 1) <= 1 END) THEN 1
    ELSE 0
  END
);

CREATE OR REPLACE TEMP FUNCTION customer_number_level(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN NOT both_hold(x.customer_numbers, y.customer_numbers) THEN -1
    WHEN shares(x.customer_numbers, y.customer_numbers) THEN 2
    WHEN EXISTS (SELECT 1 FROM UNNEST(x.customer_numbers) AS p, UNNEST(y.customer_numbers) AS q WHERE one_typo(p, q))
      THEN 1
    ELSE 0
  END
);

CREATE OR REPLACE TEMP FUNCTION birth_date_level(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN x.birth_date IS NULL OR y.birth_date IS NULL THEN -1
    WHEN x.birth_date = y.birth_date THEN 2
    WHEN one_typo(x.birth_date, y.birth_date) THEN 1
    ELSE 0
  END
);

-- agreement_of is how two records agree as a whole. A pair keeps it as one value, a list of levels.
CREATE OR REPLACE TEMP FUNCTION agreement_of(x ANY TYPE, y ANY TYPE) AS ([
  name_level(x, y, name_similarity(x, y)), company_level(x, y), address_level(x, y), phone_level(x, y),
  customer_number_level(x, y), birth_date_level(x, y)
]);


-- ==================== 3. The close tests of the strict rules ====================
-- A name is close within two edits, a company within one, and an address from a Jaro–Winkler similarity of 0.9. A phone
-- is close at any level above different. A name compares its one-byte copies if both have one, as they compare faster.
CREATE OR REPLACE TEMP FUNCTION near_name(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN x.name_folded IS NULL OR y.name_folded IS NULL THEN FALSE
    WHEN x.name_folded = y.name_folded THEN TRUE
    WHEN ABS(LENGTH(x.name_folded) - LENGTH(y.name_folded)) > 2 THEN FALSE
    ELSE cl_damerau_levenshtein_cut(
      IF(y.name_one_byte IS NULL, x.name_folded, COALESCE(x.name_one_byte, x.name_folded)),
      IF(x.name_one_byte IS NULL, y.name_folded, COALESCE(y.name_one_byte, y.name_folded)), 2) <= 2
  END
);
CREATE OR REPLACE TEMP FUNCTION near_company(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN x.company_folded IS NULL OR y.company_folded IS NULL THEN FALSE
    WHEN x.company_folded = y.company_folded THEN TRUE
    WHEN ABS(LENGTH(x.company_folded) - LENGTH(y.company_folded)) > 1 THEN FALSE
    ELSE cl_levenshtein_cut(x.company_folded, y.company_folded, 1) <= 1
  END
);
CREATE OR REPLACE TEMP FUNCTION near_address(x ANY TYPE, y ANY TYPE) AS (
  EXISTS (SELECT 1 FROM UNNEST(x.streets) AS p, UNNEST(y.streets) AS q
          WHERE CASE WHEN p = q THEN TRUE
                     ELSE cl_jaro_winkler_cut(p, q, CAST(0.9 AS FLOAT64)) >= CAST(0.9 AS FLOAT64) END)
);

-- is_close tests every field that stands after a ~ in a rule's name.
CREATE OR REPLACE TEMP FUNCTION is_close(rule STRING, x ANY TYPE, y ANY TYPE) AS (
  CASE WHEN STRPOS(rule, '~ name') > 0 AND NOT near_name(x, y) THEN FALSE
       WHEN STRPOS(rule, '~ company') > 0 AND NOT near_company(x, y) THEN FALSE
       WHEN STRPOS(rule, '~ address') > 0 AND NOT near_address(x, y) THEN FALSE
       WHEN STRPOS(rule, '~ phone') > 0 AND phone_level(x, y) < 1 THEN FALSE
       ELSE TRUE END
);


-- ==================== 4. The intake ====================
-- mapping.sql reads every input column through read_value(value, numeric, @nulls), which fixes what can be fixed
-- without losing anything, in this order:
--   - A damaged value is missing: one that holds U+FFFD, as its bytes were decoded wrongly before.
--   - A value written as a list of plain items (["8700848"], ['大分市'], [0708612]) becomes its first filled item.
--   - Control characters, zero-width characters and BOMs are removed, and each run of tabs and line breaks becomes a
--     space.
--   - A null token ([input] nulls), or a value of spaces alone, is missing.
--   - In a column of numbers (numeric is TRUE), 12345.0 becomes 12345, and a number cut short (1.23E+11) is missing.
-- SP below stands for Python's whitespace, which the regexes spell [\t-\r\x{1c}-\x{1f}\x{85}\p{Z}].

-- blank(v) is TRUE if v is empty or holds only spaces (SP, of any width).
CREATE OR REPLACE TEMP FUNCTION blank(v STRING) AS (REGEXP_CONTAINS(v, r'^[\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]*$'));

-- trimmed(v) returns v without its leading and trailing spaces (SP), as Python's str.strip removes them.
CREATE OR REPLACE TEMP FUNCTION trimmed(v STRING) AS (REGEXP_REPLACE(v, r'^[\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]+|[\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]+$', ''));

-- The two number steps are read_value's last steps. Each reads its argument once, because a function's argument is
-- copied into every place its body reads it. Their parameters are ANY TYPE because DuckDB binds a typed parameter's
-- argument twice, so each step nested in the next would double the time read_value takes to plan. A step that finds a
-- value missing writes CHR(1) in its place, and read_value makes CHR(1) missing at the end.
-- The two number steps change a value only if numeric is TRUE. cut_short_marked writes CHR(1) for a number cut short
-- in E notation (1.23E+11), whose digits are gone, and whole_number writes a whole number written as a float
-- (12345.0) as its digits. If numeric is FALSE, a step's regex is $^, which matches no value it is given (an empty
-- value is CHR(1) by then). whole_number's is ($^), which holds the group that its replacement \1 reads.
CREATE OR REPLACE TEMP FUNCTION cut_short_marked(v ANY TYPE, numeric ANY TYPE) AS (
  REGEXP_REPLACE(v, IF(numeric, r'^[ \x{3000}]*-?\p{Nd}(\.\p{Nd}+)?[eE]\+\p{Nd}+[ \x{3000}]*$', r'$^'), CHR(1))
);

CREATE OR REPLACE TEMP FUNCTION whole_number(v ANY TYPE, numeric ANY TYPE) AS (
  REGEXP_REPLACE(v, IF(numeric, r'^[ \x{3000}]*(-?\p{Nd}+)\.0+[ \x{3000}]*$', r'($^)'), r'\1')
);

-- item_read and unlisted read a value written as a list. unlisted, which read_value calls, returns a plain list's
-- first filled item. It returns any other value as it is, except that an empty or damaged value is missing.
--   A list is plain if JSON reads it as a list of strings, numbers and nulls (["a", 1, null]), or if Python reads it
--   as a list of strings (['a', "b",]). An item is filled if it holds more than spaces, and an escape counts as
--   filled.
--   shortcut: a list that JSON can't read is left as written if a string in it holds a backslash, although Python
--   would decode the escapes. Decode them if a records file ever holds such a list.
--   The regexes are made of these pieces. A JSON string is "(?:[^"\\]|\\["\\/bfnrt]|\\u[0-9a-fA-F]{4})*". A JSON
--   number is -?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?. A Python string is '…' or "…" without a
--   backslash or a line break, and the regexes write ' as \x{27}. A blank item is "SP*", 'SP*' or null. ws is the
--   space, a tab or a line break, and in a Python list also a form feed. The three plain lists read:
--     code list     SP* [ SP* digits SP* ] SP*
--     JSON list     SP* [ ws (item (ws , ws item)*)? ws ] SP*, each item a JSON string, a JSON number or null
--     Python list   SP* [ ws (string (ws , ws string)* (ws ,)?)? ws ] SP*, each string a Python string
--   A code with leading zeros, such as [0708612], isn't JSON.

-- item_read returns the value of the first filled item that unlisted found, written with its quotes, or NULL if no
-- item is filled. A string loses its quotes, and if it holds a backslash, JSON_VALUE decodes its escapes (\u5927
-- becomes 大). A number goes through read_value's two number steps, as in a column of numbers. So 12345.0 becomes
-- 12345, a number cut short like 1.23E+11 is missing, and any other stays as written.
CREATE OR REPLACE TEMP FUNCTION item_read(item STRING) RETURNS STRING AS (
  CASE
    WHEN item IS NULL THEN NULL
    WHEN NOT (STARTS_WITH(item, '"') OR STARTS_WITH(item, "'")) THEN  -- the item is a number
      NULLIF(whole_number(cut_short_marked(item, TRUE), TRUE), CHR(1))
    WHEN STRPOS(item, '\\') > 0 THEN JSON_VALUE(item)  -- JSON_VALUE decodes the escapes
    ELSE SUBSTR(item, 2, LENGTH(item) - 2)
  END
);

-- unlisted returns v, or its first filled item if v is a plain list. A code list keeps its digits as written.
CREATE OR REPLACE TEMP FUNCTION unlisted(v STRING) RETURNS STRING AS (
  CASE
    WHEN v IS NULL OR v = '' OR REGEXP_CONTAINS(v, r'\x{fffd}') THEN NULL  -- an empty or damaged value is missing
    WHEN NOT REGEXP_CONTAINS(v, r'\[') THEN v                              -- most values hold no list
    WHEN REGEXP_CONTAINS(v, r'^[\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]*\[[\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]*\p{Nd}+[\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]*\][\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]*$')  -- a code list
      THEN REGEXP_EXTRACT(v, r'(\p{Nd}+)')
    WHEN REGEXP_CONTAINS(v, r'^[\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]*\[[ \t\n\r]*(?:(?:"(?:[^"\\]|\\["\\/bfnrt]|\\u[0-9a-fA-F]{4})*"|-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?|null)(?:[ \t\n\r]*,[ \t\n\r]*(?:"(?:[^"\\]|\\["\\/bfnrt]|\\u[0-9a-fA-F]{4})*"|-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?|null))*)?[ \t\n\r]*\][\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]*$')  -- a JSON list
      OR REGEXP_CONTAINS(v, r'^[\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]*\[[ \t\n\r\x{0c}]*(?:(?:\x{27}[^\x{27}\\\r\n]*\x{27}|"[^"\\\r\n]*")(?:[ \t\n\r\x{0c}]*,[ \t\n\r\x{0c}]*(?:\x{27}[^\x{27}\\\r\n]*\x{27}|"[^"\\\r\n]*"))*(?:[ \t\n\r\x{0c}]*,)?)?[ \t\n\r\x{0c}]*\][\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]*$')  -- a Python list
      THEN item_read(REGEXP_EXTRACT(v, r'^[\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]*\[[ \t\n\r\x{0c}]*(?:(?:"[\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]*"|\x{27}[\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]*\x{27}|null)[ \t\n\r\x{0c}]*,[ \t\n\r\x{0c}]*)*("(?:[^"\\]|\\.)*(?:[^"\\\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]|\\.)(?:[^"\\]|\\.)*"|\x{27}[^\x{27}\\\r\n]*[^\x{27}\\\t-\r\x{1c}-\x{1f}\x{85}\p{Z}][^\x{27}\\\r\n]*\x{27}|-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)'))
    ELSE v
  END
);

-- read_value returns a value as read, with section 1's fixes in order: unlisted; then it removes control characters,
-- zero-width characters and BOMs, and makes each run of tabs and line breaks one space; then it writes CHR(1) for a
-- null token; then the two number steps. Last, NULLIF makes CHR(1) missing. No other value holds CHR(1) by then, as
-- the controls are gone. null_regex is the regex that method.null_regex makes of [input] nulls, and it also matches a
-- value of spaces alone. The parameter isn't named nulls, a word BigQuery reserves.
CREATE OR REPLACE TEMP FUNCTION read_value(v STRING, numeric BOOL, null_regex STRING) RETURNS STRING AS (
  NULLIF(whole_number(cut_short_marked(REGEXP_REPLACE(REGEXP_REPLACE(REGEXP_REPLACE(unlisted(v),
    r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\x{200b}-\x{200d}\x{2060}\x{feff}]', ''), r'[\t\r\n]+', ' '),
    null_regex, CHR(1)), numeric), numeric), CHR(1))
);

-- ==================== 5. The steps that several files share ====================

-- digits_of removes what people write between digits, as in 03-1234-5678: spaces, hyphens, dashes, slashes, dots,
-- brackets and 〒. padded writes a one-digit part of a date with a leading zero, so 1990/1/2 becomes 1990/01/2: call it
-- twice.
CREATE OR REPLACE TEMP FUNCTION digits_of(v ANY TYPE) AS (
  REGEXP_REPLACE(nfkc(v), r'[\s\x{3000}\-\x{2010}-\x{2015}\x{2212}\x{30fc}/.()〒]', '')
);
CREATE OR REPLACE TEMP FUNCTION padded(v ANY TYPE) AS (
  REGEXP_REPLACE(v, r'([^0-9])([0-9])([^0-9]|$)', r'\10\2\3')
);

-- pairs_of returns the number of pairs that n records make, and shown_list a list as people read it.
CREATE OR REPLACE TEMP FUNCTION pairs_of(n INT64) AS (DIV(n * (n - 1), 2));
CREATE OR REPLACE TEMP FUNCTION shown_list(a ANY TYPE) AS (NULLIF(ARRAY_TO_STRING(a, ' | '), ''));
