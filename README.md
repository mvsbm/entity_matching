# nayose: entity resolution for Japanese customer records

nayose finds the customer records that belong to the same person or company. It reads names in katakana, addresses
in any format, the last four phone digits, customer IDs and birth dates, and it needs no labels. It never merges by
itself. It scores the pairs worth comparing, people decide the pairs above a threshold they set, and their decisions
make the entities.

The method is BigQuery SQL, one file per stage ([nayose/sql/](nayose/sql/)). BigQuery runs it as written. DuckDB runs
it on a laptop or in CI after sqlglot translates it. A run is a set of tables: a BigQuery dataset, or a DuckDB file.

```mermaid
flowchart LR
  I["records"] --> R["records.sql<br/>standardize, set aside"]
  R --> F["fit.sql<br/>learn the model, no labels"]
  F --> S["score.sql<br/>rules, candidates, points"]
  S --> M["match.sql<br/>the pairs at a threshold"]
  M --> P["people decide"]
  P --> D["decide.sql<br/>entities from decisions"]
```

## Setup

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
# Windows, in PowerShell: powershell -ExecutionPolicy Bypass -File setup_venv.ps1
```

This needs Python 3.12 or later. On Windows, write `.venv\Scripts\python` in place of `.venv/bin/python`.

## Data to try it on

```bash
.venv/bin/python scripts/generate.py   # data/medallion/bronze/{train,val,test}.parquet, their entities in data/labels/
```

The generator writes synthetic records from real names, companies and addresses, and records which entity each one
belongs to. [nayose/mapping.sql](nayose/mapping.sql) reads its columns. For a file with other columns, write a mapping
of your own, name it in `NAYOSE_MAPPING`, and list the columns it reads in `nayose/config.toml` `[input]`.

## The jobs

```bash
.venv/bin/python -m nayose build data/medallion/bronze/train.parquet --out workspaces/demo  # a run's first batch
.venv/bin/python -m nayose update data/medallion/bronze/val.parquet --out workspaces/demo    # a batch added to the run
.venv/bin/python -m nayose match --out workspaces/demo --threshold 6     # the pairs at 6 points or more: matched/points-6.parquet
.venv/bin/python -m nayose decide decided.parquet --out workspaces/demo  # the match table, its decisions filled in, applied
.venv/bin/python -m nayose lookup --out workspaces/demo --record 1234    # a stored record, looked up as if it were new
.venv/bin/python -m nayose lookup --out workspaces/demo FULL_NAME_KANA=ヤマダタロウ PHONE_NUM_4=1234
```

A run is a folder. It holds `run.duckdb` (the run's tables), `report.txt` (the run on one page, with no record's
value in it), `matched/` and `bigquery_model.sql` (the build's model, for a build on BigQuery to keep:
[docs/console.md](docs/console.md)). The match table has an empty `decision` column. Reviewers fill it in with `match` or
`no_match`, in a BigQuery table or a Sheet, and `decide` reads it back. The `gold` table gives each record its entity.

Each job prints one JSON object. Exit code 2 means a mistake that people fix, and the JSON's `fix` says how. Exit
code 75 means another job is writing the run, so try again later. On BigQuery, build, update, decide and match are
procedures of the run's dataset, and Jenkins calls them ([operations](docs/operations.md)).

## A run on your own records, and what to share

```bash
.venv/bin/python -m nayose build records/ --out runs/prod --compute temp_directory=runs/spill
.venv/bin/python -m nayose match --out runs/prod --threshold -7 --sample N    # N pairs from every band, for people
.venv/bin/python -m nayose decide decided.parquet --out runs/prod             # their decisions: report.txt's REVIEWED
```

`records/` is a Parquet file or a folder of them, with the columns `nayose/config.toml` `[input]` lists
(PERSON_ORG_CODE says whether a record's name is a person's or an organization's). The files are read in place, never
copied. Past the memory limit (a quarter of the machine's memory, unless `--compute memory_limit=8GB` gives another) DuckDB spills to `temp_directory`, so
leave it free space of a few times the input. `report.txt` holds counts alone, never a record's value: share it to work on
the keys. Past the run's own sections, it gives the fields filled together, each input column's shapes, each key's
candidates, matches and biggest blocks, the matches no key finds (a sample's records paired with every record sharing
a postal code, phone, address code or birth date), how the two records of a match differ field by field, the
characters confused, and how often people found each band of points a match ([performance](docs/performance.md)).

## Tests

```bash
.venv/bin/python -m pytest -n auto
```

## The repository

| Path | Holds |
|---|---|
| `nayose/sql/` | the method: functions, records, fit, score, decide, match, lookup, report |
| `nayose/config.toml` | the values the SQL reads, a section a stage |
| `nayose/mapping.sql` | the input's columns as fields (each deployment has its own) |
| `nayose/__init__.py` | where to start reading: the files in order, the words they use, and the jobs |
| `nayose/__main__.py`, `lookup.py`, `reporting.py` | the commands and the run's folder; one record looked up; report.txt |
| `nayose/method.py` | the SQL files' statements and config.toml's values, read for whoever runs them |
| `nayose/engines.py` | DuckDB and BigQuery: the translation, the function twins |
| `nayose/procedures.py` | the deploy's statements: the functions, and one procedure a job |
| `nayose/em.py`, `plan.py`, `entities.py`, `strings.js` | EM, the key plan and connected components (Python UDFs); the comparisons in JavaScript |
| `config/` | `generator.toml` (the synthetic data) |
| `deploy/` | the deploy to BigQuery, the Jenkinsfile, the Terraform |
| `scripts/`, `design/` | design time: generate, benchmark, estimate_cost, console_files; the generator and the metrics |
| `data/reference/` | public names, companies and addresses the generator reads |
| `data/console/` | the SQL run on BigQuery by hand or by Dataform: the deploy, the run, its checks (`scripts/console_files.py`) |
| `definitions/`, `workflow_settings.yaml` | the repository as a BigQuery Dataform project |
| `reports/` | what the benchmark measured on synthetic data |
| `tests/` | the tests, by kind: standards, unit, functional and performance ([CONTRIBUTING.md](CONTRIBUTING.md)) |

## Read next

| To | Read |
|---|---|
| see how it is built: every stage, table and engine | [architecture](docs/architecture.md) |
| see each job's tables and how data flows between them | [data flow](docs/dataflow.md) |
| understand each method, and why it is the one chosen | [the guide](docs/guide/01-entity-resolution-and-our-task.md) |
| deploy and run it on BigQuery | [operations](docs/operations.md) |
| run it by hand in the BigQuery console, no Python | [console](docs/console.md) |
| run it from BigQuery Dataform | [dataform](docs/dataform.md) |
| know what each stage costs | [performance](docs/performance.md) |
| check the numbers (synthetic data only) | [benchmark](reports/benchmark.md) |
| know where the data comes from | [data](docs/data.md) |
| change the code | [contributing](CONTRIBUTING.md) |
| see what comes next | [roadmap](docs/roadmap.md) |
