[← README](../README.md) · [Console guide](console.md) · [Operations](operations.md)

# Running nayose from BigQuery Dataform

Running nayose from Dataform is planned, and it is not set up yet. Today, users operate nayose by hand in the
BigQuery console ([console guide](console.md)). This guide is for the people who will set up Dataform. It says how
Dataform would run nayose, and which steps would set it up.

## What Dataform would run

Does Dataform need its own version of nayose? No: this repository is a Dataform project as it is.
`workflow_settings.yaml` names the dataset, and `definitions/nayose.js` lists the actions. Each action sends the same
SQL of [data/console](../data/console) that a user pastes into the console. Dataform puts the project and the dataset in
place of `YOUR_PROJECT.cif_dm_masked_data`. For a full run, it also leaves out the one line that makes a smoke run.

```mermaid
---
title: "Data-flow diagram: the actions of the Dataform workflow"
---
flowchart LR
  C[check_columns] --> I[input_records] --> B[build]
  D[deploy] --> B --> M[matched] --> K[nine checks]
```

| Action | What it does | Its SQL |
|---|---|---|
| `check_columns` | It checks that each column that the run reads is in its table. | `run.sql`, statement 1 |
| `input_records` | It makes the table that nayose reads, with one row per `CONT_ID`. | `run.sql`, statement 2 |
| `deploy` | It installs nayose's functions and jobs. | `deploy.sql` |
| `build` | It builds the run, and it shows the counts and the size of the model's sample. | `run.sql`, statements 3 to 5 |
| `matched` | It lists the open pairs, the highest first. | `run.sql`, statement 6 |
| `check_…` | Nine assertions check the finished run. | `checks.sql` |

An action that fails stops the actions after it.

## Set up Dataform

The steps below have not been taken in BigQuery yet. The tests only compile the project with the Dataform command,
so no test checks the names of the console's menus.

1. In BigQuery, open *Dataform*, and create a repository in the region of your dataset. Under its *Settings*,
   [connect it to Git](https://cloud.google.com/dataform/docs/connect-repository), to a copy of this repository with its
   files at the top level. Without Git, make a workspace. Then add `workflow_settings.yaml`, `definitions/nayose.js` and
   the `.sql` files of `data/console`, each under the same path.
2. Check the two names in `workflow_settings.yaml`: the dataset (`cif_dm_masked_data`) and its region
   (`asia-northeast1`). Change them there if yours differ. The `ext_tbl_` tables and the run must be in that dataset.
3. Name your project. Under *Settings* → *Edit* → *Workspace compilation overrides*, set *Google Cloud Project ID* to
   your project ID. Leave *Table prefix* empty, because nayose's jobs name their tables themselves. `YOUR_PROJECT`
   stays in the file, because this repository is public.
4. Start with a smoke run. In a workspace, change `run: full` in `workflow_settings.yaml` to `run: smoke`, and don't
   commit the change. The run then takes the first 100,000 `CONT_ID`s. The compiled graph should show the 14 actions
   and no error.
5. Start the run: *Start execution*, every action, *Execute with user credentials*. When the run has gone through and
   every check holds, every action is green.
6. Run every record. Set `run` back to `full`, and start again. The full run replaces the tables of the smoke run, and
   people's decisions stay.

To run nayose on a schedule, make a *release configuration*, with the same project ID, and a *workflow
configuration*. A scheduled run uses a service account. The account needs at least the role *BigQuery Job User* on the
project and *BigQuery Data Editor* on the dataset. It also needs the right to read the files behind the `ext_tbl_`
tables. Run one workflow at a time, because two runs at once can lose people's decisions.

## When an action is red

What does a red action mean? Open it, and its message says what is wrong. For a check, open the view of the same name
in the dataset: its rows are what is wrong.

| Red action | What it means | What to do |
|---|---|---|
| any action, with "`YOUR_PROJECT`" in the message | The project is not set. | Take step 3 above. |
| `check_columns` | A column is missing. The message names it, and the tables that hold it. | Fix the table, or the mapping. |
| `deploy` | A function or a job could not be made, for example because a right is missing. | Give the right, and run again. |
| `build` | The build stopped. The [console guide](console.md#when-something-goes-wrong) lists its messages. | Do what the console guide says. |
| `check_run_holds_pairs` | The run holds no record or no pair, so every other check passes on nothing. | Look at `input_records`. |
| `check_no_record_is_lost` | The run holds fewer records than `CONT_ID`s, and the missing ones are not set aside. | Don't use the run. Report the check and its rows. |
| `check_every_field_is_filled` | A field is empty in every record, so nothing matched on it. | Look at that field's `ext_tbl_` table. |
| `check_equal_values_add_points` | Equal values of a field add no points, because the model didn't learn the field. | Don't use the scores yet. Report the check and its rows. |
| any other check | The run breaks one of its own rules. | Don't use the run. Report the check and its rows. |

## What the workflow doesn't do

The workflow builds and checks a run. Three jobs stay outside it:

- **Decisions and new records.** The decide job and the update (`build(FALSE)`) each need a table loaded first, as the
  [console guide](console.md#5-give-decisions-on-pairs) says. The workflow makes `input_records` again at each run. So
  don't schedule it between loading new records into `input_records` and the update.
- **Undoing a failed run.** Dataform doesn't put the tables back. Run the workflow again, because a build starts the run
  again from the beginning.
- **A lookup.** A lookup on BigQuery is Python: `deploy/run.py PROJECT.DATASET lookup`.

## How it is tested

`tests/functional/test_console.py` runs on every pull request. There, the Dataform command compiles the repository, and
the tests hold the SQL of every action to `data/console`'s, byte for byte. No statement may be left out, and the order
must be the one above. For each check, the tests break a finished run on DuckDB on purpose and require the check to
find the fault. No test executes the workflow in BigQuery. To compile the project on your machine, with no Google
account:

```bash
npm install --global @dataform/cli@3.2.1   # the version that workflow_settings.yaml names
dataform compile .
```
