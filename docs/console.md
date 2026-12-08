[← README](../README.md) · [Operations](operations.md)

# Running nayose from the BigQuery console

This page is for people who run nayose by hand, in the BigQuery console in a web browser: no Python, no Terraform,
no Jenkins. Everything here is pasting SQL and clicking **Run**, or uploading a file.

## What you need

- **A Google Cloud project with BigQuery**, and these roles: *BigQuery User* on the project (to make nayose's
  dataset and run queries), and *BigQuery Data Editor* on the dataset that holds your records table (to replace its
  contents in step 9).
- **Your records in a BigQuery table**, in the location **Tokyo (asia-northeast1)**, the same as nayose's dataset:
  BigQuery doesn't read across locations.
- **Two files from your technical contact**, made for your project, your dataset and your table:
  - `deploy.sql`: everything nayose installs in the dataset (functions and one procedure a job).
  - `name_weights.csv`: the name model, which tells a person's name from a company's.

  Your technical contact makes them once (and again only when nayose changes), from the repository:

  ```
  python deploy/deploy.py YOUR_PROJECT.nayose --mapping your_mapping.sql --sql files/
  ```

  `your_mapping.sql` is a copy of `nayose/mapping.sql` with two things changed: the table it reads, its `FROM` lines
  (`FROM input` becomes ``FROM `YOUR_PROJECT.raw.nayose_batch` ``), and the columns, where yours are named otherwise.
  A column that isn't text is read as text: `CAST(x AS STRING)`. Every column the mapping names must be in your
  table: where yours lacks one, add it empty (``ALTER TABLE `YOUR_PROJECT.raw.nayose_batch` ADD COLUMN NAME STRING``)
  or take it out of the mapping. A build otherwise stops at "Unrecognized name: NAME".

## A first test, with synthetic records

The repository's [data/console](../data/console) folder holds the four files of a first test, generated records
only: `deploy.sql` and `name_weights.csv`, made for the dataset `YOUR_PROJECT.nayose` and its table
`synthetic_records`, and `synthetic_first.parquet` (for the build) and `synthetic_batch.parquet` (for an update).
Download each from GitHub (the file, then *Download raw file*).

- **Your names.** On this page `YOUR_PROJECT.nayose` stands for your project ID and dataset: `nayose`, as step 1
  makes it, or the name you gave it (for example `my-project.nayose_poc`). Write yours in place of it in every SQL
  below. In `deploy.sql` too: open it in a text editor, replace every `YOUR_PROJECT.nayose` with yours (*Replace
  all*), and save it, before step 3.
- **The records:** after step 1, on your dataset, click ⋮ → *Create table*. Source: *Upload*, `synthetic_first.parquet`,
  format *Parquet*. Table: `synthetic_records`. Click *Create table*. Then do steps 2 to 8.
- **The update (step 9):** upload `synthetic_batch.parquet` the same way, as `synthetic_records`, and under *Advanced
  options* set *Write preference* to *Overwrite table*.

Your technical contact can write the four files for your own names, with no replacing:
`python scripts/console_files.py OUT --dataset YOUR_PROJECT.YOUR_DATASET`. That `deploy.sql` is the same method with
another fingerprint, so a run built with one is built again (step 4) after installing the other.

## Once: install nayose

1. **Make the dataset.** In the Explorer, on your project, click ⋮ → *Create dataset*. Dataset ID: `nayose` (or a
   name of your own, written then in place of `nayose` throughout). Location: *asia-northeast1 (Tokyo)*. Click
   *Create dataset*.
2. **Load the name model.** On the dataset `nayose`, click ⋮ → *Create table*. Source: *Upload*, file:
   `name_weights.csv`, format *CSV*. Table: `name_weights`. Schema: click *Edit as text* and paste
   `term:STRING,coef:FLOAT64`. Under *Advanced options*: *Write preference* *Overwrite table*, and *Header rows to
   skip* `1`. Click *Create table*.
3. **Install.** Click *+* (a new query), paste all of `deploy.sql`, and click *Run*. It takes about a minute. Then
   the dataset holds nayose's functions and three procedures: `build`, `decide` and `match`.

Each time your technical contact sends new files, run steps 2 and 3 again with them, one right after the other and no
job between them, then step 4: a run built before can't be updated by the new version.

## Each time: match your records

nayose reads the table your mapping names, here `YOUR_PROJECT.raw.nayose_batch`. Put in it the records to match:
all of them for a first build, only the new ones for an update. One person runs one job at a time: nothing here
stops two, and two at once can lose people's decisions.

