# nayose: entity resolution for Japanese customer records

nayose finds the customer records that belong to one person or one company. This page is for everyone who works with
nayose. It says what nayose does and where it runs, and it points each reader to the page for their task.

## What nayose does

How does nayose find the records of one customer? One customer often has several records, and these records can write
the same fact in different ways. nayose compares the records on their names in katakana, their addresses, phone
numbers, customer numbers (CIF numbers) and birth dates. It needs no examples of known matches. It never joins two
records by itself: people decide the pairs that it lists, and their decisions form the entities. An **entity** is the
person or company behind one or more records.

```mermaid
---
title: "Data-flow diagram: the five steps of nayose"
---
flowchart LR
  input[("Customer data<br/>one row per record")]
  clean["1 Standardize<br/>writes each value in one form"]
  pairs["2 Find candidate pairs<br/>pairs the records that share a blocking key"]
  score["3 Score<br/>weighs how each pair agrees"]
  people(["4 Decide<br/>people give match or no_match"])
  join["5 Link<br/>forms entities from the match decisions"]
  entities[("Entities<br/>each record's entity")]
  input -->|"Provides each record"| clean
  clean -->|"Passes the standardized records"| pairs
  pairs -->|"Passes the candidate pairs"| score
  score -->|"Lists the open pairs at or above the review threshold"| people
  people -->|"Return a decision for each pair"| join
  join -->|"Writes each record's entity"| entities
```

1. nayose standardizes every record, so that one fact written in two ways compares equal. It treats a **dummy value**,
   such as a phone number that far more records share than one customer could, as missing.
2. nayose finds the **candidate pairs**. One million records make 500 billion pairs, which is too many to compare. So
   nayose compares only the records that share a **blocking key**, such as a phone number.
3. nayose scores each candidate pair. The **score** adds up how much the agreement of each field counts. nayose learns
   these weights from the records themselves.
4. People decide. They choose a **review threshold**, and nayose lists the **open pairs** at or above it. An open pair
   is a pair whose records are not one entity yet and that nobody has called `no_match`. For each pair that people
   decide, they give the decision `match` or `no_match`.
5. nayose links the records. The records that `match` decisions connect form one entity, and the table `gold` gives
   each record its entity.

The [guide](docs/guide.md) explains each step with an example and with numbers.

## Where nayose runs

Where can these steps execute? The method is BigQuery SQL, with one file per stage in `nayose/sql/`. BigQuery executes
the SQL as it is written, and DuckDB executes it after sqlglot translates it. The results of the steps form a **run**:
a set of tables in a BigQuery dataset or in a DuckDB file.

