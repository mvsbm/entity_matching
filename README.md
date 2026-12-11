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
value in it) and `matched/`. The match table has an empty `decision` column. Reviewers fill it in with `match` or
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
| `nayose/fit_model.py`, `plan_keys.py`, `entities_of.py`, `comparisons.js` | EM, the key plan and connected components (Python UDFs); the comparisons in JavaScript |
| `config/` | `generator.toml` (the synthetic data) |
| `deploy/` | the deploy to BigQuery, the Jenkinsfile, the Terraform |
| `scripts/` | design time: generate (synthetic records), benchmark, estimate_cost |
| `data/reference/` | public names, companies and addresses the generator reads |
| `data/console/` | the SQL run on BigQuery by hand or by Dataform: the deploy (written by `deploy/deploy.py --sql`), the run, its checks |
| `definitions/`, `workflow_settings.yaml` | the repository as a BigQuery Dataform project |
| `reports/` | what the benchmark measured on synthetic data |
| `tests/` | the tests, by kind: standards, unit, functional and performance ([CONTRIBUTING.md](CONTRIBUTING.md)) |

## The call tree

Every function BigQuery runs, and what it calls. Grey is a SQL file, blue a SQL function, green Python, yellow JavaScript
and dashed BigQuery's own. A pale box is opened elsewhere in its diagram, and a purple one in another.

**1. The three jobs.** Read it top to bottom: `build` cleans your records, learns what each agreement is worth, scores the
likely pairs and groups the confirmed ones into entities; `match` then lists the pairs for people to review, and `decide`
reads their answers and groups again.

```mermaid
%%{init: {"flowchart": {"nodeSpacing": 10, "rankSpacing": 90, "curve": "bumpX", "padding": 8}}}%%
flowchart LR
  n0(["build"]):::job
  n0 --> n1[/"mapping.sql<br/>your columns → fields"/]:::file
  n1 --> n2["first_item"]:::sql
  n1 --> n3["read_value"]:::sql
  n3 --> n4["whole_number"]:::sql
  n3 --> n5["cut_short_marked"]:::sql
  n3 --> n6["unlisted"]:::sql
  n6 --> n7["item_read"]:::sql
  n7 --> n8["whole_number"]:::again
  n7 --> n9["cut_short_marked"]:::again
  n1 --> n10["nfkc"]:::sql
  n0 --> n11[/"records.sql<br/>clean"/]:::file
  n11 --> n12["blank"]:::sql
  n11 --> n13["read_value"]:::again
  n11 --> n14["row_hash"]:::sql
  n11 --> n15["nfkc"]:::again
  n11 --> n16["pairs_of"]:::sql
  n11 --> n17["trimmed"]:::sql
  n0 --> n18[/"fit.sql<br/>learn"/]:::file
  n18 --> n19["er_hash"]:::sql
  n18 --> n20["pairs_of"]:::again
  n18 --> n21["records_for_pairs"]:::sql
  n18 --> n22["the comparisons: diagram 2"]:::link
  n18 --> n23["fit_model: diagram 3"]:::link
  n0 --> n24[/"score.sql<br/>find and score"/]:::file
  n24 --> n25["plan_keys"]:::sql
  n25 --> n26("plan"):::py
  n24 --> n27["er_hash"]:::again
  n24 --> n28["points_of"]:::sql
  n28 --> n29["name_bits"]:::sql
  n29 --> n30["bits_at"]:::sql
  n28 --> n31["bits_at"]:::again
  n24 --> n32["the comparisons: diagram 2"]:::link
  n24 --> n33["pairs_of"]:::again
  n24 --> n34["the rules' fuzzy tests: diagram 2"]:::link
  n24 --> n35["probability_of"]:::sql
  n0 --> n36[/"decide.sql<br/>group into entities"/]:::file
  n36 --> n37["blank"]:::again
  n36 --> n38["trimmed"]:::again
  n36 --> n39["entities_of"]:::sql
  n39 --> n40("of"):::py
  n40 --> n41("root"):::py
  n0 --> n42[/"report.sql<br/>count"/]:::file
  n42 --> n43["er_hash"]:::again
  n44(["match"]):::job
  n44 --> n45[/"match.sql<br/>list the pairs"/]:::file
  n45 --> n46["household: diagram 2"]:::link
  n47(["decide"]):::job
  n47 --> n48[/"decide.sql"/]:::again
  classDef job fill:#1f2937,stroke:#1f2937,color:#ffffff
  classDef file fill:#e5e7eb,stroke:#6b7280,color:#111827
  classDef sql fill:#dbeafe,stroke:#2563eb,color:#111827
  classDef py fill:#dcfce7,stroke:#15803d,color:#111827
  classDef again fill:#f9fafb,stroke:#d1d5db,color:#6b7280
  classDef link fill:#ffffff,stroke:#7c3aed,color:#5b21b6
```

<details>
<summary><b>2. Comparing two records</b> (called by fit.sql, score.sql and match.sql)</summary>

Each field of a pair has its own function, which tries cheap tests first (are the values equal? are the lengths too
different?) and runs the slower letter-by-letter comparison (`cl_…`) only when those can't decide.

