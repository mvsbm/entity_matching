[← README](../README.md) · [Guide](guide.md) · [Architecture](architecture.md)

# Data

This reference is for users and developers who need the format of nayose's data. It says what a run reads, what it
makes of the records, and what people give back. [The run's tables](#the-runs-tables) defines each table of a run
column by column, and the [architecture](architecture.md#data-model-and-lineage) shows which stage writes and reads
each table.

## The input

Where do the records come from? In the BigQuery console, the build reads the table `input_records`, which
`data/console/run.sql` makes from the external tables ([console guide](console.md#2-build-a-smoke-run)). On a PC,
`build` and `update` read Parquet files: a file, a folder of files or a quoted glob, joined by column name. There, text
that isn't UTF-8 is refused. In the planned Jenkins setup, the job loads Parquet files from the bucket's `in/` into the
table `input`.

`nayose/config.toml` `[input]`:

| Key | Holds |
|---|---|
| `id` | the column a record's ID is read from (`CONT_ID`) |
| `columns` | every column `mapping.sql` reads; one a file lacks is read as missing |
| `lists` | those of them that are lists (arrays) |
| `nulls` | the values that mean missing (`NULL`, `\N`, `N/A`, `-` …), spaces around them or not |

`nayose/config.toml` `[bigquery]` says where the run is on BigQuery, and which source tables `run.sql` reads.
`python deploy/deploy.py --write` writes the files that use these settings. A change here needs no new build, because
the run's fingerprint leaves this section out.

| Key | Holds |
|---|---|
| `project`, `dataset` | the project, and the one dataset that holds the source tables, the procedures and the run's tables |
| `location` | where the dataset is, and in the planned Jenkins setup the bucket too |
| `smoke_records` | how many IDs the smoke run of `run.sql` takes |
| `ids` | the source table that holds every record's ID, in the column `id` of `[input]` |
| `sources` | the other source tables, each with its `table` and `columns`. In a table with `order`, a record has several rows, and each column becomes a list. A table with `via` is joined through that table, on the column `on`. `dates` cuts a column to a date |
| `dataform_core_version` | the version of Dataform that `workflow_settings.yaml` names |

## The mapping: columns to fields

`nayose/mapping.sql` turns the input's columns into the fields the method reads. The columns have the names that the
source tables give them, on BigQuery and in a Parquet file. `nayose/config.toml` `[input]` says which of them are lists,
because a record can have several addresses, phones or customer numbers. A field takes the first of its columns that is
filled.

**Every item of a list is read.** Item n of each address column is one address, so the address as typed stands in only
for a standard address that the same item lacks. A list therefore keeps an empty item where an address lacks that
column. `data/console/run.sql` writes one as an empty text, and a Parquet file can hold NULL or an empty text. A plain
value of a list column is read as a list of that one item. The last four digits of a phone stand in only for a record
that has no whole number, because many customers share them.

| Field | Columns, in order |
|---|---|
| `person_name` | FULL_NAME_KANA, O_PERSON_NAME_KANA, LAST_NAME_KANA and GIVEN_NAME_KANA joined, NYS_CNV_P_NAME_KANA |
| `given_name` | GIVEN_NAME_KANA |
| `company_name` | NYS_CNV_O_NAME_KANA, ORG_NAME_KANA |
| `address` | STD_ADDRESS, ORIGINAL_ADDRESS |
| `address_code` | SOURCE_ADDR_CD |
| `postal_code` | POST_CD, POST_CD_KANA |
| `phone` | PHONE_NUM, the whole number, then PHONE_NUM_4, its last four digits |
| `customer_number` | CIF_ID |
| `birth_date` | BIRTH_DT |

**PERSON_ORG_CODE says whose name it is,** so that one name never counts twice, as a person's and as a company's:

| Code | `person_name` | `company_name` |
|---|---|---|
| 1, a person | its columns above, then NYS_CNV_O_NAME_KANA and ORG_NAME_KANA if those are empty | none |
| 2, an organization | none, nor `given_name` | NYS_CNV_O_NAME_KANA, ORG_NAME_KANA, FULL_NAME_KANA, NYS_CNV_P_NAME_KANA, O_PERSON_NAME_KANA |
| neither | its columns above | its columns above, but NYS_CNV_P_NAME_KANA first where no other person column is filled |

A record with neither code may still hold one name in both fields. It is kept once: in `company_name` if it has a
written legal form, else in the person fields.

**A mapping of your own** has the same form. For the console, `deploy/deploy.py --mapping FILE` builds it into
`deploy.sql` ([console guide](console.md#another-project-dataset-or-table)). On a PC, `NAYOSE_MAPPING` names its file.
In the planned Jenkins setup, the secret `nayose-mapping` holds it.

The mapping makes the temporary table `mapped`, with one row per item of a record's lists. The column `item` counts the
rows of a record from 0, and `items` says how many there are. A record without lists has one row. nayose checks the
mapping before anything runs (`check_mapping` in `nayose/method.py`), and its message says what to fix. The check
refuses a mapping that does any of these things:

- It makes a function, or a statement other than a query or a temporary table.
- It gives a temporary table the name of a table of the method.
- It holds a `#` comment. A comment starts with `--`, and a statement ends with a line that ends in `;`.
- It reads a list item by a bare number, such as `[1]`, because BigQuery counts from 0 there.

The repository's mapping also keeps two forms that the check does not test. It reads each column through
`read_value(column, numeric, @nulls)`, and it casts a column that isn't text first. It takes an item of a list column
with `column[SAFE_OFFSET(item)]`.

## How a value is read

`read_value` (`nayose/sql/definitions.sql`) fixes what loses nothing, in this order:

- **damaged:** a value holding U+FFFD (bytes decoded wrong upstream) is missing;
- **lists:** `["8700848"]`, `['大分市']` or `[0708612]` give their first filled item; with none filled, the value is
  missing;
- **controls:** control characters, zero-width characters and BOMs are removed, and tabs and line breaks become one
  space;
- **null tokens:** one of `[input] nulls`, or spaces alone (any width), is missing;
- **numbers:** in a numeric column, `12345.0` is read as `12345`; one cut short in E notation (`1.23E+11`: its digits
  are gone) is missing.

Then `records.sql` (section 2) standardizes each field by the steps that suit it. These are NFKC, hiragana written as
katakana, a time of day after a birth date removed, its one-digit parts padded (1990/1/2 reads 19900102), and spaces and
separators dropped. The copies that keys and comparisons read also have legal forms cut off and kana folded. A value
left empty is missing.

## What is set aside

Rows that can't be resolved are kept apart, in the table `set_aside`, as given and each with its `reason`:

- a record without an ID;
- a record whose ID is already in the run, so a batch given twice adds nothing;
- every record of an ID that holds different content, because the run can't tell which is right. Rows that differ only
  in columns the mapping doesn't read are one record.

The table holds the latest batch's. An update whose every record is already in the run exits 0 with `added: 0`. One that
has no new record for any other reason is refused.

## Dummy values

A **dummy value** is held by too many records to be one customer's, such as a dummy phone. nayose reads it as missing
(`records.sql`, section 3). For `person_name`, `company_name`, `address_code`, `address`, `phone` and `birth_date`, a
value is a dummy value when all three of these hold:

- At least `dummy_min` records hold it (64), wherever their lists hold it, or `spread` (10) times the field's records
  per value if that is more.
- At least `crowd` (64) customers hold it, counted by customer number, else by record ID.
- Its own pairs outnumber those of all the field's values that fail either test above, taken together.

A customer number is a dummy value when it passes the first test alone.

Dummy values stay with the run (the table `dummy_values`). An update counts them as a build of the same records would.
A dummy value of the run stays one, even where a new build would no longer find it. When a value becomes a dummy value,
each record of the run that holds it is made again without it, and its pairs are scored again. The section SUMMARY of
report.txt notes the dummy values of each field.

## The run's answer: `entities`

The table `entities` gives each record its entity: `id`, and `entity`, which is the smallest ID of the entity's records.
A record that no decision joins is an entity alone.

## The open pairs

`python -m nayose match --threshold T` writes `matched/points-T.parquet`; on BigQuery it is the table `open_pairs`. It
holds the pairs at T points or more, the highest first, but those already called `no_match` and those that are one
entity already. People fill in `decision`, and `why` if they like; its other columns are in
[`open_pairs`](#open_pairs).

## People's decisions

A Parquet file with `id_l`, `id_r`, `decision` (`match` or `no_match`) and, optionally, `why`: a table of open pairs
filled in is one. A row without a decision is skipped. The file is refused for:

- a decided row without both IDs;
- rows given, but none decided;
- a decision other than `match` or `no_match`;
- a pair decided both ways;
- an ID that names no record of the run, for example `151` for `0000000151`.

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
| `checked` | for each kind of key and rule: the records its keys found (`in_blocks`), `why` none, and the big blocks it sampled (`oversized`) |

Each entity has its `entity`, its best `record`, `points`, `likely` and `rule`. It also has the kinds of key that found
it (`found_by`), the agreement in words (`evidence`), how many of its `records` were compared, and its fields (`shown`).
With `--file`, `records` has a row for each entity found for each record asked about.

## The run's tables

Every table a run holds after a job, and the open pairs. `tests/functional/test_jobs.py` builds a run and fails where
this section and the run differ: in the tables, their columns, their types or their keys. The test builds on DuckDB, and
it maps DuckDB's types to BigQuery's.
`tests/standards/test_code.py` holds the clustering to the SQL. DuckDB holds the same columns, and clusters none.

| Table | One row per | Key | Clustered by |
|---|---|---|---|
| [`records`](#records) | record of the run | `id` | `id` |
| [`set_aside`](#set_aside) | row of the latest batch that was set aside | | |
| [`dummy_values`](#dummy_values) | value read as missing | `field`, `value` | |
| [`run_facts`](#run_facts), a view | value of a record's field | | |
| [`compared`](#compared), a view | record of the run | `id` | |
| [`model`](#model) | level of a comparison | `comparison`, `level` | |
| [`fit`](#fit) | build: one row | | |
| [`blocking_keys`](#blocking_keys) | key of a record | `kind`, `key`, `id` | `key` |
| [`chosen_keys`](#chosen_keys) | kind of key that the index holds | `kind` | |
| [`name_counts`](#name_counts) | name | `person_name` | `person_name` |
| [`scored_pairs`](#scored_pairs) | pair the run kept, of any batch | `id_l`, `id_r` | |
| [`decisions`](#decisions) | decision that changed its pair's standing | `id_l`, `id_r`, `round` | |
| [`entities`](#entities) | record of the run | `id` | `id` |
| [`method`](#method) | build: one row | | |
| [`open_pairs`](#open_pairs) | open pair at or above the threshold | `id_l`, `id_r` | |

In the console, the dataset also holds `input_records`, which `run.sql` makes, and `new_decisions`, which people load
and drop. In the planned Jenkins setup, `deploy/run.py` would add more tables to the dataset. These are the tables that
a job loads its files into (`input`, `new_decisions`), and its mark and clones while it runs (`job_running`,
`before__<table>`). They also include a lookup's answers (`looked_up`: `asked`, `asked_at` and `answer` as JSON).
[Operations](operations.md#running-a-job-in-prod) says when each comes and goes.

### `records`

As `records.sql` leaves it: each fact in one form, a dummy value read as missing, and the forms that keys and
comparisons read.

| Column | Type | Holds |
|---|---|---|
| `id` | STRING | the record's ID, read from `[input] id` |
| `person_name`, `given_name`, `company_name` | STRING | the names, as the mapping fills them, in one form |
| `birth_date` | STRING | the birth date as YYYYMMDD |
| `addresses`, `address_codes`, `postal_codes`, `phones`, `customer_numbers` | ARRAY of STRING | every different value that the record holds of the field, in the order of its list |
| `streets` | ARRAY of STRING | each address in NFKC, 丁目, 番地 and 号 as hyphens, cut after its number, without spaces or prefecture |
| `address_starts` | ARRAY of STRING | the first three characters of each street |
| `name_folded`, `given_name_folded` | STRING | the name with its kana folded (`config.toml`'s folding) |
| `name_reading` | STRING | the folded name with its long vowels written one way (オオ as オウ, エエ as エイ) |
| `name_one_byte` | STRING | where the folded name is katakana alone: one byte per character, what DuckDB's own distances count |
| `name_letters_lo`, `name_letters_hi` | INT64 | the katakana the name holds, as two bit masks: a bound on two names' Jaro–Winkler that costs no function call |
| `company_folded` | STRING | the company name in NFKC, its legal form cut off, its kana folded |
| `customer` | STRING | who the record counts as where dummy values count customers: `c` and its customer number, else `r` and its ID |
| `batch` | INT64 | the batch that brought it: 0 for the build |

### `set_aside`

The latest batch's rows that can't be resolved ([what is set aside](#what-is-set-aside)): each of the input's columns,
as given, and

| Column | Type | Holds |
|---|---|---|
| `reason` | STRING | `no ID`, `already in the run` or `the same ID with different content` |

### `dummy_values`

| Column | Type | Holds |
|---|---|---|
| `field` | STRING | the field: `person_name`, `company_name`, `address_code`, `address`, `phone`, `birth_date` or `customer_number` |
| `value` | STRING | a value read as missing ([dummy values](#dummy-values)) |
| `n` | INT64 | the records that hold it |
| `batch` | INT64 | the batch that brought it |

### `run_facts`

A view: the values of `records`, one per row, which an update counts for dummy values.

| Column | Type | Holds |
|---|---|---|
| `id`, `field`, `value` | STRING | a record's ID, a field and one of its values |
| `place` | INT64 | the value's place in the record's list, from 0 |
| `customer` | STRING | as in [`records`](#records) |

### `compared`

A view: the columns of `records` that the model and the scores read, so that BigQuery bills these alone. Each is as in
[`records`](#records).

| Column | Type | Holds |
|---|---|---|
| `id`, `person_name`, `name_folded`, `name_reading`, `name_one_byte`, `given_name_folded`, `company_folded`, `birth_date` | STRING | the record's single values |
| `name_letters_lo`, `name_letters_hi` | INT64 | the name's letters |
| `address_codes`, `streets`, `postal_codes`, `phones`, `customer_numbers` | ARRAY of STRING | the lists |

### `model`

A missing side (level −1) has no row: it weighs 0 bits.

| Column | Type | Holds |
|---|---|---|
| `comparison` | STRING | `name`, `company`, `address`, `phone`, `customer number` or `birth date` |
| `level` | INT64 | the level, from the highest down to 0, which is different |
| `kind` | STRING | `equal` (an equality alone), `close` (a distance or a similarity) or `different` |
| `words` | STRING | the level as people read it, such as `one digit apart` |
| `m`, `u` | FLOAT64 | how often the level occurs for one customer, and by chance, on the sample |
| `file_m`, `file_u` | FLOAT64 | the same on the file the build scored |
| `bits` | FLOAT64 | the level's weight, log₂(file_m / file_u), which a pair's points add |

### `fit`

The build's model as a whole, which an update scores with.

| Column | Type | Holds |
|---|---|---|
| `probability` | FLOAT64 | λ: how likely two records drawn at random are one customer |
| `fit_records` | INT64 | the sample's records |
| `records` | INT64 | the run's records when the model was learned |
| `prior_bits` | FLOAT64 | the prior in bits at that size |
| `notes`, `fitted` | STRING | as JSON: the notes report.txt reads; fit_model's whole answer |

### `blocking_keys`

The index that updates and lookups read by key.

| Column | Type | Holds |
|---|---|---|
| `kind` | INT64 | the kind of key, by its place in `key_kinds()` of `definitions.sql`, from 0. A strict rule is 100 and its place in `strict_rules()` |
| `key` | INT64 | the key of the record, as `key_hash` of its text |
| `id` | STRING | the record's ID |

### `chosen_keys`

| Column | Type | Holds |
|---|---|---|
| `kind` | INT64 | a kind of key that the index holds: updates and lookups make only these keys |
| `lists` | BOOL | whether the build's key plan kept it, so that builds and updates list pairs by it. The others are there for a lookup by a name, a company, a birth date or a phone alone |

### `name_counts`

| Column | Type | Holds |
|---|---|---|
| `person_name` | STRING | a name |
| `n` | INT64 | the records that hold it: the rarer, the more bits two records of that name get |

### `scored_pairs`

| Column | Type | Holds |
|---|---|---|
| `id_l`, `id_r` | STRING | the pair's IDs, the lower first |
| `points` | FLOAT64 | its log₂ odds of being one customer. As a probability, that is 2^points / (1 + 2^points) |
| `agreement` | ARRAY of INT64 | its level in each comparison, in the order of `comparisons()`: name, company, address, phone, customer number, birth date. −1 where a side is missing |
| `found_by` | STRING | the kinds of key that listed it, joined by a comma |
| `rule` | STRING | the first strict rule that finds it, if one does |

### `decisions`

A build keeps it ([people's decisions](#peoples-decisions)).

| Column | Type | Holds |
|---|---|---|
| `id_l`, `id_r` | STRING | the pair's IDs, the lower first |
| `decision` | STRING | `match` or `no_match` |
| `why` | STRING | the reason people gave, if any |
| `round` | INT64 | the call of the decide job that stored it |
| `latest` | BOOL | whether it is the pair's latest decision: its standing |

### `entities`

The run's answer ([entities](#the-runs-answer-entities)).

| Column | Type | Holds |
|---|---|---|
| `id` | STRING | the record's ID |
| `entity` | STRING | its entity, named by the smallest ID of its records |

### `method`

| Column | Type | Holds |
|---|---|---|
| `fingerprint` | STRING | the hash of the method that built the run, which every later job checks (`procedures.fingerprint`) |

### `open_pairs`

A Parquet file on a PC, a table on BigQuery ([the open pairs](#the-open-pairs)).

| Column | Type | Holds |
|---|---|---|
| `decision`, `why` | STRING | empty, for people to fill in |
| `id_l`, `id_r` | STRING | the pair's IDs, the lower first |
| `points` | FLOAT64 | as in [`scored_pairs`](#scored_pairs) |
| `evidence` | STRING | the pair's agreement in words, each level with the points it adds: `name: the same +15.7 · phone: one digit apart +3.7` |
| `rule` | STRING | the first strict rule that finds it, if one does |
| `maybe_household` | BOOL | whether it may be two people of one household: a hint only, which changes no score |
| `person_name_l`, `person_name_r`, `given_name_l`, `given_name_r`, `company_name_l`, `company_name_r`, `address_l`, `address_r`, `address_code_l`, `address_code_r`, `postal_code_l`, `postal_code_r`, `phone_l`, `phone_r`, `customer_number_l`, `customer_number_r`, `birth_date_l`, `birth_date_r` | STRING | each record's fields, side by side. Of a field that a record can hold several values of, every value, with ` \| ` between them |

## Generated data

`scripts/generate.py` writes customers from `config/generator.toml` and the reference data, split by household into
`train`, `val` and `test`:

```
data/reference/*.parquet                 public names, companies and addresses (SOURCES.md), tracked
data/medallion/bronze/<split>.parquet    records as they arrive
data/labels/<split>.parquet              each record's entity and household
```

`--entities`, `--seed` and `--out DIR` write one unsplit `records.parquet` and `labels.parquet` instead. The tests and
the benchmark generate their own records.

A record can hold several phones, addresses and customer numbers. The setting `more` says how many a record holds beside
its current one, and the columns of these values are then lists.

The generator makes clear duplicates rare (`config/generator.toml`), and it prints how rare. Of its 11,950 true pairs
(41,578 entities, 52,115 records):

| They share | Share of the true pairs |
|---|---|
| the phone | 33.2% |
| the address code | 27.1% |
| the standard address | 9.9% |
| the exact name | 9.1% |
| the customer number | 2.3% |
| the birth date | 1.5% |
| enough for the plainest rules: the customer number and the name, or the name, address code and phone | 1.1% |
| nothing that the generator checks: no field equal (it doesn't check the birth date), and names that don't look alike | 11.3% |

nayose finds few of the last ones, because the two records share no checked field and their names don't look alike.
