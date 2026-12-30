[← README](../README.md) · [Data](data.md) · [Performance](performance.md)

# Running nayose from the BigQuery console

This guide is for users who operate nayose by hand in the BigQuery console, in a web browser. It needs no Python, no
Terraform and no Jenkins, unless the project, the dataset or the tables change
([another project, dataset or table](#another-project-dataset-or-table)). After reading it, you can install nayose,
build a run, give decisions on pairs and add new records.

Each job is a SQL file of this repository. You open the file, paste it into the console and click **Run**. The sections
below take the jobs in the order of a first run.

## Before you start

Which names do the files use, and which rights do the jobs need? Every file names its project and dataset in full. The
`[bigquery]` section of `nayose/config.toml` gives them, and Python wrote the files from it. The same section lists
the **source tables**: the tables of the dataset that hold the records.

nayose installs its functions and jobs in the same dataset, and it keeps its run there too. It reads the source tables
and never writes them.

The jobs need the right to run queries in the project, and the right to make tables and routines in the dataset. The
role *BigQuery User* on the project and the role *BigQuery Data Editor* on the dataset give these rights. The external
tables can also need the right to read the files behind them.

## 1. Install nayose

The first job installs nayose's functions and its jobs in the dataset.

1. Open [data/console/deploy.sql](../data/console/deploy.sql).
2. Paste the whole file into a new query tab, and click **Run**.

When the file has finished, the dataset holds the jobs `build`, `match` and `decide`. Install again with each
new version of the repository. A new version can change the method, its values or the mapping. Then the run refuses
its next match, decide or update, until step 2 builds it again.

## 2. Build a smoke run

A smoke run checks the whole process on the first records, before the full run takes them all. `smoke_records` in
`nayose/config.toml` says how many records the smoke run takes.

1. Open [data/console/run.sql](../data/console/run.sql).
2. Paste the whole file into a query tab, and click **Run**.
3. To see the result of a statement, open *Results*, and click *View results* on that statement.

The file executes six statements in order:

| # | What the statement does |
|---|---|
| 1 | It checks that each column that the file reads is in the table that it reads the column from. |
| 2 | It makes `input_records`, the table that the build reads, from the first `smoke_records` IDs. The table has one row per record. The columns of each source table that holds several rows per record become lists. |
| 3 | It builds the run (`CALL build(TRUE)`). The build standardizes and compares the records, learns the model, scores the pairs and links the records into entities. |
| 4 | It shows the counts of the run: records, pairs and entities. |
| 5 | It shows how many records the model was learned on. |
| 6 | It writes every pair from `keep_from` points up to the table `open_pairs`. |

Statement 6 takes its lowest points from `keep_from` in `nayose/config.toml`. To list fewer pairs, give `match` a
higher number, because it lists the pairs from that many points up. To look at the pairs, open the table `open_pairs` in
the Explorer and use its *Preview* tab, which bills nothing. A query of `open_pairs` bills every column that it reads,
even with a `LIMIT`. Statement 2 bills its read of the source tables, even in the smoke run.

## 3. Check the run

The checks find a run that breaks one of nayose's own rules.

1. Open [data/console/checks.sql](../data/console/checks.sql).
2. Paste the whole file into a query tab, and click **Run**.
3. Look at the result of each statement.

Each statement lists what is wrong with the run. So in a sound run, every statement returns no rows.

## 4. Build the full run

Once the smoke run has passed its checks, the full run takes every record.

1. In `run.sql`, delete the line of statement 2 that ends with this comment:

   ```sql
   -- the smoke run: delete this line for every record
   ```

2. Paste the whole file into a query tab, and click **Run**.

The full run replaces the tables of the smoke run, and people's decisions stay. It can keep many more pairs than the
smoke run. To look at them, open the table `open_pairs` in the Explorer and use its *Preview* tab, which bills nothing.

## 5. Give decisions on pairs

The table `open_pairs` lists the open pairs to decide. People give their decisions back in a table named
`new_decisions`, and the decide job links the records again.

1. Prepare one row per decided pair, with the columns `decision`, `why`, `id_l` and `id_r`. `decision` is `match` or
   `no_match`, and `why` can hold a reason. A row without a decision is skipped.
2. Load the rows into the table `new_decisions` of the dataset. The steps below load them from a CSV file whose first
   four columns are these, in this order.
   1. On the dataset, click ⋮, and then *Create table*.
   2. Under *Source*, choose *Upload*, select the CSV file, and choose the format *CSV*.
   3. Name the table `new_decisions`.
   4. Under *Schema*, click *Edit as text*, and paste `decision:STRING,why:STRING,id_l:STRING,id_r:STRING`.
   5. Under *Advanced options*, set *Write preference* to *Overwrite table*. Tick *Unknown values*, so that the file's
      other columns are left out. Set *Header rows to skip* to `1`.
   6. Click *Create table*.
3. Run these two statements, with the project and the dataset of `config.toml` in place of `PROJECT.DATASET`:

   ```sql
   CALL `PROJECT.DATASET`.decide();
   DROP TABLE `PROJECT.DATASET`.new_decisions;
   ```

The table `entities` then holds the entities as people decided them. The decide job refuses a table with a mistake, and
its message says what to fix. [When something goes wrong](#when-something-goes-wrong) lists the messages.

## 6. Add new records

An update adds new records to the run and scores them with the run's model.

1. Replace the rows of `input_records` with the new records only.
2. Paste these two statements into one query tab, with the project and the dataset in place of `PROJECT.DATASET`.
   Then click **Run**:

   ```sql
   CALL `PROJECT.DATASET`.build(FALSE);
   SELECT counts.* FROM report;
   ```

`build(FALSE)` is the update. The second statement shows the counts of the run. It works only in the same query as the
`CALL`, because `report` is a temporary table of that query.

## Read each record's entity

The table `entities` gives each record its entity:

```sql
SELECT * FROM `PROJECT.DATASET`.entities;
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

What a job bills depends on the keys and the pairs of your records, so this guide gives no figure.
[Performance](performance.md#what-a-job-bills) says what the bytes grow with. After a job, its *Job information* shows
the bytes that it billed. Set the cap of the next job of the same kind above that figure. Then the cap stops only a job
that reads far more than the one before.

A cap limits one query tab. A quota on *Query usage per day* (*IAM & Admin* → *Quotas*) limits everything that the
project runs. A budget alert only sends a notice, and it stops nothing.

## When something goes wrong

Each message below comes from a job of nayose or from BigQuery. The table says what the message means and what to do.

| Message | What it means | What to do |
|---|---|---|
| `not found: ext_tbl_contactstd.FULL_NAME_KANA (in no table)` | Statement 1 of `run.sql` found a column missing. The brackets name the source tables that hold the column. | Check the source tables. For other tables or columns, see [Another project, dataset or table](#another-project-dataset-or-table). |
| `the method, its values or the mapping changed since the run was built` | A new `deploy.sql` was installed after the run was built. | Run `run.sql` again. |
| `deploy: the last deploy did not finish; deploy again` | `deploy.sql` stopped partway. | Run `deploy.sql` again. |
| `Query exceeded limit for bytes billed` | The job needed more bytes than the cap allows. | Raise the cap, and run the file again. |
| `Not found: Table …new_decisions` | The dataset has no table of that name. | Load the decisions into a table named `new_decisions`. |
| `new_decisions: a decision is match or no_match, not …` | A row of `new_decisions` has another decision. | Correct those rows or leave them empty, and load `new_decisions` again. |
| `new_decisions: … IDs name no record of the run …` | An ID in `new_decisions` names no record, for example because it lost its leading zeros. | Give each ID as the run wrote it, with its leading zeros, and load `new_decisions` again. |

## Another project, dataset or table

The `[bigquery]` section of `nayose/config.toml` names the project, the dataset and the source tables with their
columns. To change one of them, edit that section, and then write the files again with Python:

```bash
python deploy/deploy.py --write
```

The command writes `deploy.sql`, `run.sql` and `checks.sql`. It also writes the settings that the planned Dataform and
Terraform setups read. Each column that a source table gives must be one of the columns of `[input]`, which the mapping
reads. Otherwise the command stops and names the column.

A table of another shape needs its own mapping, and Python makes its `deploy.sql`:

```bash
python deploy/deploy.py --mapping your_mapping.sql --sql files/
```

`your_mapping.sql` is a copy of `nayose/mapping.sql`. Its `FROM` lines name your table, and its column names are yours.
Each column that the mapping names must be in your table, or the build stops with "Unrecognized name". A column that
isn't text is read as text: `CAST(x AS STRING)`. The command takes the project and the dataset from `config.toml`,
unless `PROJECT.DATASET` comes first.
