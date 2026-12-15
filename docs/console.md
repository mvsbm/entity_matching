[← README](../README.md) · [Data](data.md) · [Performance](performance.md)

# Running nayose from the BigQuery console

This guide is for users who operate nayose by hand in the BigQuery console, in a web browser. It needs no Python, no
Terraform and no Jenkins, unless the records are in [another table](#another-table-or-other-columns). After reading
it, you can install nayose, build a run, give decisions on pairs and add new records.

Each job is a SQL file of this repository. You open the file, replace one name, paste the file into the console and
click **Run**. The sections below take the jobs in the order of a first run.

## Before you start

Which names do the files use, and which rights do the jobs need? Every file names its project and dataset in full:

- `YOUR_PROJECT` stands for your project ID, and it is the only name in the files that you replace. Open the file in
  a text editor, replace all `YOUR_PROJECT` with your project ID, and save the file.
- `cif_dm_masked_data` is the dataset. It holds the records in six external tables: `ext_tbl_contact`,
  `ext_tbl_contactstd`, `ext_tbl_address`, `ext_tbl_contactmethod`, `ext_tbl_phone` and `ext_tbl_identifier`.
  `ext_tbl_contactstd` holds one row per `CONT_ID`, with the names, the birth date and `PERSON_ORG_CODE`.

nayose installs its functions and jobs in the same dataset, and it keeps its run there too. It reads the `ext_tbl_`
tables and never writes them. None of the tables that it makes has a name that starts with `ext_tbl_`.

The jobs need the right to run queries in the project, and the right to make tables and routines in
`cif_dm_masked_data`. The role *BigQuery User* on the project and the role *BigQuery Data Editor* on the dataset give
these rights. The external tables can also need the right to read the files behind them.

## 1. Install nayose

The first job installs nayose's functions and its jobs in the dataset.

1. Open [data/console/deploy.sql](../data/console/deploy.sql), and replace `YOUR_PROJECT` with your project ID.
2. Paste the whole file into a new query tab, and click **Run**.

When the file has finished, `cif_dm_masked_data` holds the jobs `build`, `match` and `decide`. Install again with each
new version of the repository. A new version can change the method, its values or the mapping. Then the run refuses
its next match, decide or update, until step 2 builds it again.

## 2. Build a smoke run

A smoke run checks the whole process on the first 100,000 records, before the full run takes them all.

1. Open [data/console/run.sql](../data/console/run.sql), and replace `YOUR_PROJECT` with your project ID.
2. Paste the whole file into a query tab, and click **Run**.
3. To see the result of a statement, open *Results*, and click *View results* on that statement.

The file executes six statements in order:

| # | What the statement does |
|---|---|
| 1 | It checks that each column that the file reads is in the table that it reads the column from. |
| 2 | It makes `input_records`, the table that the build reads, from the first 100,000 `CONT_ID`s. The table has one row per `CONT_ID`, and the columns of the address, phone and CIF tables become lists. |
| 3 | It builds the run (`CALL build(TRUE)`). The build standardizes and compares the records, learns the model, scores the pairs and links the records into entities. |
| 4 | It shows the counts of the run: records, pairs and entities. |
| 5 | It shows how many records the model was learned on. |
| 6 | It writes every pair from −7 points up to the table `matched`, and it shows the 100,000 pairs with the most points. |

Statement 6 takes −7 points from `keep_from` in `nayose/config.toml`. To list fewer pairs, give `match` a higher
number, because it lists the pairs from that many points up. The estimates in [performance](performance.md) put the
build and the match of 100,000 generated records at about 1.5 GB. Statement 2 bills its read of the external tables
on top.

## 3. Check the run

The checks find a run that breaks one of nayose's own rules.

1. Open [data/console/checks.sql](../data/console/checks.sql), and replace `YOUR_PROJECT` with your project ID.
2. Paste the whole file into a query tab, and click **Run**.
3. Look at the result of each statement.

Each statement lists what is wrong with the run. So in a sound run, every statement returns no rows.

## 4. Build the full run

Once the smoke run has passed its checks, the full run takes every record.

1. In `run.sql`, delete this line of statement 2:

   ```sql
     ORDER BY CONT_ID LIMIT 100000  -- the smoke run: delete this line for every record
   ```

2. Paste the whole file into a query tab, and click **Run**.

The full run replaces the tables of the smoke run, and people's decisions stay. It can keep many more pairs than the
smoke run. To look at them, open the table `matched` in the Explorer and use its *Preview* tab, which bills nothing.
The estimates in [performance](performance.md) put the build of 1.27 million generated records at about 11.1 GB,
plus the read of the external tables.

## 5. Give decisions on pairs

The table `matched` lists the open pairs to decide. People give their decisions back in a table named `given`, and the
decide job links the records again.

1. Prepare one row per decided pair, with the columns `decision`, `why`, `id_l` and `id_r`. `decision` is `match` or
   `no_match`, and `why` can hold a reason. A row without a decision is skipped.
2. Load the rows into the table `given` of `cif_dm_masked_data`. The steps below load them from a CSV file whose first
   four columns are these, in this order.
   1. On the dataset `cif_dm_masked_data`, click ⋮, and then *Create table*.
   2. Under *Source*, choose *Upload*, select the CSV file, and choose the format *CSV*.
   3. Name the table `given`.
   4. Under *Schema*, click *Edit as text*, and paste `decision:STRING,why:STRING,id_l:STRING,id_r:STRING`.
   5. Under *Advanced options*, set *Write preference* to *Overwrite table*. Tick *Unknown values*, so that the file's
      other columns are left out. Set *Header rows to skip* to `1`.
   6. Click *Create table*.
3. Run these two statements:

   ```sql
   CALL `YOUR_PROJECT.cif_dm_masked_data`.decide();
   DROP TABLE `YOUR_PROJECT.cif_dm_masked_data`.given;
   ```

The table `gold` then holds the entities as people decided them. The decide job refuses a table with a mistake, and its
message says what to fix. [When something goes wrong](#when-something-goes-wrong) lists the messages.

## 6. Add new records

An update adds new records to the run and scores them with the run's model.

1. Replace the rows of `input_records` with the new records only.
2. Paste these two statements into one query tab, and click **Run**:

   ```sql
   CALL `YOUR_PROJECT.cif_dm_masked_data`.build(FALSE);
   SELECT * FROM report_counts;
   ```

`build(FALSE)` is the update. The second statement shows the counts of the run. It works only in the same query as the
`CALL`, because `report_counts` is a temporary table of that query.

## Read each record's entity

The table `gold` gives each record its entity:

```sql
SELECT * FROM `YOUR_PROJECT.cif_dm_masked_data`.gold;
```

The column `entity` is the record's entity, named after its smallest record ID. Records with the same `entity` belong
to one customer.

## Run one job at a time

Nothing in the console stops two jobs at once, and two jobs at once can lose people's decisions. So start a job only
after the one before it has finished. The console also undoes nothing that a job did before it stopped. A build starts
the run again from the beginning.

## Cap what a job costs

On-demand billing charges for the bytes that a query reads. A cap makes BigQuery refuse a query that would bill more
than the cap. When the cap stops a job partway, the statements that ran before stay done and billed.

1. On the query tab, open *More*, then *Query settings*, then *Advanced options*.
2. Set *Maximum bytes billed*, in bytes.

Choose a cap above what the job bills, so that the cap stops only a job that reads far more than expected. The table
gives the estimates of [performance](performance.md), on generated records. After a job, its *Job information* shows
the bytes that it billed.

| Job | Records | Estimated bytes billed |
|---|---|---|
| Build and match | 100,000 | about 1.5 GB, plus the read of the external tables |
| Build | 1.27 million | about 11.1 GB, plus the read of the external tables |
| Match from −7 points | 1.27 million | about 0.29 GB |
| Update with 9,839 new records | 1.27 million | about 3.2 GB |

A cap limits one query tab. A quota on *Query usage per day* (*IAM & Admin* → *Quotas*) limits everything that the
project runs. A budget alert only sends a notice, and it stops nothing.

## When something goes wrong

Each message below comes from a job of nayose or from BigQuery. The table says what the message means and what to do.

| Message | What it means | What to do |
|---|---|---|
| `not found: ext_tbl_contactstd.FULL_NAME_KANA (in no table)` | Statement 1 of `run.sql` found a column missing. The brackets name the tables that hold the column. | Check the external tables. For other columns, see [Another table or other columns](#another-table-or-other-columns). |
| `the method, its values or the mapping changed since the run was built` | A new `deploy.sql` was installed after the run was built. | Run `run.sql` again. |
| `deploy: the last deploy did not finish; deploy again` | `deploy.sql` stopped partway. | Run `deploy.sql` again. |
| `Query exceeded limit for bytes billed` | The job needed more bytes than the cap allows. | Raise the cap, and run the file again. |
| `given: a decision is match or no_match, not …` | A row of `given` has another decision. | Correct those rows or leave them empty, and load `given` again. |
| `given: … IDs name no record of the run …` | An ID in `given` names no record, for example because it lost its leading zeros. | Give each ID as the run wrote it, with its leading zeros, and load `given` again. |

## Another table or other columns

A `deploy.sql` for another table, or for other column names, is made from the repository with Python:

```bash
python deploy/deploy.py YOUR_PROJECT.DATASET --mapping your_mapping.sql --sql files/
```

`your_mapping.sql` is a copy of `nayose/mapping.sql`. Its `FROM` lines name your table, and its column names are yours.
Each column that the mapping names must be in your table, or the build stops with "Unrecognized name". A column that
isn't text is read as text: `CAST(x AS STRING)`. Without `--mapping`, the command writes a file for the repository's
mapping in a dataset of another name.
