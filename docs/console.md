[← README](../README.md) · [Operations](operations.md)

# Running nayose from the BigQuery console

This page is for people who run nayose by hand, in the BigQuery console in a web browser: no Python, no Terraform,
no Jenkins. Everything here is pasting SQL and clicking **Run**, or uploading a file.

## What you need

- **A Google Cloud project with BigQuery**, and these roles: *BigQuery User* on the project (to make nayose's
  dataset and run queries), and *BigQuery Data Editor* on the dataset that holds your records table (to replace its
  contents in step 8).
- **Your records in a BigQuery table**, in the location **Tokyo (asia-northeast1)**, the same as nayose's dataset:
  BigQuery doesn't read across locations.
- **One file from your technical contact**, made for your project, your dataset and your table: `deploy.sql`,
  everything nayose installs in the dataset (functions and one procedure a job).

  Your technical contact makes it once (and again only when nayose changes), from the repository:

  ```
  python deploy/deploy.py YOUR_PROJECT.nayose --mapping your_mapping.sql --sql files/
  ```

  `your_mapping.sql` is a copy of `nayose/mapping.sql` with two things changed: the table it reads, its `FROM` lines
  (`FROM input` becomes ``FROM `YOUR_PROJECT.raw.nayose_batch` ``), and the columns, where yours are named otherwise.
  A column that isn't text is read as text: `CAST(x AS STRING)`. Every column the mapping names must be in your
  table: where yours lacks one, add it empty (``ALTER TABLE `YOUR_PROJECT.raw.nayose_batch` ADD COLUMN NAME STRING``)
  or take it out of the mapping. A build otherwise stops at "Unrecognized name: NAME".

## A first test, with synthetic records

The repository's [data/console](../data/console) folder holds the three files of a first test, generated records
only: `deploy.sql`, made for the dataset `YOUR_PROJECT.nayose` and its table
`input_records`, and `synthetic_first.parquet` (for the build) and `synthetic_batch.parquet` (for an update).
Download each from GitHub (the file, then *Download raw file*).

- **Your names.** On this page `YOUR_PROJECT.nayose` stands for your project ID and dataset: `nayose`, as step 1
  makes it, or the name you gave it (for example `my-project.nayose_poc`). Write yours in place of it in every SQL
  below. In `deploy.sql` too: open it in a text editor, replace every `YOUR_PROJECT.nayose` with yours (*Replace
  all*), and save it, before step 2.
- **The records:** after step 1, on your dataset, click ⋮ → *Create table*. Source: *Upload*, `synthetic_first.parquet`,
  format *Parquet*. Table: `input_records`. Under *Advanced options*, tick *Enable list inference*: the mapping
  reads the real file's list columns as arrays (they are empty here). Click *Create table*. Then do steps 2 to 7.
- **The update (step 8):** upload `synthetic_batch.parquet` the same way, as `input_records`, and under *Advanced
  options* set *Write preference* to *Overwrite table*.

Your technical contact can write the three files for your own names, with no replacing:
`python scripts/console_files.py OUT --dataset YOUR_PROJECT.YOUR_DATASET`. That `deploy.sql` is the same method with
another fingerprint, so a run built with one is built again (step 3) after installing the other.

## A smoke run on the CIF_DM tables, with the model a PC learned

This runs nayose end to end on BigQuery, on the first 100,000 `CONT_ID`s of the external tables of
`cif_dm_masked_data`, scored with the model a build on a PC learned. BigQuery then learns no model: it draws no EM
sample and runs no EM. It still makes its records, measures the model's u on them, and plans, makes and scores their
keys, as these records are BigQuery's own.

1. **On the PC, build** as always (`python -m nayose build records\ --out runs\prod --overwrite`). The run's folder
   then holds `bigquery_model.sql`: the model, rates and counts alone, no record's value.
2. **Install** with `data/console/deploy.sql` (steps 1 and 2 below), `YOUR_PROJECT.nayose` replaced with your dataset,
   for example `my-project.nayose_poc`. Its mapping reads the CIF_DM columns, from the dataset's table `input_records`.
