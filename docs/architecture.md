[← README](../README.md) · [Guide](guide/01-entity-resolution-and-our-task.md)

# Architecture

nayose's method is SQL in BigQuery's dialect, one file per stage, in `nayose/sql/`. The files read from top to bottom.
BigQuery runs them as written. DuckDB, on a laptop or in CI, runs them after sqlglot translates them. A run is a set of
tables: a BigQuery dataset in prod, and a DuckDB database file here. Python does six things only:

- **the jobs** (`nayose/__main__.py`, `nayose/__init__.py`, `nayose/reporting.py`), which run each stage file's
  statements in order and write report.txt;
- **the method read** (`nayose/method.py`): the SQL files' statements, and config.toml's values as the SQL reads them;
- **the engines** (`nayose/engines.py`), which run the SQL: on BigQuery as written, on DuckDB translated;
- **the deploy's statements** (`nayose/procedures.py`): a stub of each job's procedure, the functions, and one
  procedure a job, made from the SQL;
- **EM** (`nayose/fit_model.py`), which learns the model from the counts the SQL leaves;
- **connected components** (`nayose/entities_of.py`), which make entities from people's decisions.

EM and connected components are Python UDFs on both engines. On BigQuery they run as python-3.11 with the standard
library only. Prod therefore runs the same SQL files that the tests run, and no Python outside BigQuery touches a
record there.
Why each method is the one chosen is in [the guide](guide/01-entity-resolution-and-our-task.md). What each stage
costs is in [performance](performance.md).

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

*The developer changes the SQL through a pull request, which GitHub Actions checks; Jenkins ships main to BigQuery
and starts the jobs the data owner asks for; reviewers decide a match table and give it back; DuckDB runs the same
SQL locally.*

| Who | Does | Uses |
|---|---|---|
| developer | changes the SQL or `config.toml`, measures the change on synthetic data, and opens a pull request | `python -m nayose`, `scripts/benchmark.py`, `scripts/estimate_cost.py` |
| data owner | starts a job in prod | Jenkins' `JOB` and `ARGS` ([operations](operations.md)) |
| reviewer | decides the pairs of a match table, in a BigQuery table or a Sheet | `matched`, `report.txt`; gives the decisions back to `decide` |
| DevOps team | applies the infrastructure and holds the credentials and the column mapping | `deploy/terraform/`, the secret `nayose-mapping` |
| downstream system | takes each record's entity | `gold` |

Design time never runs in prod: `scripts/generate.py` (synthetic records with known answers),
`scripts/benchmark.py` (quality and cost on them) and `scripts/estimate_cost.py` (what each statement bills).

## 2 · Components

```mermaid
flowchart TB
  cli["The jobs, here: nayose/__main__.py<br/>python -m nayose build, update, match, decide, lookup:<br/>a run's folder, its lock, the JSON printed, the exit code"]
  deploy["The deploy: deploy/<br/>deploy.py: stubs, functions and procedures · run.py: a job called<br/>compare_engines.py: BigQuery against DuckDB · Jenkinsfile · terraform/"]
  tools["Design time: scripts/<br/>synthetic data, the benchmark, the cost estimate"]
  stages["Stages and jobs: nayose/__init__.py, nayose/lookup.py<br/>records, fit, score, decide, match, build, update, lookup:<br/>each stage file run with its values"]
  reporting["report.txt: nayose/reporting.py<br/>report.sql run, then its tables on a page:<br/>no record's value in it"]
  engines["Engines: nayose/engines.py<br/>DuckDB: the SQL translated, the function twins<br/>BigQuery: the SQL as written, a session a job"]
  method["The method read: nayose/method.py<br/>stage_statements: a stage's statements, in order<br/>values_of: what each reads from config.toml"]
  procedures["Deploy: nayose/procedures.py<br/>stubs(), functions(), procedures(): the SQL as BigQuery's procedures,<br/>each condition decided or asked once"]
  udfs["Python UDFs: nayose/fit_model.py, nayose/plan_keys.py, nayose/entities_of.py<br/>fit_model: EM · plan_keys: the key plan · entities_of: connected components<br/>standard library only, BigQuery's python-3.11"]
  sql[("The method: nayose/sql/*.sql, mapping.sql<br/>functions, records, fit, score, decide, match, lookup, report")]
  values[("The values: nayose/config.toml<br/>a section a stage")]
  js[("The comparisons in JavaScript: nayose/comparisons.js")]
  cli -->|"calls"| stages
  cli -->|"report"| reporting
  deploy -->|"BigQuery"| engines
  deploy -->|"functions(), procedures()"| procedures
  deploy -->|"report_text"| reporting
  reporting -->|"runs report.sql"| stages
  tools -->|"build, on DuckDB"| stages
  stages -->|"statements, values"| method
  procedures -->|"statements, values"| method
  method -->|"reads"| sql
  method -->|"reads"| values
  stages -->|"runs each statement on"| engines
  engines -->|"registers"| udfs
  procedures -->|"embeds"| udfs
  procedures -->|"embeds"| js
```

