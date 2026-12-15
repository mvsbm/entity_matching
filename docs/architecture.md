[← README](../README.md) · [Guide](guide.md) · [Data](data.md) · [Operations](operations.md)

# Architecture

nayose's design in the twelve chapters of [arc42](https://arc42.org), the common template for software architecture,
with [C4](https://c4model.com)'s views: the system in its context (level 1, chapter 3), its containers (level 2) and
their components (level 3, both in chapter 5), and the code (level 4: the README's
[call tree](../README.md#the-call-tree)). Every diagram is Mermaid, which GitHub draws.

Two views are held to the code by tests: the lineage (8.1) is what `tests/standards/test_code.py` finds in the SQL, and
each table's columns ([data](data.md#the-runs-tables)) and the entity–relationship diagram (8.1) are what
`tests/functional/test_jobs.py` finds in a run. A change that moves either fails until the doc moves with it. The other
diagrams are kept true by review.

## 1. Introduction and goals

nayose finds the records of one customer in a file of Japanese customer records, and gives each record its entity. It
scores pairs of records with a model learned without labels; people decide the pairs above a threshold they set; their
decisions make the entities. Nothing merges by itself, because joining two customers costs far more than missing a
duplicate. Why each step is the one chosen is in the [guide](guide.md).

**Quality goals**, the most important first:

| # | Goal | Here it means |
|---|---|---|
| 1 | Correctness | a higher score means a higher chance of one customer; no record joins another without a person's decision |
| 2 | Privacy | the records stay in BigQuery, or on the PC that holds them; report.txt holds counts, never a record's value |
| 3 | Reproducibility | BigQuery and DuckDB give the same tables from the same SQL; a run names the method that built it |
| 4 | Cost at scale | a few million customer records, measured in what BigQuery bills ([10](#10-quality-requirements)) |
| 5 | Understandability | one SQL file a stage, read top to bottom; as few files and as shallow calls as the tests allow |

**Stakeholders:**

| Who | Expects |
|---|---|
| Data owner | starts the jobs in prod, and gets each record's entity (`gold`) |
| Reviewer | a match table of the open pairs, best first, to decide |
| Developer | to change the SQL or `config.toml`, measure it on synthetic data, and ship it by pull request |
| DevOps team | the projects, credentials and column mapping set up once, every change by pull request |
| Downstream systems | each record's entity |

## 2. Constraints

| Constraint | Because | So |
|---|---|---|
| Prod runs on BigQuery alone, the model learned there | the records may not leave the platform | what SQL can't state simply runs as Python UDFs of Python 3.11's standard library ([ADR 1](#9-architecture-decisions)) |
| The same SQL runs on a Windows PC and in CI | people run real records on a PC, and CI has no BigQuery | DuckDB runs it, translated by sqlglot; a form DuckDB would answer otherwise is refused (8.3) |
| The repository is public | | it holds no project ID, company or record: `YOUR_PROJECT` stands for the project |
| No labels | real records carry no true answers | the model is learned without them (EM) |
| Three ways to run on BigQuery | teams use Jenkins, the console or Dataform | one generated SQL serves all three: `data/console/` ([ADR 9](#9-architecture-decisions)) |
| The code's rules | [CONTRIBUTING.md](../CONTRIBUTING.md) | one file a stage, every limit named, a budget of files, tests by kind |

## 3. Context and scope

C4 level 1: nayose and who and what it works with.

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

| Interface | In or out | Form | Defined in |
|---|---|---|---|
| Records | in | Parquet files in the bucket's `in/`, or the table the mapping's `FROM` names | [data](data.md#the-input) |
| Column mapping | in | `mapping.sql`; in prod, the secret `nayose-mapping` | [data](data.md#the-mapping-columns-to-fields) |
| Match table | out | the table `matched`; on a PC, a Parquet file | [data](data.md#matched) |
| Decisions | in | the match table, its `decision` filled in | [data](data.md#peoples-decisions) |
| Entities | out | the table `gold` | [data](data.md#gold) |
| Report | out | `report.txt`: counts alone | [operations](operations.md#running-a-job-in-prod) |
| Lookup | in, out | a record's ID or values; the entities it would join, as JSON | [data](data.md#a-lookups-answer) |

## 4. Solution strategy

| To | nayose | Explained in |
|---|---|---|
| find the few pairs worth comparing among billions | keys list candidates; a key plan keeps the cheapest keys that list every pair worth keeping; rules give the near-certain pairs; a gate samples oversized blocks | [guide 3](guide.md#3-find-the-pairs-worth-comparing), [4](guide.md#4-recognize-the-near-certain-pairs) |
| weigh evidence without labels | a Fellegi–Sunter model, learned by EM on a sample of fixed size | [guide 5](guide.md#5-weigh-the-evidence), [6](guide.md#6-learn-the-weights-without-labels) |
| never join two customers by mistake | people decide; entities are the connected components of their matches | [guide 7](guide.md#7-let-people-decide), [8](guide.md#8-make-the-entities) |
| keep one method on two engines | BigQuery's SQL is the source, translated for DuckDB and held to the same answers | [8.3](#83-two-engines) |
| keep a run current cheaply | the key index is kept, and an update scores only the pairs that touch its batch | [6.3](#63-an-update) |
| leave no run half made | one job at a time; a failed job is undone from clones | [6.2](#62-a-job-on-bigquery), [8.6](#86-errors-and-undo) |

## 5. Building block view

### 5.1 Containers

C4 level 2: what runs, and where.

```mermaid
flowchart TB
  owner(["Data owner"])
  reviewer(["Reviewer"])
  pcuser(["Someone with records on a PC"])
  subgraph cloud ["Google Cloud project: staging, and prod alike"]
    bucket[("Bucket [Cloud Storage]<br/>in/: the jobs' input files")]
    secret[("Secret [Secret Manager]<br/>nayose-mapping: prod's mapping.sql")]
    subgraph dataset ["Run [BigQuery dataset nayose]"]
      procedures["Procedures [SQL]<br/>build(new_run), match(threshold), decide()"]
      functions["Functions [SQL, JavaScript, Python UDFs]<br/>comparisons, fit_model, plan_keys, entities_of"]
      tables[("Tables<br/>records, scored, gold, decisions, ...")]
    end
  end
  jenkins["Pipeline [Jenkins: deploy/Jenkinsfile]<br/>Checks, Staging, Approve, Prod; Run"]
  deploy["Deploy [Python: deploy/deploy.py]<br/>stubs, functions, procedures"]
  runner["Job runner [Python: deploy/run.py]<br/>mark, clone, load, call, undo; lookups"]
  dataform["Workflow [Dataform: definitions/nayose.js]<br/>or by hand in the console: data/console/"]
  cli["Command line [Python: python -m nayose]<br/>build, update, match, decide, lookup"]
  folder[("Run [a folder: run.duckdb, report.txt, matched/]")]
  owner -->|"JOB, ARGS"| jenkins
  jenkins --> deploy
  jenkins --> runner
  deploy -->|"CREATE OR REPLACE"| procedures
  deploy -->|"CREATE OR REPLACE"| functions
  jenkins -->|"reads prod's mapping"| secret
  runner -->|"loads"| bucket
  runner -->|"CALL"| procedures
  dataform -->|"the same SQL"| procedures
  procedures --> functions
  procedures --> tables
  tables -->|"matched"| reviewer
  pcuser --> cli
  cli -->|"DuckDB, the same SQL translated"| folder
```

### 5.2 Components

C4 level 3: the parts of the repository, an arrow from a part to one it imports or reads (the main ones). The README's
[repository](../README.md#the-repository) table says what each file holds.

```mermaid
flowchart LR
  subgraph method ["the method"]
    sql["nayose/sql/*.sql<br/>one file a stage"]
    config["nayose/config.toml<br/>the values"]
    mapping["nayose/mapping.sql<br/>columns as fields"]
    udfs["fit_model.py, plan_keys.py, entities_of.py,<br/>comparisons.js: the functions SQL calls"]
  end
  subgraph core ["nayose/"]
    methodpy["method.py<br/>statements, values, the mapping checked"]
    engines["engines.py<br/>DuckDB and BigQuery, the translation"]
    procedures["procedures.py<br/>functions and procedures, the fingerprint"]
    jobs["__init__.py, __main__.py<br/>the jobs and the command line"]
    lookup["lookup.py<br/>one record looked up"]
    reporting["reporting.py<br/>report.txt"]
  end
  subgraph ship ["deploy/, definitions/, data/console/"]
    deploypy["deploy.py"]
    runpy["run.py"]
    checks["compare_engines.py,<br/>bigquery_check.py"]
    console["data/console/*.sql,<br/>definitions/nayose.js"]
  end
  methodpy --> sql
  methodpy --> config
  methodpy --> mapping
  engines --> methodpy
  engines --> udfs
  procedures --> methodpy
  procedures --> engines
  jobs --> methodpy
  jobs --> engines
  jobs --> procedures
  jobs --> lookup
  jobs --> reporting
  lookup --> engines
  reporting --> engines
  deploypy --> procedures
  deploypy -->|"--sql writes"| console
  runpy --> jobs
  runpy --> procedures
  checks --> runpy
  checks --> deploypy
```

### 5.3 Code

C4 level 4 is the README's [call tree](../README.md#the-call-tree): every function BigQuery runs, and what it calls.

## 6. Runtime view

### 6.1 A build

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

**decide.sql · `O(D + N)`**, then **report.sql · `O(N·F + C)`**: the entities ([6.4](#64-match-and-decide)), then the
numbers that `report.txt` prints, in temporary `report_*` tables with no record's value in them.

The tables that outlive a job are those a later job or a person reads; which stage writes and reads each is in
[8.1](#81-data-model-and-lineage). Every other table is temporary and ends with the job's session.

### 6.2 A job on BigQuery

Every job but a lookup is one call of a procedure, made all or nothing by `deploy/run.py`, as BigQuery takes no DDL in
a transaction ([ADR 8](#9-architecture-decisions)).

```mermaid
sequenceDiagram
  autonumber
  actor owner as Data owner
  participant jenkins as Jenkins (Run stage)
  participant run as deploy/run.py
  participant bq as BigQuery: the run's dataset
  owner->>jenkins: JOB, ARGS
  jenkins->>run: python deploy/run.py PROJECT.DATASET JOB ARGS
  run->>bq: is job_running there?
  alt another job's mark
    run-->>jenkins: exit 75: wait, or undo a job that died
  else no mark
    run->>bq: CREATE TABLE job_running (the mark: the job, its session, the dataset's tables)
    run->>bq: CREATE TABLE before__t CLONE t, for each table the job writes
    run->>bq: load the job's files into input (build, update) or given (decide)
    run->>bq: CALL build(TRUE), build(FALSE), match(threshold) or decide()
    alt the procedure succeeds
      run->>bq: rename the mark, drop input, given, the mark and the clones
      run-->>jenkins: report.txt (build, update), exit 0
    else it fails
      run->>bq: each table again from its clone, the tables it made dropped, the mark and clones dropped
      run-->>jenkins: one JSON line (error, fix), exit 1 or 2
    end
  end
```

A job whose process died leaves its mark: `deploy/run.py PROJECT.DATASET undo` puts the tables back once no query of its
session still runs. The exit codes and their fixes are in `deploy/run.py`'s docstring and
[operations](operations.md#running-a-job-in-prod). On a PC the same promise is kept another way (8.6).

### 6.3 An update

An update is the job of 6.2 calling `build(FALSE)`. A run grows by batches, and a build is its first batch. Every record
carries its `batch` number, and `this_batch` names the latest. An update (`nayose.update`) runs the build's stages on a
new batch:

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

### 6.4 Match and decide

```mermaid
sequenceDiagram
  actor reviewer as Reviewer
  participant job as deploy/run.py, or python -m nayose
  participant run as The run
  job->>run: match(threshold)
  run-->>reviewer: matched: the open pairs at the threshold or more, best first
  reviewer->>reviewer: fills in decision (match or no_match), and why
  reviewer->>job: the filled-in table, as Parquet
  job->>run: given, then decide()
  run->>run: decisions: each that changed its pair's standing
  run->>run: gold: the entities again (entities_of)
  Note over reviewer,run: the next match lists only what is still open
```

Nothing merges by itself. The **match job** (`match.sql`, `O(C + P·F)`) lists the pairs at `@threshold` points or more,
highest first, in one table for people ([data](data.md#the-match-table)). It leaves out the pairs whose latest decision
is `no_match` and those whose records are one entity already, so each round lists only what is still open.

The **decide job** (`decide.sql`, `O(D + N)`) reads that table back once people have filled it in, and refuses a wrong
one ([data](data.md#peoples-decisions)). It stores each decision that changes its pair's standing, then makes the
entities again: connected components over the pairs whose latest decision is `match` (`entities_of`), each entity named
by its smallest ID. A–B and B–C make one entity even if no one decided A–C. A later `no_match` parts what only that pair
joined. The match table no longer lists a pair of one entity, so that `no_match` is given in a file of its own.

### 6.5 A lookup

```mermaid
sequenceDiagram
  participant caller as Jenkins, or python -m nayose lookup
  participant lookup as nayose/lookup.py
  participant run as The run, read alone
  caller->>lookup: --record ID, or COLUMN=VALUE words
  lookup->>run: records.sql on the record, into temporary tables: its keys
  lookup->>run: every_key and rule_keys, read by those keys
  lookup->>run: those records and their entities, read by ID (records, gold)
  lookup->>run: score.sql on them alone, then lookup.sql
  lookup-->>caller: the entities it would join, best first, as JSON
  Note over caller,run: on BigQuery, deploy/run.py writes the answer to looked_up, not to the log
```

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

### 6.6 From the console, or Dataform

The same procedures, called by hand ([console](console.md)) or as a Dataform workflow ([dataform](dataform.md)), from
the one file `deploy/deploy.py --sql` writes. Those calls aren't marked or undone: 6.2's promise is `deploy/run.py`'s.

## 7. Deployment view

```mermaid
flowchart LR
  subgraph github ["GitHub"]
    pr["a pull request"] --> actions["GitHub Actions: lint, the tests,<br/>the Terraform checked"]
    actions -->|"merged"| main["main"]
  end
  subgraph jenkins ["Jenkins: deploy/Jenkinsfile, one build at a time"]
    checks["Checks"] --> staging_deploy["Staging: deploy,<br/>smoke test against DuckDB"]
    staging_deploy --> approve["Approve: someone in APPROVERS"]
    approve --> prod_deploy["Prod: deploy"]
    run_stage["Run: one job, JOB and ARGS"]
  end
  subgraph project ["a Google Cloud project, staging or prod: the same Terraform, its own variables"]
    accounts["service accounts nayose-deployer, nayose-runtime;<br/>Workload Identity Federation: no key"]
    bucket[("bucket PROJECT-nayose-runs: in/")]
    dataset[("dataset nayose: the run's tables,<br/>the functions, the procedures")]
    secret[("secret nayose-mapping: prod's mapping.sql")]
    budget["budget: alerts at 50%, 90%, 100%"]
  end
  subgraph pc ["a Windows PC"]
    cli["python -m nayose"] --> folder[("a run's folder: run.duckdb")]
  end
  main --> checks
  jenkins -.->|"signs in as"| accounts
  staging_deploy -->|"staging: deployer, then runtime"| dataset
  prod_deploy -->|"prod: deployer"| dataset
  prod_deploy -->|"reads"| secret
  run_stage -->|"prod: runtime"| dataset
  bucket -->|"a job's files, loaded"| dataset
```

`deploy/terraform/` makes each project's dataset, bucket, secret, service accounts, Workload Identity Federation and
budget; staging's secret stays empty, as staging deploys the repository's own mapping. [Operations](operations.md#what-runs-where) lists each with what it does, and how to set one up and release to
it. On a PC a run is a folder, and nothing else is deployed.

## 8. Cross-cutting concepts

### 8.1 Data model and lineage

The run's main tables and what joins them, with their keys. Every table's columns are in
[data](data.md#the-runs-tables).

```mermaid
erDiagram
  records ||--|| gold : "its entity"
  records ||--|| compared : "the columns compared"
  records ||--o{ every_key : "its keys"
  records ||--o{ rule_keys : "its rule keys"
  planned_keys ||--o{ every_key : "the generators kept"
  records }o--|| name_counts : "how many hold its name"
  records ||--o{ cands : "the latest batch's candidates"
  records ||--o{ scored : "the pairs kept"
  model ||--o{ scored : "weighs each level"
  scored ||--o| matched : "listed for people"
  records ||--o{ decisions : "people's decisions"
  records {
    STRING id PK
    STRING person_name
    STRING customer
    INT64 batch
  }
  gold {
    STRING id PK
    STRING entity
    STRING resolved_by
  }
  compared {
    STRING id PK
  }
  every_key {
    INT64 g FK
    STRING key
    STRING id FK
  }
  rule_keys {
    INT64 i
    STRING key
    STRING id FK
  }
  planned_keys {
    INT64 g PK
  }
  name_counts {
    STRING person_name PK
    INT64 n
  }
  cands {
    STRING l FK
    STRING r FK
  }
  scored {
    STRING id_l FK
    STRING id_r FK
    FLOAT64 points
  }
  model {
    STRING comparison PK
    INT64 gamma PK
    FLOAT64 bits
  }
  matched {
    STRING id_l FK
    STRING id_r FK
    STRING decision
  }
  decisions {
    STRING id_l FK
    STRING id_r FK
    STRING decision
    BOOL latest
  }
```

`set_aside`, `placeholders`, `fit` and `method` stand alone: the rows a batch set aside, the values read as missing,
the model whole and the method's fingerprint.

**Lineage:** which stage file writes (→ table) and reads (table →) which of the run's tables.

<!-- lineage: tests/standards/test_code.py's lineage() draws it from the SQL; when the SQL changes, paste what it prints -->
```mermaid
flowchart LR
  s_mapping["mapping.sql"]
  s_records["records.sql"]
  s_fit["fit.sql"]
  s_score["score.sql"]
  s_decide["decide.sql"]
  s_report["report.sql"]
  s_match["match.sql"]
  s_lookup["lookup.sql"]
  t_cands[("cands")]
  t_compared[("compared")]
  t_decisions[("decisions")]
  t_every_key[("every_key")]
  t_fit[("fit")]
  t_given[("given")]
  t_gold[("gold")]
  t_input[("input")]
  t_matched[("matched")]
  t_model[("model")]
  t_name_counts[("name_counts")]
  t_placeholders[("placeholders")]
  t_planned_keys[("planned_keys")]
  t_records[("records")]
  t_rule_keys[("rule_keys")]
  t_scored[("scored")]
  t_set_aside[("set_aside")]
  t_input --> s_mapping
  t_input --> s_records
  s_records --> t_placeholders
  s_records --> t_records
  s_records --> t_set_aside
  t_records --> s_fit
  s_fit --> t_compared
  s_fit --> t_fit
  s_fit --> t_model
  t_compared --> s_score
  t_fit --> s_score
  t_model --> s_score
  t_records --> s_score
  s_score --> t_cands
  s_score --> t_every_key
  s_score --> t_name_counts
  s_score --> t_planned_keys
  s_score --> t_rule_keys
  s_score --> t_scored
  t_given --> s_decide
  t_records --> s_decide
  s_decide --> t_decisions
  s_decide --> t_gold
  t_cands --> s_report
  t_decisions --> s_report
  t_gold --> s_report
  t_records --> s_report
  t_set_aside --> s_report
  t_decisions --> s_match
  t_gold --> s_match
  t_model --> s_match
  t_records --> s_match
  t_scored --> s_match
  s_match --> t_matched
  t_gold --> s_lookup
  t_model --> s_lookup
  t_records --> s_lookup
```
<!-- /lineage -->

Left out, as no SQL file states them: a stage's reads of a table it writes itself (score reads the key index it
keeps; decide, the decisions it adds to); report.txt's own reads of `placeholders`, `model` and `fit`; a lookup's run
of `records.sql` and `score.sql` on temporary tables, and its reads of `every_key` and `rule_keys` (6.5); and `method`,
which a build writes last.

### 8.2 Values and columns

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

### 8.3 Two engines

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

### 8.4 Security and privacy

- **The records stay where they are.** In prod every step runs inside BigQuery, Python included, as UDFs; on a PC
  nothing leaves the PC. The repository holds no record and no project ID.
- **report.txt holds no record's value:** counts alone, so it can be shared. A lookup's answer holds values, so on
  BigQuery it goes to the table `looked_up`, not to Jenkins' log. The tables a job loads its files into
  (`input`, `given`) are dropped when it ends.
- **Two accounts, each with what its step needs:** `nayose-deployer` makes the functions and procedures;
  `nayose-runtime` loads the inputs and calls the procedures (`deploy/terraform/iam.tf`). Workload Identity Federation
  gives Jenkins either one without a key.
- **The column mapping is a secret in prod.** It holds column names, never a record.
- What the repository can't set (keys forbidden by policy, VPC Service Controls, encryption keys, audit logs, quotas)
  is the DevOps team's: [operations](operations.md#what-the-devops-team-decides).

### 8.5 Visibility

| To see | Look at |
|---|---|
| what a build or an update did | `report.txt`, which Jenkins archives: counts by section (SUMMARY, KEYS, COVERAGE, …), no record's value |
| which method built a run | report.txt's second line: the fingerprint in the table `method` |
| what each job read and cost | the label `nayose_job` on each BigQuery job `deploy/run.py` sends, in `INFORMATION_SCHEMA.JOBS` |
| whether a job runs, or died | the table `job_running`, while it is there |
| how a job ended | one JSON line on stderr: its severity, `error` and `fix`, and the exit code |
| whether a finished run is sound | `data/console/checks.sql`'s checks, which Dataform runs as its assertions |
| what is spent | the budget's alerts at 50%, 90% and 100% |
| where each table comes from | the lineage, 8.1 |
| a PC's job as it runs | a progress line in a terminal; each stage's seconds as JSON lines on stderr; `timings.json` |

### 8.6 Errors and undo

A job finishes or leaves the run as it found it. On BigQuery, `deploy/run.py` marks the dataset and clones what the job
will write (6.2). On a PC, a writer takes the folder's lock, works on a copy (`run.duckdb.new`) and puts it in place when
done. A refusal says what to fix: exit 2 with `error` and `fix`; 75 means another job holds the run; 1 is a failure,
undone. The table of outcomes is in `deploy/run.py`'s docstring and [operations](operations.md#running-on-a-pc).

## 9. Architecture decisions

Each decision, why it was taken, and what it costs. The source is the pull request or commit that made it.

| # | Decision | Why | What it costs | Source |
|---|---|---|---|---|
| 1 | Every job runs on BigQuery, which learns its own model; what SQL can't state simply (the model, the key plan, the entities) runs as Python UDFs | the records stay in BigQuery, and nothing else needs running | a Python UDF takes 13 to 15 s to start | f753e2c |
| 2 | One dialect, BigQuery's; DuckDB runs it through sqlglot, on a PC and in CI | one method, tested without BigQuery, and run where the records are | forms DuckDB answers otherwise are refused (`AVOID`) or rewritten | 8.3 |
| 3 | Run from the console or Dataform, nayose installs itself in the dataset that holds the records, and keeps its run there | no dataset to create, and one dataset's roles to grant | its tables sit beside the source tables, which it never writes: none of its tables takes their names | #295 |
| 4 | `PERSON_ORG_CODE` decides a record's name fields: a person's holds no company name, an organization's no person name | one name never counts twice | a wrong code puts a name in the wrong field | #298 |
| 5 | Tables read by one column are clustered by it; no partitioning, no search index; the cost tuning of an update reverted | the run is read by ID or key, not by date; a search index isn't filled under 10 GB; at a few million records the tuning didn't pay | an update reads the whole key index | #299, #301, 01a325c |
| 6 | A run keeps every pair from −7 points (`keep_from`), and gates big blocks at the same floor (`search_floor`) | find every pair that may be one customer; people choose the threshold they review from | more pairs are stored than reviewed | #282 |
| 7 | The model is learned without labels, and nothing merges without a person's decision | there are no labels; a wrong merge costs far more than a missed one | people review every match | [guide](guide.md#the-task) |
| 8 | One job at a time: a mark, and zero-copy clones to undo | BigQuery takes no DDL in a transaction | a second job waits (exit 75) | `deploy/run.py` |
| 9 | The repository is a Dataform project; `data/console/` is the one SQL the console and Dataform run | one source, however a team runs it | `deploy.sql` is generated, and a test holds it to the code | #311 |
| 10 | The comparisons are JavaScript functions, but Levenshtein, which is BigQuery's own `EDIT_DISTANCE` | BigQuery's own string distance is `EDIT_DISTANCE`; the other distances the model reads (Jaro–Winkler, Damerau, Hamming) are written once, in `comparisons.js` | a statement calling JavaScript takes 20 to 30 slot-seconds; lengths and letter masks skip calls that can't pass | `nayose/engines.py` |
| 11 | `CONT_ID` is a record's ID; the CIF number is evidence, never an ID | CIF numbers are incomplete, and one customer often has several | no rule pairs on a CIF number alone: each needs a name, a company name or a phone with it | `score.sql` |
| 12 | A lookup is Python's statements, not a procedure, on temporary tables | it writes nothing, so it runs while no job does | it has no undo, and needs none | `nayose/lookup.py` |

## 10. Quality requirements

| Quality | Scenario | Measured or held by |
|---|---|---|
| Correctness | the same input gives the same tables on BigQuery and DuckDB | `tests/functional/test_results.py` (recorded digests), `deploy/compare_engines.py` in staging, `deploy/bigquery_check.py` |
| Correctness | a run's decisions and entities hold after any job | `data/console/checks.sql`, Dataform's assertions |
| Cost | a build of 1.27 million records bills 11.1 GB, about $0.06 at the US list price, and takes 24.7 s on a 16-thread PC | [performance](performance.md#a-run-of-127-million-records), `tests/performance/test_cost.py` |
| Cost | an update of 9,839 records bills 3.2 GB | the same |
| Reliability | a job that fails leaves the run as it found it | `tests/functional/test_deploy.py`, `tests/functional/test_jobs.py` |
| Privacy | report.txt holds no record's value | `tests/functional/test_report.py` |
| Understandability | at most 87 files; no chain of calls deeper than 10 | `tests/standards/test_code.py` |
| Documentation | the lineage and the tables' columns are the code's | `tests/standards/test_code.py`, `tests/functional/test_jobs.py` |

## 11. Risks and technical debt

| Risk | What it would do | What meets it |
|---|---|---|
| A billed project hasn't run it yet | DML, loads from Cloud Storage, costs and quotas are unseen | staging's smoke test, before prod ([operations](operations.md#what-only-a-billed-project-shows)) |
| A run outgrows its model | an update's points drift as the run grows | report.txt says to build again after `[fit] rebuild_after` |
| A true pair sits in an oversized block the gate skips | it is never listed | report.txt's KEYS and MISSED count it on a PC; the gate's floor is the run's |
| JavaScript is slow to start on BigQuery | a small job's time is its statements' | bounds that skip calls (lengths, letter masks) |
| Hand-drawn diagrams drift | a reader trusts a picture that is wrong | review; the lineage and the tables are tested |

Each limit chosen on purpose is named where it is, as `shortcut: <the limit>, <when to raise it>`
([CONTRIBUTING.md](../CONTRIBUTING.md)): `git grep "shortcut:"` lists them.

## 12. Glossary

The method's words (record, entity, level, key, block, bits, points, …) are in the [guide](guide.md#words). Those of
this page:

| Word | Meaning |
|---|---|
| run | one set of tables: a BigQuery dataset, or a folder on a PC |
| stage | one SQL file of `nayose/sql/`; a job runs several in order |
| job | build, update, match, decide or lookup; on BigQuery, a call of its procedure |
| procedure | a BigQuery stored procedure the deploy makes: `build`, `match`, `decide` |
| mark, clone | `job_running`, which says a job runs; `before__<table>`, a table as the job found it |
| fingerprint | the hash of the method that built a run, in the table `method` |
| lineage | which stage writes and reads which table |
| arc42 | a template of twelve chapters for describing a system's architecture |
| C4 | four levels of diagram: context, containers, components, code |
| container (C4) | something that runs or holds data: a pipeline, a script, a dataset, a folder |
| component (C4) | a part of a container's code: a module, a SQL file |