3. **The records.** In a new query, paste the SQL below. Replace `YOUR_PROJECT.nayose` with your dataset, then
   `YOUR_PROJECT` with your project ID (*Replace all*, each), and click *Run*. It makes `input_records`: one row a
   `CONT_ID`, the CONTACT table's columns as they are, and the other tables' as lists, each in order of its rows' IDs,
   as the PC's file holds them. To take more records, raise the `LIMIT`.
4. **The model.** Open `bigquery_model.sql` from the run's folder, replace `YOUR_PROJECT.nayose` with your dataset,
   paste it in a new query and click *Run*. It makes the table `given_model`.
5. **Build:** step 3 below, `CALL build(TRUE)`. Where the dataset holds `given_model`, the build keeps its model. To
   learn the model on BigQuery again, `DROP TABLE` it. On 100,000 prod-shaped records a build bills about 1.5 GB,
   given the model or not: most of the fit is measuring the model's u on these records, which it still does, as u
   describes them. Cap it at 15 GB (`16106127360`, see *Capping what a job costs*).

```sql
CREATE OR REPLACE TABLE `YOUR_PROJECT.nayose.input_records` AS
WITH ids AS (  -- the first 100,000 CONT_IDs
  SELECT DISTINCT CONT_ID FROM `YOUR_PROJECT.cif_dm_masked_data.ext_tbl_contact` ORDER BY CONT_ID LIMIT 100000
),
addresses AS (
  SELECT CONT_ID,
    ARRAY_AGG(CAST(STD_ADDRESS AS STRING) IGNORE NULLS ORDER BY ADDRESS_ID) AS STD_ADDRESS_ADDRESS,
    ARRAY_AGG(CAST(ORIGINAL_ADDRESS AS STRING) IGNORE NULLS ORDER BY ADDRESS_ID) AS ORIGINAL_ADDRESS_ADDRESS,
    ARRAY_AGG(CAST(SOURCE_ADDR_CD AS STRING) IGNORE NULLS ORDER BY ADDRESS_ID) AS SOURCE_ADDR_CD_ADDRESS,
    ARRAY_AGG(CAST(POST_CD AS STRING) IGNORE NULLS ORDER BY ADDRESS_ID) AS POST_CD_ADDRESS,
    ARRAY_AGG(CAST(POST_CD_KANA AS STRING) IGNORE NULLS ORDER BY ADDRESS_ID) AS POST_CD_KANA_ADDRESS,
    ARRAY_AGG(CAST(ADDRESS_ONE AS STRING) IGNORE NULLS ORDER BY ADDRESS_ID) AS ADDRESS_ONE_ADDRESS,
    ARRAY_AGG(CAST(ADDR_CD AS STRING) IGNORE NULLS ORDER BY ADDRESS_ID) AS ADDR_CD_ADDRESS,
    ARRAY_AGG(CAST(ADDRESS_TWO AS STRING) IGNORE NULLS ORDER BY ADDRESS_ID) AS ADDRESS_TWO_ADDRESS
  FROM `YOUR_PROJECT.cif_dm_masked_data.ext_tbl_address` JOIN ids USING (CONT_ID)
  GROUP BY CONT_ID
),
phones AS (
  SELECT m.CONT_ID, ARRAY_AGG(CAST(p.PHONE_NUM AS STRING) IGNORE NULLS ORDER BY p.PHONE_ID) AS PHONE_NUM_PHONE
  FROM `YOUR_PROJECT.cif_dm_masked_data.ext_tbl_contactmethod` AS m JOIN ids USING (CONT_ID)
  JOIN `YOUR_PROJECT.cif_dm_masked_data.ext_tbl_phone` AS p ON p.CONTACT_METHOD_ID = m.CONTACT_METHOD_ID
  GROUP BY m.CONT_ID
),
identifiers AS (
  SELECT CONT_ID, ARRAY_AGG(CAST(CIF_ID AS STRING) IGNORE NULLS ORDER BY IDENTIFIER_ID) AS CIF_ID_IDENTIFIER
  FROM `YOUR_PROJECT.cif_dm_masked_data.ext_tbl_identifier` JOIN ids USING (CONT_ID)
  GROUP BY CONT_ID
)
SELECT
  CAST(c.CONT_ID AS STRING) AS CONT_ID,
  CAST(c.FULL_NAME_KANA AS STRING) AS FULL_NAME_KANA,
  CAST(c.O_PERSON_NAME_KANA AS STRING) AS O_PERSON_NAME_KANA,
  CAST(c.LAST_NAME_KANA AS STRING) AS LAST_NAME_KANA,
  CAST(c.GIVEN_NAME_KANA AS STRING) AS GIVEN_NAME_KANA,
  CAST(c.NYS_CNV_P_NAME_KANA AS STRING) AS NYS_CNV_P_NAME_KANA,
  CAST(c.NYS_CNV_O_NAME_KANA AS STRING) AS NYS_CNV_O_NAME_KANA,
  CAST(c.ORG_NAME_KANA AS STRING) AS ORG_NAME_KANA,
  SUBSTR(CAST(c.BIRTH_DT AS STRING), 1, 10) AS BIRTH_DT,  -- a date, without a time of day
  a.* EXCEPT (CONT_ID), p.PHONE_NUM_PHONE, i.CIF_ID_IDENTIFIER,
  -- the generated data's columns, which the mapping reads too: empty here
  CAST(NULL AS STRING) AS STD_ADDRESS, CAST(NULL AS STRING) AS ORIGINAL_ADDRESS, CAST(NULL AS STRING) AS SOURCE_ADDR_CD,
  CAST(NULL AS STRING) AS POST_CD, CAST(NULL AS STRING) AS POST_CD_KANA, CAST(NULL AS STRING) AS ADDRESS_ONE,
  CAST(NULL AS STRING) AS ADDR_CD, CAST(NULL AS STRING) AS ADDRESS_TWO, CAST(NULL AS STRING) AS PHONE_NUM_4,
  CAST(NULL AS STRING) AS CIF_ID, CAST(NULL AS STRING) AS BIRTH_DATE, CAST(NULL AS STRING) AS PERSON_ORG_CODE
FROM `YOUR_PROJECT.cif_dm_masked_data.ext_tbl_contact` AS c JOIN ids USING (CONT_ID)
LEFT JOIN addresses AS a USING (CONT_ID)
LEFT JOIN phones AS p USING (CONT_ID)
LEFT JOIN identifiers AS i USING (CONT_ID);
```

