[← README](../README.md) · [Console guide](console.md) · [Architecture](architecture.md)

# Operations: nayose on Google Cloud

The Jenkins setup, its Terraform and the Google Cloud resources below are planned, and they are not set up yet. Today,
users operate nayose by hand, in the BigQuery console ([console guide](console.md)) or [on a PC](#running-on-a-pc).

This guide is for the DevOps team and for the users who would start the jobs in Jenkins. It says what to do once per
environment, on each release, for each job, and when something goes wrong. Its code is in `deploy/`. The section
[Running on a PC](#running-on-a-pc) is for everyone who operates nayose on a PC, and that setup is in use.

## What runs where

| Part | What it does | Defined in |
|---|---|---|
| GitHub Actions | checks every pull request with the lint and the tests, and checks that the Terraform is formatted and valid when a change touches it | `.github/workflows/` |
| Jenkins | ships what main holds: staging, a person's approval, then prod; runs one job in prod when asked | `deploy/Jenkinsfile` |
| the dataset of `config.toml` | the source tables, and the run: its tables, the functions, one procedure per job | made before Terraform, which grants the accounts their roles on it (`deploy/terraform/iam.tf`); the run by `deploy/deploy.py` and the jobs |
| bucket `PROJECT-nayose-runs` | the jobs' input files, in `in/`; a deleted object can be brought back for a week | `deploy/terraform/main.tf` |
| secret `nayose-mapping` | prod's `mapping.sql`, which the prod deploy builds the procedures with | `deploy/terraform/main.tf`; the value is the DevOps team's |
| service accounts | `nayose-deployer` makes the dataset's functions and procedures; `nayose-runtime` loads inputs and calls the procedures | `deploy/terraform/iam.tf` |
| Workload Identity Federation | exchanges Jenkins' OIDC token for either account, so no key is needed (optional) | `deploy/terraform/iam.tf` |
| budget | the month's spending, with alerts at 50%, 90% and 100% (optional) | `deploy/terraform/main.tf` |

Staging and prod are each a project of their own, made by the same Terraform with their own variables. A run on BigQuery
is its dataset's tables. The bucket holds only inputs.

## Setting up an environment

What does a new environment need? Each project is set up once, staging first, in four steps.

1. **Apply the Terraform** of `deploy/terraform/`. It needs Terraform 1.6 or later, and the google provider 6.x at the
   hashes of `.terraform.lock.hcl`. Copy `staging.tfvars.example` or `prod.tfvars.example` to `ENV.tfvars`, and fill
   it in. Then run these commands:
   ```
   terraform init -backend-config="bucket=STATE_BUCKET" -backend-config="prefix=nayose/ENV"
   terraform apply -var-file=ENV.tfvars
   ```
   The state lives in a bucket of the team's, never in the repository. The apply also turns on the APIs the jobs use
   (`main.tf` `services`). Terraform also reads `config.auto.tfvars.json`, which `python deploy/deploy.py --write`
   writes from `nayose/config.toml`. That file gives the dataset and the bucket's region. The dataset must exist before
   the apply, because Terraform only reads it and grants the accounts their roles on it.

   | Variable | Sets | Default |
   |---|---|---|
   | `project` | the environment's project | required |
   | `environment` | `staging` or `prod`. Staging's runtime account may write the bucket (for the smoke test's file) | required |
   | `region` | where the bucket is | `location` of `config.toml`'s `[bigquery]` |
   | `dataset` | the run's dataset, the same in both projects. It must exist before the apply | `dataset` of `config.toml`'s `[bigquery]` |
   | `bucket` | the bucket of the jobs' input files | `PROJECT-nayose-runs` |
   | `jenkins_oidc_issuer`, `jenkins_oidc_subject` | Jenkins' OIDC issuer, and the token subject of its job; empty means keys instead | empty |
   | `alert_emails` | who the budget emails | none |
   | `billing_account`, `monthly_budget`, `budget_currency` | the budget; with no billing account there is none | empty, 0, `JPY` |

   The Terraform outputs `dataset`, `bucket`, `runtime_service_account`, `deployer_service_account`,
   `mapping_secret` and `workload_identity_provider`.
2. **Store the column mapping of prod** in the secret:
   `gcloud secrets versions add nayose-mapping --project=PROD_PROJECT --data-file=mapping.sql`. The file is the
   deployment's mapping, in the form of `nayose/mapping.sql` ([data](data.md#the-mapping-columns-to-fields)). It holds
   column names and never a record. Staging deploys the repository's `nayose/mapping.sql` instead, because the smoke
   test's generated file needs it. So the secret of staging stays empty.
3. **Make the credentials.** Jenkins needs four file credentials, one per account and project:
   `nayose-staging-deployer`, `nayose-staging-runtime`, `nayose-prod-deployer` and `nayose-prod-runtime`.
   - **Best:** each credential is a Workload Identity Federation configuration, where Jenkins issues OIDC tokens with
     its OpenID Connect Provider plugin. Then no service-account key exists. The command is
     `gcloud iam workload-identity-pools create-cred-config WORKLOAD_IDENTITY_PROVIDER
     --service-account=ACCOUNT_EMAIL --credential-source-file=TOKEN_FILE --output-file=FILE`.
   - **Otherwise:** each credential is a key of the account.
4. **Make the Jenkins job:** a multibranch pipeline on the repository, with the script path `deploy/Jenkinsfile`.
   - **Environment:** set `STAGING_PROJECT`, `PROD_PROJECT` and `APPROVERS`, the Jenkins users or group that may
     promote to prod. If staging's `bucket` in Terraform isn't the default, set `NAYOSE_STAGING_BUCKET` to the same
     value. The dataset needs no setting, because Jenkins and Terraform both read it from `config.toml`.
   - **A mapping that reads a table of yours:** a job that is given no file reads the table that the mapping's `FROM`
     names. For that, grant `nayose-runtime` *BigQuery Data Viewer* on the dataset of that table. Without the grant,
     every job is denied.
   - **Agents:** they need Python 3.12 or later with `venv`, and the gcloud CLI. The BigQuery client comes from pip
     (`deploy/requirements.txt`).
   - **Plugins:** the Jenkinsfile uses the plugins Pipeline and Credentials Binding.

## A release

Every push to main goes through these stages (`deploy/Jenkinsfile`, one build at a time):

| Stage | What happens | Runs as |
|---|---|---|
| Checks | each pull request, and each push to main: the code's and the SQL's rules (`ruff`, `mypy`, `complexipy`, `sqlfluff`) and every test | — |
| Staging | `deploy/deploy.py STAGING_PROJECT`, into the dataset that `config.toml` names: a stub of each job's procedure that refuses, then the functions, then the procedures in the stubs' place, so a deploy stopped partway leaves every job refusing ("deploy again"). Then the smoke test (`deploy/compare_engines.py`): a generated file of 2,000 entities is built by BigQuery and by DuckDB on the agent, and the two runs' scored pairs and entities are compared row for row | deployer, then runtime |
| Approve | someone in `APPROVERS` promotes the commit; this waits up to 7 days | — |
| Prod | the same commit made in prod's dataset, with the secret's mapping | deployer |

Every deploy statement is `CREATE OR REPLACE`, so deploying again gives the same result. Jenkins deploys only what
`main` holds, so a rollback is a revert on `main`, which Jenkins then deploys like any change. No test has tried a
rollback. A deploy leaves the run's tables alone: a change to the method reaches them only through a build.

## Running a job in prod

Start the Jenkins job on main with `JOB` and `ARGS` (space-separated). Only the Run stage runs, as `nayose-runtime`
(`deploy/run.py`):

| JOB | ARGS | What it does |
|---|---|---|
| `build` | `gs://PROJECT-nayose-runs/in/…parquet` …, or none | makes the run again from these records (with none, from the table the mapping's `FROM` names); people's decisions stay |
| `update` | the batch's `gs://` files, or none | adds a batch to the run (with none, the table the mapping's `FROM` names) |
| `decide` | a filled-in match table's `gs://` files | stores people's decisions and makes the entities again |
| `match` | a threshold in points, 4 or more | writes the table `nayose.open_pairs`: the pairs at that threshold or more |
| `undo` | none | undoes a job whose process died: every table as that job found it |
| `lookup` | `--record ID`, or `COLUMN=VALUE` words (no spaces: Jenkins splits `ARGS` on them) | looks a record up. The answer holds records' values, so it goes to the table `nayose.looked_up` (`asked`, `asked_at`, `answer` as JSON), and the job prints only that it did. It refuses while a job runs (exit 75). Look up by `--record ID`: Jenkins keeps a build's `ARGS`, so typed values would stay with it |

build and update print `report.txt`, which Jenkins archives. It holds no record's value. On BigQuery, report.txt has
no section COLUMNS NOT MAPPED, and its section STEPS has one line for the whole job. On DuckDB, STEPS also lists the ten
slowest statements.

A refusal, such as a decisions file with a bad row, fails the Jenkins build with BigQuery's error, which says what to
fix. People put the input files in `in/`. In prod, the runtime account only reads them. In staging, it may also write
them, for the smoke test's file.

**All or nothing.** A job that fails leaves the run as it found it:

1. The job makes the table `job_running` and clones each table it will write, as `before__<table>`. A clone bills no
   bytes.
2. If the job fails, each table is made again from its clone, and a table that the job made is dropped. The job exits
   1, with a JSON line that says what failed.
3. Either way the clones go, and so do the tables its files were loaded into (`input`, `new_decisions`): the raw records
   and decisions outlive no job.

**Exit 75** means that `job_running` is there: another job is running, or one's process died.

- In the second case, run `undo`. BigQuery finishes a query or a load whose caller is gone, so `undo` itself exits 75
  until that ends, then undoes the job. It can be run again if it is interrupted.
- A job interrupted while it loads, clones or runs exits 75 too, and says what stopped it: run `undo`.

A procedure called other than through `deploy/run.py` is neither marked nor undone.

## Running from the BigQuery console, or from Dataform

The [console guide](console.md) runs nayose by hand in the BigQuery console. The planned
[Dataform setup](dataform.md) runs the same SQL as a workflow. In both, the deploy is the file that
`deploy/deploy.py --sql DIR` writes. The records are the table that the mapping's `FROM` names. A build or an update
that is given no file reads that table (`deploy/run.py PROJECT.DATASET build`).

## Running on a PC

How does a user operate nayose on a Windows PC? The GUI, a page in the browser, does every job, and the same jobs are
commands too. Both need Python 3.12 or later. First open PowerShell in the folder of the repository, and install the
Python packages. Do it once, and again after each `git pull`:

```powershell
powershell -ExecutionPolicy Bypass -File setup_venv.ps1
```

### In the GUI

1. Start the GUI with the folder of the run. The page opens in the browser.

   ```powershell
   .venv\Scripts\python -m nayose.gui --out runs\prod --compute temp_directory=runs\spill
   ```

2. On **Run**, click **Choose file**, and choose the Parquet file of the records. The page shows how full each field
   is, before any job starts.
3. Click **Build run**. The page shows each finished stage, and then says that the run is built.
4. Open **Review**, choose from how many points you want to review, and click **List pairs**. In a wide window, the
   first pair opens beside the list.
5. Answer each pair with **Same** or **Different**, or with the keys M and N. The key S skips a pair, and the arrow keys
   move through the list.
6. Click **Your answers**. The page lists the answers that wait, and you can change or remove each one.
7. Click **Apply answers**. The records that you called the same are now one entity, and the list holds the pairs that
   are left.

The page has four places, and each one serves one purpose:

| Place | What a user does there |
|---|---|
| Review | Decides whether two records are the same customer. |
| Entities | Sees which records are one customer, and changes a wrong decision. |
| Find | Types what is known of a customer, and sees which entities it could belong to. Nothing typed there is stored. |
| Run | Loads records, builds the run, adds records, saves the entities, and reads the report. |

The button with three lines folds the sidebar to its icons, and unfolds it again. The search above every page opens the
entity of a record by its ID. The key `/` leads to it.

A record can hold several phones, addresses and customer numbers. The score compares every value of one record with
every value of the other, and counts the best match of each field once. Review shows them all. A value that both records
hold is on top, and any other that both hold has the sign of a link. Where two values on top are nearly the same, the
characters that differ are marked.

Under these fields, Review shows the policies and claims of both records: the policy number with its dates, the product
with its status, and the claim with its date of loss. No key, score or rule reads them. A row appears only if one of the
two records has a value for it, and a policy number that both records hold is on top and has the sign of a link.
**Entities** shows the same for each record of an entity.

The page reads the policies from the Parquet file that the run was built from, so keep that file where it is. If the run
doesn't say which file that was, the page asks for it once. `[gui]` in `nayose/config.toml` lists the columns.

**Entities** also names each pair that you called different and that other matches still join. **Save entities** on Run
writes the ID and the entity of each record to `entities.parquet` in the run folder.

To stop the GUI, press Ctrl+C in PowerShell. A job that is running stops too, and the run stays as it was. The answers
that wait stay in `answers.parquet` in the run folder. Only the PC that runs the GUI can open the page, with the link
that the GUI prints.

### With commands

```powershell
# 1. Put the Parquet files in records\. Then build the run in the folder runs\prod.
.venv\Scripts\python -m nayose build records\ --out runs\prod --compute temp_directory=runs\spill

# 2. List the open pairs from 6 points up, the highest first, in runs\prod\matched\points-6.parquet.
.venv\Scripts\python -m nayose match --out runs\prod --threshold 6

# 3. Fill in the column decision with match or no_match, and save the file. The decide job reads it.
.venv\Scripts\python -m nayose decide decided.parquet --out runs\prod
```

- **The input files** need the columns that `[input]` in `nayose/config.toml` lists. A missing column is read as
  empty. nayose reads the files in place and never copies them. git ignores the folders `records\` and `runs\`.
- **The threshold** is the user's choice, and a higher threshold lists fewer pairs. A run keeps no pair below 4 points
  (`keep_from` in `nayose/config.toml`). `--sample N` lists at most N pairs, as many from each band of points. Once
  people decide them, report.txt shows how many pairs of each band are matches.
- **The keys** are chosen by each build for its own records. If you add records that fill a field that was empty in
  every record before, build again, so that nayose also plans for that field.

Two more jobs add new records and look up one record:

```powershell
# Add new records to the run.
.venv\Scripts\python -m nayose update new_records.parquet --out runs\prod

# Show the entities that one record would join: a record of the run, or values typed in.
.venv\Scripts\python -m nayose lookup --out runs\prod --record 1234
.venv\Scripts\python -m nayose lookup --out runs\prod FULL_NAME_KANA=ヤマダタロウ PHONE_NUM=0312345678
```

### What the jobs leave and print

- **A run is a folder:** `run.duckdb` (its tables), `report.txt`, `matched/`, and `timings.json` (each statement's
  seconds, for the next progress line).
- **report.txt** describes the run on one page. It contains counts and no value of a record.
- **One writer at a time.** build, update and decide take the folder's lock (`.lock`). The system frees the lock when
  the process ends, even if the process dies. A writer works on `run.duckdb.new` and puts it in place when it is done.
  So a job that fails leaves `run.duckdb` as it was. Windows refuses to replace a file that a program has open. A
  finished job therefore waits up to 60 seconds, and after that it keeps `run.duckdb.new` and says how to put it in
  place. match and lookup never wait. Every job except a lookup needs free disk for one more copy of `run.duckdb`, and
  on Windows the lookup command needs it too.
- **What a job prints:** one JSON object on stdout, and the seconds of each stage as a JSON line on stderr. In a
  terminal, a build or an update also shows a progress line. The line shows the share done, the time so far, the time
  left and the statement that runs. On Windows, run the job in PowerShell or Windows Terminal, because Git Bash may not
  count as a terminal to Python.

| Exit | Means | Then |
|---|---|---|
| 0 | done, including an update with nothing new (`added: 0`) | |
| 2 | a mistake people fix: the JSON's `error` says what is wrong, and `fix` how to fix it | fix it and run again |
| 75 | another job is writing the run | try again later |
| 1 | a bug: a traceback on stderr; the run is as it was | report it |

- **Limits:** nayose uses a quarter of the machine's memory by default, and then it uses the disk. `--compute`
  gives build and update DuckDB's settings, such as `memory_limit=8GB threads=4`
  ([performance](performance.md#memory-and-disk-on-a-pc)).
- **Building again:** `build FILES --out RUN --overwrite` replaces the run and keeps people's decisions. Build again
  when
  - **the method changed:** the SQL, the mapping, `config.toml`'s values or the functions (a comment may change). Until
    then every other job refuses the run (exit 2). report.txt's second line names the method that built it;
  - **the run has grown by a tenth** (`[model] rebuild_after`): an update scores with the build's model, and report.txt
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
  It prints one line per check: PASS, FAIL, or SKIP for a table that is temporary on BigQuery. It exits 1 if any
  check failed.
- **What it costs:** it is meant for a project without billing. Before it runs a job, it checks that the project
  refuses an INSERT, and it stops if the project takes one.
- **A sandbox's limits:** a sandbox stores at most 10 GB and allows 1 TB of queries a month. Its tables expire after
  60 days.
- **How it differs from prod:** a sandbox refuses DML. So the check sends each INSERT, DELETE and UPDATE as the DDL
  that leaves its table with the same rows. It loads files from this machine, because a sandbox has no Cloud Storage.
  DML, Cloud Storage and a billed project's costs are left to staging's smoke test.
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
  run's dataset is not Terraform's, so Terraform sets neither its storage billing nor its time travel.
- **A daily query quota** for `nayose-runtime` (BigQuery's query usage per user per day). Set it above the largest
  bytes billed by a job, so that a runaway scan stops there. The label `nayose_job` in `INFORMATION_SCHEMA.JOBS` finds
  each job's bytes.
- **Who is in `APPROVERS`,** who receives `alert_emails`, and who may write prod's `in/`.
