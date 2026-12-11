# Operations: nayose on Google Cloud

For the DevOps team and the people who run the jobs. The code is in `deploy/`. This page covers what people do: once per environment, on every release, for each job, and when something goes wrong.

## What runs where

| Part | What it does | Defined in |
|---|---|---|
| GitHub Actions | gates every pull request: the lint, the tests, the Terraform formatted and valid | `.github/workflows/` |
| Jenkins | ships what main holds: staging, a person's approval, then prod; runs one job in prod when asked | `deploy/Jenkinsfile` |
| dataset `nayose` | the run: its tables, the functions, one procedure per job | `deploy/terraform/main.tf`; its contents by `deploy/deploy.py` |
| bucket `PROJECT-nayose-runs` | the jobs' input files, in `in/`; a deleted object can be brought back for a week | `deploy/terraform/main.tf` |
| secret `nayose-mapping` | prod's `mapping.sql`, which the prod deploy builds the procedures with | `deploy/terraform/main.tf`; the value is the DevOps team's |
| service accounts | `nayose-deployer` makes the dataset's functions and procedures; `nayose-runtime` loads inputs and calls the procedures | `deploy/terraform/iam.tf` |
| Workload Identity Federation | exchanges Jenkins' OIDC token for either account, so no key is needed (optional) | `deploy/terraform/iam.tf` |
| budget | the month's spending, with alerts at 50%, 90% and 100% (optional) | `deploy/terraform/main.tf` |

Staging and prod are each a project of their own, made by the same Terraform with their own variables. A run on BigQuery is its dataset's tables. The bucket holds only inputs.

## Setting up an environment

Once per project, staging first.

1. **Terraform** (`deploy/terraform/`: Terraform 1.6 or later; the google provider 6.x, at `.terraform.lock.hcl`'s hashes). Copy `staging.tfvars.example` or `prod.tfvars.example` to `ENV.tfvars` and fill it in. Then run:
   ```
   terraform init -backend-config="bucket=STATE_BUCKET" -backend-config="prefix=nayose/ENV"
   terraform apply -var-file=ENV.tfvars
   ```
   The state lives in a bucket of the team's, never in the repository. The apply also turns on the APIs the jobs use (`main.tf` `services`).

   | Variable | Sets | Default |
   |---|---|---|
   | `project` | the environment's project | required |
   | `environment` | `staging` or `prod`. Staging's runtime account may write the bucket (for the smoke test's file) | required |
   | `region`, `bigquery_location` | where the bucket and the datasets are | `asia-northeast1` |
   | `dataset` | the run's dataset; the same in both projects, as Jenkins' `NAYOSE_DATASET` names both | `nayose` |
   | `bucket` | the bucket of the jobs' input files | `PROJECT-nayose-runs` |
   | `jenkins_oidc_issuer`, `jenkins_oidc_subject` | Jenkins' OIDC issuer, and the token subject of its job; empty means keys instead | empty |
   | `alert_emails` | who the budget emails | none |
   | `billing_account`, `monthly_budget`, `budget_currency` | the budget; with no billing account there is none | empty, 0, `JPY` |

   Outputs: `dataset`, `bucket`, `runtime_service_account`, `deployer_service_account`, `mapping_secret`, `workload_identity_provider`.
