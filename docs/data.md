[← README](../README.md) · [Guide](guide.md) · [Architecture](architecture.md)

# Data

What a run reads, what it makes of it, and what people give back. The method's own tables are in
[architecture](architecture.md).

## The input

Records as Parquet. On a PC, `build` and `update` take a file, a folder of them or a quoted glob, joined by column name.
On BigQuery, the records are files in the bucket's `in/`, loaded into the table `input`, or, given no file, the table
the mapping's `FROM` names. Text that isn't UTF-8 is refused.

`nayose/config.toml` `[input]`:

| Key | Holds |
|---|---|
| `id` | the column a record's ID is read from (`CONT_ID`) |
| `columns` | every column `mapping.sql` reads; one a file lacks is read as missing |
| `lists` | those of them that are lists (arrays) |
| `nulls` | the values that mean missing (`NULL`, `\N`, `N/A`, `-` …), spaces around them or not |

## The mapping: columns to fields

`nayose/mapping.sql` turns the input's columns into the fields the method reads. It reads two inputs alike: the real
file, a wide table whose related tables' columns are lists, and the generated data, whose columns are plain. A field
takes the first of its columns that is filled:

| Field | The real file's columns (a list: its first item), then the generated data's |
|---|---|
| `full_name` | FULL_NAME_KANA |
| `person_name` | FULL_NAME_KANA, O_PERSON_NAME_KANA, LAST_NAME_KANA and GIVEN_NAME_KANA joined, NYS_CNV_P_NAME_KANA |
| `given_name` | GIVEN_NAME_KANA |
| `company_name` | NYS_CNV_O_NAME_KANA, ORG_NAME_KANA |
| `any_name` | person_name's columns, then company_name's |
| `address` | STD_ADDRESS_ADDRESS, ORIGINAL_ADDRESS_ADDRESS; STD_ADDRESS, ORIGINAL_ADDRESS |
| `address_code` | SOURCE_ADDR_CD_ADDRESS; SOURCE_ADDR_CD |
| `postal_code` | POST_CD_ADDRESS, POST_CD_KANA_ADDRESS; POST_CD, POST_CD_KANA |
| `prefecture`, `city` | ADDRESS_ONE_ADDRESS, ADDRESS_TWO_ADDRESS; ADDRESS_ONE, ADDRESS_TWO |
| `town_code` | ADDR_CD_ADDRESS; ADDR_CD |
| `phone` | PHONE_NUM_PHONE, the whole number; PHONE_NUM_4, its last four digits |
| `other_phone` | PHONE_NUM_PHONE's last item, if it isn't the first |
| `customer_id` | CIF_ID_IDENTIFIER; CIF_ID |
| `birth_date` | BIRTH_DT; BIRTH_DATE |

**PERSON_ORG_CODE says whose name it is,** so that one name never counts twice, as a person's and as a company's:

| Code | `person_name` | `company_name` |
|---|---|---|
| 1, a person | its columns above, then NYS_CNV_O_NAME_KANA and ORG_NAME_KANA if those are empty | none |
| 2, an organization | none, nor `full_name` or `given_name` | NYS_CNV_O_NAME_KANA, ORG_NAME_KANA, FULL_NAME_KANA, NYS_CNV_P_NAME_KANA, O_PERSON_NAME_KANA |
| neither | its columns above | its columns above, but NYS_CNV_P_NAME_KANA first where no other person column is filled |

A record with neither code may still hold one name in both fields. It is kept once: in `company_name` if it has a
written legal form, else in the person fields.

**A mapping of your own** has the same form. On a PC, `NAYOSE_MAPPING` names its file; in prod it is the secret
`nayose-mapping`. nayose checks it before anything runs (`check_mapping` in `nayose/method.py`), and says what to fix:

- It makes the temporary table `mapped`, one row a record. It writes no other table and makes no function, and its
  temporary tables take names the method doesn't use.
- A statement ends with a line ending in `;`, and a comment starts with `--`.
- Each column is read through `read_value(column, numeric, @nulls)`, and one that isn't text is cast first.
- A list column is read through `first_item(column)`. A bare `[1]` is refused, as BigQuery counts it from 0.

## How a value is read

`read_value` (`nayose/sql/functions.sql`) fixes what loses nothing, in this order:

- **damaged:** a value holding U+FFFD (bytes decoded wrong upstream) is missing;
- **lists:** `["8700848"]`, `['大分市']` or `[0708612]` give their first filled item; with none filled, the value is
  missing;
- **controls:** control characters, zero-width characters and BOMs are removed, and tabs and line breaks become one
  space;
- **null tokens:** one of `[input] nulls`, or spaces alone (any width), is missing;
- **numbers:** in a numeric column, `12345.0` is read as `12345`; one cut short in E notation (`1.23E+11`: its digits
  are gone) is missing.

Each field is then standardized (`records.sql`, step 2), by the steps that suit it: NFKC, hiragana as katakana, a birth
date's one-digit parts padded (1990/1/2 reads 19900102), and spaces and separators dropped. The copies that keys and
comparisons read also have legal forms cut off and kana folded. A value left empty is missing.