*python -m nayose calls the stages and jobs in nayose/__init__.py, which take each stage's statements and values from
nayose/method.py and run them on an engine, and report.txt's code in nayose/reporting.py, which reads report.sql's
tables; the DuckDB engine registers the Python UDFs' twins. deploy/ makes the BigQuery functions and procedures from
the same statements and values (nayose/procedures.py), embedding the Python UDFs and the JavaScript comparisons. No
module imports one that imports it, and no call goes more than 10 deep: `tests/standards/test_code.py` holds both.*

| File | Holds |
|---|---|
| `nayose/__main__.py` | the jobs as a machine runs them here: the arguments, the run's folder, its lock, the JSON printed, the exit code |
| `nayose/__init__.py` | one function per stage and job (`records`, `fit`, `score`, `decide`, `match`, `build`, `update`), and `stage`, which runs a stage's statements in order |
| `nayose/method.py` | the method as files: `stage_statements` (a stage's statements), `values_of` (what each stage reads from `config.toml`), what a statement says of itself (`when`, `table_made`), and `check_mapping` |
| `nayose/reporting.py` | `report_text`: report.txt from report.sql's tables, with no record's value in it; on DuckDB, a build's sections for the keys (`report_keys`) and people's decisions by points (`report_reviewed`) |
| `nayose/engines.py` | `Engine` (the verbs an engine answers), and `DuckDB` and `BigQuery`, which answer them alike (`run`, `rows`, `value`, `frame`, `put`, `read_parquet`); the translation (`duckdb_sql`, `AVOID`) |
| `nayose/procedures.py` | the deploy's statements: `stubs` (a procedure a job that refuses until the deploy ends), `functions` (the comparisons, the hash, the Python UDFs) and `procedures` (each job's stages as one procedure: `in_dataset`, `folded`, `queried_once`) |
| `nayose/sql/*.sql` | the method. Each header says what the stage does, its cost, and the tables it reads and writes |
| `nayose/fit_model.py`, `nayose/plan_keys.py`, `nayose/entities_of.py` | `fit_model`, `plan_keys` and `entities_of`: pure functions, JSON in and JSON out |
| `nayose/comparisons.js` | the character-level comparisons as BigQuery runs them |
| `nayose/config.toml`, `nayose/mapping.sql` | the values, and the input's columns ([4](#4--values-and-columns)) |
| `deploy/` | `deploy.py`, `run.py`, `compare_engines.py`, the Jenkinsfile and the Terraform ([10](#10--on-bigquery)) |

## 3 · A run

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
  names --> records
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

*A box is a stage file, what it does and its cost; a cylinder, the run's tables it writes; a slanted box, a file read
or written. A solid arrow makes or reads; a dotted one gives values. A build runs records, fit, score, decide and
report; an update the same on a new batch; decide and match their own file alone.*

Every job runs `functions.sql` first. It holds the functions the other files call: the intake's `read_value`, the
comparisons (`gamma_*`, and the name's `name_score` then `name_level`; one level per pair) and the rules' fuzzy tests
(`near_*`). A stage passes its tables to the
next by name, and each file's header lists them. The costs below use these symbols: N records in the run, Δ in the
batch, L a value's length, n the fit's sample, K the comparisons (6), b the pairs a record's keys list, C the
candidates scored, P the pairs kept, F the fields, D the decisions and G the keys a record has (one a
generator, and L + 1 a deletion generator).

**records.sql · `O(Δ·L) + O(N)`.** The batch's rows go through `mapping.sql` and come out as fields. A row is set
aside (`set_aside`, with the reason) when it has no ID, is already in the run, or shares its ID with different content.
Each field is standardized by its chain: NFKC, kana folded, the address cut to its street. A name in a person
field and the company field is kept once: in the company field if it holds a written legal form, else in the person
fields. Where the file says whose record it is
(`PERSON_ORG_CODE`), the mapping fills that one's fields alone. A value held by
too many records and customers to be evidence is a placeholder, and the record reads it as missing. Placeholders are
counted over the run's records and the batch's together, which is the `O(N)` term. Finally the copies that the keys
and comparisons read are made.

**fit.sql · `O(n + P·K)` on the sample, `O(N + max_pairs·K)` on the file.** The model is Fellegi–Sunter, fitted
without labels, as Splink 5.0 fits it, with m smoothed by one match. The sample is whole postal areas (else names) by
hash, `fit_records` records, so the cost of learning does not grow with the file. λ comes from the file's pairs equal on
a name and a birth date or phone, beyond chance. m comes from EM sessions on the sample's pairs that share a phone,
then an address, a birth date and a name (`fit_model`). u is counted exactly where equality allows, from
how many records hold each value, and is sampled elsewhere. It is measured once on the sample and once on the file,
because in a bigger file a field agrees by chance less often. The `model` table gives each level its bits,
`log2(file_m / file_u)`.

**score.sql · `O(Δ·b + C·K·L²) + O(N·L)`.** The batch's records, and the run's records made again, are scored against
all of the run's.

1. The rules, in order, give the certain pairs (`rule_pairs`, in `batch_pairs`). A rule ignores a key value held by `oversized` records
   or more.
2. The 30 generators' keys list the pairs worth comparing (`every_key`). Some match a value exactly, some a value with
   one character deleted, and some a name's reading; every_phone's, each number of a phone list, its first and its
   other. A build's report.txt tries 6 keys more on the run (TRIAL KEYS, reporting.py's TRIALS).
3. The points (`level_bits`). A pair of the same name weighs by how many of the run's records hold it
   (`name_counts`): a name n records hold shares by chance (n − 1)/(named − 1) of the time, so the rarer, the more
   bits; weighed over the records, these u average to the level's. The key plan takes a name two records hold, the most
   the level gives.
4. The key plan (`key_plan`, `nayose/plan_keys.py`, a Python UDF as `fit_model` is). Each pattern of levels, one of each
   comparison, whose points reach `keep_from` at the run's size says what its pairs share for sure: `level_atoms`
   says what each level guarantees (an equal name is equal folded and read, one digit off is one deletion apart), and
   `generators` (`shares`) what two records sharing a generator's key share. Each pattern keeps its cheapest generator whose key its pairs surely
   share (the cost: the pairs its blocks hold with the batch), and the other generators list nothing in this job. A
   bigger run has a lower prior, so fewer patterns reach the floor, and a crowded field's own key (a birth date's, at
   a billion records) leaves its pairs to the keys pairing it with another field (`birth_postal`, `phone`). report.txt's
   COVERAGE shows the plan, and any pattern at the floor no key surely lists. A comparison whose agreeing levels all
   weigh 0 bits (m = u) lends no key its atoms, so no key is kept for it: on a file whose CIF is one a record, handed
   out in sequence, the CIF's deletion key listed 102M neighbours by chance (prod, 2026-12-09).
   Oversized blocks that hold the same records under two generators (a name's and its reading's, where names are
   written as read) are twins (`twins`): the first generator's block is gated once and lists their pairs once, with
   both bits in each pair's mask. Smaller blocks are not compared: their pairs listed twice are kept once.
5. The gate handles blocks of `oversized` records or more. Such a block is listed only if a sample of its pairs holds
   one at `search_floor` points or more (`gated`), because a block that big holds few true matches: a placeholder is
   read as missing and makes no key, so such a block is a crowded value its test let through (a dummy phone held by
   too few customers, say). A block of more than `largest_listed` records is never listed whole: it would make up to
   its size squared candidates.
6. The candidates: the pairs the keys list, and every pair of a listed oversized block that touches the batch (`cands`).
7. The scores: each kept pair gets its level of each comparison and its points (`points_of`). `scored` keeps every
   pair from `keep_from` points up, and every rule pair.

The key index is kept: a job makes the keys of its batch's records and of the records made again, and those join the index once the records made again have left it. It holds only the keys of the generators the build's plan kept (`planned_keys`): the build costs every generator from the keys it made, plans, and indexes the kept ones' keys alone; an update and a lookup make only theirs, and an update plans again among them, as its bigger run may need fewer. Reading the index for the blocks the batch's keys name is the `O(N·L)` term, a scan. Nothing merges here.

**decide.sql · `O(D + N)`**, then **report.sql · `O(N·F + C)`**: the entities ([6](#6--decisions)), then the run's
numbers for `report.txt` (temporary `report_*` tables, which the job prints from before it ends), with no record's value in them.

The run's tables, those that outlive a job. A table is one of them only if a later job or a person reads it; every
other table a job makes is temporary, and ends with the job's session. Besides these, `method` holds the fingerprint
every job after a build checks; on BigQuery, `looked_up` holds a lookup's answer, and `input` and `given` are the files a
job loads:

| Stage | Tables |
|---|---|
| records | `records` (a record a row: its fields, copies, `customer` and `batch`), `set_aside`, `placeholders` |
| fit | `compared` (a view: the columns the fit and the scores read of a record), `model`, `fit` (λ, sizes, notes, and `fitted`: the model whole, which an update scores with) |
| score | `rule_keys` and `every_key` (each record's keys: the index lookups read), `cands` (the last batch's candidates, each with its `generators`, which report.txt's KEYS reads), `scored` (each pair once: `id_l`, `id_r`, its levels, `points`, `match_probability`, `rule`, `generators`) |
| decide | `decisions` (every decision that changed its pair, with its `round`, the latest flagged), `gold` (each record's `entity` and `resolved_by`) |
| match | `matched` (on BigQuery; here the job writes it to a file) |

## 4 · Values and columns

The SQL text never changes between runs. What changes is given to it:

- **`nayose/config.toml`** holds the values, one section per stage file: thresholds, seeds, lists (legal forms,
  prefectures, kana folding) and sizes. The generators and the rules are lists in
  `score.sql` (`generators`, `rules`): deleting one's line there runs without it. `method.values_of` turns a section into the `@name` parameters a stage reads, together with the regexes built from the lists.
  `nayose.stage` gives each statement only the values it names, because BigQuery refuses a parameter that a statement
  does not read.
- **`nayose/mapping.sql`** maps the input's columns to the fields that `records.sql` reads. Each column is read
  through `read_value`, and each field is built from the first of its sources that is filled. Each deployment has its
  own mapping. Prod's is in Secret Manager as `nayose-mapping`, outside the repository. `config.toml` `[input]` lists
  the columns it reads, and a column the file lacks is read as missing.

`report.txt` names the method the run was built by: the fingerprint its build stored in `method`
(`procedures.fingerprint`), a hash of the stage files' and the mapping's code (their comments aside), of `config.toml`'s
values as the stages read them, and of the functions the deploy makes, so two reports show whether two runs ran the
same method.

## 5 · An update

A run grows by batches, and a build is its first batch. Every record carries its `batch` number, and `this_batch`
names the latest. An update (`nayose.update`) runs the build's stages on a new batch:

- **records**: the batch's records join the run's. A record already in the run is set aside, so a batch given twice
  adds nothing. Placeholders are counted again over all records, and a run's record holding a new placeholder is
  made again with that value read as missing. A batch that brings none reads no record to make again.
- **fit** doesn't run: the update scores with the model the build left (`model`, `fit`), as a saved model is
  reused. Only the prior follows the run's size. An exact level's u falls as the run grows, by about log2(1 + growth)
  bits, so a pair's points fall by about k·log2(1 + growth), k the exact levels it agrees on: 0.014 a level for a 1%
  batch. report.txt says to build again once the run has grown by `[fit] rebuild_after` (a tenth: 0.14 a level)
  since its build, which measures u on the run as it is. On generated data no true match was lost up to a tenth;
  at a quarter, 5 of 130 were.
- **score**: the keys of the batch and of the records made again join the key index. Only the pairs touching the batch or a record made again are scored, and added to `scored`. A record made again first leaves `scored` with its pairs, so they are scored again with its values as they are now: a dummy phone no longer counts as the phone agreeing. On BigQuery that DELETE bills `scored` whole, as the index's bill the index, and only an update that finds a new placeholder runs them.
- **decide**: the entities are made again.

An update costs `O(Δ·(L + b) + C_Δ·K·L²)`, plus `O(N)` scans of the run's records and keys.

## 6 · Decisions

Nothing merges by itself. The **match job** (`match.sql`, `O(C + P·F)`) lists the pairs at `@threshold` points or more,
less those whose latest decision is `no_match` and those whose records are one entity already (`gold`): deciding such
a pair again would change no entity, so each round lists only the pairs still open. The list is one table for people,
highest points first. Each row has
an empty `decision` and an empty `why`, both records' fields side by side, each comparison's level and bits, the
rule that joins the pair, the generators whose keys listed it, and whether it may be two people of one household. A
threshold below `keep_from` is refused, because the run keeps no pair below it.

The **decide job** (`decide.sql`, `O(D + N)`) reads that table back once it is filled in (`given`: `id_l`, `id_r`,
`decision`, and `why` where given). It refuses a decided row without both IDs, a decision other than `match` or
`no_match`, a pair decided both ways, and an ID that names no record. It stores each decision that changes its pair's
standing and flags each pair's latest. It then makes the entities again: connected components over the pairs whose
latest decision is `match` (`entities_of`), each entity named by its smallest ID. A–B and B–C make one entity even if
no one decided A–C. A later `no_match` parts what only that pair joined: the match table no longer lists a pair of
one entity, so that `no_match` is given in a file of its own, for the pair `decisions` holds as its latest `match`. A
record that no decision joins is an entity of its own.

## 7 · Lookups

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
statement that would change a run's table, so a lookup writes nothing. `lookup.sql` gives each entity from `[lookup] at_least` points up, or joined by a rule, with its best
record, its points, each comparison's level and the generators whose keys listed it. With no such entity, it gives
the closest record. It also reports, generator by generator, what was looked up and the gate's verdict on big blocks.
The cost is `O(G)` for its keys, plus `O(b + C·K·L²)`.

## 8 · Two engines

**BigQuery** runs the SQL as written, in one session per job, so the temporary tables die with the job. A statement
Python sends (a lookup's, the report's) names tables alone: the run's dataset is the session's default. A procedure
has no default dataset (BigQuery reads no `SET @@dataset_id` there), so the deploy names each of the run's tables in it
with its dataset (`procedures.in_dataset`), the job's temporary tables aside, and writes a `LIMIT`'s value as its
number, as BigQuery takes no variable there. Calls to the deploy's functions are qualified with
the dataset (`engines.CALLS`), and so are the method's own SQL functions, which the deploy made in the dataset
(`engines.OWN`): a statement that would make one again, Python's (a lookup's, the report's), isn't sent.
BigQuery reads a bare name as a `FROM` item before a column, so no column is read bare where an item of its name is
in scope (it would be the item's whole row), and no name is one of its reserved keywords; `tests/standards/test_code.py` holds
both.

**A statement that may not need to run** says when it does, in a comment: `-- when: <condition>`, a SQL condition
on the job's values and tables, on a `--` line of its leading comments (one within a `/* */` comment is that
comment's text). `nayose.stage` asks the engine and skips the statement where it is false. The deploy makes it the
procedure's `IF <condition> THEN … END IF`, and each `@name` the procedure's variable `v_name`, in the code and its
`--` comments but never in a string. A condition on a value the procedure declares TRUE or FALSE (`@given`, FALSE for
a build's and an update's decide stage; `@lookup`, FALSE in every procedure) is decided as the deploy makes it
(`procedures.folded`): the statement is there without its `IF`, or not there at all, as BigQuery runs every other
condition as a query of its own. So a condition that `IF`s ask again, or ask as `NOT` it, is asked once into a
variable where nothing between its first `IF` and its last writes a table it reads (`procedures.queried_once`). BigQuery bills a statement's scans whatever its result, so a
statement that isn't run is the only one that bills nothing.

**DuckDB** runs the SQL after `duckdb_sql` translates it (sqlglot, BigQuery to DuckDB, cached per statement). Some
forms would translate into another result, and `avoided` refuses each one by name, saying what to write instead:

| Refused | Because | Written instead |
|---|---|---|
| `COUNTIF` | DuckDB's gives NULL where every test is NULL, BigQuery's 0 | `COUNT(CASE WHEN … THEN 1 END)` |
| `GROUP BY ALL` | it comes back as a column named ALL | the columns named |
| `EDIT_DISTANCE` | DuckDB's Levenshtein counts bytes | `cl_levenshtein_cut` |
| `NORMALIZE` | DuckDB has no NFKC | `nfkc(x)` |
| `CONCAT_WS` | its NULLs translate otherwise | `ARRAY_TO_STRING([…], sep)` |
| `UNPIVOT` | translated, it loses rows | one `SELECT` per column, `UNION ALL` |
| a decimal literal | BigQuery reads FLOAT64, DuckDB DECIMAL | `CAST(1.5 AS FLOAT64)` |

Where sqlglot's translation answers otherwise, `as_bigquery` rewrites the node to keep BigQuery's answer. This covers
`DIV`, an `ANY TYPE` parameter, `UNNEST … WITH OFFSET` counted from 0, `array[OFFSET(i)]` with a computed `i`, and
`REGEXP_EXTRACT`'s group and its NULL on no match. A node it replaces has its arguments translated first, as
sqlglot's transform goes into no node it replaced.

**The function twins.** The SQL calls each function by one name, and each engine supplies its own version:

| Function | BigQuery (the deploy's, `functions`) | DuckDB (`DuckDB.__init__`) |
|---|---|---|
| `cl_levenshtein_cut` | SQL UDF over `EDIT_DISTANCE`, in characters (`BUILT_IN`; the staging smoke test checks it) | DuckDB's own where both strings are a byte a character, else rapidfuzz |
| `cl_jaro_winkler_cut`, `cl_damerau_levenshtein_cut`, `cl_hamming_cut` | JavaScript UDFs (`comparisons.js`) | DuckDB's own where both strings are a byte a character, else rapidfuzz; Jaro–Winkler as float32 |
| `er_hash` (every draw and order by hash) | SQL UDF: MD5's first 15 hex digits as INT64 | a macro, the same |
| `first_item` (the mapping's list columns) | SQL UDF: the first item that isn't NULL, by `UNNEST … WITH OFFSET` | a macro over `list_any_value`, vectorized: a subquery a row, as BigQuery's, would make DuckDB hold every row's columns once for each list |
| `row_hash` (`set_aside`'s rows identical in every column) | SQL UDF: `FARM_FINGERPRINT` of the row's JSON | a macro over `hash` of the row: no JSON string a row. It is one for a NULL list, `[]` and `[NULL]`, as a BigQuery table holds no NULL array and the mapping reads all three as missing. Each engine's own hash, compared within a run only |
| `nfkc` | `NORMALIZE(x, NFKC)` | Arrow's `utf8_normalize` |
| `fit_model` | Python UDF, `fit_model.py` | `fit_model.fit` |
| `plan_keys` | Python UDF, `plan_keys.py` | `plan_keys.plan` |
| `entities_of` | Python UDF, `entities_of.py` | `entities_of.of` |

`tests/unit/test_functions.py` runs the JavaScript in V8 against the DuckDB twins, score for score.
`tests/standards/test_code.py` checks that every stage file parses as BigQuery SQL and translates.

## 9 · The jobs here

`python -m nayose build | update | match | decide | lookup --out FOLDER` runs a job on DuckDB. A run is a folder:

| File | Holds |
|---|---|
| `run.duckdb` | the run's tables ([3](#3--a-run)) |
| `report.txt` | after a build or an update: the run on one page with no record's value in it, to send when asking for help |
| `matched/points-<t>.parquet` | a match table at threshold `t` (or the file `--into` names) |
| `.lock` | the writers' lock |

### The run's folder

A job that writes (build, update, decide) takes the folder's lock, an OS lock that the system releases if the process
dies. It works on a copy, `run.duckdb.new` (a build starts from an empty one), and renames the copy over `run.duckdb`
once done. A run is therefore never half written, and a job that fails leaves the run as it was. A job that reads
(match, lookup) never waits and writes nothing back: match works on a copy of the run, a lookup on the run itself, read-only (on a copy on Windows, where an open file can't be replaced). `build --overwrite`
replaces the run and keeps people's decisions. An update with nothing new changes nothing and says `added: 0`.

Each job prints one JSON object on stdout, and one JSON line on stderr as each stage ends. In a terminal, a build and
an update also keep a progress line on stderr (`__main__.Progress`): the share done, the time so far and the time
left, and the statement running. Each statement weighs the seconds it took the last time the job ran in the folder
(`timings.json`), else a profile of a 1.27M-record build; the time left is the weight left at the job's own pace, and
DuckDB's own progress of a running statement, where it gives one. The exit code is 0 on
success. It is 2 for a mistake people fix, where the JSON says what is wrong and how to fix it, including a refusal
raised by the SQL. It is 75 when another job is writing the run, so try again later. `--compute memory_limit=8GB
threads=4` sets DuckDB's limits for one build or update.

## 10 · On BigQuery

In prod, the run is one dataset in each project, Terraform's `dataset` (`nayose` by default, Jenkins'
`NAYOSE_DATASET`), and nothing changes it by hand.

- **`deploy/deploy.py PROJECT.DATASET [--mapping FILE] [--sql DIR]`** first makes a stub of each job's procedure
  (`procedures.stubs`), which refuses ("deploy: the last deploy did not finish; deploy again"). Then it makes the
  dataset's functions (`procedures.functions`). Last, in the stubs' place, it makes the
  method's own SQL functions (each file's `CREATE TEMP FUNCTION`, made persistent) and one procedure per job
  (`procedures.procedures`): `build`, `decide` and `match`. A procedure holds its stages' statements in
  order, with the deployment's mapping. Each value they read is `DECLARE`d at its top from `config.toml`, so a change
  of values reaches prod only by a deploy. `build(TRUE)` drops the run's tables first and keeps `decisions`;
  `build(FALSE)` is the update: no table dropped and no fit, the fingerprint checked. `match` takes its threshold
  as an argument. Every statement is `CREATE OR REPLACE`, so a deploy can be run again, and one stopped
  partway leaves every job refusing. `--sql DIR` sends nothing: it writes `deploy.sql` to DIR,
  for the console ([console](console.md)).
- **`deploy/run.py PROJECT.DATASET JOB ARGS`** loads the job's input from Cloud Storage into `input` or `given` and
  `CALL`s the procedure. A build or an update given no file drops any `input` left and reads the table the mapping's
  `FROM` names. After a build or an update it prints `report.txt` from the `report_` tables. A job is all or nothing:
  it first marks the dataset (`job_running`) and clones each table the job writes, and a failed job is undone from
  the clones (`undo` undoes one whose process died, once its procedure has ended in BigQuery). The tables cloned are
  those the deployed procedure writes (`INFORMATION_SCHEMA.ROUTINES`) and those a file is loaded into, or every table
  where it finds no procedure or only a stub.
- **`deploy/compare_engines.py`** builds one generated file on BigQuery in staging and on DuckDB on the agent, and
  compares `scored` and `gold` row for row, and an edit distance on kanji.
- **`deploy/bigquery_check.py PROJECT`** runs every job on a BigQuery sandbox (a project without billing) and holds
  each table it keeps, each lookup's answer and each function to DuckDB's, with BigQuery's own measures of each
  statement ([operations](operations.md#checking-on-a-bigquery-sandbox)).
- **`deploy/Jenkinsfile`** runs the stages in order. Checks runs the lint and the tests. Staging deploys and runs the
  smoke test. Approve waits for a person in `APPROVERS`. Prod deploys the same commit with the secret
  `nayose-mapping`. A build with `JOB` set does only one thing: Run, one job in prod, archiving its `report.txt`. The
  deploy runs as `nayose-deployer`, and the jobs as `nayose-runtime`.
- **`deploy/terraform/`** describes one environment per project: the input bucket, the secret, the run's dataset and
  a sandbox dataset whose tables expire in a day, the two accounts with the least each needs, Workload Identity
  Federation for Jenkins, and the budget. The DevOps team applies it ([operations](operations.md)).

A lookup has no procedure: `nayose/lookup.py` sends its statements, each step in a session of its own, writing only
temporary tables ([7](#7--lookups)). `deploy/run.py`'s `lookup` writes the answer to the run's table `looked_up`.

The results are proven on DuckDB: `tests/functional/test_results.py` holds every job's tables to their recorded digests. The
deploy's statements are checked offline: `tests/functional/test_deploy.py` runs them against a client that records what it is
sent. On BigQuery itself, `deploy/bigquery_check.py` runs every job on a sandbox and finds each table the same as
DuckDB's; DML as BigQuery runs it is left to staging's smoke test, as a sandbox refuses DML.
