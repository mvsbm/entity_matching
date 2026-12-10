[← README](../README.md) · [Operations](operations.md)

# Running nayose from the BigQuery console

This page is for people who run nayose by hand, in the BigQuery console in a web browser: no Python, no Terraform,
no Jenkins. Each query of a run is a file of the repository: open it, replace one name, paste it in the console,
click **Run**.

## The names

Every file here is written for:

- `YOUR_PROJECT`: your project ID, the one name you replace. Open the file in a text editor, *Replace all*
  `YOUR_PROJECT` with your project ID, and save it.
- `cif_dm_masked_data`: the one dataset. It holds the records, in the external tables `ext_tbl_contact`,
  `ext_tbl_contactstd` (names, birth date and `PERSON_ORG_CODE`, one row a `CONT_ID`), `ext_tbl_address`,
  `ext_tbl_contactmethod`, `ext_tbl_phone` and `ext_tbl_identifier` (CIF_DM's tables, each named `ext_tbl_` and its
  own name, every column a STRING), and nayose installs itself and keeps its run there too.
  nayose reads the `ext_tbl_` tables and never writes them: none of the tables it makes is named so.

You need the roles *BigQuery User* on the project and *BigQuery Data Editor* on `cif_dm_masked_data`.

## The smoke run: two files, in this order

The whole run is on BigQuery: it learns its model there, and needs no PC.

1. **[data/console/deploy.sql](../data/console/deploy.sql): install nayose.** It makes nayose's functions and its three
   jobs in `cif_dm_masked_data`: `build` (the matching), `match` (the list to review) and `decide` (people's decisions
   read back). It takes about a minute. Run it once, and again with each new version of the repository: a run built by
   an older version is then built again.
