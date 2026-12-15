[← README](../README.md) · [Operations](operations.md) · [Console](console.md)

# Running nayose from BigQuery Dataform

Running nayose from Dataform is planned but not set up yet. Today, people run nayose by hand in the BigQuery console
([console](console.md)). This page explains how Dataform would run it.

This repository is a Dataform project as it is: `workflow_settings.yaml` names the dataset, and `definitions/nayose.js`
lists the steps. Nothing is converted. Each step sends the same SQL of [data/console](../data/console) that
[the console run](console.md) pastes by hand, with your project and dataset in place of `YOUR_PROJECT.cif_dm_masked_data`,
and for a full run without the one line that makes it a smoke run.

```mermaid
flowchart LR
  C[check_columns] --> I[input_records] --> B[build]
  D[deploy] --> B --> M[matched] --> K[nine checks]
```

| Step | Does | Its SQL |
|---|---|---|
| `check_columns` | checks that every column the run reads is in its table | `run.sql`, statement 1 |
| `input_records` | makes the table nayose reads, one row a `CONT_ID` | statement 2 |
| `deploy` | installs nayose's functions and jobs, so the run is always this version's | `deploy.sql` |
| `build` | cleans, learns the model, scores the pairs, makes the entities | statements 3 to 5 |
| `matched` | lists the pairs to review, best first | statement 6 |
| `check_…` | nine assertions on the finished run | `checks.sql` |

A step that fails stops the steps after it.

## Day zero, in order

1. **Make the repository.** In BigQuery, open *Dataform* and create a repository in your dataset's region. Under its
   *Settings*, [connect it to Git](https://cloud.google.com/dataform/docs/connect-repository): your organization's copy
   of this repository, its files at the top level as here. Without Git, make a workspace and add `workflow_settings.yaml`,
   `definitions/nayose.js` and the `.sql` files of `data/console`, each under the same path.
2. **Check the two names.** `workflow_settings.yaml` holds the dataset (`cif_dm_masked_data`) and its region
   (`asia-northeast1`). Change them there if yours differ. Both the `ext_tbl_` tables and the run are in that dataset.
3. **Name your project.** Under *Settings* → *Edit* → *Workspace compilation overrides*, set the *Google Cloud Project
   ID* to yours, and leave *Table prefix* empty: nayose's jobs name their tables themselves. `YOUR_PROJECT` stays in the
   file, as this repository is public.
4. **Start small.** In a workspace, change `run: full` in `workflow_settings.yaml` to `run: smoke`, and don't commit it:
   the run then takes the first 100,000 `CONT_ID`s. The compiled graph shows the 14 actions above and no error.
5. **Run it.** *Start execution*, every action, *Execute with user credentials*. Whoever can run the console's files
   needs no other rights on BigQuery. Every action is green when the run went through and every check holds.
6. **Run every record.** Set `run` back to `full` and start again. It replaces the smoke run's tables, and keeps
   people's decisions.

To run it on a schedule, make a *release configuration* (with the same project ID) and a *workflow configuration*. A
scheduled run uses a service account of yours. It needs *BigQuery Job User* on the project, *BigQuery Data Editor* on the
dataset, and the right to read the files behind the `ext_tbl_` tables. One run at a time, whoever starts it: two at once
can lose people's decisions.

## When an action is red

Open it: the job's message says what is wrong. For a check, open its view of the same name in the dataset: its rows are
what is wrong.

| Red | It means | Do |
|---|---|---|
| anything, "`YOUR_PROJECT`" in the message | the project isn't set | step 3 above |
| `check_columns` | a column is missing; the message names it, and the tables that hold it | fix the table, or the mapping |
| `deploy` | a function or job couldn't be made, often a missing right | give the right, run again |
| `build` | [the console page](console.md#when-something-goes-wrong) lists its messages | as it says there |
| `check_run_holds_pairs` | no record, or no pair: every other check passes on nothing | look at `input_records` |
| `check_no_record_is_lost` | fewer records than `CONT_ID`s, and not set aside | tell your technical contact |
| `check_every_field_is_filled` | a field is empty in every record, so nothing matched on it | look at that field's `ext_tbl_` table |
| `check_equal_values_add_points` | equal values of a field add no points: the model didn't learn it | don't use the scores yet; tell your technical contact |
| any other check | the run breaks one of its own rules | don't use the run; tell your technical contact |

## What isn't a step

- **People's decisions, and new records.** `decide` and the update (`build(FALSE)`) each need a table loaded first:
  [console](console.md#after-the-smoke-run-review-decisions-and-new-records). Don't schedule the workflow between
  loading new records into `input_records` and the update: `input_records` is made again at each run.
- **Undoing a failed run.** `deploy/run.py` puts the tables back; Dataform doesn't. Run the workflow again: a build
  starts the run again whole.
- **A lookup** is Python: `deploy/run.py PROJECT.DATASET lookup`.

## How it is tested

`tests/functional/test_console.py` runs on every pull request. Dataform itself compiles the repository there, and the tests hold
every action's SQL to `data/console`'s, byte for byte, with no statement left out and the order above. For each check,
they break a finished run on purpose and require that check to find it. To compile it on your machine, with no Google
account:

```bash
npm install --global @dataform/cli@3.2.1   # the version workflow_settings.yaml names
dataform compile .
```