| Setup | How the jobs start | Status | Page |
|---|---|---|---|
| BigQuery console | A user pastes the SQL files of `data/console/` into the BigQuery console. | In use | [Console guide](docs/console.md) |
| PC | A user runs `python -m nayose` on a PC, and DuckDB executes the SQL. | Planned | [Run nayose on a Windows PC](#run-nayose-on-a-windows-pc) |
| Jenkins | Jenkins deploys nayose to BigQuery and runs each job that a user starts. | Planned | [Operations](docs/operations.md) |
| Dataform | A Dataform workflow executes the SQL files of `data/console/`. | Planned | [Dataform guide](docs/dataform.md) |

The code of every setup is in this repository. Each setup has its own design document, which
`python scripts/design.py SETUP` writes. The design document of the setup in use is
[architecture.md](docs/architecture.md).

## Which page to read

Which page answers your question? Each page serves one need. A how-to guide gives the steps of a task, a reference
lists facts to look up, and an explanation says how something works and why.

| To | Read | Kind |
|---|---|---|
| operate nayose in the BigQuery console, and review and decide pairs | [Console guide](docs/console.md) | How-to guide |
| understand how nayose matches records, and why it works this way | [Guide](docs/guide.md) | Explanation |
| look up the input's columns, the tables of a run or the format of the decisions | [Data](docs/data.md) | Reference |
| look up how each job's work grows, and what more BigQuery slots shorten | [Performance](docs/performance.md) | Reference |
| see the quality that nayose reaches on generated records | [Benchmark](reports/benchmark.md) | Reference |
| understand how nayose is built and why | [Architecture](docs/architecture.md) | Explanation |
| change the method or the code | [CONTRIBUTING.md](CONTRIBUTING.md) | How-to guide |
| set up the planned Jenkins setup, or run nayose on a PC | [Operations](docs/operations.md) | How-to guide |
| set up the planned Dataform setup | [Dataform guide](docs/dataform.md) | How-to guide |
| know where the names and addresses of the generated records come from | [Sources](data/reference/SOURCES.md) | Reference |

## Run nayose on a Windows PC

This setup is planned. The steps below run nayose on a Windows PC with Python 3.12 or later. Open PowerShell in this
folder, and run the commands in order.

```powershell
# 1. Install the Python packages in .venv. Do it once, and again after each git pull.
powershell -ExecutionPolicy Bypass -File setup_venv.ps1

# 2. Put the Parquet files in records\. Then build the run in the folder runs\prod.
.venv\Scripts\python -m nayose build records\ --out runs\prod --compute temp_directory=runs\spill

# 3. List the open pairs from -7 points up, the highest first, in runs\prod\matched\points--7.parquet.
.venv\Scripts\python -m nayose match --out runs\prod --threshold -7

# 4. Fill in the column decision with match or no_match, and save the file. The decide job reads it.
.venv\Scripts\python -m nayose decide decided.parquet --out runs\prod
```

- **The input files** need the columns that `[input]` in `nayose/config.toml` lists. A missing column is read as
  empty. nayose reads the files in place and never copies them. git ignores the folders `records\` and `runs\`.
- **To build again** after the code or the files change, add `--overwrite`. People's decisions stay.
- **`runs\prod\report.txt`** describes the run on one page. It contains counts and no value of a record.
- **Memory:** nayose uses a quarter of the machine's memory by default, and then it uses the disk. `--compute
  memory_limit=8GB temp_directory=runs\spill` gives it more memory
  ([performance](docs/performance.md#memory-and-disk-on-a-pc)).
- **The threshold** is the user's choice, and a higher threshold lists fewer pairs. A run keeps no pair below −7 points
  (`keep_from` in `nayose/config.toml`). `--sample N` lists N pairs of every band of points. Once people decide them,
  report.txt shows how many pairs of each band are matches.

Two more jobs add new records and look up one record:

```powershell
# Add new records to the run.
.venv\Scripts\python -m nayose update new_records.parquet --out runs\prod

# Show the entities that one record would join: a record of the run, or values typed in.
.venv\Scripts\python -m nayose lookup --out runs\prod --record 1234
.venv\Scripts\python -m nayose lookup --out runs\prod FULL_NAME_KANA=ヤマダタロウ PHONE_NUM_PHONE=0312345678
```

Each job prints one JSON object. Exit code 2 means a mistake that the user can fix, and the field `fix` of the JSON says
how. Exit code 75 means that another job is writing the run ([operations](docs/operations.md#running-on-a-pc)).

## Try nayose on Linux or macOS with generated records

The commands below make generated records, build a run from them, and run the tests.

```bash
python3 -m venv .venv && .venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/generate.py      # writes data/medallion/bronze/{train,val,test}.parquet
.venv/bin/python -m nayose build data/medallion/bronze/train.parquet --out workspaces/demo
.venv/bin/python -m nayose match --out workspaces/demo --threshold 6
.venv/bin/python -m pytest -n auto        # runs the tests
```

The generator writes synthetic records from public names, companies and addresses
([sources](data/reference/SOURCES.md)). It knows which customer each record belongs to, so the benchmark can measure
how many true pairs nayose finds. The other jobs work as on a Windows PC.

## The repository

| Path | What it contains |
|---|---|
| `nayose/sql/` | The method: one SQL file per stage (functions, records, fit, score, decide, match, lookup and report). |
| `nayose/config.toml` | The values that the SQL reads, with one section per stage. |
| `nayose/mapping.sql` | The mapping of the input's columns to fields. Each deployment can have its own. |
| `nayose/__init__.py` | The place to start reading: the files in order, the words that they use, and the jobs. |
| `nayose/__main__.py`, `lookup.py`, `reporting.py` | The commands and the folder of a run on a PC, the lookup of one record, and report.txt. |
| `nayose/method.py` | The code that reads the statements of the SQL files and the values of config.toml. |
| `nayose/engines.py` | DuckDB and BigQuery: the translation of the SQL, and DuckDB's twins of the functions. |
| `nayose/procedures.py` | The statements of the deploy: the functions, and one procedure per job. |
| `nayose/fit_model.py`, `plan_keys.py`, `entities_of.py`, `comparisons.js` | The Python functions that BigQuery calls (the learning of the model, the key plan and the linking), and the comparisons in JavaScript. |
| `config/generator.toml` | The settings of the generated records. |
| `deploy/` | The deploy to BigQuery. It also holds the Jenkinsfile, the job runner and the Terraform of the planned Jenkins setup. |
| `scripts/` | The tools for development: generate (generated records), benchmark, estimate_cost and design (the design document of each setup). |
| `data/reference/` | The public names, companies and addresses that the generator reads. |
| `data/console/` | The SQL files that a user pastes into the BigQuery console: the deploy (written by `deploy/deploy.py --sql`), the run and its checks. |
| `definitions/`, `workflow_settings.yaml` | The files that make the repository a BigQuery Dataform project, for the planned Dataform setup. |
| `reports/` | What the benchmark measured on generated records. |
| `tests/` | The tests, by kind: standards, unit, functional and performance ([CONTRIBUTING.md](CONTRIBUTING.md#the-tests)). |
