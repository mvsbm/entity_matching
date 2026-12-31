> This is the template of nayose's design documents, one document per setup. Edit it, and then execute `python scripts/design.py SETUP` (CONTRIBUTING.md, section "Docs"). The document of the setup `bigquery` is [architecture.md](architecture.md).
[← README](../README.md) · [Guide](guide.md) · [Data](data.md)

# Architecture

<!-- the setup -->

The design document explains how nayose is built and why. It is for developers, and for anyone who needs to know how
nayose works inside. It follows the twelve chapters of [arc42](https://arc42.org), and its diagrams follow the
[C4 model](https://c4model.com). Chapter 1 says what nayose does. Chapters 3, 5 and 7 show its structure at three levels
of detail, and chapter 6 shows its parts at work. Chapter 8 explains the matching method in detail.

## How to read the diagrams

Each diagram's title names the type of the diagram. The context, container, component, dynamic and deployment diagrams
are the diagrams of the C4 model. The <!-- only: bigquery -->call trees and the <!-- /only -->data-flow,
entity-relationship and lineage diagrams are not part of the C4 model. The legend below shows the shapes that the
flowcharts use.

```mermaid
---
title: "Legend: the shapes and arrows of the flowcharts"
---
flowchart LR
  person(["Name [Person]<br/>what the person does"])
  block["Name [Type: technology]<br/>what the element does"]
  store[("Name [Type: technology]<br/>what the store contains")]
  subgraph frame ["Name [Type] of a boundary"]
    inner["An element inside the boundary"]
  end
  person -->|"Says what the element at the tail does [technology]"| block
  block -->|"Writes data [technology]"| store
```

A rounded box is a person, and a rectangle is a software system, a container or a component. A cylinder is a store of
data, and a frame is a boundary. The square brackets of an element give its type and its technology. An arrow points
the way that data or a request moves. Its label says what the element at the tail does. The technology follows in
square brackets, except in the system context diagram, which leaves technology to the technical context.

People and systems that start work stand on the left, and what nayose gives out stands on the right. In a sequence
diagram, time goes from top to bottom, and the messages are numbered in order. A solid arrow is a request, and a dashed
arrow is an answer. The entity-relationship diagram uses crow's-foot notation: a bar means one, a circle means zero,
and a fork means many.

## 1. Introduction and goals

What must nayose do, and what must its design achieve? nayose finds the records that belong to one customer, and
people decide which of its findings are true. The sections below describe the task, the quality goals and the people
who depend on nayose.

### Requirements overview

The customer data contains many records for the same customer. A **record** is one row of the customer data, and its
ID is in the column `CONT_ID`. A record contains **fields**, such as names, an address, a phone number and a customer
number (the CIF number). One customer can appear in several records, with the same facts written differently. The
records of one customer form an **entity**. nayose gives the records of each entity a shared ID in five steps.

```mermaid
---
title: "Data-flow diagram: the five steps of nayose"
---
flowchart LR
  input[("Customer data<br/>one row per record")]
  clean["1 Standardize<br/>writes each value in one form"]
  pairs["2 Find candidate pairs<br/>pairs the records that share a blocking key"]
  score["3 Score<br/>weighs how each pair agrees"]
  people(["4 Decide<br/>people give match or no_match"])
  join["5 Link<br/>forms entities from the match decisions"]
  entities[("Entities<br/>each record's entity")]
  input -->|"Provides each record"| clean
  clean -->|"Passes the standardized records"| pairs
  pairs -->|"Passes the candidate pairs"| score
  score -->|"Lists the open pairs at or above the review threshold"| people
  people -->|"Return a decision for each pair"| join
  join -->|"Writes each record's entity"| entities
```

1. nayose standardizes every record. Two records can state one fact in different ways, so nayose writes each value in
   one form. It also treats **dummy values** as missing. A dummy value is a value that far more records share than one
   customer could.
2. nayose finds the pairs to compare. One million records make 500 billion pairs, and nayose cannot compare them all.
   So it compares only the records that share a **blocking key**, such as the phone number. These pairs are the
   **candidate pairs**.
3. nayose scores each candidate pair. It compares the two records field by field and adds up the evidence into a
   **score**. A higher score means that the two records more likely belong to one customer. No pair comes with a known
   answer, so nayose learns from the records themselves how much each kind of agreement counts.
4. People decide. nayose joins no records by itself. Instead, people choose a **review threshold**, and nayose lists
   the **open pairs** at or above it in the **review table**. An open pair is a pair
   whose records are not yet one entity and whose latest decision is not `no_match`. For each pair that people
   decide, they give a **decision**: `match` or `no_match`.
5. nayose links the records. The records that `match` decisions connect, directly or through other records, form one
   entity. Each entity takes the smallest record ID among its records as its ID.

nayose does these steps in **jobs**, and it keeps their results in a **run**. A run is the set of tables that a build
creates and that later jobs read and change. A **build** creates a run from all records and does steps 1, 2, 3 and 5.
New records form a **batch**, and an **update** adds a batch to the run. The **match job** writes the review table for
step 4. The **decide job** stores people's decisions and does step 5 again.

Each job executes a fixed sequence of **stages**, and each stage is one SQL file in the folder `nayose/sql/`.
<!-- only: pc jenkins -->
A **lookup** shows which entities a given record would join.
<!-- /only -->
Chapter 8 explains each step in detail, and the [guide](guide.md) gives examples with numbers.

### Quality goals

The design must reach the quality goals below. Each goal carries the name of its quality characteristic in
ISO/IEC 25010. Chapter 4 explains how the design reaches each goal, and chapter 10 says how each goal is checked.

| # | Quality characteristic (ISO/IEC 25010) | Goal |
|---|---|---|
| 1 | Functional correctness | A higher score means a more likely match, and no record joins another record without a person's decision. |
<!-- only: console -->
| 2 | Confidentiality | In this setup, nayose processes the records only inside BigQuery, the learning of the weights included. |
<!-- /only -->
<!-- only: local -->
| 2 | Confidentiality | nayose processes the records only on the PC that stores them, and its report contains counts only. |
<!-- /only -->
<!-- only: jenkins -->
| 2 | Confidentiality | nayose processes the records only inside BigQuery or on the PC that stores them, and its report contains counts only. |
<!-- /only -->
| 3 | Testability | The same SQL gives the same results on BigQuery and on DuckDB, so tests can check the method without BigQuery. |
| 4 | Resource utilization | nayose is built for runs of a few million records, and it compares only candidate pairs. |
| 5 | Analysability | Each stage is one SQL file that reads from top to bottom. The code has few files and short chains of calls. |
<!-- only: pc jenkins -->
| 6 | Recoverability | A job that fails leaves the run as the job found it. |
<!-- /only -->

### Stakeholders

Which people depend on nayose? A **user** is any person who operates nayose or gives decisions on pairs. The design
does not prescribe who does which. The table lists each role, what the role needs, and where its documentation is.

| Role | What the role needs | Documentation |
|---|---|---|
<!-- only: console -->
| User | To execute the console scripts, to give decisions on pairs, and to read each record's entity. | [console guide](console.md) |
<!-- /only -->
<!-- only: local -->
| User | To execute the jobs on a PC, to give decisions on pairs, and to read each record's entity. | [operations](operations.md#running-on-a-pc) |
<!-- /only -->
<!-- only: jenkins -->
| User | To start the jobs in Jenkins or on a PC, to give decisions on pairs, and to read each record's entity. | [operations](operations.md) |
<!-- /only -->
| Developer | To change the method, to measure the effect of a change on generated records, and to deliver it through a pull request. | [CONTRIBUTING.md](../CONTRIBUTING.md), [guide](guide.md) |
<!-- only: jenkins -->
| DevOps team | To set up each Google Cloud project once, and to receive every later change through a pull request. | [operations](operations.md#what-the-devops-team-decides) |
<!-- /only -->

## 2. Constraints

The goals of chapter 1 must be reached within fixed limits. Which limits does the design accept? The limits come from
the platform, from the data and from the repository.

| Constraint | Reason |
|---|---|
<!-- only: bigquery -->
| Every step executes inside BigQuery, the learning of the weights included. | This setup uses no other machine to process the records. |
| A Python function that BigQuery executes uses only the standard library of Python 3.11. | BigQuery receives the source of a Python function as one text, without packages. |
<!-- /only -->
<!-- only: console -->
| People need a web browser and two roles: *BigQuery User* on the project and *BigQuery Data Editor* on the dataset. | People operate nayose by hand, without a Python installation. |
<!-- /only -->
<!-- only: local -->
| nayose needs a PC with Python, and no database server. | People operate nayose on the PC that stores the records. |
<!-- /only -->
| The method is one SQL text in BigQuery's dialect, and DuckDB can execute it too. | Tests check the method without BigQuery<!-- only: pc -->, and people can execute it on a PC<!-- /only -->. |
| The repository contains no customer record. | The repository is public. `nayose/config.toml` names the project and the dataset, and Python writes every file that names them. |
| No pair of records comes with a known answer. | The customer data contains no labels, so nayose must learn its weights without them. |
| The code follows the rules of [CONTRIBUTING.md](../CONTRIBUTING.md). | The rules keep the code readable. |

## 3. Context and scope

Within these limits, what does nayose exchange with people and other systems? The business context names the inputs
and the outputs. The technical context names the channel and the format of each one.

### Business context

```mermaid
---
title: "System context diagram of nayose"
---
flowchart LR
%% The user comes first, so that the layout places the user on the left.
  user(["User [Person]<br/>operates nayose and gives decisions"])
  developer(["Developer [Person]<br/>changes the method"])
  github["GitHub [Software System]<br/>stores the repository"]
<!-- only: jenkins -->
  devops(["DevOps team [Person]<br/>sets up each project"])
  jenkins["Jenkins [Software System]<br/>deploys nayose and starts its jobs"]
<!-- /only -->
<!-- only: dataform -->
  dataform["Dataform [Software System]<br/>builds runs from the repository"]
<!-- /only -->
  customers[("Customer data [Data store]<br/>the customer records")]
  nayose["nayose [Software System]<br/>finds the records of one customer"]
  developer -->|"Submits changes"| github
<!-- only: console -->
  github -->|"Provides the console scripts"| user
  user -->|"Executes the console scripts"| nayose
<!-- /only -->
<!-- only: local -->
  github -->|"Provides the code"| user
  user -->|"Starts the jobs"| nayose
<!-- /only -->
<!-- only: jenkins -->
  github -->|"Provides the code on main"| jenkins
  user --->|"Starts the jobs"| jenkins
  devops -->|"Sets up the Google Cloud projects"| nayose
  jenkins -->|"Deploys nayose and starts its jobs"| nayose
<!-- /only -->
<!-- only: dataform -->
  github -->|"Provides the repository"| dataform
  dataform -->|"Builds runs"| nayose
<!-- /only -->
  customers -->|"Provides the customer records"| nayose
  user -->|"Gives decisions on pairs"| nayose
  nayose -->|"Lists the open pairs and gives each record its entity"| user
```

A developer changes nayose through a pull request on GitHub.
<!-- only: console -->
A user takes the console scripts from the repository and executes them.
<!-- /only -->
<!-- only: local -->
A user installs the code on a PC and starts each job there.
<!-- /only -->
<!-- only: jenkins -->
After each merge, Jenkins deploys the code on `main`, and a user starts each job through Jenkins. The DevOps team sets
up each Google Cloud project.
<!-- /only -->
<!-- only: dataform -->
Dataform takes the repository from GitHub and builds runs.
<!-- /only -->
nayose reads the customer records and lists the open pairs. Decisions on these pairs come back to nayose, and nayose
gives each record its entity.

### Technical context

| Interface | Direction | Channel and format | Defined in |
|---|---|---|---|
<!-- only: console -->
| Customer records | in | The external tables `ext_tbl_`… in the dataset. Statement 2 of `run.sql` copies them into the table `input_records`. | [console](console.md#before-you-start) |
| Column mapping | in | `nayose/mapping.sql`, which `deploy.sql` contains. It says which column contains each field. | [data](data.md#the-mapping-columns-to-fields) |
| Review table | out | The table `open_pairs` in the dataset, with one row per open pair. | [data](data.md#the-open-pairs) |
| Decisions | in | The table `new_decisions` in the dataset, with the columns `decision`, `why`, `id_l` and `id_r`. | [data](data.md#peoples-decisions) |
| Entities | out | The table `entities` in the dataset, with one row per record. | [data](data.md#the-runs-answer-entities) |
| Run summary | out | The results of statements 4 and 5 of `run.sql`: the counts of the run, and the size of the training sample. | [console](console.md#2-build-a-smoke-run) |
<!-- /only -->
<!-- only: pc -->
| Customer records<!-- only: jenkins --> on a PC<!-- /only --> | in | A Parquet file with one row per record. | [data](data.md#the-input) |
| Column mapping<!-- only: jenkins --> on a PC<!-- /only --> | in | `nayose/mapping.sql`. It says which column contains each field. | [data](data.md#the-mapping-columns-to-fields) |
| Review table<!-- only: jenkins --> on a PC<!-- /only --> | out | Parquet files in the folder `matched/` of the run folder. | [data](data.md#the-open-pairs) |
| Decisions<!-- only: jenkins --> on a PC<!-- /only --> | in | A Parquet file with the columns `id_l`, `id_r`, `decision` and, optionally, `why`. | [data](data.md#peoples-decisions) |
| Entities<!-- only: jenkins --> on a PC<!-- /only --> | out | The table `entities` in `run.duckdb`. | [data](data.md#the-runs-answer-entities) |
| Report<!-- only: jenkins --> on a PC<!-- /only --> | out | `report.txt` in the run folder. | [operations](operations.md#running-on-a-pc) |
| Lookup<!-- only: jenkins --> on a PC<!-- /only --> | in and out | A record's ID or values go in, and the entities that the record would join come out as JSON. | [data](data.md#a-lookups-answer) |
<!-- /only -->
<!-- only: jenkins -->
| Job and its arguments | in | The Jenkins parameters `JOB` and `ARGS`. | [operations](operations.md#running-a-job-in-prod) |
| Customer records on BigQuery | in | Parquet files in the folder `in/` of the bucket. The job runner loads them into the table `input`. | [data](data.md#the-input) |
| Column mapping on BigQuery | in | In prod, the secret `nayose-mapping`. In staging, `nayose/mapping.sql`. | [data](data.md#the-mapping-columns-to-fields) |
| Review table on BigQuery | out | The table `open_pairs` in the dataset that `config.toml` names. | [data](data.md#the-open-pairs) |
| Decisions on BigQuery | in | A Parquet file. The job runner loads it into the table `new_decisions`. | [data](data.md#peoples-decisions) |
| Entities on BigQuery | out | The table `entities` in the dataset that `config.toml` names. | [data](data.md#the-runs-answer-entities) |
| Report on BigQuery | out | `report.txt`, which Jenkins keeps with the job. | [operations](operations.md#running-a-job-in-prod) |
| Lookup on BigQuery | in and out | `JOB=lookup` with a record's ID or values. The job runner writes the question and the answer to the table `looked_up`. | [data](data.md#a-lookups-answer) |
<!-- /only -->
<!-- only: dataform -->
| Customer records for Dataform | in | The external tables `ext_tbl_`… in the dataset that contains the records. Dataform copies them into `input_records`. | [Dataform](dataform.md) |
<!-- /only -->

<!-- only: console -->
In this setup, people operate nayose by hand in the **BigQuery console**, the web page of Google Cloud where people
write SQL and execute it. They take three SQL files, the **console scripts**, from the folder `data/console/`. They
paste each script into the BigQuery console and execute it. The table lists what to execute for each task, and the
[console guide](console.md) describes each task step by step.

| Task | What to execute in the BigQuery console |
|---|---|
| Install or update nayose in the dataset | `data/console/deploy.sql` |
| Build a run of the first records (`smoke_records` of `config.toml`), or of all records | `data/console/run.sql`. The script marks the line to delete to copy all records. |
| Check a finished run | `data/console/checks.sql` |
| Store the decisions | `CALL decide()`, after the table `new_decisions` contains the decisions |
| Add a batch to the run | `CALL build(FALSE)`, after the rows of `input_records` are replaced with the batch |
<!-- /only -->
<!-- only: pc -->
On a PC, people operate nayose in the **GUI**, a page in the browser that `python -m nayose.gui` serves, or from a
terminal with the command `python -m nayose JOB`. The GUI starts the same commands. The table lists the command for each
job, and [operations](operations.md#running-on-a-pc) describes both ways.

| Job | Command on a PC |
|---|---|
| build | `python -m nayose build records.parquet --out RUN` |
| update | `python -m nayose update batch.parquet --out RUN` |
| match | `python -m nayose match --out RUN --threshold T`, which writes the review table to `RUN/matched/` |
| decide | `python -m nayose decide decided.parquet --out RUN` |
| lookup | `python -m nayose lookup --out RUN --record ID` |
<!-- /only -->
<!-- only: jenkins -->

On BigQuery, a person starts the Jenkins pipeline with the parameters `JOB` and `ARGS`, and Jenkins executes one job
at a time. The table lists the parameters for each job, and [operations](operations.md) describes each one.

| Job | `JOB` | `ARGS` |
|---|---|---|
| build | `build` | The records' files, for example `gs://BUCKET/in/records.parquet` |
| update | `update` | The batch's files |
| match | `match` | The review threshold |
| decide | `decide` | The decisions as a Parquet file |
| lookup | `lookup` | `--record ID` |
| undo | `undo` | None. The job restores the tables after a job whose process died. |
<!-- /only -->
<!-- only: dataform -->

Dataform is the Google Cloud service that executes SQL workflows from a git repository. Its workflow executes the
SQL of `data/console/` as actions. It deploys `deploy.sql`, copies the records into `input_records`, and calls the
build and the match job. It then executes the queries of `checks.sql` as assertions. The workflow has no update, no
decide job and no lookup. [Dataform](dataform.md) describes each action.
<!-- /only -->

## 4. Solution strategy

Chapter 3 drew the boundary of nayose. How does the design inside it reach the goals of chapter 1? nayose is SQL in
BigQuery's dialect, with functions in JavaScript and Python for work that SQL cannot express simply. The method is
split into stages, one SQL file per stage, and each job executes a fixed sequence of stages. The table names the
approach to each goal and the decisions, building blocks and scenarios that belong to it.

| Goal | Approach | Decisions | Building blocks | Scenarios |
|---|---|---|---|---|
| 1 Functional correctness | A Fellegi–Sunter model scores each pair, and people decide every match. | 6, 12 | Stages score and link | Q1 |
<!-- only: bigquery -->
| 2 Confidentiality | Every stage and function executes inside BigQuery<!-- only: jenkins -->, and on a PC every stage executes on DuckDB<!-- /only -->. | 1 | Procedures | <!-- only: console -->none<!-- /only --><!-- only: jenkins -->Q2<!-- /only --> |
<!-- /only -->
<!-- only: local -->
| 2 Confidentiality | Every stage executes on DuckDB in the Python process, and the report contains counts only. | 2 | Command line | Q2 |
<!-- /only -->
| 3 Testability | One SQL text executes on both databases, and each run stores the fingerprint of its method. | 2 | All stages | Q3 |
| 4 Resource utilization | Blocking keys and the key plan limit the pairs that nayose compares. An update scores only the pairs that its batch changes. | 4, 5, 13 | Stage score | Q4 |
| 5 Analysability | One file per stage, a budget of files, and short chains of calls. | 2 | All | Q5, Q6 |
<!-- only: pc jenkins -->
| 6 Recoverability | On a PC, a job works on a copy of the run.<!-- only: jenkins --> On BigQuery, the job runner clones the tables that a job writes.<!-- /only --> | <!-- only: local -->none<!-- /only --><!-- only: jenkins -->7<!-- /only --> | Command line<!-- only: jenkins --> and job runner<!-- /only --> | Q7 |
<!-- /only -->

## 5. Building block view

Chapter 3 showed nayose as one system. What is the system made of? The sections below open it at three levels of the
C4 model. The **containers** execute code or store data on their own. The **components** are the parts of one
container. The last level is the code.

### Containers

<!-- only: console -->
In this setup, nayose consists of SQL in the dataset that contains the customer data. A developer generates
`deploy.sql` with the deploy script. A user executes the console scripts in the BigQuery console. `deploy.sql`
creates the procedures. `run.sql` copies the customer records into the input tables and calls the procedures. The
procedures read the input tables and write the tables of the run.

```mermaid
---
title: "Container diagram of nayose: BigQuery only"
---
flowchart LR
  developer(["Developer [Person]"])
  user(["User [Person]"])
  customers[("Customer data [Data store: BigQuery external tables]<br/>ext_tbl_… in the same dataset")]
  subgraph system ["nayose [Software System]"]
    deploy["Deploy script [Container: Python]<br/>deploy/deploy.py"]
    scripts["Console scripts [Container: BigQuery SQL scripts]<br/>deploy.sql, run.sql and checks.sql"]
    input[("Input tables [Container: BigQuery tables]<br/>input_records and given")]
    procedures["Procedures [Container: BigQuery procedures and functions]<br/>build, match and decide"]
    run[("Run [Container: BigQuery tables]<br/>records, scored_pairs, open_pairs, entities and others")]
  end
  developer -->|"Executes with --sql [Python]"| deploy
  deploy -->|"Writes deploy.sql [file]"| scripts
  user -->|"Pastes and executes [BigQuery console]"| scripts
  customers -->|"Provides the records that run.sql copies [BigQuery SQL]"| input
  scripts -->|"Create the procedures and call them [BigQuery SQL]"| procedures
  input -->|"Provide the records and the decisions [BigQuery SQL]"| procedures
  procedures -->|"Write the tables of the run [BigQuery SQL]"| run
%% Invisible links place the elements outside the frame to the left of it.
  user ~~~ deploy
  customers ~~~ deploy
```

| Container | Responsibility | Inputs and outputs |
|---|---|---|
| Deploy script | Writes the procedures and functions of the method as SQL statements. | In: the stage files, `config.toml`, `mapping.sql` and the function sources. Out: `data/console/deploy.sql`. |
| Console scripts | Install nayose, build a run and check it. | In: the customer data. Out: the procedures, the table `input_records` and the results of each statement. |
| Input tables | Contain what a job reads: `input_records` for a build or an update, and `new_decisions` for the decide job. | Out: the rows for the procedures. |
| Procedures | Execute the stages of each job in order: `build(TRUE)` for a build, `build(FALSE)` for an update, `match(threshold)` and `decide()`. | In: the input tables and the run. Out: the tables of the run. |
| Run | Contains the tables of one run, which chapter 8 describes. | Out: the review table `open_pairs` and the entity table `entities`. |
<!-- /only -->
<!-- only: pc -->
On a PC, nayose consists of the command line, the GUI and the folder that contains the run. A user starts a job in the
GUI, which starts the command line, or in a terminal. The command reads a Parquet file and writes the tables of the run
and `report.txt` to the run folder. The GUI reads the run to show its pairs and its entities. It reads the Parquet file
to show the policies and claims of a record, because the run doesn't hold them.

```mermaid
---
title: "Container diagram of nayose: on a PC"
---
flowchart LR
  user(["User [Person]"])
  files[("Customer data [Data store: Parquet file]")]
  subgraph system ["nayose [Software System]"]
    gui["GUI [Container: Python API with FastAPI, and a React page]<br/>python -m nayose.gui"]
    cli["Command line [Container: Python with DuckDB]<br/>python -m nayose"]
    folder[("Run folder [Container: DuckDB file and Parquet files]<br/>run.duckdb, report.txt and matched/")]
  end
  user -->|"Reviews pairs and starts a job [browser]"| gui
  user -->|"Starts a job [terminal]"| cli
  gui -->|"Starts a job [process]"| cli
  files -->|"Provides the customer records [Parquet]"| cli
  files -->|"Provides the policies of a record [Parquet]"| gui
  cli -->|"Writes the run and report.txt [DuckDB]"| folder
  folder -->|"Provides the pairs and the entities [DuckDB]"| gui
```

| Container | Responsibility | Inputs and outputs |
|---|---|---|
| GUI | Shows the run, checks a file before a build, keeps the answers that wait and starts the jobs. | In: the user's answers, and the Parquet file of the records. Out: `answers.parquet` for the decide job, and `entities.parquet`. |
| Command line | Executes the stages of each job on DuckDB, and answers lookups. | In: Parquet files of records or decisions. Out: the run folder, and one JSON object per job. |
| Run folder | Contains the run in `run.duckdb`, the review table in `matched/` and the report `report.txt`. | Out: the files that the user reads. |
<!-- /only -->
<!-- only: jenkins -->

On BigQuery, the procedures and functions contain the method, and two Python programs deploy them and call them.
Jenkins starts the **deploy script** (`deploy/deploy.py`), which creates the procedures in the dataset. To start a
job, Jenkins starts the **job runner** (`deploy/run.py`). The job runner loads the job's files from the bucket into the
input tables and then calls one procedure.
<!-- only: dataform -->
The Dataform workflow creates the same procedures from `data/console/deploy.sql` and calls them itself.
<!-- /only -->

```mermaid
---
title: "Container diagram of nayose: on BigQuery with Jenkins"
---
flowchart LR
  jenkins["Jenkins [Software System]"]
  subgraph system ["nayose [Software System]"]
    secret[("Mapping [Container: Secret Manager secret]<br/>the column mapping of prod")]
    deploy["Deploy script [Container: Python]<br/>deploy/deploy.py"]
    runner["Job runner [Container: Python]<br/>deploy/run.py"]
    bucket[("Input files [Container: Cloud Storage bucket]<br/>in/ contains the Parquet files of a job")]
    input[("Input tables [Container: BigQuery tables]<br/>input and given")]
%% only: dataform
    workflow["Workflow [Container: Dataform]<br/>definitions/nayose.js"]
%% /only
    procedures["Procedures [Container: BigQuery procedures and functions]<br/>build, match and decide"]
    run[("Run [Container: BigQuery tables]<br/>records, scored_pairs, open_pairs, entities and others")]
  end
  jenkins -->|"Starts the deploy of main [shell]"| deploy
  secret -->|"Provides the column mapping in prod [file that Jenkins passes]"| deploy
  deploy -->|"Creates the procedures [BigQuery API]"| procedures
  jenkins -->|"Starts a job with JOB and ARGS [shell]"| runner
  bucket -->|"Provides the records or the decisions [BigQuery load job]"| input
  runner -->|"Calls a procedure [BigQuery API]"| procedures
  input -->|"Provide the records or the decisions [BigQuery SQL]"| procedures
  procedures -->|"Write the tables of the run [BigQuery SQL]"| run
%% Invisible links place the elements outside the frame to the left of it.
  jenkins ~~~ secret
  jenkins ~~~ bucket
%% only: dataform
  workflow -->|"Creates the procedures and calls them [BigQuery SQL]"| procedures
  jenkins ~~~ workflow
%% /only
```

| Container | Responsibility | Inputs and outputs |
|---|---|---|
| Deploy script | Creates the procedures and functions in the dataset. | In: the code on `main`, and in prod the column mapping as a file. Out: the procedures. |
| Job runner | Makes one job all or nothing, loads its files and calls its procedure. | In: `JOB`, `ARGS` and the files in the bucket. Out: the changes to the run, `report.txt` and one JSON line. |
| Mapping | Contains the column mapping of prod. | Out: the mapping for the deploy script and for lookups. |
| Input files | Contain the Parquet files of a job. | Out: the rows for the input tables. |
| Input tables | Contain what a job reads: `input` for a build or an update, and `new_decisions` for the decide job. | Out: the rows for the procedures. The job runner drops these tables when the job ends. |
| Procedures | Execute the stages of each job in order. | In: the input tables and the run. Out: the tables of the run. |
| Run | Contains the tables of one run. | Out: the review table `open_pairs` and the entity table `entities`. |
<!-- /only -->

### Components of the method

The containers differ between setups, but the method inside them is the same SQL. A job first executes
`definitions.sql`, which says what nayose compares and defines the SQL functions that the stages call. Then it executes
its stages in a fixed order. Each stage passes its results to the next stage in tables. The header of each stage file
lists the tables that it reads and writes, and [data](data.md#the-runs-tables) gives their columns.

| Stage | File | Step of chapter 1 | Executed by | Writes |
|---|---|---|---|---|
| Standardize | `records.sql`, which reads the input through `mapping.sql` | 1 | build, update<!-- only: pc jenkins --> and lookup<!-- /only --> | `records` with one row per record, `set_aside` with the rows that nayose cannot use, and `dummy_values` with the values read as missing |
| Learn | `model.sql` | 3 | build | `model` with the weight of each comparison level, and `fit` with the prior and the size of the training sample |
| Score | `pairs.sql` | 2 and 3 | build and update | `scored_pairs` with the kept pairs and their scores, and the key index (`blocking_keys`) |
| Link | `entities.sql` | 5 | build, update and decide | `decisions` with people's decisions, and `entities` with each record's entity |
| Count | `report.sql` | none | build and update | Counts of the run in the temporary table `report` |
| List | `review.sql` | 4 | match | `open_pairs`, the review table |
<!-- only: pc jenkins -->
| Look up | `lookup.sql` | none | lookup | Nothing. It returns the entities that a record would join. |
<!-- /only -->

The stages call functions for work that SQL cannot express simply. `fit_model` and `plan_keys` take JSON and return
JSON.

| Function | Responsibility | Input and output |
|---|---|---|
| `cl_levenshtein_cut`, `cl_damerau_levenshtein_cut`, `cl_jaro_winkler_cut` and `cl_hamming_cut` | Compare two strings. | In: two strings and a threshold. Out: the distance or the similarity. |
| `fit_model` (`fit_model.py`) | Learns the model. | In: the counts that `model.sql` makes, and the settings of `[model]`. Out: the model. |
| `plan_keys` (`plan_keys.py`) | Chooses the key plan. | In: the levels and their weights, and the kinds of key. Out: the kinds of key to keep. |

<!-- only: bigquery -->
On BigQuery, `cl_levenshtein_cut` uses BigQuery's own `EDIT_DISTANCE`. `cl_jaro_winkler_cut` and `cl_hamming_cut`
are JavaScript functions (`comparisons.js`). `cl_damerau_levenshtein_cut` is SQL below a threshold of 2, and from 2
it calls the JavaScript function `cl_damerau_levenshtein_js`. `fit_model` and `plan_keys` are Python functions, and
each one contains the whole source of its module.
<!-- /only -->
<!-- only: pc -->
On DuckDB, each function is DuckDB's own function or a function of the Python process (chapter 8).
<!-- /only -->

### Components of a container

<!-- only: bigquery -->
The deploy script turns each job's stages into one BigQuery procedure, and each function into a BigQuery function.
The method component reads the stage files and the values. The procedure writer combines each job's statements with
the sources of the functions. The deploy command then writes the resulting `CREATE` statements.
<!-- only: console dataform -->
A test checks that `data/console/deploy.sql` matches what the deploy script writes.
<!-- /only -->

```mermaid
---
title: "Component diagram of the deploy script"
---
flowchart LR
  files[("Method files [Component: SQL and TOML files]<br/>sql/*.sql, config.toml and mapping.sql")]
  sources[("Function sources [Component: Python and JavaScript files]<br/>fit_model.py, plan_keys.py<br/>and comparisons.js")]
  subgraph container ["Deploy script [Container: Python]"]
    method["Method [Component: Python module]<br/>method.py prepares a stage's statements"]
    writer["Procedure writer [Component: Python module]<br/>procedures.py, with the fingerprint"]
    command["Deploy command [Component: Python module]<br/>deploy/deploy.py"]
  end
  files -->|"Provide the stage files and the values [file]"| method
  method -->|"Passes the statements [Python call]"| writer
  sources -->|"Provide each module's source [file]"| writer
  writer -->|"Passes the CREATE statements [Python call]"| command
%% only: console dataform
  command -->|"Writes deploy.sql [file]"| scripts["Console scripts [Container]"]
%% /only
%% only: jenkins
  command -->|"Creates the procedures and functions [BigQuery API]"| procedures["Procedures [Container]"]
%% /only
```
<!-- /only -->
<!-- only: pc -->

On a PC, the command line executes a job's SQL on DuckDB. The method component reads the stage files and the values, and
it passes each stage's statements to the run component. The run component sends them to the engine, which executes them
on DuckDB. Only the run component changes a run. After a build or an update, the report component reads the counts of
the run and writes `report.txt`.

```mermaid
---
title: "Component diagram of the command line"
---
flowchart LR
  files[("Method files [Component: SQL and TOML files]<br/>sql/*.sql, config.toml and mapping.sql")]
  subgraph container ["Command line [Container: Python with DuckDB]"]
    cli["Command interface [Component: Python module]<br/>__main__.py"]
    method["Method [Component: Python module]<br/>method.py prepares a stage's statements"]
    jobs["Run [Component: Python module]<br/>run.py: build, update, match and decide"]
    lookup["Lookup [Component: Python module]<br/>lookup.py"]
    engines["Engine [Component: Python module]<br/>engines.py"]
    reporting["Report [Component: Python module]<br/>reporting.py"]
  end
  folder[("Run folder [Container]")]
  files -->|"Provide the stage files and the values [file]"| method
  method -->|"Passes the statements [Python call]"| jobs
  cli -->|"Starts a job with its input files [Python call]"| jobs
  cli -->|"Asks about a record [Python call]"| lookup
  lookup -->|"Passes the record's statements [Python call]"| jobs
  jobs -->|"Sends the statements [Python call]"| engines
  engines -->|"Executes the SQL [DuckDB]"| folder
  folder -->|"Provides the counts [DuckDB]"| reporting
  reporting -->|"Writes report.txt [file]"| folder
```
<!-- /only -->
<!-- only: jenkins -->

On BigQuery, the job runner calls a procedure through the engine component. It uses the lookup component for lookups
and the report component for `report.txt`.

```mermaid
---
title: "Component diagram of the job runner"
---
flowchart LR
  subgraph container ["Job runner [Container: Python]"]
    runner["Run command [Component: Python module]<br/>deploy/run.py"]
    lookup["Lookup [Component: Python module]<br/>lookup.py"]
    engines["Engine [Component: Python module]<br/>engines.py"]
    reporting["Report [Component: Python module]<br/>reporting.py"]
  end
  run[("Run [Container]")]
  runner -->|"Calls a procedure [Python call]"| engines
  runner -->|"Asks about a record [Python call]"| lookup
  lookup -->|"Sends the record's statements [Python call]"| engines
  engines -->|"Executes the SQL [BigQuery API]"| run
  run -->|"Provides the counts [BigQuery API]"| reporting
  reporting -->|"Passes report.txt [Python call]"| runner
```
<!-- /only -->

### Code

The last level of the C4 model is the code itself.
<!-- only: local -->
The file `nayose/__init__.py` lists the code's files in the order in which to read them.
<!-- /only -->
<!-- only: bigquery -->
The three call trees below show every function that BigQuery executes, and the functions that each one calls.

A grey box is a SQL file, and a blue box is a function that the deploy creates in the dataset. Inside such a function, a
green box is a Python function, and a yellow box is a JavaScript function. A dashed box is a function of BigQuery
itself. A pale box is expanded elsewhere in the same call tree, and a purple box is expanded in another call tree. No
test checks the call trees, so a pull request that changes which function calls which draws them again by hand.

Call tree 1 reads from top to bottom. The build standardizes the records, learns the model, and scores the candidate
pairs. Then it links the records into entities and counts the results. The match job lists the open pairs, and the
decide job links the records again.

```mermaid
---
title: "Call tree 1: the functions that the build, the match job and the decide job call"
---
%%{init: {"flowchart": {"nodeSpacing": 10, "rankSpacing": 90, "curve": "bumpX", "padding": 8}}}%%
flowchart LR
  n0(["build"]):::job
  n0 --> n1[/"mapping.sql<br/>columns → fields"/]:::file
  n1 --> n2["read_value"]:::sql
  n2 --> n3["whole_number"]:::sql
  n2 --> n4["cut_short_marked"]:::sql
  n2 --> n5["unlisted"]:::sql
  n5 --> n6["item_read"]:::sql
  n6 --> n7["whole_number"]:::sql
  n6 --> n8["cut_short_marked"]:::sql
  n1 --> n9["nfkc"]:::sql
  n0 --> n10[/"records.sql<br/>standardize"/]:::file
  n10 --> n11["blank"]:::sql
  n10 --> n12["read_value"]:::again
  n10 --> n13["row_hash"]:::sql
  n10 --> n14["nfkc"]:::sql
  n10 --> n15["digits_of"]:::sql
  n15 --> n16["nfkc"]:::sql
  n10 --> n17["padded"]:::sql
  n10 --> n18["pairs_of"]:::sql
  n10 --> n19["trimmed"]:::sql
  n0 --> n20[/"model.sql<br/>learn"/]:::file
  n20 --> n21["er_hash"]:::sql
  n20 --> n22["pairs_of"]:::sql
  n20 --> n23["may_be_one_edit"]:::sql
  n20 --> n24["cl_hamming_cut"]:::sql
  n24 --> n25["cl_hamming_js"]:::sql
  n25 --> n26{{"hamming"}}:::js
  n26 --> n27{{"chars"}}:::js
  n20 --> n28["one_typo"]:::sql
  n28 --> n29["may_be_one_edit"]:::sql
  n28 --> n30["cl_damerau_levenshtein_cut"]:::sql
  n30 --> n31["cl_damerau_levenshtein_js"]:::sql
  n31 --> n32{{"damerau_levenshtein"}}:::js
  n32 --> n33{{"chars"}}:::again
  n20 --> n34["the levels: diagram 2"]:::link
  n20 --> n35["comparisons"]:::sql
  n20 --> n36["fit_model: diagram 3"]:::link
  n20 --> n37["levels"]:::sql
  n0 --> n38[/"pairs.sql<br/>find and score"/]:::file
  n38 --> n39["comparisons"]:::sql
  n38 --> n40["rarity_bits"]:::sql
  n38 --> n41["key_kinds"]:::sql
  n38 --> n42["strict_rules"]:::sql
  n38 --> n43["key_hash"]:::sql
  n38 --> n44["the levels: diagram 2"]:::link
  n38 --> n45["plan_keys"]:::sql
  n45 --> n46("plan"):::py
  n46 --> n47("cases_of"):::py
  n47 --> n48("atoms_of"):::py
  n47 --> n49("fields_together"):::py
  n47 --> n50("with_conditions"):::py
  n46 --> n51("cheapest_set"):::py
  n51 --> n52("cheaper"):::py
  n52 --> n53("trade_for"):::py
  n38 --> n54["levels"]:::sql
  n38 --> n55["er_hash"]:::sql
  n38 --> n56["points_of"]:::sql
  n56 --> n57["total"]:::sql
  n56 --> n58["at_levels"]:::sql
  n56 --> n59["rarity_bits"]:::sql
  n56 --> n60["home_bits"]:::sql
  n38 --> n61["the close tests: diagram 2"]:::link
  n0 --> n62[/"entities.sql<br/>link into entities"/]:::file
  n62 --> n63["blank"]:::sql
  n62 --> n64["trimmed"]:::sql
  n0 --> n65[/"report.sql<br/>count"/]:::file
  n65 --> n66["er_hash"]:::sql
  n65 --> n67["key_kinds"]:::sql
  n68(["match"]):::job
  n68 --> n69[/"review.sql<br/>list the pairs"/]:::file
  n69 --> n70["comparisons"]:::sql
  n69 --> n71["shown_list"]:::sql
  n69 --> n72["at_levels"]:::sql
  n73(["decide"]):::job
  n73 --> n74[/"entities.sql"/]:::again
  classDef job fill:#1f2937,stroke:#1f2937,color:#ffffff
  classDef file fill:#e5e7eb,stroke:#6b7280,color:#111827
  classDef sql fill:#dbeafe,stroke:#2563eb,color:#111827
  classDef py fill:#dcfce7,stroke:#15803d,color:#111827
  classDef again fill:#f9fafb,stroke:#d1d5db,color:#6b7280
  classDef link fill:#ffffff,stroke:#7c3aed,color:#5b21b6
```

<details>
<summary><b>Call tree 2: the functions that compare two records.</b> model.sql and pairs.sql call them.</summary>

Each comparison has its own function, and `agreement_of` puts their levels together. `is_close` holds the close tests of
the strict rules. Each function tries cheap tests first, such as whether the two values are equal
or their lengths differ too much. It runs the slower comparison of letters (`cl_…`) only when the cheap tests cannot
decide.

```mermaid
---
title: "Call tree 2: the functions that compare two records"
---
%%{init: {"flowchart": {"nodeSpacing": 10, "rankSpacing": 90, "curve": "bumpX", "padding": 8}}}%%
flowchart LR
  n0["agreement_of"]:::sql
  n0 --> n1["name_level"]:::sql
  n0 --> n2["name_similarity"]:::sql
  n2 --> n3["name_most"]:::sql
  n3 --> n4["letters_in"]:::sql
  n3 --> n5["common_start"]:::sql
  n2 --> n6["cl_jaro_winkler_cut"]:::sql
  n6 --> n7{{"jaro_winkler"}}:::js
  n7 --> n8{{"chars"}}:::js
  n7 --> n9{{"jaro_double"}}:::js
  n9 --> n10{{"chars"}}:::again
  n0 --> n11["company_level"]:::sql
  n11 --> n12["cl_jaro_winkler_cut"]:::again
  n0 --> n13["address_level"]:::sql
  n13 --> n14["both_hold"]:::sql
  n13 --> n15["shares"]:::sql
  n13 --> n16["may_be_two_edits"]:::sql
  n13 --> n17["cl_levenshtein_cut"]:::sql
  n17 --> n18["EDIT_DISTANCE"]:::bq
  n0 --> n19["phone_level"]:::sql
  n19 --> n20["both_hold"]:::sql
  n19 --> n21["shares"]:::sql
  n19 --> n22["may_be_one_edit"]:::sql
  n19 --> n23["cl_hamming_cut"]:::sql
  n23 --> n24["cl_hamming_js"]:::sql
  n24 --> n25{{"hamming"}}:::js
  n25 --> n26{{"chars"}}:::again
  n0 --> n27["customer_number_level"]:::sql
  n27 --> n28["both_hold"]:::sql
  n27 --> n29["shares"]:::sql
  n27 --> n30["one_typo"]:::sql
  n30 --> n31["may_be_one_edit"]:::sql
  n30 --> n32["cl_damerau_levenshtein_cut"]:::sql
  n32 --> n33["cl_damerau_levenshtein_js"]:::sql
  n33 --> n34{{"damerau_levenshtein"}}:::js
  n34 --> n35{{"chars"}}:::again
  n0 --> n36["birth_date_level"]:::sql
  n36 --> n37["one_typo"]:::again
  n38["is_close"]:::sql
  n38 --> n39["near_name"]:::sql
  n39 --> n40["cl_damerau_levenshtein_cut"]:::again
  n38 --> n41["near_company"]:::sql
  n41 --> n42["cl_levenshtein_cut"]:::again
  n38 --> n43["near_address"]:::sql
  n43 --> n44["cl_jaro_winkler_cut"]:::again
  n38 --> n45["phone_level"]:::again
  classDef sql fill:#dbeafe,stroke:#2563eb,color:#111827
  classDef js fill:#fef3c7,stroke:#b45309,color:#111827
  classDef bq fill:#ffffff,stroke:#2563eb,color:#111827,stroke-dasharray:4 3
  classDef again fill:#f9fafb,stroke:#d1d5db,color:#6b7280
```

</details>

<details>
<summary><b>Call tree 3: the functions that learn the model.</b> model.sql calls them.</summary>

`fit` takes the counts that the SQL makes. It works out how often two values agree by chance. Then it learns how often
they agree for one customer, by guessing and correcting in rounds (`session`). Finally, it returns what each
agreement is worth. The tree leaves out two small helpers, `key_of` and `of`.

```mermaid
---
title: "Call tree 3: the functions that learn the model"
---
%%{init: {"flowchart": {"nodeSpacing": 10, "rankSpacing": 90, "curve": "bumpX", "padding": 8}}}%%
flowchart LR
  n0["fit_model"]:::sql
  n0 --> n1("fit"):::py
  n1 --> n2("scope_counts"):::py
  n2 --> n3("rows_of"):::py
  n1 --> n5("exact_u"):::py
  n1 --> n8("fitted"):::py
  n8 --> n9("bits"):::py
  n1 --> n10("learn"):::py
  n10 --> n11("anchor_counts"):::py
  n10 --> n14("learn_m"):::py
  n14 --> n16("session"):::py
  n16 --> n17("odds"):::py
  n16 --> n19("first_m"):::py
  n16 --> n22("expect"):::py
  n16 --> n24("bits"):::py
  n16 --> n25("maximise"):::py
  n25 --> n26("share"):::py
  n16 --> n27("seen"):::py
  n10 --> n28("sensible_m"):::py
  n28 --> n30("close_without_equal"):::py
  n30 --> n31("held"):::py
  n28 --> n33("at_least_looser"):::py
  n33 --> n34("held"):::py
  n10 --> n35("sampled_u"):::py
  n10 --> n38("exact_u"):::again
  n10 --> n39("usable"):::py
  n10 --> n42("prior_rate"):::py
  n10 --> n43("u_bound"):::py
  n1 --> n45("assemble"):::py
  n45 --> n46("sensible_m"):::again
  n45 --> n47("u_bound"):::py
  n1 --> n50("sampled_u"):::again
  classDef sql fill:#dbeafe,stroke:#2563eb,color:#111827
  classDef py fill:#dcfce7,stroke:#15803d,color:#111827
  classDef again fill:#f9fafb,stroke:#d1d5db,color:#6b7280
```

</details>
<!-- /only -->

## 6. Runtime view

Chapter 5 showed the parts of nayose. How do they work together? The scenarios start with a build, because a build
does most of the matching. Then come the decisions, an update, the execution of a job, and the ways a job can stop.

### A build, stage by stage

A build creates a run from all records. Each stage reads the tables that the stages before it wrote. Each stage in the
diagram names the step of chapter 1 that it does.

```mermaid
---
title: "Data-flow diagram: a build, stage by stage"
---
flowchart LR
  input[("Input table<br/>the records as given")]
  clean["Standardize (step 1)<br/>records.sql"]
  records[("records")]
  learn["Learn (step 3)<br/>model.sql"]
  model[("model")]
  score["Score (steps 2 and 3)<br/>pairs.sql"]
  scored[("scored_pairs")]
  join["Link (step 5)<br/>entities.sql"]
  gold[("entities")]
  input -->|"Provides each row through the column mapping"| clean
  clean -->|"Writes the standardized records"| records
  records -->|"Provides the training sample"| learn
  learn -->|"Writes the weight of each comparison level"| model
  records -->|"Provides all records"| score
  model -->|"Provides the weights"| score
  score -->|"Writes the kept pairs"| scored
  records -->|"Provides the record IDs"| join
  join -->|"Writes each record's entity"| gold
  scored ~~~ join
```

The standardize stage reads each row of the input table through the column mapping. It writes each value in one form,
and it sets aside the rows that it cannot use. The learn stage learns the weights on the training sample and writes
them to `model`.

The score stage builds the blocking keys and scores the candidate pairs. It keeps the pairs at or above the lowest
kept score in `scored_pairs`. The link stage reads the decisions of the run and writes each record's entity
to `entities`. A first build has no decisions, so each record is an entity by itself.

The count stage, which the diagram leaves out, then counts the records, the pairs and the entities.
<!-- only: console -->
Statement 4 of `run.sql` shows these counts, and statement 5 shows the size of the training sample. Together, they
are the **run summary**.
<!-- /only -->
<!-- only: pc jenkins -->
`report.txt` prints these counts.
<!-- /only -->

### Match and decide

After the first build, the run has scored pairs but no decisions. The match and decide jobs bring in people's
decisions, which are steps 4 and 5 of chapter 1.

<!-- only: console -->
```mermaid
---
title: "Dynamic diagram: match and decide in the BigQuery console"
---
sequenceDiagram
  autonumber
  actor user as User [Person]
  participant procedures as Procedures [Container]
  participant run as Run [Container]
  user->>procedures: Calls match(threshold) [BigQuery console]
  procedures->>run: Writes the open pairs at or above the threshold to open_pairs [BigQuery SQL]
  Note over run: The table given receives the decisions.
  user->>procedures: Calls decide() [BigQuery console]
  procedures->>run: Stores each decision that changes the standing of its pair [BigQuery SQL]
  procedures->>run: Links the records into entities again and writes entities [BigQuery SQL]
```
<!-- /only -->
<!-- only: local -->
```mermaid
---
title: "Dynamic diagram: match and decide on a PC"
---
sequenceDiagram
  autonumber
  actor user as User [Person]
  participant cli as Command line [Container]
  participant folder as Run folder [Container]
  user->>cli: Starts the match job with a threshold [terminal]
  cli->>folder: Writes the open pairs at or above the threshold to matched/ [Parquet]
  user->>cli: Starts the decide job with a file of decisions [terminal]
  cli->>folder: Stores each decision that changes the standing of its pair [DuckDB]
  cli->>folder: Links the records into entities again and writes entities [DuckDB]
```
<!-- /only -->
<!-- only: jenkins -->
```mermaid
---
title: "Dynamic diagram: match and decide on BigQuery"
---
sequenceDiagram
  autonumber
  actor user as User [Person]
  participant runner as Job runner [Container]
  participant procedures as Procedures [Container]
  participant run as Run [Container]
  user->>runner: Starts JOB=match with a threshold [Jenkins]
  runner->>procedures: Calls match(threshold) [BigQuery API]
  procedures->>run: Writes the open pairs at or above the threshold to open_pairs [BigQuery SQL]
  user->>runner: Starts JOB=decide with a file of decisions [Jenkins]
  runner->>procedures: Loads the file into given and calls decide() [BigQuery API]
  procedures->>run: Stores each changing decision and links the records into entities again [BigQuery SQL]
```
<!-- /only -->

The decide job stores only the decisions that change the standing of a pair. It refuses a set of decisions with
errors, and it says what to fix ([data](data.md#peoples-decisions)). The next match job lists only the pairs that are
still open. So the review table never lists a pair whose records are already one entity. People can still give
`no_match` for such a pair. The decide job then separates the records that only this pair connected.

### An update

New records arrive after the build. A new build would learn the weights again and score every pair again. An update
instead adds the batch to the existing run.
<!-- only: console -->
In this setup, the batch replaces the rows of `input_records`, and then `CALL build(FALSE)` executes the update.
<!-- /only -->

An update executes the standardize, score and link stages, but not the learn stage. The standardize stage adds the
batch to the records, and it sets aside a record whose ID is already in the run. A batch that arrives twice therefore
adds nothing the second time. The stage also counts the dummy values again over all records. It standardizes again
each record that contains a new dummy value.

The score stage keeps the weights of the build. It adjusts the prior to the new size of the run, and it counts the
personal names again. It then scores only the pairs that involve a new record or a record that was standardized again.
The other pairs keep their scores. Finally, the link stage forms the entities again.
<!-- only: pc jenkins -->

### A lookup

A lookup answers one question without a job: which entities would a given record join?

```mermaid
---
title: "Dynamic diagram: a lookup"
---
sequenceDiagram
  autonumber
  actor user as User [Person]
  participant lookup as Lookup [Component]
  participant run as Run [Container]
  user->>lookup: Asks about a record by its ID or its values
  lookup->>run: Standardizes the record into temporary tables and builds its blocking keys [SQL]
  run-->>lookup: Returns the records that share a blocking key, with their entities
  lookup->>run: Scores the record against these records, then executes lookup.sql [SQL]
  lookup-->>user: Returns the entities that the record would join, highest score first [JSON]
```

A lookup's tables are temporary tables with the same names as the run's tables. A statement reads a temporary table
before a table of the run with the same name. So a lookup changes no table that a job reads.
<!-- only: pc -->
On a PC, a lookup writes nothing to the run.
<!-- /only -->
<!-- only: jenkins -->
On BigQuery, the job runner writes each lookup's question and answer to the table `looked_up` in the run's dataset.
Both contain values of records, and nothing deletes the table.
<!-- /only -->
<!-- /only -->

### How a job is executed

<!-- only: console -->
In the BigQuery console, a job is a script of statements that execute in order. Nothing locks the run, and nothing
undoes a statement. When a statement fails, the script stops, and the statements before it keep their effect. The
diagram shows a build with `run.sql`, whose statements the file numbers from 1 to 6.

```mermaid
---
title: "Dynamic diagram: a build in the BigQuery console"
---
sequenceDiagram
  autonumber
  actor user as User [Person]
  participant scripts as Console scripts [Container]
  participant procedures as Procedures [Container]
  participant run as Run [Container]
  user->>scripts: Pastes deploy.sql and executes it [BigQuery console]
  scripts->>procedures: Creates the functions and the procedures build, match and decide [BigQuery SQL]
  user->>scripts: Pastes run.sql and executes it [BigQuery console]
  scripts->>run: Statement 1 checks that each column that run.sql reads exists [BigQuery SQL]
  scripts->>run: Statement 2 copies the first records, or all records, into input_records [BigQuery SQL]
  scripts->>procedures: Statement 3 calls build(TRUE) [BigQuery SQL]
  procedures->>run: Writes the tables of the run [BigQuery SQL]
  scripts-->>user: Statements 4 and 5 return the run summary
  scripts->>procedures: Statement 6 calls match with keep_from [BigQuery SQL]
  procedures->>run: Writes every kept pair to open_pairs [BigQuery SQL]
  user->>scripts: Pastes checks.sql and executes it [BigQuery console]
  scripts-->>user: Returns the rows of each check, which are none for a run without errors
```
<!-- /only -->
<!-- only: pc -->
On a PC, a job that writes to the run first takes the lock of the run folder. It then works on a copy of
`run.duckdb`. If the job succeeds, its copy replaces the run. If the job fails, the command deletes the copy, so the
run stays as it was.

```mermaid
---
title: "Dynamic diagram: a job on a PC"
---
sequenceDiagram
  autonumber
  actor user as User [Person]
  participant cli as Command line [Container]
  participant folder as Run folder [Container]
  user->>cli: Starts build, update or decide [terminal]
  cli->>folder: Takes the lock
  alt another job holds the lock
    cli-->>user: Exits with code 75
  else the lock is free
    cli->>folder: Copies run.duckdb to run.duckdb.new
    cli->>folder: Executes the stages on the copy [DuckDB]
    alt the stages succeed
      cli->>folder: Replaces run.duckdb with the copy
      cli-->>user: Prints one JSON object and exits with code 0
    else the job is refused
      cli->>folder: Deletes the copy
      cli-->>user: Prints the error and its fix as JSON and exits with code 2
    else another error occurs
      cli->>folder: Deletes the copy
      cli-->>user: Prints a traceback and exits with code 1
    end
  end
```

The operating system releases the lock when the process ends, even when the process dies. A match job works on its
own copy, and a lookup reads the run without writing to it. So neither of them waits for a job.
<!-- /only -->
<!-- only: jenkins -->

On BigQuery, a job is one call of a procedure, and the job runner makes the job all or nothing. BigQuery cannot undo
changes to tables (DDL) inside a transaction. So before the job starts, the job runner puts a **mark** in the dataset.
It also makes a **clone** of each table that the job will write.

```mermaid
---
title: "Dynamic diagram: a job on BigQuery"
---
sequenceDiagram
  autonumber
  actor user as User [Person]
  participant jenkins as Jenkins [Software System]
  participant runner as Job runner [Container]
  participant run as Run [Container]
  user->>jenkins: Starts the pipeline with JOB and ARGS
  jenkins->>runner: Executes deploy/run.py PROJECT.DATASET JOB ARGS [shell]
  runner->>run: Asks whether the mark job_running exists [BigQuery API]
  alt the mark of another job exists
    runner-->>jenkins: Exits with code 75
  else no mark exists
    runner->>run: Creates the mark job_running with the job, its session and the dataset's tables
    runner->>run: Clones each table t that the job writes to before__t
    runner->>run: Loads the job's files into input or given [BigQuery load job]
    runner->>run: Calls build(TRUE), build(FALSE), match(threshold) or decide()
    alt the procedure succeeds
      runner->>run: Renames the mark, then drops input, given, the mark and the clones
      runner-->>jenkins: Returns report.txt after a build or an update, and exits with code 0
    else the procedure fails
      runner->>run: Restores each table from its clone, then drops the new tables, the clones and the mark
      runner-->>jenkins: Prints one JSON line with error and fix, and exits with code 1, or 2 for a refusal
    end
  end
```

A job whose process dies leaves its mark behind. `JOB=undo` then restores the tables, once no query of the job's
session and no load into `input` or `new_decisions` is still active.
<!-- /only -->
<!-- only: dataform -->

Dataform executes each action of its workflow after the actions that it depends on. It locks nothing, and it undoes
nothing.

```mermaid
---
title: "Data-flow diagram: the actions of the Dataform workflow"
---
flowchart LR
  columns["check_columns<br/>checks each column that is read"]
  input["input_records<br/>copies the records"]
  deploy["deploy<br/>executes deploy.sql"]
  build["build<br/>calls build(TRUE) and returns the counts"]
  open_pairs["open_pairs<br/>calls match with keep_from"]
  checks["9 checks<br/>the queries of checks.sql as assertions"]
  columns -->|"Lets input_records start"| input
  input -->|"Provides the records"| build
  deploy -->|"Provides the procedures"| build
  build -->|"Provides the run"| open_pairs
  open_pairs -->|"Provides the run and its pairs"| checks
```

The actions `deploy` and `check_columns` depend on no other action. So each of them executes even when the other one
fails.
<!-- /only -->

### When a job stops or is refused

<!-- only: console -->
A job stops with a message in the BigQuery console. Statement 1 of `run.sql` stops the script when a column that it
reads is missing, and it names the tables that contain the column. A job refuses a run that a different method built.
This happens after a new `deploy.sql` was installed. A job also refuses to start when the last deploy did not finish.

When a job reaches the cap on billed bytes, BigQuery stops it, and the statements before it keep their effect. The
decide job refuses a table of decisions with errors and says what to fix. The
[console guide](console.md#when-something-goes-wrong) gives the messages and what to do about each one.
<!-- /only -->
<!-- only: pc -->
On a PC, a job either finishes or leaves the run as it found it. A refusal exits with code 2, and its JSON object gives
the `error` and the `fix`. Code 75 means that another job holds the lock. Code 1 means an unexpected error with a
traceback, and the run stays as it was ([operations](operations.md#running-on-a-pc)).
<!-- /only -->
<!-- only: jenkins -->

On BigQuery, the job runner ends each job with one JSON line and an exit code. Code 0 means that the job is done.
Code 75 means that a mark exists, or that a query of a stopped job still executes. Code 2 means a refusal, with `error`
and `fix`. Code 1 has three meanings, and the JSON line tells them apart:

- The job failed, and the job runner undid it.
- The job failed, and its undo failed too.
- The job finished, but its ending or `report.txt` failed. This job must never be undone.

The docstring of `deploy/run.py` lists every outcome and its fix.
<!-- /only -->
<!-- only: dataform -->
A Dataform workflow undoes nothing. [Dataform](dataform.md#when-an-action-is-red) says what each failed action means
and what to do.
<!-- /only -->

## 7. Deployment view

The containers of chapter 5 need a place to execute. Where is each one installed? Each diagram shows the **nodes**, the
machines and services that contain the containers. The table below it lists the environments.

<!-- only: console -->
```mermaid
---
title: "Deployment diagram of nayose: BigQuery only"
---
flowchart LR
  subgraph dataset ["Dataset that contains the customer data [Node: BigQuery dataset]"]
    customers[("Customer data [Data store: BigQuery external tables]")]
    input[("Input tables [Container: BigQuery tables]")]
    procedures["Procedures [Container: BigQuery procedures and functions]"]
    run[("Run [Container: BigQuery tables]")]
  end
  subgraph browser ["User's computer [Node: web browser with the BigQuery console]"]
    scripts["Console scripts [Container: BigQuery SQL scripts]"]
  end
  subgraph devpc ["Developer's computer [Node: Python]"]
    deploy["Deploy script [Container: Python]"]
  end
  deploy -->|"Writes deploy.sql [file in the repository]"| scripts
  scripts --->|"Sends the statements [HTTPS]"| procedures
  customers -->|"Provides the records that run.sql copies [BigQuery SQL]"| input
  input -->|"Provide the records and the decisions [BigQuery SQL]"| procedures
  procedures -->|"Write the tables of the run [BigQuery SQL]"| run
```

| Environment | Infrastructure | What executes there |
|---|---|---|
| CI | GitHub Actions on Linux for each pull request, and also on Windows after each merge to `main` | The lint and the tests, which use DuckDB |
| The Google Cloud project of the customer data | BigQuery | The console scripts and the procedures, in the dataset that contains the customer data |

**CI** (continuous integration) is the lint and the tests that GitHub Actions executes for each pull request. Nothing
else needs to be set up except the two roles of chapter 2. A user can set a cap on the bytes that a query may bill
([console](console.md#cap-what-a-job-costs)).
<!-- /only -->
<!-- only: local -->
```mermaid
---
title: "Deployment diagram of nayose: a Windows PC"
---
flowchart LR
  subgraph pc ["Windows PC [Node: Windows with Python and DuckDB]"]
    files[("Customer data [Data store: Parquet file]")]
    cli["Command line [Container: Python with DuckDB]"]
    folder[("Run folder [Container: DuckDB file and Parquet files]")]
  end
  files -->|"Provides the customer records [Parquet]"| cli
  cli -->|"Reads and writes the run [DuckDB in the process]"| folder
```

| Environment | Infrastructure | What executes there |
|---|---|---|
| CI | GitHub Actions on Linux for each pull request, and also on Windows after each merge to `main` | The lint and the tests, which use DuckDB |
| A PC | Windows with Python and DuckDB | The command line, which works on a run folder |

**CI** (continuous integration) is the lint and the tests that GitHub Actions executes for each pull request.
<!-- /only -->
<!-- only: jenkins -->
```mermaid
---
title: "Deployment diagram of nayose: prod"
---
flowchart LR
  subgraph pc ["Windows PC [Node: Windows with Python and DuckDB]"]
    cli["Command line [Container: Python with DuckDB]"]
    folder[("Run folder [Container: DuckDB file and Parquet files]")]
  end
  subgraph agent ["Jenkins agent [Node: Jenkins with Python]"]
    deploy["Deploy script [Container: Python]"]
    runner["Job runner [Container: Python]"]
  end
  subgraph services ["Prod project services [Node: Secret Manager and Cloud Storage]"]
    secret[("Mapping [Container: Secret Manager secret]")]
    bucket[("Input files [Container: Cloud Storage bucket]")]
%% only: dataform
    workflow["Workflow [Container: Dataform]"]
%% /only
  end
  subgraph dataset ["Dataset of config.toml in the prod project [Node: BigQuery dataset]"]
    input[("Input tables [Container: BigQuery tables]")]
    procedures["Procedures [Container: BigQuery procedures and functions]"]
    run[("Run [Container: BigQuery tables]")]
  end
  cli -->|"Reads and writes the run [DuckDB in the process]"| folder
  secret -->|"Provides the column mapping [file that Jenkins passes]"| deploy
  deploy -->|"Creates the procedures as nayose-deployer [BigQuery API]"| procedures
  runner -->|"Calls the procedures as nayose-runtime [BigQuery API]"| procedures
  bucket -->|"Provides the job's files [BigQuery load job]"| input
  input -->|"Provide the records or the decisions [BigQuery SQL]"| procedures
  procedures -->|"Write the tables of the run [BigQuery SQL]"| run
%% only: dataform
  workflow -->|"Creates and calls the procedures [BigQuery SQL]"| procedures
%% /only
```

| Environment | Infrastructure | What executes there |
|---|---|---|
| A PC | Windows with Python and DuckDB | The command line, which works on a run folder |
| CI | GitHub Actions on Linux for each pull request, and also on Windows after each merge to `main` | The lint, the tests on DuckDB, and a check of the Terraform code when a change touches it |
| Staging | A Google Cloud project of its own, with the same nodes as prod | After each merge to `main` and the checks of Jenkins: the deploy, then a smoke test that compares the results with DuckDB |
| Prod | A Google Cloud project of its own | After someone in `APPROVERS` approves: the deploy with the secret's column mapping, then the jobs, one at a time |

**CI** (continuous integration) is the lint and the tests that GitHub Actions executes for each pull request.

The Terraform code in `deploy/terraform/` creates the resources of each project. These are the dataset, the bucket, the
secret, the service accounts, Workload Identity Federation and a budget with alerts at 50%, 90% and 100%. Workload
Identity Federation lets Jenkins act as a service account without a key. In prod, Jenkins reads the column mapping
from the secret and passes it to the deploy script as a file. In staging, the deploy uses the column mapping of the
repository. [Operations](operations.md) explains how to set up a project and how to release to it.
<!-- /only -->

## 8. Cross-cutting concepts

Chapters 5 to 7 described the parts one by one. Which ideas apply to all of them? The sections below explain the
matching method in detail, then the data model and the configuration. Then come the two databases and the measures
for testing, release, concurrency, security and monitoring.

### The matching method

The first step standardizes every record. It makes full-width and half-width characters the same (Unicode NFKC). It
folds the kana of names, so that voiced and small kana compare equal to plain kana. It removes legal forms such as
株式会社 from company names, and the prefecture from the start of an address. A value counts as a dummy value only when
it passes the three tests that [data](data.md#dummy-values) lists. One of them is that at least 64 records share it.

The first step also sets aside the rows that nayose cannot use. The table `set_aside` stores each such row with the
reason. A row is set aside when it has no ID, or when its ID is already in the run. Rows that share an ID but differ in
content are set aside too.

The second step chooses the candidate pairs. nayose knows 49 ways to build a blocking key, the **kinds of key**.
Examples are the phone number, or the given name together with the postal code. A build chooses the kinds of key that it
needs in a **key plan**, and later jobs use the same ones.

The plan starts from the patterns of comparison levels that can reach the lowest kept score. The weights of the build's
own model decide which patterns can. A pattern counts only if its fields occur together in the build's records. The plan
then counts the pairs that each kind of key would list. Finally, it keeps the cheapest set of kinds of key that surely
finds the pairs of every pattern. When no kind of key surely finds a pattern's pairs, the set holds one that likely
finds them. A pair that this kind of key misses is lost.

A large block adds many pairs, because the pairs grow with the square of the block's size. So the **large-block
gate** first scores the pairs of a sample of 64 records of each block of 64 records or more. nayose lists all pairs of
the block only if a sampled pair reaches the lowest kept score. A block of more than 2,000 records is never listed in
full. A pair that only such a block contains is lost.

The third step scores each candidate pair. A **comparison** tests how well two records agree on one kind of fact. It
gives the pair a **comparison level**, such as "the same", "one digit apart" or "different". There are six comparisons:
name, company name, address, phone number, customer number and birth date. Each comparison level has a **weight**.
The pair's score is the sum of its weights and of the **prior**, a starting value that reflects how rare a true pair
is.

The score is the log₂ of the odds that the two records belong to one customer. A score of 0 means even odds, and each
additional point doubles the odds. A score of 6 means a probability of 98.5%. In the run's tables, a weight is in the
column `bits`, and a score is in the column `points`. The weight of one level is not fixed. When two records contain
the same personal name, the weight depends on how many records of the run contain that name.

nayose learns the weights with the Fellegi–Sunter model. For each level, the **m rate** is how often two records of
one customer agree at that level. The **u rate** is how often two records of different customers agree at that level
by chance. The weight is log₂(m / u). The algorithm expectation–maximization estimates the m rates without labelled
pairs.

nayose learns the m rates on a **training sample** of 125,000 records. The sample takes whole groups of records, chosen
by a hash. A record's group is its postal area, or its name when it has no postal area. The u rates that the scores
use come from all records. nayose counts them exactly where it can, and it estimates the others from pairs drawn at
random.

Twelve **strict rules** keep a pair whatever its score. An example is two records with the same customer number and
a close name. A strict rule ignores a key value that 64 or more records share. People decide these pairs as they
decide every other pair.

nayose stores each pair that a strict rule finds in the table `scored_pairs`. It also stores each pair that scores 4 or
more. This bar of 4 is the **lowest kept score**. People choose from how many points up they review.

The fourth step lists the open pairs at or above the review threshold, highest score first. Each row of the review
table shows the values of both records. The fifth step links the records with the pairs whose latest decision is
`match`. nayose keeps each decision that changes the standing of a pair. So a later `no_match` on a pair separates
the records that only that pair connected.

### Data model and lineage

Every job reads and writes the tables of one run, so the data model connects all parts of nayose. The diagram shows
the main tables of a run with their key columns only. [Data](data.md#the-runs-tables) gives all columns of each table.

```mermaid
---
title: "Entity-relationship diagram: the main tables of a run"
---
erDiagram
  chosen_keys ||--o{ blocking_keys : "kind of key"
  records ||--o{ blocking_keys : "keys"
  records ||--|| compared : "columns"
  records ||--|| entities : "entity"
  records }o--|| name_counts : "name"
  records ||--o{ scored_pairs : "pairs"
  scored_pairs ||--o| open_pairs : "review"
  records ||--o{ decisions : "decisions"
  records {
    STRING id PK
    STRING person_name
    STRING customer
    INT64 batch
  }
  entities {
    STRING id PK
    STRING entity
  }
  compared {
    STRING id PK
  }
  blocking_keys {
    INT64 kind FK
    INT64 key
    STRING id FK
  }
  chosen_keys {
    INT64 kind PK
  }
  name_counts {
    STRING person_name PK
    INT64 n
  }
  scored_pairs {
    STRING id_l FK
    STRING id_r FK
    FLOAT64 points
  }
  model {
    STRING comparison PK
    INT64 level PK
    FLOAT64 bits
  }
  open_pairs {
    STRING id_l FK
    STRING id_r FK
    STRING evidence
    STRING decision
  }
  decisions {
    STRING id_l FK
    STRING id_r FK
    STRING decision
    BOOL latest
  }
```

The tables `model`, `set_aside`, `dummy_values`, `fit` and `method` have no key that another table refers to.

The lineage diagram below shows which stage file writes each table and which stage files read it. An arrow from a stage
to a table means that the stage writes the table. An arrow from a table to a stage means that the stage reads it. A
test compares this diagram with the SQL, so it matches the code.
<!-- only: console dataform -->
In `data/console/deploy.sql`, the build reads `input_records` instead of `input`.
<!-- /only -->
<!-- only: console -->
The diagram also shows `lookup.sql`, which is part of the code, although this setup does not use it.
<!-- /only -->

<!-- lineage: tests/standards/test_code.py's lineage() draws it from the SQL; when the SQL changes, paste what it prints -->
```mermaid
---
title: Lineage of the run's tables
---
flowchart LR
  s_mapping["mapping.sql"]
  s_records["records.sql"]
  s_model["model.sql"]
  s_pairs["pairs.sql"]
  s_entities["entities.sql"]
  s_report["report.sql"]
  s_review["review.sql"]
  s_lookup["lookup.sql"]
  t_blocking_keys[("blocking_keys")]
  t_chosen_keys[("chosen_keys")]
  t_compared[("compared")]
  t_decisions[("decisions")]
  t_dummy_values[("dummy_values")]
  t_entities[("entities")]
  t_fit[("fit")]
  t_input[("input")]
  t_model[("model")]
  t_name_counts[("name_counts")]
  t_new_decisions[("new_decisions")]
  t_open_pairs[("open_pairs")]
  t_records[("records")]
  t_run_facts[("run_facts")]
  t_scored_pairs[("scored_pairs")]
  t_set_aside[("set_aside")]
  t_input --> s_mapping
  t_input --> s_records
  s_records --> t_dummy_values
  s_records --> t_records
  s_records --> t_run_facts
  s_records --> t_set_aside
  t_records --> s_model
  s_model --> t_compared
  s_model --> t_fit
  s_model --> t_model
  t_compared --> s_pairs
  t_fit --> s_pairs
  t_model --> s_pairs
  t_records --> s_pairs
  s_pairs --> t_blocking_keys
  s_pairs --> t_chosen_keys
  s_pairs --> t_name_counts
  s_pairs --> t_scored_pairs
  t_new_decisions --> s_entities
  t_records --> s_entities
  s_entities --> t_decisions
  s_entities --> t_entities
  t_chosen_keys --> s_report
  t_decisions --> s_report
  t_entities --> s_report
  t_records --> s_report
  t_set_aside --> s_report
  t_decisions --> s_review
  t_entities --> s_review
  t_model --> s_review
  t_records --> s_review
  t_scored_pairs --> s_review
  s_review --> t_open_pairs
  t_chosen_keys --> s_lookup
  t_entities --> s_lookup
  t_records --> s_lookup
```
<!-- /lineage -->

The diagram leaves out the reads that no SQL file states. The score stage reads the key index that it keeps, and the
link stage reads the decisions that it adds to. A build writes the table `method` last.
<!-- only: pc jenkins -->
The code that writes `report.txt` reads `dummy_values`, `model` and `fit`. A lookup executes `records.sql` and
`pairs.sql` on temporary tables, and it reads `blocking_keys`.
<!-- /only -->

### Configuration

The SQL text is the same for every run, and the values that change between runs come from configuration. The file
`nayose/config.toml` contains these values, with one section per stage file. Each stage reads them as `@name`
parameters. The column mapping (`nayose/mapping.sql`) says which input column contains each field
([data](data.md#the-mapping-columns-to-fields)). The kinds of key and the strict rules are lists in `definitions.sql`,
so deleting a line removes one of them.
<!-- only: bigquery -->

On BigQuery, the deploy writes the values and the column mapping into the procedures. A change therefore reaches a
dataset only with a new deploy.
<!-- /only -->

A build stores the **method fingerprint** in the table `method`. The fingerprint is a hash of the stage files, the
column mapping, the values and the functions, without the comments of the SQL. A job refuses to
change a run that a different method built. So all runs with the same fingerprint were built by the same method.
<!-- only: pc jenkins -->
`report.txt` prints the fingerprint on its second line.
<!-- /only -->

### One SQL text for two databases

<!-- only: bigquery -->
BigQuery executes the SQL as it is written, in one session per job, so the temporary tables disappear when the job
ends. The deploy turns the SQL into three procedures: `build(new_run)`, `match(threshold)` and `decide()`. Each
procedure contains the statements of its stages in order, and it declares the column mapping and the values at its
top. A procedure has no default dataset, so the deploy adds the dataset's name to each table and function.

BigQuery reads a bare name as a table before a column. So the SQL never reads a column by a bare name where a table
of that name is in scope. `tests/standards/test_code.py` checks this.

<!-- /only -->
Some statements are needed only in some cases. Such a statement has an **execution condition** in the comment above
it: `-- when: <condition>`, a SQL condition on the job's values and tables. One statement repeats instead: the
linking of the entities in `entities.sql`. It has `-- while: <condition>`, and it executes again for as long as the
condition holds.

<!-- only: pc -->
On DuckDB, the job skips the statement when the condition is false, and repeats it while a `-- while:` condition
holds.
<!-- /only -->
<!-- only: bigquery -->
On BigQuery, the deploy wraps the statement in `IF … THEN … END IF`, or in `WHILE … DO … END WHILE` for a `-- while:`
condition. The deploy decides a condition that depends on fixed values alone. A condition that several statements
share is evaluated once.

How does the deploy keep the number of statements low? BigQuery waits over a second before it runs a statement, however
small the statement is. So a procedure contains fewer statements than the stage files:

- The procedure `build` contains the statements of a new run and those of an update separately, because the deploy
  knows more about each. For example, a new run holds no earlier records, so no record is made again.
- A temporary table that one statement names once becomes a `WITH` query of that statement. A table that is named more
  than once stays a table, because BigQuery may compute a `WITH` query again each time it is named.
- In a new run, the `INSERT` that fills a table also makes it.

A test runs the deployed statements on DuckDB, and compares each table with the one that the stage files leave
(`tests/functional/test_results.py`).
<!-- /only -->

<!-- only: pc -->
DuckDB executes the SQL after `duckdb_sql` translates it with the library sqlglot.
<!-- /only -->
<!-- only: console -->
The tests execute the same SQL on DuckDB after the library sqlglot translates it.
<!-- /only -->
A SQL form whose translation would give a different result is refused by name, with a hint on what to write instead.
`AVOID` in `nayose/engines.py` lists these forms, for example `COUNTIF`, `GROUP BY ALL` and `UNPIVOT`. A decimal
literal is refused too.
<!-- only: pc -->
Other forms are rewritten so that DuckDB gives BigQuery's result (`as_bigquery`).

The SQL calls each function by one name, and each database has its own version of the function.

| Function | Version on BigQuery (`procedures.functions`) | Version on DuckDB (`engines.DuckDB`) |
|---|---|---|
| `cl_levenshtein_cut` | BigQuery's own `EDIT_DISTANCE` | DuckDB's own function when both strings have only one-byte characters, and rapidfuzz otherwise |
| `cl_jaro_winkler_cut` | The JavaScript function in `comparisons.js` | DuckDB's own function when both strings have only one-byte characters, and rapidfuzz otherwise |
| `cl_damerau_levenshtein_cut` and `cl_hamming_cut` | A SQL test of one edit (`IN_SQL` in `nayose/procedures.py`) for a threshold below 2, and the JavaScript function in `comparisons.js` from 2 | DuckDB's own function when both strings have only one-byte characters, and rapidfuzz otherwise |
| `key_hash`, which every key of the index is | `FARM_FINGERPRINT` | `er_hash`. The two hashes differ, and a run keeps the keys of one database only. |
| `er_hash`, which every random draw and every ordering by hash uses | The first 15 hex digits of MD5 as a number | The same computation as a macro |
| `first_item`, which returns the first item of a list column that is not NULL | A subquery over `UNNEST … WITH OFFSET` | A macro over `list_any_value` |
| `row_hash`, which tells whether two rows are identical | `FARM_FINGERPRINT` of the row as JSON | `hash` of the row. The two hashes differ, and each one is compared within one run only. |
| `nfkc` | `NORMALIZE(x, NFKC)` | Arrow's `utf8_normalize` |
| `fit_model` and `plan_keys` | A Python function that contains its whole module | The function of the same module |
<!-- /only -->

### Testing

Each kind of test has a folder, and CI executes all of them on every pull request. `tests/standards/` checks the shape
of the code, and `tests/unit/` checks one function or one statement. `tests/functional/` checks a stage, a job or the
deploy from end to end. `tests/performance/` checks what a build and an update cost BigQuery, counted on the generated
records of the tests. [CONTRIBUTING.md](../CONTRIBUTING.md#the-tests) describes each kind, and also the checks that
people execute by hand.

### Release

<!-- only: console -->
A new version reaches the dataset when people execute the new `deploy.sql` in the BigQuery console. If the new version
changes the method, a job refuses to change a run that the old method built. Executing `run.sql` again then builds the
run with the new method ([console](console.md#when-something-goes-wrong)).
<!-- /only -->
<!-- only: local -->
A new version reaches a PC when a user installs the new code there. If the new version changes the method, a job
refuses to change a run that the old method built. The run must then be built again.
<!-- /only -->
<!-- only: jenkins -->
A change reaches prod through four stages of the Jenkins pipeline. The stage *Checks* executes the lint and the tests.
The stage *Staging* deploys to staging and executes the smoke test, which compares BigQuery's results on generated
records with DuckDB's. The stage *Approve* waits for someone in `APPROVERS`, and the stage *Prod* deploys to prod.
<!-- /only -->
<!-- only: dataform -->
The Dataform workflow executes `deploy.sql` as one of its actions. So each execution of the workflow deploys the code
that Dataform reads from the repository.
<!-- /only -->

### Concurrency

<!-- only: console -->
Nothing in the BigQuery console prevents two jobs at once, and two jobs at once can lose people's decisions. The
console guide therefore asks that a job starts only after the one before it has finished.
<!-- /only -->
<!-- only: pc -->
On a PC, a job that writes takes the lock of the run folder, and a second writer exits with code 75.
<!-- /only -->
<!-- only: jenkins -->

On BigQuery, the mark in the dataset allows one job at a time, and a second job exits with code 75.
<!-- /only -->
<!-- only: dataform -->
A Dataform workflow sets no mark, so it can execute while a Jenkins job is active.
<!-- /only -->

### Security and privacy

The customer records are personal data. So the design limits where nayose processes them and who can reach them.

| Concern | Measure |
|---|---|
<!-- only: console -->
| Where nayose processes the records | Every step executes inside BigQuery, in the dataset that contains the customer data. The Python and JavaScript code executes there too, as functions. |
| Who has access | Each person uses their own roles: *BigQuery User* on the project and *BigQuery Data Editor* on the dataset. |
| The customer data | nayose reads the external tables and never writes to them. None of its tables has the name of an external table. |
| What a job leaves behind | `report` is a temporary table. The console guide drops the table `new_decisions` after the decide job. |
<!-- /only -->
<!-- only: local -->
| Where nayose processes the records | On the PC that stores them. |
| What a job prints | `report.txt` contains counts only. |
<!-- /only -->
<!-- only: jenkins -->
| Where nayose processes the records | On BigQuery, every step executes inside BigQuery. On a PC, every step executes on the PC. |
| What a job leaves behind | `report.txt` contains counts only. The job runner drops the input tables `input` and `new_decisions` when a job ends. The table `looked_up` keeps each lookup's question and answer, which contain values of records. Nothing deletes it. |
| Who has access | The service account `nayose-deployer` creates the functions and procedures and can read the mapping secret. The service account `nayose-runtime` loads the inputs and calls the procedures. It can also read the mapping secret for lookups and list its own BigQuery jobs for undo (`deploy/terraform/iam.tf`). Workload Identity Federation lets Jenkins act as either account without a key. |
| The column mapping | In prod, the column mapping is a secret. It contains column names, never a record. |
| What the repository cannot set | The DevOps team decides key policies, VPC Service Controls, encryption keys, audit logs and quotas ([operations](operations.md#what-the-devops-team-decides)). |
<!-- /only -->
<!-- only: dataform -->
| Who executes Dataform's scheduled workflows | A service account with *BigQuery Job User* on the project and *BigQuery Data Editor* on the dataset. It can also read the files behind the external tables. |
<!-- /only -->
| The repository | The repository contains no customer record. `nayose/config.toml` names the project and the dataset. |

### Monitoring

Each job leaves evidence of what it did. The table lists where to look.

| To see | Where to look |
|---|---|
<!-- only: console -->
| What a build did | The run summary that `run.sql` returns |
| Whether a finished run has errors | The results of `checks.sql`. A run without errors returns no rows from any check. |
| What a job cost | *Bytes billed* in the *Job information* of the job |
<!-- /only -->
<!-- only: pc jenkins -->
| What a build or an update did | The sections of `report.txt`, such as SUMMARY, KEY PLAN and AGREEMENTS |
| Which method built a run | The second line of `report.txt`, which shows the fingerprint |
<!-- /only -->
<!-- only: pc -->
| How a build or an update on a PC progresses | A progress line in the terminal, the seconds of each stage as JSON lines on stderr, and `timings.json` |
<!-- /only -->
<!-- only: jenkins -->
| What each job read and cost | The label `nayose_job` on each BigQuery job that the job runner sends, in `INFORMATION_SCHEMA.JOBS` |
| Whether a job is active or died | The table `job_running`, which exists while a job is active and after its process died |
| How a job ended | One JSON line on stderr with its severity, `error` and `fix`, and the exit code |
| What is spent | The alerts of the budget |
<!-- /only -->
<!-- only: dataform -->
| Whether a run that Dataform built has errors | The assertions of the workflow, which are the queries of `checks.sql` |
<!-- /only -->

## 9. Architecture decisions

The concepts of chapter 8 follow from a few decisions. Why was each one made? Each decision below gives its context,
the decision, its consequences, its status and its source. A decision keeps its number in the document of every
setup, so a setup that lacks a decision skips its number.
<!-- only: bigquery -->

### Decision 1: every step executes on BigQuery

In this setup the records are in BigQuery, and some of the work is hard to express in SQL. So every job executes on
BigQuery, and Python functions learn the model and choose the key plan. As a consequence, nothing outside
BigQuery needs to be operated. A Python function takes time to start, whatever its input
([performance](performance.md#what-more-slots-shorten)).
Status: in effect. Source: commit f753e2c for the learning of the model, and `nayose/procedures.py` for the Python
functions.
<!-- /only -->

### Decision 2: one SQL dialect for both databases

The method must execute on BigQuery<!-- only: pc --> and on a PC<!-- /only -->, and tests must check it without
BigQuery. So the SQL is written in BigQuery's dialect, and DuckDB executes a translation of it. As a consequence, SQL
forms that DuckDB would answer differently are refused (`AVOID`) or rewritten. Status: in effect. Source:
`nayose/engines.py`.
<!-- only: console dataform -->

### Decision 3: nayose lives in the dataset that contains the customer data

nayose needs a dataset for its procedures and its run. It installs itself in the dataset that contains the customer
data. So no dataset needs to be created, and the roles of only one dataset need to be granted. As a consequence,
nayose's tables are next to the external tables, which it never writes to. Status: in effect. Source: pull request
#295.
<!-- /only -->
<!-- only: bigquery -->

### Decision 4: clustered tables, and no cost tuning of the update

<!-- only: jenkins -->A lookup reads five tables by one column, and an update also reads the key index by `key`.<!-- /only --><!-- only: console -->An update reads the key index by `key`, and the lookup of the other setups reads five tables by one column.<!-- /only -->
So the stage files cluster `records` and `entities` by `id`, `blocking_keys` by `key`, and `name_counts` by
`person_name`. Pull requests #299 and #301 reduced the bytes that an update reads. Commit 01a325c reverted both,
because at a few million records they do not pay. Status: in effect. Source: the stage files and commit 01a325c.
<!-- /only -->

### Decision 5: a run keeps every pair from 4 points

People choose their review threshold after a build, so the run must keep the pairs that they might review. Below 4
points, almost every pair shares a name and nothing else, and nobody can decide such a pair. A run therefore keeps every
pair that scores 4 or more (`keep_from`), and the large-block gate uses the same bar (`search_floor`). As a
consequence, a review from fewer than 4 points needs a new build. A lookup scores each pair of its record whatever this
bar says. Status: in effect. Source: `keep_from` and `search_floor` in `nayose/config.toml`.

### Decision 6: no join without a person's decision

The customer data has no labels, so no score comes with a known answer. nayose learns its model without labels, and
it never joins records by itself: only a `match` decision joins two records. As a consequence, people must decide every
match. Status: in effect. Source: `nayose/sql/entities.sql`.
<!-- only: jenkins -->

### Decision 7: one job at a time, with a mark and clones

BigQuery cannot undo changes to tables inside a transaction. So the job runner allows one job at a time with a mark,
and it undoes a failed job with zero-copy clones of its tables. As a consequence, a second job must wait (exit code
75). Status: in effect. Source: `deploy/run.py`.
<!-- /only -->
<!-- only: console -->

### Decision 8: the console scripts

People must be able to operate nayose without Python. So the folder `data/console/` contains the SQL that people paste:
`deploy.sql`, `run.sql` and `checks.sql`. As a consequence, `deploy.sql` is generated (`deploy/deploy.py --sql`), and
a test checks that it matches the code. Status: in effect. Source: commit 5967293 and the
[console guide](console.md).
<!-- /only -->
<!-- only: dataform -->

### Decision 8: the repository is a Dataform project

The repository is a Dataform project, and `data/console/` contains one SQL text for Dataform and for people who
paste it. As a consequence, `deploy.sql` is generated (`deploy/deploy.py --sql`), and a test checks that it matches
the code. Status: in effect. Source: pull request #311.
<!-- /only -->
<!-- only: bigquery -->

### Decision 9: string distances

BigQuery has one string distance of its own, `EDIT_DISTANCE`. So the Levenshtein distance uses it, and the other
distances (Jaro–Winkler, Damerau–Levenshtein and Hamming) are JavaScript functions in `comparisons.js`. The birth date,
the customer number and the phone ask only whether two values are one edit apart. For them, Damerau–Levenshtein and
Hamming are SQL tests instead, because BigQuery's guide advises SQL functions over JavaScript for simple calculations
([best practices for
functions](https://cloud.google.com/bigquery/docs/best-practices-performance-functions#optimize_udfs)). As a
consequence, a statement that calls these functions uses slot time even when it compares few pairs
([performance](performance.md#what-a-job-bills)). Cheap tests, such as equality and the lengths, come first, so most
pairs never reach the JavaScript. Status: in effect. Source: `nayose/engines.py` and `nayose/procedures.py`.
<!-- /only -->

### Decision 10: the record ID is CONT_ID

A record can hold no CIF number or several, because `run.sql` reads the CIF numbers of a `CONT_ID` as a list. So the
column `CONT_ID` is a record's ID, and the customer number is evidence, never an ID. As a consequence, no strict rule
pairs records on the customer number alone. Each such rule also needs a name, a company name or a phone number.
Status: in effect. Source: `pairs.sql`.
<!-- only: local -->

### Decision 11: a lookup is not a job

A lookup changes nothing, so it needs no lock. Python sends the stages' own SQL on temporary tables, and a lookup can
read the run while a job writes to a copy. As a consequence, a lookup on Windows copies the run first in order to read
it. Status: in effect. Source: `nayose/lookup.py`.
<!-- /only -->
<!-- only: jenkins -->

### Decision 11: a lookup is not a procedure

A lookup changes none of the tables that the jobs read and write, so it needs no clones. Python sends the stages' own
SQL on temporary tables, and the job runner adds the answer to the table `looked_up`. As a consequence, a lookup on
BigQuery waits while a job is marked (exit code 75). Status: in effect. Source: `nayose/lookup.py`.
<!-- /only -->

### Decision 12: the Fellegi–Sunter model

The pairs must be scored without labels. So nayose uses the Fellegi–Sunter model, learned with
expectation–maximization as Splink 5.0 learns it. As a consequence, the weights come from the data, and a score is a
log₂ of odds. Status: in effect. Source: `nayose/sql/model.sql`.

### Decision 13: a training sample of fixed size

The learning of the m rates must not grow with the size of the data. So a build learns the m rates on a sample of
125,000 records (`fit_records`). As a consequence, the learning of the m rates does not grow with the size of the
data. The prior and the u rates are still counted on all records, so the learn stage as a whole still grows.
Status: in effect. Source: `nayose/sql/model.sql` and `nayose/config.toml`.
<!-- only: pc -->

### Decision 14: the GUI starts the commands, and changes no run itself

People need to see the pairs and to answer them without editing files. So a page in the browser shows the run and starts
each job as a command in a process of its own. As a consequence, the lock, the copy of the run and the refusals stay in
one place, and a job that crashes leaves the page and the run as they were. The page's server listens on this PC only
and asks for the token of the link that it prints. Status: in effect. Source: `nayose/session.py` and `nayose/gui.py`.
<!-- /only -->

### Decision 15: every value of a record is compared

A record can hold several phones, addresses and customer numbers, and their order says nothing about which one is
right. So nayose keeps them as lists, makes a key for each of them, and gives a pair the best level that any two values
reach. A field counts once, however many values the two records share. As a consequence, a record with long lists has
more keys and more candidate pairs. A record is still one row, because a row per value would pair a record with itself
and distort the learned weights. Status: in effect. Source: `definitions.sql`, section 2.
<!-- only: bigquery -->

### Decision 16: BigQuery runs fewer statements than the files hold

BigQuery waits over a second before it runs a statement, and DuckDB needs more memory for one large statement than for
several small ones. So the stage files hold small steps, and the deploy joins them for BigQuery where that computes
nothing twice. As a consequence, a statement of `deploy.sql` can hold several steps of a stage file, each under its own
name. Status: in effect. Source: `folded_in` and `made_once` in `nayose/procedures.py`.
<!-- /only -->
<!-- only: pc -->

### Decision 17: the page is a list of parts, and one description of the data types it

The page and its server must agree on every field, although one is TypeScript and the other is Python. So the classes in
`nayose/gui.py` describe what the page gets, and the types of the page are made from them. A page is a list of parts in
`web/pages.toml`, and each part names a brick and the data that it shows. As a consequence, a part that names a brick, a
route or a field that isn't there doesn't compile. The page takes its look from the Google Cloud console: dense tables
in white panels. `web/m3.toml` holds the rules of Material Design 3 that the page keeps, and where the console departs
from them. A PC needs no Node, because the built page `nayose/gui.html` is in the
repository. Status: in effect. Source: `nayose/gui.py` and `web/`.
<!-- /only -->

## 10. Quality requirements

Chapter 4 named an approach for each goal. How is each goal checked? Each scenario below names a situation, the
required response and the test or the measurement that checks it.

| # | Quality | Scenario | Required response | Checked by |
|---|---|---|---|---|
| Q1 | Functional correctness | People decide pairs, and then a match job lists the pairs again. | The records of each `match` are one entity, and the review table lists no decided pair. | `tests/functional/test_jobs.py` |
<!-- only: bigquery -->
| Q1 | Functional correctness | CI puts one fault at a time into a run. | `checks.sql` returns rows for each fault. | `tests/functional/test_console.py` (`FAULTS`) |
<!-- /only -->
<!-- only: pc -->
| Q2 | Confidentiality | A build on a PC writes `report.txt`. | The sections about blocking keys contain counts and no value of a record. | `tests/functional/test_report.py` |
<!-- /only -->
<!-- only: pc -->
| Q2 | Confidentiality | A program calls the GUI without the token of its link, or from another host. | The call is refused. | `tests/functional/test_gui.py` |
<!-- /only -->
| Q3 | Testability | A string comparison executes on DuckDB<!-- only: bigquery --> and as JavaScript<!-- /only -->. | Each version gives the result of rapidfuzz. | `tests/unit/test_functions.py` |
| Q3 | Testability | A build, an update and a decide job execute on the generated records of the tests. | The results are the recorded results. | `tests/functional/test_results.py` |
<!-- only: bigquery -->
| Q3 | Testability | Every job executes on a free BigQuery sandbox. | The tables are the same as on DuckDB. | `deploy/bigquery_check.py`, executed by hand |
<!-- /only -->
| Q4 | Resource utilization | A change alters the bytes that a build or an update would read on BigQuery, or the comparisons that it calls. | The test fails until the new counts are recorded. | `tests/performance/test_cost.py` |
| Q5 | Analysability | A change adds a file or deepens a chain of calls. | The repository stays within its budget of files, and no chain of calls is deeper than 10. | `tests/standards/test_code.py` |
| Q6 | Analysability | A stage file changes the tables that it reads or writes. | The lineage diagram of this document still matches the SQL. | `tests/standards/test_code.py` |
<!-- only: local -->
| Q7 | Recoverability | A job dies while it writes. | The run is as it was before the job. | `tests/functional/test_jobs.py` |
<!-- /only -->
<!-- only: jenkins -->
| Q7 | Recoverability | A job fails or dies. | The job runner restores the run as the job found it. | `tests/functional/test_jobs.py` and `tests/functional/test_deploy.py` |
<!-- /only -->

<!-- only: console -->
No test checks goal 2 in this setup. The goal follows from decision 1, which keeps every step inside BigQuery.
<!-- /only -->
For goal 4, [performance](performance.md#how-the-work-grows) gives how the work of each stage grows with the records,
in big-O notation. It gives no measured cost, because the cost depends on the keys and the pairs of the real records.

## 11. Risks and technical debt

The checks of chapter 10 cover the known requirements. What can still go wrong? Each risk below names its effect and
the measure against it.
<!-- only: dataform -->

### Dataform and Jenkins deploy the same procedures

Dataform's deploy and the Jenkins deploy create the same procedures. If both deploy to one dataset, the last deploy
decides which input table a build reads, and which column mapping it uses. If each deploys to its own dataset, there
are two runs, and the decisions in one run are missing from the other. The measure is open: the team must decide
which of the two deploys to which dataset.
<!-- /only -->
<!-- only: console -->

### Nothing undoes a job, and nothing prevents two jobs at once

An update or a decide job that fails halfway leaves its tables half written. Two jobs at once can lose people's
decisions. The measure is that a job starts only after the one before it has finished. A build creates every table
of the run again, except the decisions, which it keeps. So executing `run.sql` again repairs a build that failed.
<!-- /only -->
<!-- only: dataform -->

### A Dataform workflow sets no mark and undoes nothing

The workflow can execute while a Jenkins job is active, and the two can lose people's decisions. A workflow that fails
halfway leaves the run half built. The measure is to schedule the workflow apart from the Jenkins jobs.
<!-- /only -->

### The blocking keys miss a true pair

A true pair is lost when no kind of key surely finds it, and it doesn't share the one that likely does. It is also lost
when only a block of more than 2,000 records contains it, or when the large-block gate stops its block. The review table
then never lists the pair. The key plan prefers kinds of key that surely find a pattern's pairs, and the gate samples at
the lowest kept score.
<!-- only: pc -->
After a build on a PC, the section MISSED of `report.txt` counts such pairs on a sample of records.
<!-- /only -->

### A run outgrows its model

An update keeps the u rates that the build measured. So a pair's score drifts from the score that a new build would
give it. The drift is about k × log₂(1 + growth) points, where k is the number of comparisons on which the pair agrees
exactly. The measure is to build again once the run has grown by a tenth (`[model] rebuild_after`).
<!-- only: pc jenkins -->
`report.txt` says when this is due.
<!-- /only -->
<!-- only: console -->
The console scripts do not say when this is due.
<!-- /only -->

### A wrong decision

A person can give `match` for two different customers, and nayose then joins their records. The decide job refuses a
set of decisions only for the errors that [data](data.md#peoples-decisions) lists, such as an ID that names no record.
The measure is that the latest decision on a pair stands. So a later `no_match` separates the records that only this
pair connected.
<!-- only: console -->

### A job costs more than expected

With on-demand billing, BigQuery bills the bytes that each query reads. The measure is a cap on the bytes that a query
may bill, which the [console guide](console.md#cap-what-a-job-costs) describes.
<!-- /only -->
<!-- only: jenkins -->

### A job costs more than expected

With on-demand billing, BigQuery bills the bytes that each query reads. The measure is the budget of each project,
which sends alerts at 50%, 90% and 100%.
<!-- /only -->

### A diagram drawn by hand drifts away from the code

A reader would trust a wrong picture. Review checks the diagrams. A test checks the lineage diagram, and another test
checks that the tracked document matches the template.

### Technical debt

The code marks each limit that was chosen on purpose with a `shortcut:` comment. The comment names the limit and when
to raise it ([CONTRIBUTING.md](../CONTRIBUTING.md)). `git grep "shortcut:"` lists them.

## 12. Glossary

The glossary lists the terms that the document defines, in alphabetical order.

| Term | Meaning |
|---|---|
| batch | A group of new records that an update adds to a run. |
<!-- only: console -->
| BigQuery console | The web page of Google Cloud where people write SQL and execute it. |
<!-- /only -->
| block | The group of records that share one blocking key. nayose compares only the pairs inside a block. |
| blocking key | A value that nayose builds from a record's fields, for example the phone number. |
| build | The job that creates a run from all records. |
| candidate pair | Two records in the same block. Only candidate pairs get a score. |
| CI | Continuous integration: the lint and the tests that GitHub Actions executes for each pull request. |
| CIF number | The customer number. It is evidence, never a record's ID. |
<!-- only: jenkins -->
| clone | A copy of a table as a job found it (`before__<table>`). The job runner restores the table from it when the job fails. |
<!-- /only -->
| column mapping | The file `mapping.sql`, which says which input column contains each field. |
| comparison | The test of how well two records agree on one kind of fact. There are six. |
| comparison level | The result of a comparison, for example "exact", "one digit off" or "different". |
| component | A part of a container, such as one Python module. |
<!-- only: console -->
| console scripts | The three SQL files in `data/console/` that people paste into the BigQuery console: `deploy.sql`, `run.sql` and `checks.sql`. |
<!-- /only -->
| container | A part of nayose that executes code or stores data on its own. It is not a Docker container. |
| decide job | The job that stores people's decisions and forms the entities again. |
| decision | A person's answer for one pair: `match` or `no_match`, with an optional reason. |
<!-- only: bigquery -->
| deploy | The step that creates or replaces nayose's functions and procedures in a BigQuery dataset. |
<!-- /only -->
| dummy value | A value that far more records share than one customer could. nayose treats it as missing. |
| DuckDB | A database that works inside the Python process. <!-- only: pc -->nayose uses it on a PC and in the tests.<!-- /only --><!-- only: console -->The tests use it in place of BigQuery.<!-- /only --> |
| entity | The records that belong to one customer. Its ID is the smallest record ID among its records. |
| entity table | The table `entities`, which gives each record its entity. |
| execution condition | A comment `-- when: <condition>` above a SQL statement, which says when the statement executes, or `-- while: <condition>`, which says how long it repeats. |
| field | One fact in a record, such as a name, an address or a phone number. |
| input table | The table that a build or an update reads the records from<!-- only: console -->, `input_records`<!-- /only --><!-- only: local -->, `input`<!-- /only -->. The decide job reads the table `new_decisions`. |
| job | One operation on a run<!-- only: pc jenkins -->, except a lookup<!-- /only -->: build, update, match or decide. |
| key index | The table `blocking_keys`, which keeps every record's blocking keys for later jobs. |
| key plan | The kinds of key that a run uses: the cheapest set that still finds the pairs that could reach the lowest kept score. |
| kind of key | One of the 49 ways to build a blocking key. |
| large-block gate | The test that lists all pairs of a block of 64 records or more only if a pair of a sample of the block reaches the lowest kept score. |
| lineage | The diagram that shows which stage writes and reads each table. |
<!-- only: pc jenkins -->
| lookup | A query that shows which entities a record would join. |
<!-- /only -->
| lowest kept score | The bar of 4 points. A run stores every pair that scores 4 or more. |
| m rate | How often two records of one customer agree at a comparison level. |
<!-- only: jenkins -->
| mark | The table `job_running`, which shows that a job is active or that its process died. |
<!-- /only -->
| match job | The job that writes the review table. |
| method fingerprint | A hash of everything that defines the method, stored in the table `method`. |
| model | The weights of all comparison levels, and the prior. |
| node | A machine or a service that contains containers, such as a PC or a BigQuery dataset. |
| open pair | A kept pair whose records are not yet one entity and whose latest decision is not `no_match`. |
| prior | The starting value of every score. It reflects how rare a true pair is. |
<!-- only: bigquery -->
| procedure | A BigQuery stored procedure that executes the stages of a job in order: `build` for a build or an update, `match` or `decide`. |
<!-- /only -->
| record | One row of the customer data. Its ID is in the column `CONT_ID`. |
| review table | The table `open_pairs`, which lists the open pairs at or above the review threshold. [Data](data.md#the-open-pairs) gives its columns. |
| review threshold | The lowest score that people choose to review. |
| run | The set of tables that a build creates and that later jobs read and change. |
<!-- only: console -->
| run summary | The results of statements 4 and 5 of `run.sql`: the counts of the run, and the size of the training sample. |
<!-- /only -->
| score | The sum of a pair's weights and the prior, as the log₂ of the odds that the two records belong to one customer. The tables call it `points`. |
| setup | One of the four ways to operate nayose. The first paragraph of this document names them. |
| stage | One SQL file in `nayose/sql/`. A job executes its stages in a fixed order. |
| strict rule | One of 12 conditions that keep a pair whatever its score. |
| training sample | The 125,000 records on which a build learns the m rates. |
| u rate | How often two records of different customers agree at a comparison level by chance. |
| update | The job that adds a batch to a run. It keeps the weights of the build. |
| user | A person who operates nayose or gives decisions on pairs. |
| weight | How much one comparison level raises or lowers a pair's score. The tables call it `bits`. |
