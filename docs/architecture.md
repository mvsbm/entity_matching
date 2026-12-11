[← README](../README.md) · [Guide](guide.md)

# Architecture

nayose's method is SQL in BigQuery's dialect, one file per stage, in `nayose/sql/`, and each file reads from top to
bottom. BigQuery runs it as written. DuckDB, on a PC or in CI, runs it after sqlglot translates it. A run is a set of
tables: a BigQuery dataset, or a DuckDB file. Python runs the statements in order, writes report.txt, and holds three
functions that SQL can't state simply: learning the model, planning the keys, and joining pairs into entities. BigQuery
runs those three as Python UDFs, so there no record leaves BigQuery.

Which file holds what, and which function calls which, is in the [README](../README.md#the-repository). Why each method
is the one chosen is in the [guide](guide.md), what each stage costs in [performance](performance.md), and how to deploy
and run it in [operations](operations.md).

## 1 · Context

```mermaid
flowchart TB
  developer(["Developer: changes the SQL or config.toml,<br/>measures it on synthetic data, opens a pull request"])
  owner(["Data owner: starts the jobs in prod"])
  reviewer(["Reviewer: decides a match table's pairs,<br/>in a BigQuery table or a Sheet"])
  devops(["DevOps team: applies deploy/terraform/,<br/>holds the credentials and the column mapping"])
  subgraph repo ["this repository"]
    nayose["nayose: the method as BigQuery SQL (nayose/sql/),<br/>its values (config.toml), the jobs, the deploy"]
  end
  github["GitHub Actions: every pull request,<br/>lint, the tests, the Terraform checked"]
  jenkins["Jenkins (deploy/Jenkinsfile): staging, smoke test,<br/>a person's approval, prod; then one job at a time"]
  bigquery[("BigQuery: a run is the dataset nayose,<br/>its tables, functions and procedures")]
  storage[("Cloud Storage and Secret Manager: the input files,<br/>the deployment's mapping.sql")]
  duckdb[("DuckDB: a laptop or CI,<br/>the same SQL translated; a run is a folder")]
  downstream["Downstream systems: each record's entity"]
  developer -->|"changes, by pull request"| nayose
  nayose -->|"is checked by"| github
  developer -->|"runs the jobs and the benchmark on"| duckdb
  nayose -->|"main is shipped by"| jenkins
  owner -->|"starts a job: JOB, ARGS"| jenkins
  devops -->|"sets up"| storage
  jenkins -->|"deploys to, calls: deploy.py, run.py"| bigquery
  bigquery -->|"loads input from"| storage
  jenkins -->|"reads the mapping from"| storage
  bigquery -->|"gives a match table to: matched"| reviewer
  reviewer -->|"gives decisions back to: decide"| bigquery
  bigquery -->|"gives: gold"| downstream
```

## 2 · A run

```mermaid
flowchart TB
  input[/"input: the batch's Parquet files (a build: the first batch)"/]
  mapping[/"mapping.sql: the input's columns as fields"/]
  values[/"config.toml: each stage's values"/]
  records["records.sql: set aside, standardize, a name in one field,<br/>read placeholders as missing, make the copies<br/>O(Δ·L) + O(N)"]
  fit["fit.sql + fit_model (fit_model.py): sample, λ, EM, u on the sample and the file;<br/>an update doesn't run it: it scores with the build's model<br/>O(n + P·K) + O(N + max_pairs·K)"]
  score["score.sql: rules, the generators' candidates, the gate on big blocks,<br/>the scores of the pairs touching the batch<br/>O(Δ·b + C·K·L²) + O(N·L)"]
  decide["decide.sql + entities_of (entities_of.py): decisions stored,<br/>entities by connected components<br/>O(D + N)"]
  report["report.sql: the run's numbers, no record's value<br/>O(N·F + C)"]
  match["match.sql (the match job): the pairs at a threshold,<br/>less those people said differ or joined<br/>O(C + P·F)"]
  t_records[("records · set_aside · placeholders")]
  t_fit[("compared · model · fit")]
  t_score[("rule_keys · every_key (the key index)<br/>cands · scored")]
  t_decide[("decisions · gold")]
  t_matched[("matched")]
  f_report[/"report.txt"/]
  f_matched[/"matched/points-#lt;t#gt;.parquet (on BigQuery: the table matched)"/]
  people(["people"])
  given[/"given: the match table, its decision filled in"/]
  input --> mapping
  mapping -->|"mapped"| records
  values -.-> records
  values -.-> fit
  values -.-> score
  records --> t_records
  t_records --> fit
  fit --> t_fit
  t_records --> score
  t_fit -->|"model, fit"| score
  score --> t_score
  t_score --> report
  t_records --> decide
  decide --> t_decide
  t_decide --> report
  report -->|"nayose.reporting.report_text"| f_report
  t_score -->|"scored"| match
  t_decide -->|"decisions"| match
  match --> t_matched
  t_matched --> f_matched
  f_matched --> people
  people --> given
  given --> decide
```

*A build runs records, fit, score, decide and report. An update runs the same on a new batch, but fit. `match` and
`decide` run their own file alone.*

Every job runs `functions.sql` first. It holds the functions the other files call: the intake's `read_value`, the
comparisons (`gamma_*`, and the name's `name_score` then `name_level`; one level per pair) and the rules' fuzzy tests
(`near_*`). A stage passes its tables to the next by name, and each file's header lists them. The symbols of the costs
are in [performance](performance.md#the-symbols).

**records.sql · `O(Δ·L) + O(N)`.** The batch's rows go through `mapping.sql` and come out as fields. A row is set
aside (`set_aside`, with the reason) when it has no ID, is already in the run, or shares its ID with different content.
Each field is standardized by its chain ([data](data.md#how-a-value-is-read)), and a name that a person field and the
company field both hold is kept once. A value held by too many records and customers to be evidence is a placeholder,
and the record reads it as missing. Placeholders are counted over the run's records and the batch's together, which is
the `O(N)` term. Finally the copies that the keys and comparisons read are made.

**fit.sql · `O(n + P·K)` on the sample, `O(N + max_pairs·K)` on the file.** The model is Fellegi–Sunter, fitted
without labels, as Splink 5.0 fits it, with m smoothed by one match. The sample is whole postal areas (else names) by
hash, `fit_records` records, so the cost of learning does not grow with the file. λ comes from the file's pairs equal on
a name and a birth date, or a name and a phone, beyond chance. m is the median of four EM sessions, on the sample's
pairs that share a phone, an address, a birth date and a name (`fit_model`). u is counted exactly where equality allows,
from how many records hold each value, and is sampled elsewhere. It is measured once on the sample and once on the
file, because in a bigger file a field agrees by chance less often. The `model` table gives each level its bits,
`log2(file_m / file_u)`.

**score.sql · `O(Δ·b + C·K·L²) + O(N·L)`.** The batch's records, and the run's records made again, are scored against
all of the run's.

1. The rules, in order, give the near-certain pairs. A rule ignores a key value held by `oversized` records or more.
2. The 30 generators' keys list the pairs worth comparing (`every_key`). Some match a value exactly, some a value with
   one character deleted, and some a name's reading; every_phone's, each number of a phone list, its first and its
   other. A build's report.txt tries 6 keys more on the run (TRIAL KEYS, reporting.py's TRIALS).
3. The points (`level_bits`). Two records of the same name get more bits the fewer records hold it (`name_counts`): by
   chance, a name that n records hold is shared (n − 1)/(named − 1) of the time.
4. The key plan (`key_plan`, `nayose/plan_keys.py`). A pattern is one level of each comparison, and only a pattern whose
   points reach `keep_from` matters.
   - `level_atoms` says what each level guarantees that two records share (an equal name is also equal folded), and
     `generators` (`shares`) what two records with the same key share. So the plan knows which generators surely list
     a pattern's pairs.
   - Each pattern keeps the cheapest of them, by the pairs its blocks hold with the batch. The other generators list
     nothing. report.txt's COVERAGE shows the plan, and any pattern no key surely lists.
   - A comparison whose agreeing levels weigh 0 bits keeps no key. A customer ID handed out in sequence, one a record,
     is such a one: its neighbours differ by a digit and mean nothing.
   - Oversized blocks that hold the same records under two generators are `twins`: they are gated once, and list
     their pairs once.
5. The gate handles blocks of `oversized` records or more. Such a block is listed only if a sample of its pairs holds
   one at `search_floor` points or more (`gated`), because a block that big holds few true matches. A block of more than
   `largest_listed` records is never listed: its pairs grow with the square of its size.
6. The candidates: the pairs the keys list, and every pair of a listed oversized block that touches the batch (`cands`).
7. The scores: each kept pair gets its level of each comparison and its points (`points_of`). `scored` keeps every
   pair from `keep_from` points up, and every rule pair.

The key index (`rule_keys`, `every_key`) is kept for updates and lookups. It holds only the keys of the generators the
build's plan kept (`planned_keys`): an update and a lookup make only theirs. Reading the index for the blocks the
batch's keys name is the `O(N·L)` term, a scan. Nothing merges here.

**decide.sql · `O(D + N)`**, then **report.sql · `O(N·F + C)`**: the entities ([5](#5--decisions)), then the numbers
that `report.txt` prints, in temporary `report_*` tables with no record's value in them.

The tables that outlive a job are those a later job or a person reads. Every other table is temporary and ends with the
job's session. Besides these, `method` holds the fingerprint that every job after a build checks. On BigQuery,
`looked_up` holds a lookup's answer, and `input` and `given` are the files a job loads.

| Stage | Tables |
|---|---|
| records | `records` (a record a row: its fields, copies, `customer` and `batch`), `set_aside`, `placeholders` |
| fit | `compared` (a view: the columns the fit and the scores read of a record), `model`, `fit` (λ, sizes, notes, and `fitted`: the model whole, which an update scores with) |
| score | `rule_keys` and `every_key` (each record's keys: the index lookups read), `cands` (the last batch's candidates, each with its `generators`, which report.txt's KEYS reads), `scored` (each pair once: `id_l`, `id_r`, its levels, `points`, `match_probability`, `rule`, `generators`) |
| decide | `decisions` (every decision that changed its pair, with its `round`, the latest flagged), `gold` (each record's `entity` and `resolved_by`) |
| match | `matched` (on BigQuery; here the job writes it to a file) |

## 3 · Values and columns

The SQL text never changes between runs. What changes is given to it:

- **`nayose/config.toml`** holds the values, one section per stage file: thresholds, seeds, lists (legal forms,
  prefectures, kana folding) and sizes. `method.values_of` turns a section into the `@name` parameters a stage reads,
  with the regexes built from the lists. The generators and the rules are lists in `score.sql` (`generators`, `rules`):
  deleting one's line there runs without it.
- **`nayose/mapping.sql`** maps the input's columns to the fields that `records.sql` reads
  ([data](data.md#the-mapping-columns-to-fields)). A deployment may have its own.

`report.txt` names the method the run was built by: the fingerprint its build stored in `method`
(`procedures.fingerprint`), a hash of the stage files' and the mapping's code (their comments aside), of `config.toml`'s
values as the stages read them, and of the functions the deploy makes, so two reports show whether two runs ran the
same method.

## 4 · An update

A run grows by batches, and a build is its first batch. Every record carries its `batch` number, and `this_batch`
names the latest. An update (`nayose.update`) runs the build's stages on a new batch:

- **records**: the batch's records join the run's. A record already in the run is set aside, so a batch given twice
  adds nothing. Placeholders are counted again over all records, and a run's record holding a new placeholder is
  made again with that value read as missing. A batch that brings none reads no record to make again.
- **fit** doesn't run: the update scores with the model the build left (`model`, `fit`), as a saved model is
  reused. Only the prior follows the run's size. An exact level's u falls as the run grows, by about log2(1 + growth)
  bits, so a pair's points fall by about k·log2(1 + growth), k the exact levels it agrees on: 0.014 a level for a 1%
  batch. report.txt says to build again once the run has grown by `[fit] rebuild_after` (a tenth: 0.14 a level)
  since its build, which measures u on the run as it is.
- **score**: the keys of the batch and of the records made again join the key index. Only the pairs touching one of them
  are scored, and added to `scored`. A record made again first leaves `scored` with its pairs, so they are scored with
  its values as they are now: a dummy phone no longer counts as the phone agreeing. On BigQuery those DELETEs bill
  their tables whole, and only an update that finds a new placeholder runs them.
- **decide**: the entities are made again.

An update costs `O(Δ·(L + b) + C_Δ·K·L²)`, plus `O(N)` scans of the run's records and keys.

## 5 · Decisions

Nothing merges by itself. The **match job** (`match.sql`, `O(C + P·F)`) lists the pairs at `@threshold` points or more,
highest first, in one table for people ([data](data.md#the-match-table)). It leaves out the pairs whose latest decision
is `no_match` and those whose records are one entity already, so each round lists only what is still open.

The **decide job** (`decide.sql`, `O(D + N)`) reads that table back once people have filled it in, and refuses a wrong
one ([data](data.md#peoples-decisions)). It stores each decision that changes its pair's standing, then makes the
entities again: connected components over the pairs whose latest decision is `match` (`entities_of`), each entity named
by its smallest ID. A–B and B–C make one entity even if no one decided A–C. A later `no_match` parts what only that pair
joined. The match table no longer lists a pair of one entity, so that `no_match` is given in a file of its own.

## 6 · Lookups

A lookup (`nayose/lookup.py`, `lookup.sql`) answers which entities a record would join, as an update of that record
alone would score it. It reads what it touches, in three steps:

1. **Its keys,** made from it alone. A stored record (`--record`) gets a new batch number. Typed values or a file's
   rows go through `records.sql` with `@lookup`: the run's placeholders still apply, and the record adds none of its
   own.
2. **The run's key index,** read by those keys. `score.sql` keeps every record's keys as the run's tables `every_key`
   and `rule_keys`, clustered by key on BigQuery. Every record of its rule keys comes back, and of its blocks, but of
   an oversized block (`oversized` records or more) only the first 65 by hash: the gate's sample and one more, so the
   record asked about may rank anywhere. Such a block's whole size goes in `block_size`, which `key_blocks` takes
   for its count, so sizes and the gate's report stay exact. If the gate lists such a block, every pair of it is a
   candidate: the lookup reads the rest of it from the run's index and scores again.
3. **The record scored against those records alone,** read by ID, with their entities (`records` and `gold` are
   clustered by ID). `score.sql` scores every candidate, whatever its points, with the run's model as it stands. Its
   prior is read at the run's size: `@outside` counts the records the step doesn't hold.

Steps 1 and 3 run in temporary tables named like the run's, since a statement reads a temporary table before the
run's table of the same name. `engine.scratch` holds them in a transaction rolled back on DuckDB, and in a session
of their own on BigQuery. `lookup.TemporaryTables` makes every table a statement creates a temporary one, and refuses a
statement that would change a run's table, so a lookup writes nothing. `lookup.sql` then makes the answer
([data](data.md#a-lookups-answer)). On BigQuery a lookup has no procedure: Python sends its statements. The cost is
`O(G)` for its keys, plus `O(b + C·K·L²)`.

## 7 · Two engines

**BigQuery** runs the SQL as written, in one session per job, so the temporary tables die with the job. The deploy
(`deploy/deploy.py`) makes three procedures of it: `build(new_run)`, where `build(FALSE)` is an update,
`match(threshold)` and `decide()`. Each holds its stages' statements in order, with the deployment's mapping and
`config.toml`'s values declared at its top, so a change of either reaches a dataset only by a deploy. A procedure has no
default dataset, so the deploy names each of the run's tables with its dataset (`procedures.in_dataset`), and each
function it made (`engines.qualified`). BigQuery reads a bare name as a `FROM` item before a column, so no column is
read bare where an item of its name is in scope; `tests/standards/test_code.py` holds that.

**A statement that may not need to run** says when it does: `-- when: <condition>`, a SQL condition on the job's values
and tables, in the comment above it. `nayose.stage` asks the engine and skips the statement where it is false, and the
deploy makes it the procedure's `IF … THEN … END IF`. Skipping matters on BigQuery, which bills a statement's scans
whatever it returns. There a condition is a query too, so the deploy decides one that reads only a fixed value itself
(`procedures.folded`), and asks one that several statements share once (`procedures.queried_once`).

**DuckDB** runs the SQL after `duckdb_sql` translates it (sqlglot, BigQuery to DuckDB). Both engines must answer alike,
so a form whose translation answers otherwise is either refused by name, with what to write instead (`AVOID` in
`nayose/engines.py`: `COUNTIF`, `GROUP BY ALL`, `UNPIVOT`, a decimal literal and others), or rewritten to keep
BigQuery's answer (`as_bigquery`).

**The function twins.** The SQL calls each function by one name, and each engine has its own version:

| Function | BigQuery (`procedures.functions`) | DuckDB (`engines.DuckDB`) |
|---|---|---|
| `cl_levenshtein_cut` | its own `EDIT_DISTANCE` | its own where both strings are a byte a character, else rapidfuzz |
| `cl_jaro_winkler_cut`, `cl_damerau_levenshtein_cut`, `cl_hamming_cut` | JavaScript (`comparisons.js`) | the same |
| `er_hash` (every draw and order by hash) | MD5's first 15 hex digits as a number | the same, as a macro |
| `first_item` (a list column's first item that isn't NULL) | a subquery over `UNNEST … WITH OFFSET` | a macro over `list_any_value`: a subquery would hold every column once a list |
| `row_hash` (are two rows identical?) | `FARM_FINGERPRINT` of the row's JSON | `hash` of the row. The two differ, and each is compared within a run only |
| `nfkc` | `NORMALIZE(x, NFKC)` | Arrow's `utf8_normalize` |
| `fit_model`, `plan_keys`, `entities_of` | a Python UDF, its module whole | the same module's function |

**What proves it.** `tests/unit/test_functions.py` runs the JavaScript against DuckDB's twins, score for score.
`tests/functional/test_results.py` holds every job's tables to recorded digests, and `tests/functional/test_deploy.py`
runs the deploy's statements against a stand-in for BigQuery. On BigQuery itself, `deploy/compare_engines.py` (in
staging) and `deploy/bigquery_check.py` (on a free sandbox) hold a run's tables to DuckDB's
([operations](operations.md)).
