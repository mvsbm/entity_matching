[← README](../README.md) · [Guide](guide.md) · [Data](data.md) · [Operations](operations.md)

# Architecture

nayose's architecture in the twelve chapters of [arc42](https://arc42.org), with [C4](https://c4model.com)'s four
levels of diagram: the system context (chapter 3), its containers (5.1) and components (5.2), and its code (5.4).

Key to the C4 diagrams: a rounded box is a person; a box is a software system, a container or a component, its type
in brackets; a cylinder is a container that stores data; a frame is a boundary, of the system, a container or a
deployment node; an arrow points from the element that acts to the one it acts on, and its label says how.

## 1. Introduction and goals

### 1.1 Requirements overview

nayose gives each customer record its entity, the same for every record of one customer. It scores pairs of records
with a model learned without labels; people decide the pairs at or above a threshold they set, and their decisions make
the entities ([guide](guide.md#the-task)). It runs on BigQuery for a few million records, and on a Windows PC.

| Job | Does |
|---|---|
| build | makes a run of the first batch of records: the model, the key index, the scored pairs, the entities, report.txt |
| update | adds a batch to the run and scores it with the build's model |
| match | lists the open pairs at or above a threshold, for people to decide |
| decide | stores people's decisions and makes the entities again |
| lookup | answers which entities a record would join, and writes nothing |

### 1.2 Quality goals

| # | Goal | Here |
|---|---|---|
| 1 | Correctness | a higher score means a higher chance of one customer; no record joins another without a person's decision |
| 2 | Privacy | the records stay in BigQuery, or on the PC that holds them; report.txt holds counts alone |
| 3 | Reproducibility | BigQuery and DuckDB give the same tables from the same SQL; a run names the method that built it |
| 4 | Cost at scale | a few million records, measured in the bytes BigQuery bills ([10](#10-quality-requirements)) |
| 5 | Understandability | one SQL file a stage, read top to bottom; as few files and as shallow calls as the tests allow |

### 1.3 Stakeholders

| Role | Expects |
|---|---|
| Data owner | to start the jobs, and get each record's entity (`gold`) |
| Reviewer | a match table of the open pairs, best first |
| Developer | to change the SQL or `config.toml`, measure the change on synthetic data, and ship it by pull request |
| DevOps team | to set up each project, its credentials and its column mapping once, and every change by pull request |

## 2. Constraints

| Constraint | Background |
|---|---|
| Prod runs on BigQuery alone, and learns its model there | the records may not leave BigQuery |
| A function BigQuery runs in Python uses Python 3.11's standard library alone | the deploy sends each module's source whole, with no package, as a `python-3.11` UDF |
| The same SQL runs on a Windows PC and in CI | people run real records on a PC, and CI has no BigQuery |
| The repository holds no project ID, company name or record | it is public; `YOUR_PROJECT` stands for the project |
| Jenkins, the BigQuery console and Dataform each run it | teams use each of the three |
| No pair is labelled | the real records carry no true answers |
| [CONTRIBUTING.md](../CONTRIBUTING.md)'s rules | one file a stage, every limit named, a budget of files, tests by kind |

## 3. Context and scope

```mermaid
---
title: System context of nayose
---
flowchart TB
  owner(["Data owner [Person]<br/>runs the jobs: in prod by Jenkins, or on a PC"])
  reviewer(["Reviewer [Person]<br/>decides the pairs of a match table"])
  developer(["Developer [Person]<br/>changes the SQL or config.toml"])
  devops(["DevOps team [Person]<br/>sets up each Google Cloud project"])
  nayose["nayose [Software System]<br/>gives each customer record its entity,<br/>on BigQuery or on a PC"]
  github["GitHub Actions [Software System]<br/>checks each pull request"]
  jenkins["Jenkins [Software System]<br/>deploys main; runs one job at a time"]
  source["Source system [Software System]<br/>the customer records: a table, or Parquet files"]
  downstream["Downstream systems [Software System]<br/>use each record's entity"]
  developer -->|"opens pull requests on"| github
  github -->|"runs the lint and tests of"| nayose
  owner -->|"starts a job on: JOB, ARGS"| jenkins
  owner -->|"runs a job of, on a PC"| nayose
  jenkins -->|"deploys, and calls a job of"| nayose
  devops -->|"applies deploy/terraform/ for;<br/>holds the credentials and mapping of"| nayose
  nayose -->|"reads the records of"| source
  reviewer -->|"reads match tables from;<br/>gives decisions to"| nayose
  downstream -->|"read gold from"| nayose
```

| Interface | In or out | Form | Defined in |
|---|---|---|---|
| Records | in | Parquet files in the bucket's `in/`, or the table the mapping's `FROM` names | [data](data.md#the-input) |
| Column mapping | in | `mapping.sql`; in prod, the secret `nayose-mapping` | [data](data.md#the-mapping-columns-to-fields) |
| Match table | out | the table `matched`; on a PC, a Parquet file | [data](data.md#the-match-table) |
| Decisions | in | the match table, its `decision` filled in | [data](data.md#peoples-decisions) |
| Entities | out | the table `gold` | [data](data.md#the-runs-answer-gold) |
| Report | out | `report.txt`: counts alone | [operations](operations.md#running-a-job-in-prod) |
| Lookup | in, out | a record's ID or values; the entities it would join, as JSON | [data](data.md#a-lookups-answer) |

## 4. Solution strategy

| Goal | Approach | Details |
|---|---|---|
| 1 Correctness | a Fellegi–Sunter model, learned by EM without labels; people decide; the entities are the connected components of their matches | [guide 5–8](guide.md#5-weigh-the-evidence) |
| 2 Privacy | every step runs inside BigQuery, as SQL with Python and JavaScript functions; report.txt holds counts | [8.4](#84-security-and-privacy) |
| 3 Reproducibility | one SQL, in BigQuery's dialect, translated for DuckDB and held to the same answers; each run stores the fingerprint of its method | [8.2](#82-configuration), [8.3](#83-two-engines) |
| 4 Cost at scale | keys list the pairs worth comparing, and a key plan keeps the cheapest; a gate samples oversized blocks; an update scores only the pairs that touch its batch | [guide 3](guide.md#3-find-the-pairs-worth-comparing), [performance](performance.md#what-keeps-the-cost-down) |
| 5 Understandability | one SQL file a stage, run in order; one procedure a job | [5.3](#53-level-3-the-stages) |

## 5. Building block view

### 5.1 Level 1: containers

The method is SQL in BigQuery's dialect. The other containers deploy it, call it, or run it on a PC.

```mermaid
---
title: Containers of nayose
---
flowchart TB
  owner(["Data owner [Person]"])
  reviewer(["Reviewer [Person]"])
  jenkins["Jenkins [Software System]<br/>deploy/Jenkinsfile"]
  subgraph system ["nayose [Software System]"]
    cli["Command line [Container: Python]<br/>python -m nayose"]
    folder[("Run folder [Container: DuckDB, Parquet]<br/>run.duckdb, report.txt, matched/")]
    deploy["Deploy [Container: Python]<br/>deploy/deploy.py"]
    runner["Job runner [Container: Python]<br/>deploy/run.py: one job, all or nothing; lookups"]
    workflow["Workflow [Container: Dataform]<br/>definitions/nayose.js"]
    procedures["Procedures [Container: BigQuery SQL]<br/>build(new_run), match(threshold), decide()"]
    functions["Functions [Container: SQL, JavaScript, Python]<br/>the comparisons, fit_model, plan_keys, entities_of"]
    tables[("Run tables [Container: BigQuery dataset]<br/>records, scored, gold, decisions, …")]
    bucket[("Input files [Container: Cloud Storage]<br/>in/: a job's Parquet files")]
    secret[("Mapping [Container: Secret Manager]<br/>nayose-mapping: prod's mapping.sql")]
  end
  owner -->|"starts a job"| jenkins
  owner -->|"runs a job on a PC"| cli
  jenkins -->|"runs, on each release"| deploy
  jenkins -->|"runs: JOB, ARGS"| runner
  jenkins -->|"reads, in prod"| secret
  deploy -->|"makes: CREATE OR REPLACE [BigQuery API]"| procedures
  deploy -->|"makes: CREATE OR REPLACE [BigQuery API]"| functions
  runner -->|"loads a job's files from [BigQuery load job]"| bucket
  runner -->|"CALL [BigQuery API]"| procedures
  runner -->|"marks, clones, undoes [BigQuery API]"| tables
  workflow -->|"deploy.sql, then CALL [Dataform]"| procedures
  procedures -->|"call"| functions
  procedures -->|"read and write"| tables
  reviewer -->|"reads matched; gives decisions"| tables
  cli -->|"runs the same SQL, translated [DuckDB]"| folder
```

### 5.2 Level 2: components of the nayose package

`method.py` reads the method's files and `engines.py` runs SQL on either engine; the other components build on those
two. The command line is this package; the deploy and the job runner import it. An arrow is a main call: the
README's [call tree](../README.md#the-call-tree) has every one, and its [repository](../README.md#the-repository)
table says what each file holds.

```mermaid
---
title: Components of the nayose package
---
flowchart TB
  deploy["Deploy [Container: Python]"]
  runner["Job runner [Container: Python]"]
  subgraph package ["nayose package [Container: Python]"]
    cli["Command line [Component: __main__.py]"]
    jobs["Jobs [Component: __init__.py]<br/>build, update, match, decide"]
    lookup["Lookup [Component: lookup.py]"]
    reporting["Report [Component: reporting.py]<br/>report.txt"]
    procedures["Procedures [Component: procedures.py]<br/>BigQuery's functions and procedures; the fingerprint"]
    engines["Engines [Component: engines.py]<br/>BigQuery or DuckDB; the translation"]
    method["Method [Component: method.py]<br/>a stage's statements and values"]
    files["Method files [Component: sql/*.sql, config.toml, mapping.sql]"]
    udfs["Functions [Component: fit_model.py, plan_keys.py,<br/>entities_of.py, comparisons.js]"]
  end
  store[("Run tables or run folder [Container: BigQuery, DuckDB]")]
  cli -->|"runs a job"| jobs
  cli -->|"runs a lookup"| lookup
  cli -->|"writes report.txt with"| reporting
  runner -->|"runs a lookup"| lookup
  runner -->|"names the procedure to CALL"| procedures
  runner -->|"writes report.txt with"| reporting
  deploy -->|"gets each statement from"| procedures
  deploy -->|"sends it to BigQuery with"| engines
  lookup -->|"runs records.sql and score.sql with"| jobs
  jobs -->|"reads each stage from"| method
  jobs -->|"runs each statement with"| engines
  reporting -->|"queries with"| engines
  procedures -->|"reads the stages from"| method
  procedures -->|"defines each function as"| udfs
  method -->|"reads"| files
  engines -->|"registers on DuckDB"| udfs
  engines -->|"SQL [BigQuery API, DuckDB]"| store
```

### 5.3 Level 3: the stages

Each job runs `functions.sql` first: the SQL functions the stages call. Then it runs its stages in order. A stage hands
its tables to the next by name, and its file's header lists them. Each stage's cost is in
[performance](performance.md#the-symbols), and each table it writes and reads in [8.1](#81-data-model-and-lineage).

| Stage | Run by | Does | Details |
|---|---|---|---|
| `records.sql` | build, update, lookup | reads the input through `mapping.sql`; sets aside the rows it can't resolve; standardizes each field; reads placeholders as missing; makes the copies that keys and comparisons read | [data](data.md#how-a-value-is-read) |
| `fit.sql` | build | learns the model on a sample of fixed size: λ, then m by EM (`fit_model`), then u on the sample and on the file; `model` gives each level its bits | [guide 6](guide.md#6-learn-the-weights-without-labels), `nayose/fit_model.py` |
| `score.sql` | build, update, lookup | the rules give the near-certain pairs; the key plan (`plan_keys`) picks the generators whose keys list the candidates; the gate samples oversized blocks; each candidate gets its levels and points; `scored` keeps the pairs from `keep_from`; the key index (`every_key`, `rule_keys`) stays for updates and lookups | [guide 3–5](guide.md#3-find-the-pairs-worth-comparing), `score.sql`'s header |
| `decide.sql` | build, update, decide | stores people's decisions; makes the entities: the connected components of the pairs decided `match` (`entities_of`) | [6.3](#63-match-and-decide) |
| `report.sql` | build, update | the numbers report.txt prints, in temporary tables | `nayose/reporting.py` |
| `match.sql` | match | lists the open pairs at or above the threshold, best first | [6.3](#63-match-and-decide) |
| `lookup.sql` | lookup | the entities a record would join, best first | [6.4](#64-a-lookup) |

### 5.4 Level 4: code

The README's [call tree](../README.md#the-call-tree): every function BigQuery runs, and what it calls.

## 6. Runtime view

### 6.1 A job on BigQuery

Every job but a lookup is one call of a procedure, which `deploy/run.py` makes all or nothing
([ADR 7](#9-architecture-decisions)).

```mermaid
---
title: A job on BigQuery
---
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
    Note over bq: the stages in order: build runs records, fit, score, decide, report, and an update the same but fit
    alt the procedure succeeds
      run->>bq: rename the mark, so no undo finds it, then drop input, given, the mark and the clones
      run-->>jenkins: report.txt (build, update), exit 0
    else it fails
      run->>bq: each table again from its clone, then the tables it made, the clones and the mark dropped
      run-->>jenkins: one JSON line (error, fix), exit 1 or 2
    end
  end
```

A job whose process died leaves its mark: `deploy/run.py PROJECT.DATASET undo` puts the tables back once no query of
its session still runs. The exit codes and their fixes are in `deploy/run.py`'s docstring. From the console or Dataform
([operations](operations.md#running-from-the-bigquery-console-or-from-dataform)) the same procedures run without the
mark and the clones.

### 6.2 An update

An update is 6.1's job calling `build(FALSE)`: the build's stages on a new batch, but fit.

| Stage | In an update |
|---|---|
| records | the batch joins the run; a record already in it is set aside, so a batch given twice adds nothing; placeholders are counted again over all records, and a record holding a new one is made again |
| fit | doesn't run: the update scores with the build's model (`model`, `fit`), its prior at the run's new size |
| score | the keys of the batch, and of the records made again, join the key index; only the pairs that touch one of them are scored; a record made again first leaves `scored` with its pairs |
| decide | makes the entities again |

### 6.3 Match and decide

```mermaid
---
title: Match and decide
---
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

The match leaves out the pairs whose latest decision is `no_match` and those whose records are one entity already. The
decide refuses a wrong file ([data](data.md#peoples-decisions)), stores each decision that changes its pair's standing,
and names each entity by its smallest ID. A–B and B–C make one entity even if no one decided A–C. A later `no_match`
parts what only that pair joined; as the match table no longer lists a pair of one entity, that `no_match` comes in a
file of its own.

### 6.4 A lookup

```mermaid
---
title: A lookup
---
sequenceDiagram
  participant caller as deploy/run.py, or python -m nayose lookup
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

A lookup's tables are temporary and named like the run's: a statement reads a temporary table before the run's table
of that name. `lookup.TemporaryTables` keeps every statement off the run's tables, so a lookup writes nothing
([ADR 11](#9-architecture-decisions)). Of an oversized block it reads the gate's sample, and the rest only if the gate
lists the block.

## 7. Deployment view

```mermaid
---
title: Deployment of nayose
---
flowchart TB
  subgraph agent ["Jenkins agent [Node]"]
    deploy["Deploy [Container]"]
    runner["Job runner [Container]"]
  end
  subgraph pc ["Windows PC [Node]"]
    cli["Command line [Container]"] -->|"DuckDB, in process"| folder[("Run folder [Container]")]
  end
  subgraph project ["Google Cloud project [Node]: staging and prod, each its own"]
    secret[("Mapping [Container: Secret Manager]")]
    workflow["Workflow [Container: Dataform]"]
    bucket[("Input files [Container: Cloud Storage]")]
    subgraph dataset ["BigQuery dataset nayose [Node]"]
      functions["Functions [Container]"]
      procedures["Procedures [Container]"]
      tables[("Run tables [Container]")]
    end
  end
  deploy -->|"reads its mapping from, in prod"| secret
  deploy -->|"as nayose-deployer [BigQuery API]"| functions
  deploy -->|"as nayose-deployer [BigQuery API]"| procedures
  runner -->|"as nayose-runtime [BigQuery API]"| procedures
  workflow -->|"sends data/console's SQL"| procedures
  bucket -->|"a load job"| tables
```

| Environment | Infrastructure | Runs |
|---|---|---|
| a PC | Windows, Python, DuckDB | the command line, on a run folder |
| CI | GitHub Actions: Linux on each pull request, Windows too on `main` | the lint, the tests on DuckDB, `terraform validate` |
| staging | its own Google Cloud project | on each merge to `main`, after Jenkins' Checks: the deploy, then a smoke test against DuckDB |
| prod | its own Google Cloud project | after someone in `APPROVERS` approves: the deploy, with the secret's mapping; then the jobs, one at a time |

`deploy/terraform/` makes each project's dataset, bucket, secret, service accounts, Workload Identity Federation (so
Jenkins holds no key) and a budget with alerts at 50%, 90% and 100%: the same code, each project's own variables.
Staging's secret stays empty: staging deploys the repository's own mapping. Setting up a project and releasing to it
are in [operations](operations.md).

## 8. Cross-cutting concepts

### 8.1 Data model and lineage

The run's main tables, their keys, and what joins them. Each table's columns are in
[data](data.md#the-runs-tables).

```mermaid
---
title: Data model of a run
---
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

`set_aside`, `placeholders`, `fit` and `method` join no other table.

The lineage shows which stage file writes (→ table) and reads (table →) which of the run's tables.

<!-- lineage: tests/standards/test_code.py's lineage() draws it from the SQL; when the SQL changes, paste what it prints -->
```mermaid
---
title: Lineage of the run's tables
---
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
of `records.sql` and `score.sql` on temporary tables, and its reads of `every_key` and `rule_keys` (6.4); and `method`,
which a build writes last.

### 8.2 Configuration

The SQL text never changes between runs; what changes is given to it. `nayose/config.toml` holds the values, one
section per stage file: thresholds, seeds, lists and sizes. `method.values_of` turns a section into the `@name`
parameters the stage reads. `nayose/mapping.sql` maps the input's columns to the fields `records.sql` reads
([data](data.md#the-mapping-columns-to-fields)), and a deployment may have its own. The generators and the rules are
lists in `score.sql`: deleting one's line runs without it.

A build stores the fingerprint of its method in `method` (`procedures.fingerprint`): a hash of the stage files and the
mapping, their comments aside, of the values as the stages read them, and of the functions the deploy makes.
report.txt prints it, so two reports show whether two runs ran the same method.

### 8.3 Two engines

BigQuery runs the SQL as written, in one session per job, so the temporary tables end with the job. The deploy makes
three procedures of it, `build(new_run)`, `match(threshold)` and `decide()`, each its stages' statements in order with
the mapping and the values declared at its top: a change of either reaches a dataset only by a deploy. A procedure has
no default dataset, so the deploy names each of the run's tables with its dataset (`procedures.in_dataset`) and each
function it made (`engines.qualified`). BigQuery reads a bare name as a `FROM` item before a column, so no column is
read bare where an item of its name is in scope; `tests/standards/test_code.py` holds that.

A statement that may not need to run says when it does, in the comment above it: `-- when: <condition>`, a SQL
condition on the job's values and tables. `nayose.stage` skips the statement where it is false, and the deploy makes it
the procedure's `IF … THEN … END IF`, as BigQuery bills a statement's scans whatever it returns. A condition on fixed
values alone is decided by the deploy (`procedures.folded`), and one that several statements share is asked once
(`procedures.queried_once`).

DuckDB runs the SQL after `duckdb_sql` translates it with sqlglot. A form whose translation would answer otherwise is
refused by name, with what to write instead (`AVOID` in `nayose/engines.py`: `COUNTIF`, `GROUP BY ALL`, `UNPIVOT`, a
decimal literal and others), or rewritten to keep BigQuery's answer (`as_bigquery`).

The SQL calls each function by one name; each engine has its own version:

| Function | BigQuery (`procedures.functions`) | DuckDB (`engines.DuckDB`) |
|---|---|---|
| `cl_levenshtein_cut` | its own `EDIT_DISTANCE` | its own where both strings are a byte a character, else rapidfuzz |
| `cl_jaro_winkler_cut`, `cl_damerau_levenshtein_cut`, `cl_hamming_cut` | JavaScript (`comparisons.js`) | the same |
| `er_hash` (every draw and order by hash) | MD5's first 15 hex digits as a number | the same, as a macro |
| `first_item` (a list column's first item that isn't NULL) | a subquery over `UNNEST … WITH OFFSET` | a macro over `list_any_value`: a subquery would hold every column once a list |
| `row_hash` (are two rows identical?) | `FARM_FINGERPRINT` of the row's JSON | `hash` of the row; the two differ, and each is compared within a run only |
| `nfkc` | `NORMALIZE(x, NFKC)` | Arrow's `utf8_normalize` |
| `fit_model`, `plan_keys`, `entities_of` | a Python UDF, its module whole | the same module's function |

What holds the two engines to the same answers is in [10](#10-quality-requirements).

### 8.4 Security and privacy

| Concern | Measure |
|---|---|
| Where the records are | in prod every step runs inside BigQuery, Python included, as UDFs; on a PC nothing leaves the PC; the repository holds no record and no project ID |
| What leaves a job | report.txt holds counts alone; a lookup's answer holds values, so on BigQuery it goes to the table `looked_up`, not to Jenkins' log; the tables a job loads its files into (`input`, `given`) are dropped when it ends |
| Access | `nayose-deployer` makes the functions and procedures; `nayose-runtime` loads the inputs and calls the procedures (`deploy/terraform/iam.tf`); Workload Identity Federation gives Jenkins either one without a key |
| The column mapping | a secret in prod; it holds column names, never a record |
| What the repository can't set | keys forbidden by policy, VPC Service Controls, encryption keys, audit logs, quotas: the DevOps team decides them ([operations](operations.md#what-the-devops-team-decides)) |

### 8.5 Monitoring

| To see | Look at |
|---|---|
| what a build or an update did | `report.txt`, which Jenkins archives: counts by section (SUMMARY, KEYS, COVERAGE, …) |
| which method built a run | report.txt's second line: the fingerprint in the table `method` |
| what each job read and cost | the label `nayose_job` on each BigQuery job `deploy/run.py` sends, in `INFORMATION_SCHEMA.JOBS` |
| whether a job runs, or died | the table `job_running`, while it is there |
| how a job ended | one JSON line on stderr: its severity, `error` and `fix`; and the exit code |
| whether a finished run is sound | `data/console/checks.sql`'s checks, which Dataform runs as its assertions |
| what is spent | the budget's alerts |
| a job on a PC as it runs | a progress line in the terminal; each stage's seconds as JSON lines on stderr; `timings.json` |

### 8.6 Errors and undo

A job finishes, or leaves the run as it found it. On BigQuery, `deploy/run.py` marks the dataset and clones what the
job will write (6.1). On a PC, a writer takes the folder's lock, works on a copy (`run.duckdb.new`) and puts it in
place when done. A refusal says what to fix: exit 2 with `error` and `fix`; 75 means another job holds the run; 1 is a
failure, undone. The outcomes are in `deploy/run.py`'s docstring and [operations](operations.md#running-on-a-pc).

## 9. Architecture decisions

The source is the pull request, commit or file that holds the decision.

| # | Decision | Why | Cost | Source |
|---|---|---|---|---|
| 1 | Every job runs on BigQuery, which learns its own model; what SQL can't state simply (the model, the key plan, the entities) runs as Python UDFs | the records stay in BigQuery, and nothing else needs running | a Python UDF takes 13 to 15 s to start | f753e2c |
| 2 | One dialect, BigQuery's; DuckDB runs it through sqlglot, on a PC and in CI | one method, tested without BigQuery, and run where the records are | forms DuckDB would answer otherwise are refused (`AVOID`) or rewritten | [8.3](#83-two-engines) |
| 3 | Run from the console or Dataform, nayose installs itself in the dataset that holds the records, and keeps its run there | no dataset to create, and one dataset's roles to grant | its tables sit beside the source tables, which it never writes: none of its tables takes their names | #295 |
| 4 | Tables read by one column are clustered by it; no partitioning, no search index; the cost tuning of an update reverted | the run is read by ID or key, not by date; BigQuery fills no search index on a table under 10 GB; at a few million records the tuning didn't pay | an update reads the whole key index | #299, #301, 01a325c |
| 5 | A run keeps every pair from −7 points (`keep_from`), and gates big blocks at the same floor (`search_floor`) | keep every pair that may be one customer; people choose the threshold they review from | more pairs are stored than reviewed | #282 |
| 6 | The model is learned without labels, and nothing merges without a person's decision | there are no labels; a wrong merge costs far more than a missed one | people review every match | [guide](guide.md#the-task) |
| 7 | One job at a time: a mark, and zero-copy clones to undo | BigQuery takes no DDL in a transaction | a second job waits (exit 75) | `deploy/run.py` |
| 8 | The repository is a Dataform project; `data/console/` is the one SQL the console and Dataform run | one source, however a team runs it | `deploy.sql` is generated (`deploy/deploy.py --sql`), and a test holds it to the code | #311 |
| 9 | Levenshtein is BigQuery's own `EDIT_DISTANCE`; the other distances (Jaro–Winkler, Damerau, Hamming) are JavaScript functions, in `comparisons.js` | `EDIT_DISTANCE` is BigQuery's one string distance | a statement calling JavaScript takes 20 to 30 slot-seconds; lengths and letter masks skip the calls that can't pass | `nayose/engines.py` |
| 10 | `CONT_ID` is a record's ID; the CIF number is evidence, never an ID | CIF numbers are incomplete, and one customer often has several | no rule pairs on a CIF number alone: each needs a name, a company name or a phone with it | `score.sql` |
| 11 | A lookup is no procedure: Python sends the stages' own SQL, on temporary tables | it writes nothing, so it needs no mark and no clones | it waits while a job runs (exit 75) | `nayose/lookup.py` |

## 10. Quality requirements

| Goal | Scenario | Measured or held by |
|---|---|---|
| 1 Correctness | after any job, the run's decisions and entities agree | `data/console/checks.sql`, Dataform's assertions |
| 2 Privacy | report.txt holds no record's value | `tests/functional/test_report.py` |
| 3 Reproducibility | the same input gives the same tables on BigQuery and DuckDB | `tests/unit/test_functions.py` (the JavaScript against DuckDB's versions), `tests/functional/test_results.py` (recorded digests), `tests/functional/test_deploy.py` (the deploy's statements against a stand-in for BigQuery); on BigQuery, `deploy/compare_engines.py` in staging and `deploy/bigquery_check.py` on a sandbox |
| 4 Cost at scale | a build of 1.27 million records bills 11.1 GB, about $0.06 at the US list price, and takes 24.7 s on a 16-thread PC | [performance](performance.md#a-run-of-127-million-records), `tests/performance/test_cost.py` |
| 4 Cost at scale | an update of 9,839 records bills 3.2 GB | the same |
| 5 Understandability | at most 87 files; no chain of calls deeper than 10 | `tests/standards/test_code.py` |
| 5 Understandability | the lineage and the table definitions are the code's | `tests/standards/test_code.py`, `tests/functional/test_jobs.py` |
| Reliability | a job that fails leaves the run as it found it | `tests/functional/test_deploy.py`, `tests/functional/test_jobs.py` |

## 11. Risks and technical debt

The most serious first.

| Risk | Effect | Measure |
|---|---|---|
| No billed project has run it yet | DML, loads from Cloud Storage, costs and quotas are unseen | staging's smoke test, before prod ([operations](operations.md#what-only-a-billed-project-shows)) |
| A true pair sits in an oversized block the gate skips | it is never listed | report.txt's KEYS and MISSED count such pairs on a PC; the gate samples at the floor a run keeps pairs from |
| A run outgrows its model | an update keeps the build's u, so a pair's points fall by about k·log2(1 + growth), k the exact levels it agrees on: 0.014 a level after a 1% batch | report.txt says to build again once the run has grown by `[fit] rebuild_after` (a tenth: 0.14 a level) |
| JavaScript is slow on BigQuery | a small job's time is its statements' | bounds skip the calls that can't pass (lengths, letter masks) |
| A hand-drawn diagram drifts from the code | a reader trusts a wrong picture | review; the lineage and the table definitions are tested |

The technical debt is in the code: each limit chosen on purpose is marked `shortcut: <the limit>, <when to raise it>`
([CONTRIBUTING.md](../CONTRIBUTING.md)), and `git grep "shortcut:"` lists them.

## 12. Glossary

The method's words (record, entity, level, key, block, bits, points, …) are in the [guide](guide.md#words). This
page's:

| Word | Meaning |
|---|---|
| run | one set of tables: a BigQuery dataset, or a folder on a PC |
| batch | the records one build or update brings |
| stage | one SQL file of `nayose/sql/`; a job runs several in order |
| job | build, update, match, decide or lookup; on BigQuery, a call of its procedure |
| procedure | a BigQuery stored procedure the deploy makes: `build`, `match`, `decide` |
| mark, clone | `job_running`, which says a job runs; `before__<table>`, a table as the job found it |
| fingerprint | the hash of the method that built a run, in the table `method` |
| lineage | which stage writes and reads which table |