2. **[data/console/smoke_run.sql](../data/console/smoke_run.sql): the run.** It
   1. checks that every column it reads is in the table it reads it from;
   2. makes `input_records`, the table nayose reads, from the first 100,000 `CONT_ID`s: one row a `CONT_ID`, the
      names, birth date and `PERSON_ORG_CODE` of `ext_tbl_contactstd` as they are and the address, phone and CIF
      tables' as lists, as the PC's file holds them;
   3. runs the build (`CALL build(TRUE)`): it cleans and compares the records, learns the model, makes the records'
      keys, scores the pairs and makes the entities;
   4. shows the run's counts, and the model it scored with: `learned here`. `the PC model, from given_model` means that
      the dataset holds a PC's model (below);
   5. lists every pair the run kept, from −7 points up (config.toml's `keep_from`), best first, both records side
      by side (their CIF IDs in `customer_id_l` and `customer_id_r`). They stay in the table `matched` of
      `cif_dm_masked_data`. To list fewer, raise the number in `match(-7.0)`: it lists the pairs from that many
      points up.

   Each statement's result is under *Results*: click *View results* on it. It bills about 1.5 GB for 100,000
   records, plus its read of the columns it names of the whole external tables.

To check either run, run [data/console/checks.sql](../data/console/checks.sql) after it the same way. Each statement
lists what is wrong with the run, so a good run answers every one with no rows.

## The full run: every record

Once the smoke run went through, run **[data/console/full_run.sql](../data/console/full_run.sql)** the same way. It is
`smoke_run.sql` for every `CONT_ID` (scripts/console_files.py writes it from that file), so it replaces the smoke run's
tables. Its last statement counts the pairs `match(-7.0)` listed rather than showing them: on 1.27 million records the
PC scored about 22 million, more than the console shows, and reading them all bills the table whole. Look at them in the
Explorer: the table `matched` of `cif_dm_masked_data`, its *Preview* tab, which bills nothing. It bills about 10 GB for
1.27 million records, plus its read of the external tables; a first cap, as below, ten times that:
100 GB (`107374182400`).

## A model from a PC instead (optional)

A build on a PC writes `bigquery_model.sql` in its run folder (`runs\prod`), beside `report.txt`. Run between the two
files, it makes the table `given_model` in `cif_dm_masked_data`: the model the PC learned (rates and counts, no record's
value). Each build on BigQuery then keeps that model and learns none, until the table goes:

```sql
DROP TABLE IF EXISTS `YOUR_PROJECT.cif_dm_masked_data`.given_model;
```

Run that once if you ran a `bigquery_model.sql` before and now want BigQuery to learn its own model. To keep the PC's,
the PC and `deploy.sql` must be of the same version of the repository: after downloading a new one, build on the PC
again and run `bigquery_model.sql` again.

## When something goes wrong

- **"not found: ext_tbl_contact.FULL_NAME_KANA (in ext_tbl_contactstd)"**, at statement 1 of `smoke_run.sql`: a
  column isn't in the table the file reads it from; the brackets name the tables that hold it. Send the message to
  your technical contact.
- **"the model given has other levels than this nayose compares"**: the dataset holds a PC's model (`given_model`) of
  another version. Drop it, as above, or build on the PC with the version `deploy.sql` came from and run
  `bigquery_model.sql` again.
- **"the method, its values or the mapping changed since the run was built"**: a new `deploy.sql` was installed.
  Run `smoke_run.sql` again.
- **"deploy: the last deploy did not finish"**: `deploy.sql` stopped partway. Run it again.
- **"Query exceeded limit for bytes billed"**: the job needed more than the cap below allows. Raise it, and run the
  file again. The console undoes nothing a job did before it stopped; a build starts the run again whole.

## After the smoke run: review, decisions and new records

One person runs one job at a time: nothing here stops two, and two at once can lose people's decisions.

- **Each record's entity:** `` SELECT * FROM `YOUR_PROJECT.cif_dm_masked_data`.gold; ``. `entity` is the record's
  entity, named by its smallest ID; records with one `entity` are one customer.
- **Review.** In the sheet `smoke_run.sql` lists, people write `match` or `no_match` in the column `decision`, row by
  row, and a reason in `why` if they like. A row left empty is skipped. Keep the columns as they are: the next step
  reads the first four (`decision`, `why`, `id_l`, `id_r`) by their place.
- **Give the decisions back.** Download the sheet as CSV (*File* → *Download* → *CSV*). On the dataset
  `cif_dm_masked_data`, click ⋮ → *Create table*. Source: *Upload*, that CSV, format *CSV*. Table: `given`. Schema:
  click *Edit as text* and paste `decision:STRING,why:STRING,id_l:STRING,id_r:STRING`. Under *Advanced options*: *Write
  preference* *Overwrite table*, *Unknown values* ticked (the other columns are left out), and *Header rows to skip*
  `1`. Click *Create table*. Then run:

  ```sql
  CALL `YOUR_PROJECT.cif_dm_masked_data`.decide();
  DROP TABLE `YOUR_PROJECT.cif_dm_masked_data`.given;
  ```

  `gold` then holds the entities as people decided them. A wrong file is refused with what to fix, for example
  "given: a decision is match or no_match, not maybe; correct those rows, or leave them empty". IDs that lost their
  leading zeros (`151` for `0000000151`) mean the sheet read them as numbers: tell your technical contact.
- **New records later.** Replace the contents of `input_records` with only the new records, then run
  `` CALL `YOUR_PROJECT.cif_dm_masked_data`.build(FALSE); `` and `SELECT * FROM report_counts;`. `build(FALSE)` is the
  update: it adds the batch to the run and scores it with the run's model.

## Capping what a job costs

On-demand billing charges for the bytes a query reads. A cap stops a job before it bills more: on the query tab,
open *More* → *Query settings* → *Advanced options*, and set *Maximum bytes billed* (in bytes).

- **The cap is one budget for the whole tab's run.** A `CALL` runs a few hundred statements, and the cap counts them
  all together: the statement that would pass it is refused, unbilled, and the run stops there. What ran before it is
  billed and stays. So set the cap well above what the job needs: as a guard against surprises, not as a tight fit.
- **What the jobs bill:** for 100,000 prod-shaped records, a build about 1.4 GB, given the PC's model or not (most of
  the model's cost there is measuring its u on these records, which a build given the model still does), and
  `match(-7.0)` about 0.05 GB; as measured before #274, a build of a million records about 11 GB and an update of a
  million about 3.3 GB.
- **A first cap:** ten times what the job bills, 15 GB (`16106127360`) for `smoke_run.sql` without its read of the
  external tables. After a job, its *Job information* shows *Bytes billed*; from then on, cap it at about twice that.
- **For the whole project**, an administrator can set BigQuery's *Query usage per day* quota (*IAM & Admin* →
  *Quotas*) and a budget alert: limits on everything the project runs, not one query tab.

## Other tables, or a test with generated records

- **Another table or other columns:** your technical contact makes a `deploy.sql` for them, from the repository:
  `python deploy/deploy.py YOUR_PROJECT.DATASET --mapping your_mapping.sql --sql files/`. `your_mapping.sql` is a copy
  of `nayose/mapping.sql` with its `FROM` lines naming your table and its columns named as yours. Every column the
  mapping names must be in your table (else the build stops at "Unrecognized name"), and a column that isn't text is
  read as text: `CAST(x AS STRING)`. `python scripts/console_files.py OUT --dataset YOUR_PROJECT.YOUR_DATASET` writes
  `deploy.sql` for other names with the repository's mapping.
- **A test with generated records**, no real record: [data/console](../data/console) also holds
  `synthetic_first.parquet` and `synthetic_batch.parquet`. Install with `deploy.sql`. On `cif_dm_masked_data`, click ⋮ →
  *Create table*, Source *Upload*, `synthetic_first.parquet`, format *Parquet*, Table `input_records`, and under
  *Advanced options* tick *Enable list inference*. Then run statements 3 to 6 of `smoke_run.sql` (from its
  `CALL ... build(TRUE)` down). For an update, upload `synthetic_batch.parquet` the same way with *Write preference*
  *Overwrite table*, and run `build(FALSE)` as above.