If the build stops at "the model given has other levels than this nayose compares", the PC's nayose and
`deploy.sql` are of different versions: build on the PC with the version `deploy.sql` was made from, and do step 4
again.

If the query stops at *Unrecognized name*, a column isn't in the table this SQL reads it from. This query lists the
tables that hold each column it reads (replace `YOUR_PROJECT` first): send its result to your technical contact.

```sql
SELECT column_name, STRING_AGG(table_name, ', ' ORDER BY table_name) AS tables
FROM `YOUR_PROJECT.cif_dm_masked_data`.INFORMATION_SCHEMA.COLUMNS
WHERE UPPER(column_name) IN ('CONT_ID', 'FULL_NAME_KANA', 'O_PERSON_NAME_KANA', 'LAST_NAME_KANA', 'GIVEN_NAME_KANA',
  'NYS_CNV_P_NAME_KANA', 'NYS_CNV_O_NAME_KANA', 'ORG_NAME_KANA', 'BIRTH_DT', 'ADDRESS_ID', 'STD_ADDRESS',
  'ORIGINAL_ADDRESS', 'SOURCE_ADDR_CD', 'POST_CD', 'POST_CD_KANA', 'ADDRESS_ONE', 'ADDR_CD', 'ADDRESS_TWO',
  'CONTACT_METHOD_ID', 'PHONE_ID', 'PHONE_NUM', 'IDENTIFIER_ID', 'CIF_ID')
GROUP BY column_name ORDER BY column_name;
```

## Once: install nayose

1. **Make the dataset.** In the Explorer, on your project, click ⋮ → *Create dataset*. Dataset ID: `nayose` (or a
   name of your own, written then in place of `nayose` throughout). Location: *asia-northeast1 (Tokyo)*. Click
   *Create dataset*.
2. **Install.** Click *+* (a new query), paste all of `deploy.sql`, and click *Run*. It takes about a minute. Then
   the dataset holds nayose's functions and three procedures: `build`, `decide` and `match`.

