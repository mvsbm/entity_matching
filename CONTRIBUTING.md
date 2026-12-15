[← README](README.md) · [Architecture](docs/architecture.md)

# Contributing

A change reaches `main` through a pull request, rebased onto it, whose checks pass. `.github/workflows/tests.yml` runs
the lint and the tests on Python 3.12 and 3.14. `terraform.yml` checks the Terraform when a change touches it, and
`checklist.yml` checks the pull request's checklist. After a merge, `main` runs the tests on Windows too, and so does a
run started by hand on a branch (`gh workflow run tests.yml --ref BRANCH`). Each rule below says why it holds and what
checks it: a test, the pipeline, or the review that every pull request gets. Where code can check a rule, it does.

## The rules

| # | Rule | Why | Checked by |
|---|---|---|---|
| 1 | **Errors are values.** Code that a job runs raises `InputError` (what is wrong, and the fix) or returns a value. Only the entry points (`nayose/__main__.py`, `deploy/*.py`, `scripts/*.py`) write to the terminal or exit | whatever calls a job decides what to say and when to stop | `tests/functional/test_jobs.py`: each job's JSON and exit code; review |
| 2 | **No process-wide state.** Nothing in `nayose/` redirects or replaces stdout or stderr, or changes the working folder, the environment or `sys.path` | a process is shared by the code a job calls and by whatever calls the job (a test, the benchmark) | review |
| 3 | **A store that grows says what bounds it.** A module-level dict, list or set that code adds to says, on the line that makes it, what bounds it (`bounded: …`) or which limit it lacks (`shortcut: …`) | a long-lived process keeps what it never drops | review |
| 4 | **Every limit names itself.** A number that caps work or output carries `shortcut: <the limit>, <when to raise it>`, or is a value in `nayose/config.toml` | a silent cap shows only at the real size | review |
| 5 | **Declared once, read by everything.** The method lives in `nayose/sql/`, its values in `nayose/config.toml`, the input's columns in `mapping.sql`, the jobs' words in `nayose/__main__.py`, and the pins in `requirements.txt` (with `deploy/requirements.txt` for the BigQuery client). Things are looked up by name, never by position | a second copy drifts from the first | `tests/unit/test_procedures.py`: every value a procedure reads, declared from `config.toml`; review |
| 6 | **One owner per thing.** The run's folder and the terminal belong to `nayose/__main__.py`. Each table belongs to the stage file whose header lists it under `Writes` | two writers of one thing disagree | review |
| 7 | **The unhappy paths are tested:** two writers at once, an input given twice, decisions that name nothing or are given twice. A check done by hand becomes a test | a careful walk that waits after every step never meets a race | `tests/functional/test_jobs.py`; review |
| 8 | **Every pull request is reviewed before it merges**, with its checklist ticked | an author's own walk follows only the paths the author thought of | `.github/workflows/checklist.yml` fails while a box of `.github/pull_request_template.md` is unticked |
| 9 | **Readable at first sight.** Lines keep to 120 characters (the SQL's string literals aside). A function has at most 10 paths through it and a cognitive complexity of 10, and each argument and result names its type, a `dict`'s and a `list`'s contents included. A statement in SQL says what it means: each alias with `AS`, each join with `ON`. A docstring says, in sentences, what a function does or returns (PEP 257), and one name means one thing. A comment explains the code beside it: it names no project, company, person or date, and doesn't address the reader | the code is read far more often than it is written, mostly by someone who didn't write it | `ruff format --check`, `ruff check`, `mypy` (strict), `complexipy` and `sqlfluff`, each with its rules in `pyproject.toml`; `tests/standards/test_code.py` for the SQL's lines; review |
| 10 | **No new file without one going.** The repository holds at most `FILE_BUDGET` tracked files (`tests/standards/test_code.py`). A pull request that needs one more raises the number and says why; one that removes files lowers it | a few deep files are quicker to learn than many shallow ones (Ousterhout, *A Philosophy of Software Design*) | `tests/standards/test_code.py`; review |
| 11 | **One thing calls many; a call never goes far.** A module imports only those below it (`nayose/__init__.py` lists them), so none imports another in a circle. From a command to the last function it reaches, at most 10 functions stand one inside another. A step is a function where its name says more than its lines; a helper used once, of a line or two, is written in place | a reader holds one caller and its steps in mind, not a chain of small functions | `tests/standards/test_code.py`; review |

The tests keep the same layout, lint, type and complexity rules as the code.

## The tests

Each kind of test has a folder, and CI runs them all on every pull request:

| Folder | What its tests hold |
|---|---|
| `tests/standards/` | the code's own shape: how many files, which module imports which, how deep the calls go, how the SQL is written. Nothing is run |
| `tests/unit/` | one function, or one statement |
| `tests/functional/` | a stage, a job or the deploy from end to end, on DuckDB or on a stand-in for BigQuery (`tests/fake_bigquery.py`) |
| `tests/performance/` | what a build and an update cost BigQuery: the bytes they read and the comparisons they call |

Some checks need a real BigQuery, or minutes, so people run them:

| Check | What it holds |
|---|---|
| `data/console/checks.sql` | a finished run on BigQuery is sound. Dataform runs each check as an assertion of its name |
| `deploy/compare_engines.py` | one file gives the same scores and entities on a deployed dataset as on DuckDB |
| `deploy/bigquery_check.py` | every job leaves the same tables on a free BigQuery sandbox as on DuckDB |
| `scripts/benchmark.py` | how many true pairs are found, how many found are true, and how long it takes |
| `scripts/estimate_cost.py` | what each statement costs BigQuery, on a file of any size |

How a test is written, so that a failure says what broke before anyone opens the file:

- **One situation a test.** Its name is a sentence that says what holds: `test_a_batch_given_twice_leaves_the_run_as_it_is`.
- **Three parts, a blank line between them:** what is set up, the one act, and the checks.
- **One fact an `assert`.** Several cases of one rule are one test, its cases listed by `parametrize`.
- **The reason, if it needs one, is in the docstring:** why it matters on BigQuery, or what goes wrong without it.
- **A test file reads alone.** It imports no other test. `tests/conftest.py` holds the fixtures that several share,
  among them 500 generated customers, and `tests/helpers.py` the functions.
- **No expected number is made up.** A result too long to write out is held to `tests/recorded.json`. A change that
  moves one changes the results, or their cost: its pull request says so and records them anew.

`tests/standards/test_code.py` also checks that every stage file parses as BigQuery SQL and translates for DuckDB. Each
form whose translation would answer otherwise is refused by name (`AVOID` in `nayose/engines.py`).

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

A pull request that changes SQL quotes BigQuery's cost before and after, as measured by
`scripts/estimate_cost.py FILE [FILE ...]` (bytes billed and work, statement by statement, on DuckDB).
A pull request that changes the method (anything deploy.sql holds: the SQL, config.toml, the mapping, the Python
functions) writes data/console/deploy.sql again
(`python deploy/deploy.py YOUR_PROJECT.cif_dm_masked_data --sql data/console`), which a test holds to the code.
One that changes which function calls which draws README.md's call tree again by hand: no test holds it.
A check added to data/console/checks.sql comes with the fault it finds (`FAULTS` in `tests/functional/test_console.py`).
The tests that compile the repository with Dataform are skipped on a machine without it
(`npm install --global @dataform/cli@VERSION`, the version `workflow_settings.yaml` names), never in CI.

## Docs

Docs describe the code as it is now, in the present tense, and git keeps the history. The diagrams are Mermaid diagrams
inside the Markdown. GitHub draws them, so no image file needs to be rendered or kept.

The design document follows the chapters of arc42 and the views of the C4 model. When a decision shapes the design, it
gets a row in chapter 9. nayose can be operated in four setups (`local`, `bigquery`, `local-bigquery-jenkins` and
`local-bigquery-dataform-jenkins`), and each setup has its own design document. All four come from one template,
`docs/architecture.template.md`. In the template, text that only some setups have stands between `<!-- only: TAGS -->`
and `<!-- /only -->`. To change a design document, edit the template and then execute `python scripts/design.py
bigquery`. Only the document of the setup in use, [architecture.md](docs/architecture.md), is tracked, and the test
`test_the_architecture_doc_is_what_the_template_writes` fails when it differs from the template.

Three more tests keep the docs in line with the code. When a stage file starts to write or read another table,
`test_the_architecture_s_lineage_is_the_code_s` fails and prints the lineage diagram to paste into the template. When
the columns, types or key of a run table change, `test_the_docs_give_each_table_of_a_run_its_columns` fails. When its
clustering changes, `test_the_data_docs_cluster_each_table_as_the_sql_does` fails. Both pass again once data.md's
[tables](docs/data.md#the-runs-tables) say the same as the code.

### How to write

All new and changed text follows three sources: ISO 24495-1 (plain language), the writing rules of ASD-STE100
(Simplified Technical English), and the C4 model's rules for diagrams. This applies to docs, code comments, commit
messages and pull requests. In practice, it means the rules below.

1. Each chapter or section opens with the question it answers and a short answer. Its first sentence links it to the
   section before it.
2. Each paragraph holds one idea. The first sentence states the idea, and the other sentences support it.
3. Each sentence starts with what the reader already knows and ends with what is new. Words such as *because*, *so*,
   *instead*, *then* and *finally* state how a sentence follows from the one before it.
4. Each step of a process says which problem it solves. Usually that is the problem that the step before it leaves
   open.
5. Text and diagram follow the same order. When a diagram numbers its steps, the paragraphs use the same numbers.
6. Every sentence is complete, with a subject and a verb. Do not leave out words to make a sentence shorter. For
   example, do not write "the mapping, in prod". Write "In prod, the deploy reads the column mapping from the secret."
7. One word has one meaning. Define each term in bold where it first appears, and never use it in another sense. In
   the design document, for example, a **run** is a set of tables, so the document does not use "run" as a verb.
8. Write "one row per record", not "one row a record".
9. Use tables for facts that readers look up, such as commands, files and settings. Write explanations as paragraphs.
10. In a diagram, each arrow points the way data or a request moves. Its label is a verb phrase whose subject is the
    element at the tail of the arrow, followed by the technology in brackets: "Writes the tables of the run
    [BigQuery SQL]". People and systems that start work stand on the left, nayose stands in the middle, and what nayose
    keeps and gives out stands on the right.