## What is set aside

Rows that can't be resolved are kept apart, in the table `set_aside`, as given and each with its `reason`:

- a record without an ID;
- a record whose ID is already in the run, so a batch given twice adds nothing;
- every record of an ID that holds different content, because the run can't tell which is right. Rows that differ only
  in columns the mapping doesn't read are one record.

The table holds the latest batch's. An update whose every record is already in the run exits 0 with `added: 0`. One that
has no new record for any other reason is refused.

## Placeholders

A value held by too many records to be one entity's, such as a dummy phone, is read as missing (`records.sql`, step 4).
For `person_name`, `company_name`, `address_code`, `address`, `phone` and `birth_date`, a value is a placeholder when
all three of these hold:

- it is held by at least `placeholder_min` records (64), or by `spread` (10) times the field's records per value if that
  is more;
- it is held by at least `crowd` (64) customers, counted by customer ID, else by record ID;
- its own pairs outnumber those of all the field's values that fail either test above, taken together.

A `customer_id` value is one when it passes the first test alone.

Placeholders stay with the run (the table `placeholders`), and each update counts them again over all its records. A
record of the run that holds a value newly found to be one is made again without it, and its pairs are scored again.
report.txt's SUMMARY notes each field's.

## The run's answer: `gold`

The table `gold` gives each record its entity: `id`, `entity` (named by its smallest ID) and `resolved_by` (`review`
where people's decisions joined it). A record that no decision joins is an entity alone.

## The match table

`python -m nayose match --threshold T` writes `matched/points-T.parquet`; on BigQuery it is the table `matched`. It
holds the pairs at T points or more, the highest first, but those already called `no_match` and those that are one
entity already:

- `decision`, empty, for people to fill in, and `why`, for a reason if they like;
- `id_l` and `id_r`, `points`, `match_probability`, `rule` (the rule that finds the pair, if one does), `named` (a name
  was compared), `household` (it may be two people of one household: a label only) and `generators` (whose keys listed
  it);
- each record's fields side by side: `person_name_l`, `person_name_r`, and so on for `given_name`, `company_name`,
  `address_code`, `address`, `postal_code`, `phone`, `customer_id` and `birth_date`;
- each comparison's level and its bits: `name`, `name_bits`, then `company`, `address`, `phone`, `cif` and `birth`
  alike.

## People's decisions

A Parquet file with `id_l`, `id_r`, `decision` (`match` or `no_match`) and, optionally, `why`: a match table filled in
is one. A row without a decision is skipped. The file is refused for:

- a decided row without both IDs;
- rows given, but none decided;
- a decision other than `match` or `no_match`;
- a pair decided both ways;
- an ID that names no record of the run (a spreadsheet may have read `0000000151` as `151`).

The table `decisions` keeps each decision that changed its pair's standing, the latest flagged (`latest`), with its
`round`: one call of the decide job. It outlives a build. A decision on a record the run no longer holds joins nothing.

## A lookup's answer

`python -m nayose lookup` prints one JSON object:

| Key | Holds |
|---|---|
| `record` | the record as compared |
| `entities` | the entities of `[lookup] at_least` points or more, or joined by a rule: best first, `most` of them |
| `entities_total`, `candidates`, `likely` | the entities found, before `most` cut them; the records compared; the entities that are likely (`likely_from` points or more and a name compared, or a rule's) |
| `at_least` | the points asked for |
| `closest` | the nearest record, where no entity is shown |
| `checked` | for each generator and rule: the records its keys found (`in_blocks`), `why` none, and the `oversized` blocks it sampled |

Each entity has its `entity`, its best `record`, `points`, `likely`, `rule`, `generators`, each comparison's level
(`compared`), how many of its `records` were compared, and its fields (`shown`). With `--file`, `records` has a row for
each entity found for each record asked about.

## Generated data

`scripts/generate.py` writes customers from `config/generator.toml` and the reference data, split by household into
`train`, `val` and `test`:

```
data/reference/*.parquet                 public names, companies and addresses (SOURCES.md), tracked
data/medallion/bronze/<split>.parquet    records as they arrive
data/labels/<split>.parquet              each record's entity and household
```

`--entities`, `--seed` and `--out DIR` write one unsplit `records.parquet` and `labels.parquet` instead. Work on the
method never reads the `test` split. The tests and the benchmark generate their own.

Real data holds few clear duplicates, so the generator makes them rare, and prints how rare. Of its 11,950 true pairs
(40,000 entities, 52,115 records):

| They share | Share of the true pairs |
|---|---|
| the phone | 33.2% |
| the address code | 27.1% |
| the standard address | 9.9% |
| the exact name | 9.1% |
| the customer ID | 2.3% |
| the birth date | 1.5% |
| enough for the plainest rules: the customer ID and the name, or the name, address code and phone | 1.1% |
| nothing: no field equal, and names that don't look alike | 11.3% |

No method can find the last ones, so recall is read against the rest.