Each time your technical contact sends a new `deploy.sql`, run step 2 again with it, no job running, then
step 3: a run built before can't be updated by the new version.

## Each time: match your records

nayose reads the table your mapping names, here `YOUR_PROJECT.raw.nayose_batch`. Put in it the records to match:
all of them for a first build, only the new ones for an update. One person runs one job at a time: nothing here
stops two, and two at once can lose people's decisions.

3. **Build** (the first time, or to start again from all your records). In a new query:

   ```sql
   CALL `YOUR_PROJECT.nayose`.build(TRUE);
   SELECT * FROM report_counts;
   ```

   The second line shows the run's counts (records, pairs, entities). A build takes a few minutes, longer for a
   large table.
4. **See each record's entity:**

   ```sql
   SELECT * FROM `YOUR_PROJECT.nayose`.gold;
   ```

   `entity` is the record's entity, named by its smallest ID; records with one `entity` are one customer.
5. **Make the list for people to review**, the pairs from 8 points up, highest first:

   ```sql
   CALL `YOUR_PROJECT.nayose`.match(8.0);
   SELECT * FROM `YOUR_PROJECT.nayose`.matched ORDER BY points DESC, id_l, id_r;
   ```

   Click *Save results* → *Google Sheets*.
6. **Review.** In the sheet, people write `match` or `no_match` in the column `decision`, row by row, and a reason in
   `why` if they like. A row left empty is skipped. Keep the columns as they are: step 7 reads the first four
   (`decision`, `why`, `id_l`, `id_r`) by their place.
7. **Give the decisions back.** Download the sheet as CSV (*File* → *Download* → *CSV*). On the dataset `nayose`,
   click ⋮ → *Create table*. Source: *Upload*, that CSV, format *CSV*. Table: `given`. Schema: click *Edit as text*
   and paste `decision:STRING,why:STRING,id_l:STRING,id_r:STRING`. Under *Advanced options*: *Write preference*
   *Overwrite table*, *Unknown values* ticked (the other columns are left out), and *Header rows to skip* `1`. Click
   *Create table*. Then, in a new query:

   ```sql
   CALL `YOUR_PROJECT.nayose`.decide();
   DROP TABLE `YOUR_PROJECT.nayose`.given;
   ```

   `gold` then holds the entities as people decided them.
8. **New records later.** Replace the contents of `nayose_batch` with only the new records, then:

   ```sql
   CALL `YOUR_PROJECT.nayose`.build(FALSE);
   SELECT * FROM report_counts;
   ```

   `build(FALSE)` is the update: it adds the batch to the run and scores it with the model the build learned.
   Then review again from step 5.

## When something goes wrong

- **A wrong decisions file is refused** with what to fix, for example "given: a decision is match or no_match, not
  maybe; correct those rows, or leave them empty". Correct the sheet and do step 7 again.
- **"IDs name no record of the run"**, with IDs that lost their leading zeros (`151` for `0000000151`): the sheet
  read the IDs as numbers. Tell your technical contact.
- **A job that stops partway isn't undone here** (deploy/run.py undoes it; the console doesn't). Run step 3 again
  with all your records: people's decisions are always kept.
- **"the method, its values or the mapping changed since the run was built"**: a new `deploy.sql` was installed.
  Run step 3 with all your records.
- **"deploy: the last deploy did not finish"**: step 2 stopped partway. Run step 2 again.
- **"Query exceeded limit for bytes billed"**: the job needed more than the cap below allows. Raise it, and run
  step 3 again with all your records.

## Capping what a job costs

On-demand billing charges for the bytes a query reads. A cap stops a job before it bills more: on each query tab
that runs a `CALL`, open *More* → *Query settings* → *Advanced options*, and set *Maximum bytes billed* (in bytes).

- **The cap is one budget for the whole job.** A `CALL` runs a few hundred statements, and the cap counts them all
  together: the statement that would pass it is refused, unbilled, and the job stops there. What ran before it is
  billed and stays, and the console undoes nothing. So set the cap well above what the job needs: as a guard
  against surprises, not as a tight fit.
- **What the jobs bill**, as measured before #274 (whose fit scans the name, birth date and phone once more):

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