```mermaid
%%{init: {"flowchart": {"nodeSpacing": 10, "rankSpacing": 90, "curve": "bumpX", "padding": 8}}}%%
flowchart LR
  n0["name_score"]:::sql
  n0 --> n1["name_jw_most"]:::sql
  n1 --> n2["jaro_winkler_most"]:::sql
  n2 --> n3["winkler"]:::sql
  n2 --> n4["common_start"]:::sql
  n1 --> n5["winkler"]:::again
  n1 --> n6["letter_count"]:::sql
  n1 --> n7["common_start"]:::again
  n0 --> n8["cut_from"]:::sql
  n0 --> n9["cl_jaro_winkler_cut"]:::sql
  n9 --> n10{{"jaro_winkler"}}:::js
  n10 --> n11{{"jaro_double"}}:::js
  n11 --> n12{{"chars"}}:::js
  n10 --> n13{{"chars"}}:::again
  n14["name_level"]:::sql
  n15["gamma_company"]:::sql
  n15 --> n16["cl_jaro_winkler_cut"]:::again
  n17["gamma_address"]:::sql
  n17 --> n18["address_close"]:::sql
  n18 --> n19["cl_levenshtein_cut"]:::sql
  n19 --> n20["EDIT_DISTANCE"]:::bq
  n21["gamma_phone"]:::sql
  n21 --> n22["may_be_one_edit"]:::sql
  n21 --> n23["cl_hamming_cut"]:::sql
  n23 --> n24{{"hamming"}}:::js
  n24 --> n25{{"chars"}}:::again
  n26["gamma_cif"]:::sql
  n26 --> n27["may_be_one_edit"]:::again
  n26 --> n28["cl_damerau_levenshtein_cut"]:::sql
  n28 --> n29{{"damerau_levenshtein"}}:::js
  n29 --> n30{{"chars"}}:::again
  n31["gamma_birth"]:::sql
  n31 --> n32["may_be_one_edit"]:::again
  n31 --> n33["cl_damerau_levenshtein_cut"]:::again
  n34["near_name"]:::sql
  n34 --> n35["cl_damerau_levenshtein_cut"]:::again
  n36["near_company"]:::sql
  n36 --> n37["cl_levenshtein_cut"]:::again
  n38["near_address"]:::sql
  n38 --> n39["cl_jaro_winkler_cut"]:::again
  n40["near_phone"]:::sql
  n40 --> n41["may_be_one_edit"]:::again
  n40 --> n42["cl_hamming_cut"]:::again
  n43["household"]:::sql
  n43 --> n44["two_edits_apart"]:::sql
  n44 --> n45["may_be_one_edit"]:::again
  n44 --> n46["cl_damerau_levenshtein_cut"]:::again
  n43 --> n47["cl_damerau_levenshtein_cut"]:::again
  classDef sql fill:#dbeafe,stroke:#2563eb,color:#111827
  classDef js fill:#fef3c7,stroke:#b45309,color:#111827
  classDef bq fill:#ffffff,stroke:#2563eb,color:#111827,stroke-dasharray:4 3
  classDef again fill:#f9fafb,stroke:#d1d5db,color:#6b7280
```

</details>

<details>
<summary><b>3. Learning the model</b> (called by fit.sql)</summary>

`fit` takes the SQL's counts, works out how often values agree by chance, learns how often they agree for the same
customer by guessing and correcting in rounds (`session`), and returns what each agreement is worth.

```mermaid
%%{init: {"flowchart": {"nodeSpacing": 10, "rankSpacing": 90, "curve": "bumpX", "padding": 8}}}%%
flowchart LR
  n0["fit_model"]:::sql
  n0 --> n1("fit"):::py
  n1 --> n2("scope_counts"):::py
  n2 --> n3("rows_of"):::py
  n1 --> n4("exact_u"):::py
  n4 --> n5("comparisons"):::py
  n4 --> n6("counted_u"):::py
  n1 --> n7("given"):::py
  n1 --> n8("learn"):::py
  n8 --> n9("comparisons"):::again
  n8 --> n10("sample_u"):::py
  n10 --> n11("exact_u"):::again
  n10 --> n12("sampled_u"):::py
  n10 --> n13("u_bound"):::py
  n8 --> n14("anchor_counts"):::py
  n8 --> n15("prior_rate"):::py
  n8 --> n16("learn_m"):::py
  n16 --> n17("session"):::py
  n17 --> n18("odds"):::py
  n17 --> n19("first_m"):::py
  n17 --> n20("bits"):::py
  n17 --> n21("seen"):::py
  n17 --> n22("expect"):::py
  n17 --> n23("maximise"):::py
  n23 --> n24("share"):::py
  n8 --> n25("usable"):::py
  n8 --> n26("sensible_m"):::py
  n26 --> n27("comparisons"):::again
  n26 --> n28("fuzzy_without_exact"):::py
  n26 --> n29("at_least_else"):::py
  n26 --> n30("at_least_looser"):::py
  n1 --> n31("sampled_u"):::again
  n1 --> n32("comparisons"):::again
  n1 --> n33("fitted"):::py
  n33 --> n34("bits"):::again
  n1 --> n35("assemble"):::py
  n35 --> n36("exact_u"):::again
  n35 --> n37("u_bound"):::again
  n35 --> n38("sensible_m"):::again
  classDef sql fill:#dbeafe,stroke:#2563eb,color:#111827
  classDef py fill:#dcfce7,stroke:#15803d,color:#111827
  classDef again fill:#f9fafb,stroke:#d1d5db,color:#6b7280
```

</details>

## Read next

| To | Read |
|---|---|
| see how it is built: every stage, table and engine | [architecture](docs/architecture.md) |
| understand each method, and why it is the one chosen | [the guide](docs/guide/01-entity-resolution-and-our-task.md) |
| deploy and run it on BigQuery | [operations](docs/operations.md) |
| run it by hand in the BigQuery console, no Python | [console](docs/console.md) |
| run it from BigQuery Dataform | [dataform](docs/dataform.md) |
| know what each stage costs | [performance](docs/performance.md) |
| check the numbers (synthetic data only) | [benchmark](reports/benchmark.md) |
| know where the data comes from | [data](docs/data.md) |
| change the code | [contributing](CONTRIBUTING.md) |
| see what comes next | [roadmap](docs/roadmap.md) |
