[← README](README.md) · [Architecture](docs/architecture.md)

# Contributing

This page is for developers who change the code or the method. A change reaches `main` through a pull request,
rebased onto it, whose checks pass. `.github/workflows/tests.yml` runs the lint and the tests on Python 3.12 and 3.14.
`terraform.yml` checks the Terraform when a change touches it, and `checklist.yml` checks the pull request's checklist.
After a merge, `main` runs the tests on Windows too. A run started by hand on a branch does the same
(`gh workflow run tests.yml --ref BRANCH`).

## The repository

Where is each part of nayose? The table gives each folder and file, and what it contains.

| Path | What it contains |
|---|---|
| `nayose/sql/` | The method: `definitions.sql` says what nayose compares, and each other file is a stage (records, model, pairs, entities, review, lookup and report). |
| `nayose/config.toml` | The values that the SQL reads, with one section per stage. |
| `nayose/mapping.sql` | The mapping of the input's columns to fields. Each deployment can have its own. |
| `nayose/__init__.py` | The place to start reading: the files in order. |
| `nayose/run.py` | A run: its states, its jobs and their stages. Everything changes a run through it. |
| `nayose/__main__.py`, `run_folder.py`, `progress.py` | The commands on a PC, the folder of a run, and the line that says how far a job is. |
| `nayose/lookup.py`, `reporting.py` | The lookup of one record, and report.txt. |
| `nayose/policies.py` | The policies and claims that the page shows beside a record. |
| `nayose/gui.py`, `gui.html` | The GUI of a run on a PC: its server and API, and the page as `web/` builds it. |
| `nayose/session.py` | A person's work on a run in the GUI: the job that works, the list of pairs, and the answers that wait. |
| `nayose/method.py` | The code that reads the statements of the SQL files and the values of config.toml. |
| `nayose/engines.py` | DuckDB and BigQuery: the translation of the SQL, and DuckDB's twins of the functions. |
| `nayose/procedures.py` | The statements of the deploy: the functions, and one procedure per job. |
| `nayose/fit_model.py`, `plan_keys.py`, `comparisons.js` | The Python functions that BigQuery calls (the learning of the model and the key plan), and the comparisons in JavaScript. |
| `config/generator.toml` | The settings of the generated records. |
| `deploy/` | The deploy to BigQuery. It also holds the Jenkinsfile, the job runner and the Terraform of the planned Jenkins setup. |
| `web/` | The source of the GUI's page: `pages.toml` lists the parts of each page, `src/` holds the parts, and `m3.toml` the rules of the look ([the page](#changing-the-page-of-the-gui)). |
| `scripts/` | The tools for development: generate (generated records), benchmark, estimate_cost and design (the design document of each setup). |
| `data/reference/` | The public names, companies and addresses that the generator reads. |
| `data/console/` | The SQL files that a user pastes into the BigQuery console: the deploy (written by `deploy/deploy.py --sql`), the run and its checks. |
| `definitions/`, `workflow_settings.yaml` | The files that make the repository a BigQuery Dataform project, for the planned Dataform setup. |
| `reports/` | What the benchmark measured on generated records. |
| `tests/` | The tests, by kind: standards, unit, functional and performance ([the tests](#the-tests)). |

## The rules

Each rule below says why it holds and what checks it: a test, the pipeline, or a review.

| # | Rule | Why | Checked by |
|---|---|---|---|
| 1 | **Errors are values.** Code that a job runs raises `InputError` (what is wrong, and the fix) or returns a value. Only the entry points (`nayose/__main__.py`, `nayose/gui.py`, `deploy/*.py`, `scripts/*.py`) write to the terminal or exit | whatever calls a job decides what to say and when to stop | `tests/functional/test_jobs.py`: each job's JSON and exit code; review |
| 2 | **No process-wide state.** Nothing in `nayose/` redirects or replaces stdout or stderr, or changes the working folder, the environment or `sys.path` | a process is shared by the code a job calls and by whatever calls the job (a test, the benchmark) | review |
| 3 | **A store that grows says what bounds it.** A module-level dict, list or set that code adds to says, on the line that makes it, what bounds it (`bounded: …`) or which limit it lacks (`shortcut: …`) | a long-lived process keeps what it never drops | review |
| 4 | **Every limit names itself.** A number that caps work or output carries `shortcut: <the limit>, <when to raise it>`, or is a value in `nayose/config.toml` | a silent cap shows only at the real size | review |
| 5 | **Declared once, read by everything.** What nayose compares is in `nayose/sql/definitions.sql`, the method in `nayose/sql/`, its values in `nayose/config.toml`, the input's columns in `mapping.sql`, the jobs' words in `nayose/__main__.py`, what the page gets in `nayose/gui.py`, and the pins in `requirements.txt` (with `deploy/requirements.txt` for the BigQuery client, and `web/package-lock.json` for the page). Things are looked up by name, never by position | a second copy drifts from the first | `tests/unit/test_procedures.py`: every value a procedure reads, declared from `config.toml`; review |
| 6 | **One owner per thing.** A run changes only through `nayose/run.py`. The terminal belongs to `nayose/__main__.py`, and the run's folder to `nayose/run_folder.py`. In that folder, `answers.parquet`, `entities.parquet` and `matched/review.parquet` belong to `nayose/session.py`. Each table belongs to the stage file whose header lists it under `Writes` | two writers of one thing disagree | review |
| 7 | **The unhappy paths are tested:** two writers at once, an input given twice, decisions that name nothing or are given twice. A check done by hand becomes a test | a careful walk that waits after every step never meets a race | `tests/functional/test_jobs.py`; review |
| 8 | **Every pull request is reviewed before it merges**, with its checklist ticked | an author's own walk follows only the paths the author thought of | `.github/workflows/checklist.yml` fails while a box of `.github/pull_request_template.md` is unticked |
| 9 | **Readable at first sight.** Lines keep to 120 characters (the SQL's string literals aside). A function has at most 10 paths through it and a cognitive complexity of 10, and each argument and result names its type, a `dict`'s and a `list`'s contents included. A statement in SQL says what it means: each alias with `AS`, each join with `ON`. A docstring says, in sentences, what a function does or returns (PEP 257), and one name means one thing. A comment explains the code beside it: it names no project, company, person or date, and doesn't address the reader | the code is read far more often than it is written, mostly by someone who didn't write it | `ruff format --check`, `ruff check`, `mypy` (strict), `complexipy` and `sqlfluff`, each with its rules in `pyproject.toml`; `tests/standards/test_code.py` for the SQL's lines; review |
| 10 | **No new file without one going.** The repository holds at most `FILE_BUDGET` tracked files (`tests/standards/test_code.py`). A pull request that needs one more raises the number and says why; one that removes files lowers it | a few deep files are quicker to learn than many shallow ones (Ousterhout, *A Philosophy of Software Design*) | `tests/standards/test_code.py`; review |
| 11 | **One thing calls many; a call never goes far.** A module imports only those below it (`nayose/__init__.py` lists them), so none imports another in a circle. From a command to the last function it reaches, at most 10 functions stand one inside another. A step is a function where its name says more than its lines; a helper used once, of a line or two, is written in place | a reader holds one caller and its steps in mind, not a chain of small functions | `tests/standards/test_code.py`: no import in a circle, and the depth of calls; review |

The tests keep the same layout, lint, type and complexity rules as the code.

## The tests

Each kind of test has a folder, and CI runs them all on every pull request:

| Folder | What its tests hold |
|---|---|
| `tests/standards/` | the code's own shape: how many files, which module imports which, how deep the calls go, how the SQL is written. Nothing is run |
| `tests/unit/` | one function, or one statement |
| `tests/functional/` | a stage, a job or the deploy from end to end, on DuckDB or on a stand-in for BigQuery (`tests/fake_bigquery.py`) |
| `tests/performance/` | what a build and an update would cost BigQuery, as estimated on DuckDB: the bytes they read and the comparisons they call |

Some checks need a real BigQuery, or minutes, so people run them:

| Check | What it holds |
|---|---|
| `data/console/checks.sql` | A finished run on BigQuery is sound. In the planned Dataform setup, each check becomes an assertion of the same name. |
| `deploy/compare_engines.py` | One file gives the same scores and entities on a deployed dataset as on DuckDB. It needs the bucket and `deploy/run.py` of the planned Jenkins setup. |
| `deploy/bigquery_check.py` | every job leaves the same tables on a free BigQuery sandbox as on DuckDB |
| `scripts/benchmark.py` | how many true pairs are found, and how many found are true |
| `scripts/estimate_cost.py` | An estimate of what each statement would cost BigQuery: the bytes billed and the comparisons called, from a run on DuckDB. |

How a test is written, so that a failure says what broke before anyone opens the file:

- **One situation per test.** The test's name is a sentence that says what holds:
  `test_a_batch_given_twice_leaves_the_run_as_it_is`.
- **Three parts, a blank line between them:** what is set up, the one act, and the checks.
- **One fact per `assert`.** Several cases of one rule are one test, its cases listed by `parametrize`.
- **The reason, if it needs one, is in the docstring:** why it matters on BigQuery, or what goes wrong without it.
- **A test file reads alone.** It imports no other test. `tests/conftest.py` holds the fixtures that several share,
  among them 500 generated customers, and `tests/helpers.py` the functions.
- **No expected number is made up.** A result too long to write out is held to `tests/recorded.json`. A change that
  moves one changes the results, or their cost: its pull request says so and records them anew.

`tests/standards/test_code.py` also checks that every stage file parses as BigQuery SQL and translates for DuckDB. Each
form whose translation would answer otherwise is refused by name (`AVOID` in `nayose/engines.py`).

## Try nayose on Linux or macOS with generated records

How can a developer see nayose work without real records? The commands below make generated records, build a run
from them, and run the tests.

```bash
python3 -m venv .venv && .venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/generate.py      # writes data/medallion/bronze/{train,val,test}.parquet
.venv/bin/python -m nayose build data/medallion/bronze/train.parquet --out workspaces/demo
.venv/bin/python -m nayose match --out workspaces/demo --threshold 6
.venv/bin/python -m pytest -n auto        # runs the tests
```

The generator writes synthetic records from public names, companies and addresses
([sources](data/reference/SOURCES.md)). It knows which customer each record belongs to, so the benchmark can measure
how many true pairs nayose finds. The other jobs work as [on a PC](docs/operations.md#running-on-a-pc).

## Running the tests

```bash
.venv/bin/ruff format . && .venv/bin/ruff check .     # the layout written, then the rules
.venv/bin/mypy && .venv/bin/complexipy
.venv/bin/sqlfluff lint nayose data/console/run.sql data/console/checks.sql
.venv/bin/python -m pytest -n auto                    # every test, on every core, as CI runs them
.venv/bin/python -m pytest -n auto tests/unit         # one kind, or one file
NAYOSE_RECORD=1 .venv/bin/python -m pytest tests      # a change of results: recorded.json written again
```

The tests run this checkout's code, a git worktree's too: the processes they start get its root on `PYTHONPATH`.

Some changes need more than the tests. A pull request that changes one of these things does the step beside it:

- **The SQL:** the pull request quotes BigQuery's cost before and after. `scripts/estimate_cost.py FILE [FILE ...]`
  estimates the bytes billed and the work, statement by statement, on DuckDB.
- **The method or `config.toml`:** the pull request writes the files that come from them again, with
  `python deploy/deploy.py --write`. These are data/console's three SQL files, `workflow_settings.yaml` and
  `deploy/terraform/config.auto.tfvars.json`. The method is anything that `deploy.sql` holds: the SQL, config.toml,
  the mapping and the Python functions. A test holds each written file to the code.
- **Which function calls which:** the pull request draws the call trees again by hand, in chapter 5 of the design
  template. No test holds the call trees.
- **The checks of `data/console/checks.sql`** (`CHECKS` in `deploy/deploy.py`): a new check comes with the fault that it
  finds (`FAULTS` in `tests/functional/test_console.py`).

- **The page, or a class of `nayose/gui.py`:** the pull request builds the page again
  ([the page](#changing-the-page-of-the-gui)). CI fails while `nayose/gui.html` differs from what `web/` builds.

The tests that compile the repository with Dataform are skipped on a machine without the Dataform command, but never in
the Linux job of CI. To install the command, run `npm install --global @dataform/cli@VERSION`, with the version that
`workflow_settings.yaml` names.

## Changing the page of the GUI

How does a developer change what the GUI shows? The page is written in TypeScript with React and Material UI. It needs
Node 22 or later, and `.venv` for the types that it takes from `nayose/gui.py`.

1. Install the packages once: `cd web && npm ci`. The folder `web/node_modules/` appears.
2. Change the page in one of these places:

   | To change | Edit |
   |---|---|
   | which part stands on which page, with which data | `web/pages.toml` |
   | how a part looks or works | `web/src/bricks.tsx`, and `web/src/style.css` for its place |
   | a color, a size of text or a component of Material UI | `web/src/theme.ts` |
   | what the page gets | the classes and routes of `nayose/gui.py` |

3. Check the page against the rules of `web/m3.toml`: `npm run rules`. Chrome opens each page at five window sizes, by
   day and by night, and the command prints every rule that is broken. It takes about a minute.
4. Build the page: `npm run build`. TypeScript refuses a brick, a route or a field that doesn't exist. Then
   `nayose/gui.html` holds the new page.

`npm run sample` builds the page without a server, in `web/dist/sample/index.html`. It shows the answers of
`web/sample.json`, which the API gave about generated records. After a change of a class in `nayose/gui.py`,
`test_the_sample_holds_answers_that_the_api_could_give` fails until they are recorded again:

```bash
NAYOSE_RECORD=1 .venv/bin/python -m pytest tests/functional/test_gui.py -k sample
```

## Docs

Docs describe the code as it is now, in the present tense, and git keeps the history. The diagrams are Mermaid diagrams
inside the Markdown. GitHub draws them, so no image file needs to be rendered or kept.

The design document follows the chapters of arc42 and the views of the C4 model. When a decision shapes the design, it
gets a row in chapter 9. nayose has four setups (`local`, `bigquery`, `local-bigquery-jenkins` and
`local-bigquery-dataform-jenkins`). `local` and `bigquery` are in use. Each setup has its own design document.

All four design documents come from one template, `docs/architecture.template.md`. In the template, text that only some
setups have stands between `<!-- only: TAGS -->` and `<!-- /only -->`. To change a design document, edit the template,
and then execute `python scripts/design.py bigquery`. Only the document of the setup `bigquery`,
[architecture.md](docs/architecture.md), is tracked. The test `test_the_architecture_doc_is_what_the_template_writes`
fails when it differs from the template.

Three more tests keep the docs in line with the code. When a stage file starts to write or read another table,
`test_the_architecture_s_lineage_is_the_code_s` fails and prints the lineage diagram to paste into the template. When
the columns, types or key of a run table change, `test_the_docs_give_each_table_of_a_run_its_columns` fails. When its
clustering changes, `test_the_data_docs_cluster_each_table_as_the_sql_does` fails. Both pass again once data.md's
[tables](docs/data.md#the-runs-tables) say the same as the code.

### How to write

A text is good when its readers get what they need, find it quickly, understand it, and can act on it. These are the
four principles of ISO 24495-1 (plain language). The rules below apply them. They also draw on the four kinds of page
of [Diátaxis](https://diataxis.fr), on ASD-STE100 (Simplified Technical English), and on the C4 model's rules for
diagrams. The rules apply to docs, code comments, commit messages and pull requests.

**Pages**

1. Each page serves one need of its readers. A how-to guide gives the steps of a task, a reference lists facts to look
   up, and an explanation says how something works and why. The [README](README.md#which-page-to-read) gives each
   page's kind.
2. The first paragraph of a page names its readers and says what they can do after reading it. A page about a planned
   setup says so in its first sentence.
3. Every fact has a source: the code, a test, a recorded measurement, a commit, or the documentation of the product
   that the fact is about. Leave out what no source supports, such as a person's role, an owner, a reason or a number.
   Claim no more than the source shows. An estimate is not a bill, and a result on generated records is not a result
   on real records.

**Sections and paragraphs**

4. Each chapter or section opens with the question it answers and a short answer. Its first sentence links it to the
   section before it.
5. Each paragraph holds one idea. The first sentence states the idea, and the other sentences support it. A paragraph
   has at most six sentences.
6. Each sentence starts with what the reader already knows and ends with what is new. Words such as *because*, *so*,
   *instead*, *then* and *finally* state how a sentence follows from the one before it.
7. Each step of a process says which problem it solves. Usually that is the problem that the step before it leaves
   open.
8. Text and diagram follow the same order. When a diagram numbers its steps, the paragraphs use the same numbers.

**Steps of a task**

9. A how-to guide numbers its steps in the order that the reader takes them. Each step starts with a verb and holds
   one action. After the action, the step says what the reader sees when the action worked.

**Sentences and words**

10. Every sentence is complete, with a subject and a verb. Do not leave out words to make a sentence shorter. For
    example, do not write "the input, from run.sql". Write "run.sql makes the table that the build reads."
11. A sentence has at most 25 words, and a sentence in a step has at most 20.
12. One word has one meaning. Define each term in bold where it first appears, and never use it in another sense. In
    the design document, for example, a **run** is a set of tables, so the document does not use "run" as a verb.
13. Write "one row per record", not "one row a record". Write "for example", not "e.g.", and spell out each other
    abbreviation where it first appears.

**Tables and diagrams**

14. Use tables for facts that readers look up, such as commands, files and settings. Write explanations as paragraphs.
15. In a diagram, each arrow points the way data or a request moves. Its label is a verb phrase whose subject is the
    element at the tail of the arrow. In a C4 container, component or deployment diagram, the technology follows in
    brackets: "Writes the tables of the run [BigQuery SQL]". People and systems that start work stand on the left, and
    nayose stands in the middle. What nayose keeps and gives out stands on the right.
