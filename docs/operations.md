# Operations: nayose on Google Cloud

Jenkins, its Terraform and the Google Cloud resources below are planned but not set up yet. Today, people run nayose by
hand in the BigQuery console ([console](console.md)) or [on a PC](#running-on-a-pc).

For the DevOps team and the people who run the jobs. The code is in `deploy/`. This page covers what people do: once per
environment, on every release, for each job, and when something goes wrong.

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

Staging and prod are each a project of their own, made by the same Terraform with their own variables. A run on BigQuery
is its dataset's tables. The bucket holds only inputs.

## Setting up an environment

Once per project, staging first.

1. **Terraform** (`deploy/terraform/`: Terraform 1.6 or later; the google provider 6.x, at `.terraform.lock.hcl`'s
   hashes). Copy `staging.tfvars.example` or `prod.tfvars.example` to `ENV.tfvars` and fill it in. Then run:
   ```
   terraform init -backend-config="bucket=STATE_BUCKET" -backend-config="prefix=nayose/ENV"
   terraform apply -var-file=ENV.tfvars
   ```
   The state lives in a bucket of the team's, never in the repository. The apply also turns on the APIs the jobs use
   (`main.tf` `services`).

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

   Outputs: `dataset`, `bucket`, `runtime_service_account`, `deployer_service_account`, `mapping_secret`,
   `workload_identity_provider`.
2. **The column mapping, in prod:** `gcloud secrets versions add nayose-mapping --project=PROD_PROJECT
   --data-file=mapping.sql`. The file is the deployment's mapping, in `nayose/mapping.sql`'s form
   ([data](data.md#the-mapping-columns-to-fields)). It holds column names, never a record. Staging deploys the
   repository's `nayose/mapping.sql` instead, because the smoke test's generated file needs it; staging's secret stays
   empty.
3. **Credentials:** four Jenkins file credentials, one per account and project: `nayose-staging-deployer`,
   `nayose-staging-runtime`, `nayose-prod-deployer`, `nayose-prod-runtime`.
   - **Best:** a Workload Identity Federation configuration, where Jenkins issues OIDC tokens (its OpenID Connect
     Provider plugin): `gcloud iam workload-identity-pools create-cred-config WORKLOAD_IDENTITY_PROVIDER
     --service-account=ACCOUNT_EMAIL --credential-source-file=TOKEN_FILE --output-file=FILE`. No key exists to leak.
   - **Otherwise:** a key of the account, rotated at least every 90 days.
4. **The Jenkins job:** a multibranch pipeline on the repository, with script path `deploy/Jenkinsfile`.
   - **Environment:** `STAGING_PROJECT`, `PROD_PROJECT`, and `APPROVERS` (the Jenkins users or group that may promote to
     prod). Where Terraform's `dataset` or staging's `bucket` isn't the default, also `NAYOSE_DATASET` and
     `NAYOSE_STAGING_BUCKET`, set to the same.
   - **A mapping that reads a table of yours** (its `FROM` names one, and jobs are given no file): grant
     `nayose-runtime` *BigQuery Data Viewer* on that table's dataset, or every job is denied.
   - **Agents need:** Python 3.12 or later with `venv`, and the gcloud CLI. The BigQuery client comes from pip
     (`deploy/requirements.txt`).
   - **Plugins:** Pipeline and Credentials Binding.

## A release

Every push to main goes through these stages (`deploy/Jenkinsfile`, one build at a time):

| Stage | What happens | Runs as |
|---|---|---|
| Checks | each pull request, and each push to main: the code's and the SQL's rules (`ruff`, `mypy`, `complexipy`, `sqlfluff`) and every test | — |
| Staging | `deploy/deploy.py STAGING_PROJECT.DATASET` (`DATASET`: Terraform's `dataset`, `nayose` by default): a stub of each job's procedure that refuses, then the functions, then the procedures in the stubs' place, so a deploy stopped partway leaves every job refusing ("deploy again"). Then the smoke test (`deploy/compare_engines.py`): a generated file of 2,000 entities is built by BigQuery and by DuckDB on the agent, and the two runs' scored pairs and entities are compared row for row | deployer, then runtime |
| Approve | someone in `APPROVERS` promotes the commit; this waits up to 7 days | — |
| Prod | the same commit made in prod's dataset, with the secret's mapping | deployer |

Every deploy statement is `CREATE OR REPLACE`, so deploying again gives the same result, and rolling back means
replaying an earlier commit. A deploy leaves the run's tables alone: a change to the method reaches them only through a
build. Nobody changes the datasets, the bucket or the accounts by hand: a change is a pull request, applied by Jenkins
or Terraform.

## Running a job in prod

Start the Jenkins job on main with `JOB` and `ARGS` (space-separated). Only the Run stage runs, as `nayose-runtime`
(`deploy/run.py`):

| JOB | ARGS | What it does |
|---|---|---|
| `build` | `gs://PROJECT-nayose-runs/in/…parquet` …, or none | makes the run again from these records (with none, from the table the mapping's `FROM` names); people's decisions stay |
| `update` | the batch's `gs://` files, or none | adds a batch to the run (with none, the table the mapping's `FROM` names) |
| `decide` | a filled-in match table's `gs://` files | stores people's decisions and makes the entities again |
| `match` | a threshold, in points (`8`) | writes the table `nayose.matched`: the pairs at that threshold or more |
| `undo` | none | undoes a job whose process died: every table as that job found it |
| `lookup` | `--record ID`, or `COLUMN=VALUE` words (no spaces: Jenkins splits `ARGS` on them) | looks a record up. The answer holds records' values, so it goes to the table `nayose.looked_up` (`asked`, `asked_at`, `answer` as JSON), and the job prints only that it did. It refuses while a job runs (exit 75). Look up by `--record ID`: Jenkins keeps a build's `ARGS`, so typed values would stay with it |

build and update print `report.txt`, which Jenkins archives. It holds no record's value, so it can be shared. On
BigQuery it has no COLUMNS NOT MAPPED section, STEPS has one line, for the whole job, and SLOWEST STATEMENTS, the job's
ten slowest statements on DuckDB, is left out. A refusal, such as a decisions file with a bad row, fails the build with
BigQuery's error, which says what to fix. People put the input files in `in/`; the runtime account only reads them.

**All or nothing.** A job that fails leaves the run as it found it:

1. The job makes the table `job_running` and clones each table it will write, as `before__<table>`. A clone bills no
   bytes.
2. If it fails, each table is made again from its clone, a table the job made is dropped, and the job exits 1 with a
   JSON line that says what failed.
3. Either way the clones go, and so do the tables its files were loaded into (`input`, `given`): the raw records and
   decisions outlive no job.

**Exit 75** means that `job_running` is there: another job is running, or one's process died.

- In the second case, run `undo`. BigQuery finishes a query or a load whose caller is gone, so `undo` itself exits 75
  until that ends, then undoes the job. It can be run again if it is interrupted.
- A job interrupted while it loads, clones or runs exits 75 too, and says what stopped it: run `undo`.

A procedure called other than through `deploy/run.py` is neither marked nor undone.

## Running from the BigQuery console, or from Dataform

By hand, with no Python, Terraform or Jenkins: [console](console.md). As a Dataform workflow, the same SQL:
[dataform](dataform.md). The deploy is the file `deploy/deploy.py --sql DIR` writes; the records are the table the
mapping's `FROM` names, which a build or an update given no file reads (`deploy/run.py PROJECT.DATASET build`).

## Running on a PC

The commands are in the [README](../README.md#run-it-on-your-own-records-on-a-windows-pc).

- **A run is a folder:** `run.duckdb` (its tables), `report.txt`, `matched/`, and `timings.json` (each statement's
  seconds, for the next progress line).
- **One writer at a time.** build, update and decide take the folder's lock (`.lock`), which the system frees when the
  process ends, even if it dies. A writer works on `run.duckdb.new` and puts it in place when done, so a job that fails
  leaves `run.duckdb` as it was. match and lookup never wait. Every job but a lookup needs free disk for one more copy
  of `run.duckdb` (a lookup on Windows too).
- **What a job prints:** one JSON object on stdout, and each stage's seconds as a JSON line on stderr. In a terminal, a
  build or an update also shows a progress line: the share done, the time so far, the time left and the statement
  running. On Windows, run it in PowerShell or Windows Terminal: Git Bash may not count as a terminal to Python.

| Exit | Means | Then |
|---|---|---|
| 0 | done, including an update with nothing new (`added: 0`) | |
| 2 | a mistake people fix: the JSON's `error` says what is wrong, and `fix` how to fix it | fix it and run again |
| 75 | another job is writing the run | try again later |
| 1 | a bug: a traceback on stderr; the run is as it was | report it |

- **Limits:** `--compute` gives build and update DuckDB's settings, such as `memory_limit=8GB threads=4`
  ([performance](performance.md#memory-and-disk-on-a-pc)).
- **Building again:** `build FILES --out RUN --overwrite` replaces the run and keeps people's decisions. Build again
  when
  - **the method changed:** the SQL, the mapping, `config.toml`'s values or the functions (a comment may change). Until
    then every other job refuses the run (exit 2). report.txt's second line names the method that built it;
  - **the run has grown by a tenth** (`[fit] rebuild_after`): an update scores with the build's model, and report.txt
    says when it is stale.
- **Backup and restore:** copy `run.duckdb` at any time, since writers never change it in place. To restore, copy it
  back while no job is writing.
- **Another config or mapping:** set `NAYOSE_CONFIG` or `NAYOSE_MAPPING` to its path.

## Checking on a BigQuery sandbox

```
pip install pydata-google-auth     # once; the first run opens a browser to sign in
python deploy/bigquery_check.py PROJECT [--entities 400] [--plans plans.json] [--keep]
```

- **What it does:** it deploys nayose in `PROJECT.nayose_check`, made anew, and runs every job on generated records, on
  BigQuery and on DuckDB. Every table each job keeps, each lookup's answer and the functions must be the same on both.
  It prints a line a check (PASS, FAIL, or SKIP for a table temporary on BigQuery) and exits 1 if any failed.
- **What it costs: nothing.** It runs only where billing is off, and stops if the project takes an INSERT.
- **A sandbox's limits:** 10 GiB of storage in its whole life (deleting a table gives none of it back), 1 TiB of queries
  a month, and tables gone after 60 days.
- **How it differs from prod:** a sandbox refuses DML, so the check sends each INSERT, DELETE and UPDATE as the DDL that
  leaves its table the same rows. It loads files from this machine, as a sandbox has no Cloud Storage. DML, Cloud
  Storage and a billed project's costs are left to staging's smoke test.
- **`--plans`:** each statement with what BigQuery measured (time, slot time, bytes) and its query plan, as JSON.

Run it after a change to `nayose/sql/`, to the procedures (`nayose/procedures.py`) or to `deploy/`.

## What only a billed project shows

DML as BigQuery runs it, a load from Cloud Storage, and a billed project's costs and quotas haven't been seen yet.
Confirm them on the first staging deploy: its smoke test says `the same`. Confirm too that the OIDC token each Workload
Identity Federation configuration reads is on the agent, since the Jenkinsfile binds only the configuration file.

## What the DevOps team decides

These are good practice the repository can't set for you:

- **No service account keys:** Workload Identity Federation, and an organisation policy that forbids keys.
- **A VPC Service Controls perimeter** around both projects: Storage, BigQuery and Secret Manager.
- **Customer-managed encryption keys** for the bucket, the datasets and the secret, where policy asks for them.
- **Data Access audit logs** for Storage and BigQuery, and how long logs and the bucket's soft delete keep things. The
  run's dataset is billed by its compressed bytes and keeps 2 days of time travel, the least BigQuery keeps
  (`deploy/terraform/main.tf`); lengthen it only if people restore by hand, as storage bills each day.
- **A daily query quota** for `nayose-runtime` (BigQuery's query usage per user per day), above the largest job's bytes
  billed (its `nayose_job` label in `INFORMATION_SCHEMA.JOBS`), so that a runaway scan stops there.
- **Who is in `APPROVERS`,** who receives `alert_emails`, and who may write prod's `in/`.