4. **Build** (the first time, or to start again from all your records). In a new query:

   ```sql
   CALL `YOUR_PROJECT.nayose`.build(TRUE);
   SELECT * FROM report_counts;
   ```

   The second line shows the run's counts (records, pairs, entities). A build takes a few minutes, longer for a
   large table.
5. **See each record's entity:**

   ```sql
   SELECT * FROM `YOUR_PROJECT.nayose`.gold;
   ```

   `entity` is the record's entity, named by its smallest ID; records with one `entity` are one customer.
6. **Make the list for people to review**, the pairs from 8 points up, highest first:

   ```sql
   CALL `YOUR_PROJECT.nayose`.match(8.0);
   SELECT * FROM `YOUR_PROJECT.nayose`.matched ORDER BY points DESC, id_l, id_r;
   ```

   Click *Save results* → *Google Sheets*.
7. **Review.** In the sheet, people write `match` or `no_match` in the column `decision`, row by row, and a reason in
   `why` if they like. A row left empty is skipped. Keep the columns as they are: step 8 reads the first four
   (`decision`, `why`, `id_l`, `id_r`) by their place.
8. **Give the decisions back.** Download the sheet as CSV (*File* → *Download* → *CSV*). On the dataset `nayose`,
   click ⋮ → *Create table*. Source: *Upload*, that CSV, format *CSV*. Table: `given`. Schema: click *Edit as text*
   and paste `decision:STRING,why:STRING,id_l:STRING,id_r:STRING`. Under *Advanced options*: *Write preference*
   *Overwrite table*, *Unknown values* ticked (the other columns are left out), and *Header rows to skip* `1`. Click
   *Create table*. Then, in a new query:

   ```sql
   CALL `YOUR_PROJECT.nayose`.decide();
   DROP TABLE `YOUR_PROJECT.nayose`.given;
   ```

   `gold` then holds the entities as people decided them.
9. **New records later.** Replace the contents of `nayose_batch` with only the new records, then:

   ```sql
   CALL `YOUR_PROJECT.nayose`.build(FALSE);
   SELECT * FROM report_counts;
   ```

   `build(FALSE)` is the update: it adds the batch to the run and scores it with the model the build learned.
   Then review again from step 6.

## When something goes wrong

- **A wrong decisions file is refused** with what to fix, for example "given: a decision is match or no_match, not
  maybe; correct those rows, or leave them empty". Correct the sheet and do step 8 again.
- **"IDs name no record of the run"**, with IDs that lost their leading zeros (`151` for `0000000151`): the sheet
  read the IDs as numbers. Tell your technical contact.
- **A job that stops partway isn't undone here** (deploy/run.py undoes it; the console doesn't). Run step 4 again
  with all your records: people's decisions are always kept.
- **"the method, its values or the mapping changed since the run was built"**: a new `deploy.sql` was installed.
  Run step 4 with all your records.
- **"deploy: the last deploy did not finish"**: step 3 stopped partway. Run step 3 again.
- **"Query exceeded limit for bytes billed"**: the job needed more than the cap below allows. Raise it, and run
  step 4 again with all your records.

## Capping what a job costs

On-demand billing charges for the bytes a query reads. A cap stops a job before it bills more: on each query tab
that runs a `CALL`, open *More* → *Query settings* → *Advanced options*, and set *Maximum bytes billed* (in bytes).

- **The cap is one budget for the whole job.** A `CALL` runs a few hundred statements, and the cap counts them all
  together: the statement that would pass it is refused, unbilled, and the job stops there. What ran before it is
  billed and stays, and the console undoes nothing. So set the cap well above what the job needs: as a guard
  against surprises, not as a tight fit.
- **What the jobs bill**, as measured:

  | Job | the first test (13,019 records) | a million records |
  |---|---|---|
  | `build(TRUE)` | about 1 GB | about 11 GB |
  | `build(FALSE)` | under 1 GB | about 3.3 GB |
  | `match(8.0)` | about 0.04 GB | about 0.2 GB |

- **For the first test**, 10 GB (`10737418240`) for every job: ten times a build.
- **For your own records**, a first cap of ten times the table's figure for their number. After the job, its *Job
  information* shows *Bytes billed*; from then on, cap each job at about twice that. Real records, with longer
  values than generated ones, may bill more than the table says.
- **For the whole project**, an administrator can set BigQuery's *Query usage per day* quota (*IAM & Admin* →
  *Quotas*) and a budget alert: limits on everything the project runs, not one query tab.