2. **The column mapping, in prod:** `gcloud secrets versions add nayose-mapping --project=PROD_PROJECT --data-file=mapping.sql`. The file is the deployment's mapping, in `nayose/mapping.sql`'s form ([data](data.md#the-mapping-columns-to-fields)). It holds column names, never a record. Staging deploys the repository's `nayose/mapping.sql` instead, because the smoke test's generated file needs it; staging's secret stays empty.
3. **Credentials:** four Jenkins file credentials, one per account and project: `nayose-staging-deployer`, `nayose-staging-runtime`, `nayose-prod-deployer`, `nayose-prod-runtime`.
   - **Best:** a Workload Identity Federation configuration, where Jenkins issues OIDC tokens (its OpenID Connect Provider plugin): `gcloud iam workload-identity-pools create-cred-config WORKLOAD_IDENTITY_PROVIDER --service-account=ACCOUNT_EMAIL --credential-source-file=TOKEN_FILE --output-file=FILE`. No key exists to leak.
   - **Otherwise:** a key of the account, rotated at least every 90 days.
4. **The Jenkins job:** a multibranch pipeline on the repository, with script path `deploy/Jenkinsfile`.
   - **Environment:** `STAGING_PROJECT`, `PROD_PROJECT`, and `APPROVERS` (the Jenkins users or group that may promote to prod). Where Terraform's `dataset` or staging's `bucket` isn't the default, also `NAYOSE_DATASET` and `NAYOSE_STAGING_BUCKET`, set to the same.
   - **A mapping that reads a table of yours** (its `FROM` names one, and jobs are given no file): grant `nayose-runtime` *BigQuery Data Viewer* on that table's dataset, or every job is denied.
   - **Agents need:** Python 3.12 or later with `venv`, and the gcloud CLI. The BigQuery client comes from pip (`deploy/requirements.txt`).
   - **Plugins:** Pipeline and Credentials Binding.

## A release

Every push to main goes through these stages (`deploy/Jenkinsfile`, one build at a time):

| Stage | What happens | Runs as |
|---|---|---|
| Checks | each pull request, and each push to main: the code's and the SQL's rules (`ruff`, `mypy`, `complexipy`, `sqlfluff`) and every test | — |
| Staging | `deploy/deploy.py STAGING_PROJECT.DATASET` (`DATASET`: Terraform's `dataset`, `nayose` by default): a stub of each job's procedure that refuses, then the functions, then the procedures in the stubs' place, so a deploy stopped partway leaves every job refusing ("deploy again"), never one calling half a version. Then the smoke test (`deploy/smoke.py`): a generated file of 2,000 entities is copied to `in/smoke.parquet`, built by BigQuery there and by DuckDB on the agent, and the two runs' scored pairs and entities are compared row for row, with an edit distance on kanji (BigQuery's own counts characters, as the twin does) | deployer, then runtime |
| Approve | someone in `APPROVERS` promotes the commit; this waits up to 7 days | — |
| Prod | the same commit made in prod's dataset, with the secret's mapping | deployer |

Every deploy statement is `CREATE OR REPLACE`, so deploying again gives the same result, and rolling back means replaying an earlier commit. A deploy leaves the run's tables alone: a change to the method reaches them only through a build. Nobody changes the datasets, the bucket or the accounts by hand: a change is a pull request, applied by Jenkins or Terraform.

## Running a job in prod

Start the Jenkins job on main with `JOB` and `ARGS` (space-separated). Only the Run stage runs, as `nayose-runtime` (`deploy/run.py`):

| JOB | ARGS | What it does |
|---|---|---|
| `build` | `gs://PROJECT-nayose-runs/in/…parquet` …, or none | makes the run again from these records (with none, from the table the mapping's `FROM` names); people's decisions stay |
| `update` | the batch's `gs://` files, or none | adds a batch to the run (with none, the table the mapping's `FROM` names) |
| `decide` | a filled-in match table's `gs://` files | stores people's decisions and makes the entities again |
| `match` | a threshold, in points (`8`) | writes the table `nayose.matched`: the pairs at that threshold or more |
| `undo` | none | undoes a job whose process died: every table as that job found it |
| `lookup` | `--record ID`, or `COLUMN=VALUE` words (no spaces: Jenkins splits `ARGS` on them) | looks a record up, with prod's column mapping (the secret `nayose-mapping`, which the runtime account reads); the answer, which holds records' values, goes to the table `nayose.looked_up` (`asked`, `asked_at`, `answer` as JSON), and the job prints only that it did. It refuses while a job runs (exit 75). In Jenkins, look up by `--record ID`: Jenkins keeps a build's `ARGS`, so typed values would stay with it |

build and update print `report.txt`, which Jenkins archives. It holds no record's value, so it can be shared. On BigQuery it has no COLUMNS NOT MAPPED section, STEPS has one line, for the whole job, and SLOWEST STATEMENTS, the job's ten slowest statements on DuckDB, is left out. A refusal, such as a decisions file with a bad row, fails the build with BigQuery's error, which says what to fix. People put the input files in `in/`; the runtime account only reads them.

**All or nothing.** A job first makes the table `job_running` (the job, its start, the dataset's tables) and clones each table the job writes as `before__<table>`: the tables its procedure writes, as the dataset holds it (`INFORMATION_SCHEMA.ROUTINES`), and those a file is loaded into, so a match clones its `matched` alone and a decide `decisions` and `gold`. Where the dataset holds no procedure for the job, or only a stub, it clones every table. A clone bills no bytes, and it shares the table's storage until either changes. A job that fails is undone: each table is made again from its clone, and a table the job made is dropped; it exits 1 with a JSON line that says what failed, as it does for an interrupt it can undo at once. Then the clones go, and so do the tables the job's files were loaded into (`input`, `given`): the raw records and decisions outlive no job. A job done renames `job_running` to `before__job_running`, so that no job, undo or lookup finds it, then drops it and the clones; the next job drops any left. A job that finds `job_running` exits 75: another job is running, or one's process died. For the latter, run `undo`. BigQuery carries on a query or a load its caller left, so `undo` exits 75 while a query of that job's session still runs, or a load into `input` or `given` (it reads its own jobs: the custom role `nayoseRuntimeJobs`, `bigquery.jobs.list`), and undoes it once none does; an undo that failed or stopped partway can run again. A job interrupted while its file loads, its clones are made or its procedure runs (an interrupt, a client's timeout) exits 75 with what stopped it: run `undo` once that query or load ends. The run's view (`compared`) isn't a table: a first build that fails leaves it, and the next build makes it again. A procedure called other than through `deploy/run.py` is neither marked nor undone.

## Running from the BigQuery console, or from Dataform

By hand, with no Python, Terraform or Jenkins: [console](console.md). As a Dataform workflow, the same SQL: [dataform](dataform.md). The deploy is the file `deploy/deploy.py --sql DIR` writes; the records are the table the mapping's `FROM` names, which a build or an update given no file reads (`deploy/run.py PROJECT.DATASET build`).

## Running locally

```
python -m nayose build records.parquet --out runs/main         a run's first batch
python -m nayose update batch.parquet --out runs/main          a batch added
python -m nayose match --out runs/main --threshold -7          matched/points--7.parquet
python -m nayose decide decided.parquet --out runs/main        people's decisions applied
python -m nayose lookup --out runs/main --record 1234          or COLUMN=VALUE …, or --file FILE
```

- **A run is a folder:** `run.duckdb` (its tables), `report.txt`, `matched/`, `timings.json` (each job's statements' seconds, for its next progress line) and `bigquery_model.sql` (the build's model: a BigQuery build where the dataset holds `given_model`, which it makes, keeps that model and learns none; [console.md](console.md)).
- **One writer at a time:** build, update and decide take the folder's lock (`.lock`). The system frees the lock when the process ends, even if it dies, so none is ever left behind. A writer works on `run.duckdb.new` and puts it in place whole when done, so a job that fails or is killed leaves `run.duckdb` as it was; the next writer removes a leftover `run.duckdb.new` and its `run.duckdb.new.wal`. match reads a copy of its own, and a lookup the run itself, read-only (a copy on Windows, where an open file can't be replaced); neither waits. Every job but a lookup needs free disk for one more copy of `run.duckdb` (a lookup on Windows too).
- **What a job prints:** one JSON object on stdout, and each stage's seconds as a JSON line on stderr. In a terminal, a build or an update also shows a progress line on stderr: `[########------------]  41%  3:10 so far | about 4:30 left | now: score.sql: listed (0:42)`. The time left comes from the seconds each statement took the last time the job ran in that folder, at this run's pace, so a job's second run in a folder estimates best; its first uses a profile measured on a 1.27M-record build. A step that runs past its estimate says so rather than showing 0:00. On Windows, run it in PowerShell or Windows Terminal (cmd too): Git Bash may not count as a terminal to Python, and then only the JSON lines show.

| Exit | Means | Then |
|---|---|---|
| 0 | done, including an update with nothing new (`added: 0`) | |
| 2 | a mistake people fix: the JSON's `error` says what is wrong, and `fix` how to fix it | fix it and run again |
| 75 | another job is writing the run | try again later |
| 1 | a bug: a traceback on stderr; the run is as it was | report it |

- **Limits:** `--compute` gives build and update DuckDB's settings, such as `memory_limit=8GB threads=4 temp_directory=/big/disk`. Past `memory_limit`, DuckDB spills to `temp_directory`. Without it, `memory_limit` is a quarter of the machine's memory (DuckDB's own default is 80%), leaving the rest to Python and to the machine's other work.
- **Building again:** `python -m nayose build FILES --out runs/main --overwrite` replaces the run and keeps people's decisions. The old run stays until the new one is complete. Build again after any change to the method: the code of `nayose/sql/` or `mapping.sql` (a comment may change), `config.toml`'s values, or the functions the deploy makes (`procedures.functions`: `strings.js`, the hash, `nfkc`, `em.py`, `plan.py`, `entities.py`). report.txt's second line names the method the run was made by (`method <fingerprint>`). An update, a decide, a match or a lookup by a different method, values or mapping is refused (exit 2; on BigQuery, the procedure's error). report.txt says to build again once the run has grown by `[fit] rebuild_after` (a tenth) since its build: an update scores with the build's model, whose u the growth makes stale. Changing that value is a change to `config.toml`, so it too means a build.
- **Backup and restore:** copy `run.duckdb` at any time, since writers never change it in place. To restore, copy it back while no job is writing.
- **Another config or mapping:** set `NAYOSE_CONFIG` or `NAYOSE_MAPPING` to its path.

## Checking on a BigQuery sandbox

```
pip install pydata-google-auth     # once; the first run opens a browser to sign in
python deploy/bigquery_check.py PROJECT [--entities 400] [--plans plans.json] [--keep]
```

- **What it does:** it deploys nayose (`deploy/deploy.py`) in `PROJECT.nayose_check`, made anew, and runs every job through `deploy/run.py` on generated records, as `tests/functional/test_results.py` makes its runs: a build with two crowds of 70 (the gate skips one block and lists the other), an update that finds a placeholder and makes records again, a match, people's decisions, a match again, four lookups, and a decide given a wrong file, which is refused and undone. DuckDB runs the same jobs on the same files. Every table each job keeps, each lookup's answer, and the functions (the comparisons and `er_hash` on pairs of names, `nfkc` on every code point) must be the same on both. It prints a line a check (PASS, FAIL, or SKIP for a table temporary on BigQuery) and exits 1 if any failed.
- **What it costs: nothing.** It runs only where billing is off, a sandbox: it first makes sure the project refuses an INSERT, and stops if it doesn't.
- **A sandbox's limits:** 10 GiB of storage in its whole life (deleting a table gives none of it back), 1 TiB of queries a month, tables gone after 60 days. A run writes about 8 KB a record: the default 400 entities about 6 MB, 100k records about 0.8 GB. Past 4,000 entities it compares each table's row count, not its rows.
- **How it differs from prod:** a sandbox refuses DML, so the check's client sends each INSERT, DELETE and UPDATE as the DDL that leaves its table the same rows (a table clustered as the SQL first made it), and holds `records`' columns to `records.sql`'s types, as an INSERT would. It loads the jobs' files from this machine, as a sandbox has no Cloud Storage. So DML as BigQuery runs it, Cloud Storage and a billed project's costs are left to staging's smoke test (`deploy/smoke.py`).
- **`--plans`:** each procedure's statements with what BigQuery measured (wall clock, slot time, bytes processed and billed) and each one's query plan, as JSON; the costliest are printed a job.

Run it after a change to `nayose/sql/`, to the procedures (`nayose/procedures.py`) or to `deploy/`.

## What isn't there yet

- **What only a billed project shows.** Every job has run on a BigQuery sandbox, each table the same as DuckDB's (`deploy/bigquery_check.py`). A sandbox can't show DML as BigQuery runs it, a load from Cloud Storage, or a billed project's costs and quotas. Confirm these on the first staging deploy: the OIDC token each WIF configuration reads is on the agent, since the Jenkinsfile binds only the configuration file; the smoke test says `the same`.

## What the DevOps team decides

These are good practice the repository can't set for you:

- **No service account keys:** Workload Identity Federation, and an organisation policy that forbids keys.
- **A VPC Service Controls perimeter** around both projects: Storage, BigQuery and Secret Manager.
- **Customer-managed encryption keys** for the bucket, the datasets and the secret, where policy asks for them.
- **Data Access audit logs** for Storage and BigQuery, and how long logs and the bucket's soft delete keep things. The run's dataset is billed by its compressed bytes and keeps 2 days of time travel, the least BigQuery keeps (`deploy/terraform/main.tf`); lengthen it only if people restore by hand, as storage bills each day.
- **A daily query quota** for `nayose-runtime` (BigQuery's query usage per user per day), above the largest job's bytes billed (its `nayose_job` label in `INFORMATION_SCHEMA.JOBS`), so that a runaway scan stops there.
- **Who is in `APPROVERS`,** who receives `alert_emails`, and who may write prod's `in/`.
