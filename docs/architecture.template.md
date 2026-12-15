> This is the template of nayose's design documents, one document per setup. Edit it, and then execute `python scripts/design.py SETUP` (CONTRIBUTING.md, section "Docs"). The document of the setup in use is [architecture.md](architecture.md).
[← README](../README.md) · [Guide](guide.md) · [Data](data.md)

# Architecture

<!-- the setup -->

This document explains how nayose is built and why it is built that way. It is written for the developers who change
nayose and for the people who operate it. It follows the twelve chapters of [arc42](https://arc42.org), and its
diagrams follow the [C4 model](https://c4model.com). Chapter 1 explains what nayose does, step by step. The later
chapters show the parts that perform these steps: chapter 3 shows nayose as one system among people and other systems,
chapter 5 opens that system to show its parts, chapter 6 shows the parts at work, and chapter 7 shows where they are
installed.

All diagrams follow the same conventions. Each arrow points the way that data or a request moves. Its label says what
the element at the tail of the arrow does, and the technology follows in square brackets. People and systems that start
work stand on the left, nayose stands in the middle, and what nayose keeps and gives out stands on the right. A rounded
box is a person, a rectangle is a system or a part of one, a cylinder is a store of data, and a frame is a boundary.
The kind of each element is in square brackets. In a sequence diagram, time goes from top to bottom, and a dashed arrow
is an answer.

## 1. Introduction and goals

What problem does nayose solve, and how? nayose finds the records in the customer data that belong to the same
customer, and people confirm each match before it takes effect. This chapter explains the method in five steps. It
then says where nayose operates, which qualities its design must achieve, and who depends on it.

### How nayose works

The customer data holds many records for the same customer. A **record** is one row of the customer data, and its ID
is in the column `CONT_ID`. Each record holds **fields**: names, a company name, an address with its postal code, a
phone number, a customer number (the CIF number) and a birth date. One customer can appear in several records with the
same facts written differently. For example, a name is in full-width katakana in one record and in half-width katakana
in another, or one record holds an old address and another record holds the new one. nayose finds the records that
belong to one customer and gives them a shared ID. The group of records that belong to one customer is an **entity**.
nayose does this in five steps, and each step solves a problem that the step before it leaves open.

```mermaid
---
title: How nayose works
---
flowchart LR
  input[("Customer records<br/>one row per record")]
  clean["1 Standardize<br/>writes each value in one form"]
  pairs["2 Find candidate pairs<br/>pairs records that share a key"]
  score["3 Score<br/>weighs how each pair agrees"]
  people(["4 People decide<br/>match or no match"])
  join["5 Link<br/>forms entities from the matches"]
  entities[("Entities<br/>each record's customer")]
  input -->|"Provides each record"| clean
  clean -->|"Passes the standardized records"| pairs
  pairs -->|"Passes the candidate pairs"| score
  score -->|"Lists the pairs at or above the review threshold"| people
  people -->|"Return a decision for each pair"| join
  join -->|"Writes each record's entity"| entities
```

First, nayose standardizes every record (step 1). Two records can state the same fact in different ways, and a
computer would treat the two values as different. So nayose writes each value in one form. It makes full-width and
half-width characters the same (Unicode NFKC), folds the kana of names so that voiced and small kana compare equal to
plain kana, removes legal forms such as 株式会社 from company names, and removes the prefecture from the start of an
address. It also finds **dummy values** and treats them as missing. A dummy value is a value that far more records share
than any one customer could have, for example a dummy phone number. A value counts as a dummy value only when it
passes three tests, among them that at least 64 records and at least 64 different customers hold it
([data](data.md#placeholders)). Such a value says nothing about who a customer is. Finally, nayose sets aside the rows
that it cannot use: a row with no ID, a row whose ID nayose already holds, and rows that share an ID but differ in
content. It stores each of these rows with the reason in the table `set_aside`.

Next, nayose must choose which records to compare (step 2). It cannot compare every record with every other record,
because one million records make 500 billion pairs. Instead, it builds **blocking keys** from the fields of each record,
for example the phone number, or the name together with the postal code. The records that share a blocking key form a
**block**, and nayose compares only the pairs inside a block. These pairs are the **candidate pairs**. nayose knows 30
ways to build a blocking key, the **key types**, and it chooses the key types that it needs in a **key plan**: the
cheapest set of key types that still finds the pairs that could be worth keeping (step 3 defines this bar). For each
kind of pair, the plan prefers a key type that surely finds it, and when there is none, it takes a key type that finds
nearly all such pairs. A large block would add many pairs that are not worth comparing. So a **large-block check**
first scores a sample of each block of 64 records or more, and nayose compares all pairs of the block only if the
sample holds a pair worth keeping. A block of more than 2,000 records is never compared in full. So a few pairs that
could be worth keeping are never found, and chapter 11 lists this risk.

Then nayose scores each candidate pair (step 3). A **comparison** tests how well two records agree on one kind of fact
and gives the pair a **comparison level** for it, such as "exact", "one digit off" or "different". There are six
comparisons: name, company name, address, phone number, customer number and birth date. Each comparison level has a
**weight**. A positive weight means that two records of one customer agree in this way more often than two records of
different customers do, so the weight raises the chance that the pair is one customer. A negative weight lowers it.
One level is an exception: when two records hold the same person's name, the weight depends on how many records of the
run hold that name, so a rare name raises the chance more than a common one. The
pair's **score** is the sum of its weights plus the **prior**, a starting value that reflects how rare a true pair is
among all pairs. The score is a log₂ of the odds: a score of 0 means even odds, each additional point doubles the odds,
and a score of 6 means a 98.5% chance that the two records belong to one customer. In the run's tables, a weight is in
the column `bits` and a score is in the column `points`.

nayose learns the weights from the records themselves, because no pair in the customer data comes with a known answer.
For each comparison level, it estimates two rates. The **m rate** is how often two records of one customer agree at
that level, and the **u rate** is how often two records of different customers agree at that level by chance. The
weight is log₂(m / u). This is the Fellegi–Sunter model, and the algorithm called expectation–maximization estimates the
m rates without labelled pairs. To keep this cost the same whatever the size of the data, nayose learns the m rates on a
**training sample** of 125,000 records. The sample takes whole groups of records, chosen by a hash. A record's group is
its postal area, or its name when it has no postal code, so the records of a household stay together. nayose then
measures the u rates that the scores use on all records. It counts the exact agreements in full and estimates the other
levels from pairs drawn at random.

Some pairs share such strong evidence that nayose keeps them whatever their score. Twelve **strict rules** find these
pairs, for example two records with the same customer number and the same full name. A strict rule ignores a key that
64 or more records share, because such a key cannot belong to one person. People still decide these pairs,
as they decide every other pair. Finally, nayose stores each pair that scores −7 or more, and each pair that a strict
rule finds, in the table `scored`. This bar of −7 is the **lowest kept score**. It lies far below any score that people
review, so nayose keeps the pairs that could belong to one customer, and people can choose later where to start their
review. The key plan and the large-block check of step 2 look for the pairs that could reach this bar.

A score is only a probability, so nayose never joins records by itself (step 4). Joining two different customers by
mistake costs far more than missing a duplicate, so people decide every match. They choose a **review threshold**, for
example 4, and nayose lists the pairs that score at or above it, highest score first, in the **match table**
(`matched`). Each row shows the two records side by side, with the level and the weight of each comparison. For each
pair, a person enters a **decision**, `match` or `no_match`, and can add a reason. The match table leaves out the pairs
whose latest decision is `no_match` and the pairs whose records are already in one entity.

Finally, nayose turns the decisions into entities (step 5). The records that `match` decisions connect form one
entity, even when the connection is indirect. When A matches B and B matches C, then A, B and C are one entity, although
nobody compared A with C. A record that no decision connects is an entity by itself. Each entity takes the smallest
record ID among its records as its ID, and the **entity table** (`gold`) gives each record its entity. Because nayose
keeps every decision, a later `no_match` on a pair separates the records that only that pair connected.

nayose performs these steps in **jobs**, and it keeps their results in a **run**. A run is the set of tables that a
build creates and that later jobs read and change. A **build** creates a run from all records: it performs steps 1 to
3, and it performs step 5 with the decisions that exist, which are none at first. A later build creates every table of
the run again except the decisions, which it keeps. Records that arrive later form a
**batch**, and an **update** adds a batch to the run. An update performs steps 1 and 3 for the new records only and
keeps the weights that the build learned, so it costs far less than a new build. The **match** job writes the match
table for step 4, and the **decide** job stores people's decisions and performs step 5 again. Each job executes a fixed
sequence of **stages**, and each stage is one SQL file in the folder `nayose/sql/`.
<!-- only: pc jenkins -->
A **lookup** shows which entities a given record would join, and it changes nothing in the run.
<!-- /only -->
The [guide](guide.md) explains each step in more detail, with numbers.

### Where nayose operates

<!-- only: console -->
In this setup, people operate nayose by hand in the **BigQuery console**, the web page of Google Cloud where people
write SQL and execute it. Everything happens inside BigQuery, in the dataset that already holds the customer records.
This includes the learning of the weights. No PC, Python installation or service account takes part. People take three
SQL files from the folder `data/console/` of the repository, the **console scripts**, paste each one into the console
and click *Run*.

The first console script installs nayose. `deploy.sql` creates nayose's functions and **procedures** in the dataset:
the stored procedures `build`, `match` and `decide`. The procedure `build` performs both a build and an update:
`build(TRUE)` creates a new run, and `build(FALSE)` adds a batch. This installation is the **deploy**, and people repeat
it after each new version. The second script, `run.sql`, builds a run. As it is delivered, it copies only the first
100,000 records into the **input table** `input_records`, so that the first build is a small trial, which the console
guide calls the smoke run. When people delete the line that the script marks, it copies every record. Then it calls the
procedure `build` and the procedure `match` with the lowest kept score. It shows the 100,000 pairs with the highest
scores, and the table `matched` holds every kept pair. The third script, `checks.sql`, checks the finished run with 9 queries. Each query lists errors, so a sound run
returns no rows from any of them. The [console guide](console.md) describes each step, and the table below lists what to
execute for each task.

| Task | What to execute in the console |
|---|---|
| Install or update nayose in the dataset | `data/console/deploy.sql` |
| Build a run of the first 100,000 records, or of all records, and list its kept pairs | `data/console/run.sql` |
| Check a finished run | `data/console/checks.sql` |
| Store people's decisions | Upload the filled-in match table as the table `given`, and then execute `CALL decide()` |
| Add a batch to the run | Replace the rows of `input_records` with the batch, and then execute `CALL build(FALSE)` |
<!-- /only -->
<!-- only: pc -->
On a Windows PC, people operate nayose from a terminal with the command `python -m nayose JOB`. The same SQL executes
there on **DuckDB**, a database that works inside the Python process and needs no server. The run is a folder on the PC.
[Operations](operations.md#running-on-a-pc) describes each step, and the table below lists the command for each job.

| Job | Command on a PC |
|---|---|
| build | `python -m nayose build records.parquet --out RUN` reads the records from a Parquet file |
| update | `python -m nayose update batch.parquet --out RUN` |
| match | `python -m nayose match --out RUN --threshold T` writes the match table to `RUN/matched/` |
| decide | `python -m nayose decide decided.parquet --out RUN` reads the filled-in match table |
| lookup | `python -m nayose lookup --out RUN --record ID` |
<!-- /only -->
<!-- only: jenkins -->

Jenkins deploys nayose to BigQuery and starts its jobs there, one job at a time. When a change is merged to `main`,
Jenkins deploys it to a staging project and tests it there. After someone approves the change, Jenkins deploys it to
prod. To start a job, a person starts the Jenkins pipeline with two parameters: `JOB` names the job, and `ARGS` gives
its arguments. The records arrive as Parquet files in a Cloud Storage bucket. [Operations](operations.md) describes
each step, and the table below lists the parameters for each job.

| Job | `JOB` | `ARGS` |
|---|---|---|
| build | `build` | the records' files, for example `gs://BUCKET/in/records.parquet` |
| update | `update` | the batch's files |
| match | `match` | the review threshold. The job writes the match table to the table `matched` |
| decide | `decide` | the filled-in match table as a Parquet file |
| lookup | `lookup` | `--record ID`. The job writes the answer to the table `looked_up` |
| undo | `undo` | none. The job restores the tables after a job whose process died |
<!-- /only -->
<!-- only: dataform -->

Dataform also builds runs. Dataform is the Google Cloud service that executes SQL workflows from a git repository, on a
schedule or by hand. Its workflow takes the SQL files in `data/console/` and executes their steps in order. It deploys
`deploy.sql`, copies the records into the table `input_records`, calls the build and the match, and executes the
queries of `checks.sql` as its assertions. Decisions, updates and lookups still go through Jenkins.
[Dataform](dataform.md) describes each step.
<!-- /only -->

### Quality goals

The design must achieve five quality goals, in this order. Chapter 4 explains how the design reaches each goal, and
chapter 10 explains how each goal is measured.

| # | Goal | What the goal means for nayose |
|---|---|---|
| 1 | Correctness | A higher score means a more likely match, and no record joins another record without a person's decision. |
<!-- only: console -->
| 2 | Privacy | The records never leave BigQuery. Every step happens there, including the learning of the weights. |
<!-- /only -->
<!-- only: local -->
| 2 | Privacy | The records never leave the PC that holds them, and the report of a job (`report.txt`) holds counts only, never a value of a record. |
<!-- /only -->
<!-- only: jenkins -->
| 2 | Privacy | The records never leave BigQuery or the PC that holds them, and the report of a job (`report.txt`) holds counts only, never a value of a record. |
<!-- /only -->
| 3 | Reproducibility | The same SQL gives the same tables on BigQuery and on DuckDB, the database that the tests use in place of BigQuery. Each run records which version of the method built it. |
<!-- only: bigquery -->
| 4 | Cost at scale | A run of a few million records costs little, measured in the bytes that BigQuery bills. |
<!-- /only -->
<!-- only: local -->
| 4 | Cost at scale | A run of a few million records fits on one PC. |
<!-- /only -->
| 5 | Understandability | Each stage is one SQL file that reads from top to bottom, and the code has few files and short chains of calls. |

### Stakeholders

Several groups of people depend on nayose, and each group expects something different from it.

| Role | What the role expects |
|---|---|
<!-- only: console -->
| Data owner | To build and update runs by pasting the console scripts, and to receive each record's entity in the table `gold`. |
<!-- /only -->
<!-- only: local -->
| Data owner | To execute the jobs on a PC, and to receive each record's entity in the table `gold`. |
<!-- /only -->
<!-- only: jenkins -->
| Data owner | To start the jobs in Jenkins or on a PC, and to receive each record's entity in the table `gold`. |
<!-- /only -->
| Reviewer | To read the pairs to decide, the most likely pair first, with the two records side by side. |
| Developer | To change the SQL or `config.toml`, to measure the effect of a change on generated records, and to deliver the change through a pull request. |
<!-- only: jenkins -->
| DevOps team | To set up each Google Cloud project, the credentials of Jenkins and the column mapping once, and to receive every later change through a pull request. |
<!-- /only -->

## 2. Constraints

The five steps of chapter 1 must work within limits that the team cannot change. This chapter lists these limits and
the reason for each one.

| Constraint | Reason |
|---|---|
<!-- only: bigquery -->
| Every step happens inside BigQuery, including the learning of the weights. | The records must not leave BigQuery. |
| A Python function that BigQuery executes uses only the standard library of Python 3.11. | BigQuery receives the source code of a Python function as one text, without packages. |
<!-- /only -->
<!-- only: console -->
| People need only a web browser and two roles: *BigQuery User* on the project and *BigQuery Data Editor* on the dataset. | People operate nayose by hand, without Python, Terraform or a service account. |
| The method is one SQL text in BigQuery's dialect, and DuckDB can execute it too. | CI tests the method without BigQuery. |
<!-- /only -->
<!-- only: local -->
| nayose needs a Windows PC with Python, and no database server. | People operate nayose on the PC that holds the records. |
<!-- /only -->
<!-- only: pc -->
| The method is one SQL text in BigQuery's dialect, and DuckDB can execute it too. | People execute the method on a PC, and CI tests it without BigQuery. |
<!-- /only -->
| The repository holds no project ID, no company name and no record. | The repository is public, so `YOUR_PROJECT` stands for the project ID. |
| No pair of records comes with a known answer. | The customer data holds no labels, so nayose must learn its weights without them. |
| The code follows the rules of [CONTRIBUTING.md](../CONTRIBUTING.md). | The rules keep the code easy to read: one file per stage, a name for every limit, a fixed number of files and tests by kind. |

## 3. Context and scope

Within these limits, nayose exchanges data with people and with other systems. This chapter treats nayose as one box
and shows who sends what into it and who receives what from it.

<!-- only: console -->
```mermaid
---
title: System context of nayose
---
flowchart LR
  developer(["Developer [Person]<br/>changes the method"])
  github["GitHub [Software System]<br/>holds the repository"]
  owner(["Data owner [Person]<br/>builds and updates runs"])
  source[("Source system [Software System]<br/>holds the customer records<br/>in tables of the same dataset")]
  nayose["nayose [Software System]<br/>gives each record its entity"]
  reviewer(["Reviewer [Person]<br/>decides the pairs"])
  downstream["Downstream systems [Software System]<br/>use each record's entity"]
  developer -->|"Submits changes [pull request]"| github
  github -->|"Provides the console scripts [download]"| owner
  owner -->|"Pastes and executes the console scripts [BigQuery console]"| nayose
  source -->|"Provides the customer records [external tables]"| nayose
  nayose -->|"Lists the pairs to decide [match table as a spreadsheet]"| reviewer
  reviewer -->|"Returns the decisions [CSV file uploaded as a table]"| nayose
  nayose -->|"Gives each record its entity [table gold]"| downstream
```

The diagram reads from left to right. A developer changes nayose through a pull request on GitHub. The data owner takes
the console scripts from the repository and executes them in the BigQuery console. nayose reads the customer records
from the source system's tables, which are external tables in the same dataset. nayose gives the reviewer the match
table, and the reviewer returns the decisions as a CSV file, which is uploaded as a table. Downstream systems read each
record's entity from the table `gold`. The table below lists each interface and the document that defines its format.

| Interface | Direction | Format | Defined in |
|---|---|---|---|
| Records | in | The source system's tables in the dataset (`ext_tbl_`…). `run.sql` copies them into `input_records`. | [console](console.md#the-names) |
| Column mapping | in | `nayose/mapping.sql`, which `deploy.sql` contains. It says which column holds each field. | [data](data.md#the-mapping-columns-to-fields) |
| Match table | out | The table `matched`, which people read in the console or as a spreadsheet. | [data](data.md#the-match-table) |
| Decisions | in | The match table with the column `decision` filled in. People upload it as a CSV file to the table `given`. | [console](console.md#after-the-smoke-run-review-decisions-and-new-records) |
| Entities | out | The table `gold`. | [data](data.md#the-runs-answer-gold) |
| Run summary | out | The results of `run.sql`: the counts of records, pairs and entities in the temporary table `report_counts`, and the size of the training sample. | [console](console.md#the-smoke-run-two-files-in-this-order) |
<!-- /only -->
<!-- only: local -->
```mermaid
---
title: System context of nayose
---
flowchart LR
  developer(["Developer [Person]<br/>changes the method"])
  github["GitHub [Software System]<br/>holds the repository"]
  owner(["Data owner [Person]<br/>executes the jobs"])
  source[("Source system [Software System]<br/>holds the customer records")]
  nayose["nayose [Software System]<br/>gives each record its entity"]
  reviewer(["Reviewer [Person]<br/>decides the pairs"])
  downstream["Downstream systems [Software System]<br/>use each record's entity"]
  developer -->|"Submits changes [pull request]"| github
  github -->|"Provides the code [git]"| owner
  owner -->|"Starts a job [python -m nayose]"| nayose
  source -->|"Provides the customer records [Parquet file]"| nayose
  nayose -->|"Lists the pairs to decide [Parquet files]"| reviewer
  reviewer -->|"Returns the decisions [Parquet file]"| nayose
  nayose -->|"Gives each record its entity [table gold]"| downstream
```

The diagram reads from left to right. A developer changes nayose through a pull request on GitHub, and the data owner
installs the code on a PC and starts each job there. nayose reads the customer records from a Parquet file. It gives
the reviewer the match table as Parquet files, and the reviewer returns the decisions as a Parquet file. Downstream
systems read each record's entity from the table `gold`. The table below lists each interface and the document that
defines its format.

| Interface | Direction | Format | Defined in |
|---|---|---|---|
| Records | in | A Parquet file with one row per record. | [data](data.md#the-input) |
| Column mapping | in | `nayose/mapping.sql`. It says which column holds each field. | [data](data.md#the-mapping-columns-to-fields) |
| Match table | out | Parquet files in the folder `matched/` of the run folder. | [data](data.md#the-match-table) |
| Decisions | in | The match table with the column `decision` filled in, as a Parquet file. | [data](data.md#peoples-decisions) |
| Entities | out | The table `gold` in `run.duckdb`. | [data](data.md#the-runs-answer-gold) |
| Report | out | `report.txt`, which holds counts only. | [operations](operations.md#running-on-a-pc) |
| Lookup | in and out | A record's ID or values go in. The entities that the record would join come out as JSON. | [data](data.md#a-lookups-answer) |
<!-- /only -->
<!-- only: jenkins -->
```mermaid
---
title: System context of nayose
---
flowchart LR
  developer(["Developer [Person]<br/>changes the method"])
  github["GitHub [Software System]<br/>holds the repository"]
  owner(["Data owner [Person]<br/>starts the jobs"])
  devops(["DevOps team [Person]<br/>sets up each project"])
  jenkins["Jenkins [Software System]<br/>deploys main and starts one job at a time"]
%% only: dataform
  dataform["Dataform [Software System]<br/>builds runs on a schedule"]
%% /only
  source[("Source system [Software System]<br/>holds the customer records")]
  nayose["nayose [Software System]<br/>gives each record its entity"]
  reviewer(["Reviewer [Person]<br/>decides the pairs"])
  downstream["Downstream systems [Software System]<br/>use each record's entity"]
  developer -->|"Submits changes [pull request]"| github
  github -->|"Sends main after each merge"| jenkins
  owner -->|"Starts a job [JOB and ARGS]"| jenkins
  owner -->|"Starts a job on a PC [python -m nayose]"| nayose
  devops -->|"Sets up the projects, accounts and mapping [Terraform]"| nayose
  jenkins -->|"Deploys nayose and then starts jobs [BigQuery API]"| nayose
%% only: dataform
  github -->|"Provides the repository [git]"| dataform
  dataform -->|"Executes the SQL of data/console"| nayose
  source -->|"Provides the customer records [external tables]"| nayose
%% /only
  source -->|"Provides the customer records [Parquet files]"| nayose
  nayose -->|"Lists the pairs to decide [table matched]"| reviewer
  reviewer -->|"Returns the decisions [Parquet file]"| nayose
  nayose -->|"Gives each record its entity [table gold]"| downstream
```

The diagram reads from left to right. A developer changes nayose through a pull request on GitHub. After each merge,
Jenkins deploys the code on `main`, and the data owner starts each job through Jenkins or on a PC. The DevOps team sets
up each Google Cloud project with Terraform.
<!-- only: dataform -->
Dataform takes the repository from GitHub and builds runs from the SQL files in `data/console/`.
<!-- /only -->
nayose reads the customer records from Parquet files. It gives the reviewer the match table, and the reviewer returns
the decisions as a Parquet file. Downstream systems read each record's entity from the table `gold`. The table below
lists each interface and the document that defines its format.

| Interface | Direction | Format | Defined in |
|---|---|---|---|
| Records | in | Parquet files in the folder `in/` of the bucket, or on a PC. | [data](data.md#the-input) |
<!-- only: dataform -->
| Records for Dataform | in | The source system's tables in the dataset (`ext_tbl_`…). Dataform copies them into `input_records`. | [console](console.md#the-names) |
<!-- /only -->
| Column mapping | in | `nayose/mapping.sql`. In prod, the deploy reads it from the secret `nayose-mapping`. | [data](data.md#the-mapping-columns-to-fields) |
| Match table | out | The table `matched`. On a PC, the match table is a set of Parquet files in `matched/`. | [data](data.md#the-match-table) |
| Decisions | in | The match table with the column `decision` filled in, as a Parquet file. | [data](data.md#peoples-decisions) |
| Entities | out | The table `gold`. | [data](data.md#the-runs-answer-gold) |
| Report | out | `report.txt`, which holds counts only. | [operations](operations.md#running-a-job-in-prod) |
| Lookup | in and out | A record's ID or values go in. The entities that the record would join come out as JSON. | [data](data.md#a-lookups-answer) |
<!-- /only -->

## 4. Solution strategy

Chapter 1 set five quality goals. This chapter states the main approach that reaches each goal, and the later chapters
show the details.

For correctness, nayose scores each pair with a Fellegi–Sunter model, which weighs how the fields of two records agree.
People decide every match, and the entities follow from their decisions alone.
<!-- only: bigquery -->

For privacy, every step happens inside BigQuery. The stages are SQL, and BigQuery itself executes the JavaScript and
Python functions that do the work that SQL cannot express simply.
<!-- /only -->
<!-- only: pc -->

For privacy on a PC, every step happens in the Python process on DuckDB, and `report.txt` prints counts only.
<!-- /only -->

For reproducibility, the method is one SQL text in BigQuery's dialect. DuckDB executes a translation of it, and tests
hold the two databases to the same results. Each run also stores the fingerprint of the method that built it
(chapter 8).

For cost at scale, nayose avoids comparing pairs that cannot match. The key plan keeps the cheapest key types that still
find the pairs worth keeping, and the large-block check samples a large block before nayose compares all of its pairs.
An update scores only the pairs that involve its batch.

For understandability, each stage is one SQL file that executes from top to bottom, and each job is one fixed sequence
of stages.

## 5. Building block view

Chapter 3 showed nayose as one box. This chapter opens that box in three levels of detail, as the C4 model does. First
it shows the **containers**, the parts of nayose that execute code or store data on their own. Then it shows the
**components** inside them, and finally it points to the code.

### Containers

<!-- only: console -->
In this setup, nayose consists of SQL inside the dataset that holds the records. The data owner pastes the console
scripts into the BigQuery console and executes them. `deploy.sql` creates the procedures and the functions that they
call, and `run.sql` copies the records from the source tables into the input table and then calls the procedures. The
procedures read the input table and write the tables of the run. The reviewer reads the match table and returns the
decisions in the table `given`, which the procedure `decide` reads.

```mermaid
---
title: Containers of nayose
---
flowchart LR
  owner(["Data owner [Person]"])
  source[("Source tables [Software System]<br/>ext_tbl_… external tables")]
  subgraph system ["nayose [Software System] in the dataset that holds the records"]
    scripts["Console scripts [Container: BigQuery SQL]<br/>deploy.sql, run.sql and checks.sql"]
    input[("Input table [Container: BigQuery table]<br/>input_records")]
    procedures["Procedures [Container: BigQuery SQL, JavaScript and Python]<br/>build, match and decide with their functions"]
    tables[("Run [Container: BigQuery tables]<br/>records, scored, gold, matched and others")]
  end
  reviewer(["Reviewer [Person]"])
  owner -->|"Pastes and executes [BigQuery console]"| scripts
  source -->|"Provides the records that run.sql copies"| input
  scripts -->|"Create the procedures and call them"| procedures
  input -->|"Provides the records"| procedures
  procedures -->|"Write the scored pairs and the entities"| tables
  tables -->|"Provides the match table [spreadsheet]"| reviewer
  reviewer -->|"Uploads the decisions [table given]"| procedures
```
<!-- /only -->
<!-- only: pc -->
On a PC, nayose consists of one Python command and the folder that holds the run. The data owner starts a job in a
terminal, and the command reads the records from a Parquet file. The command writes the tables of the run and
`report.txt` to the run folder. The reviewer reads the match table from the folder and returns the decisions to the
command as a Parquet file.

```mermaid
---
title: Containers of nayose on a PC
---
flowchart LR
  owner(["Data owner [Person]"])
  files[("Records [Parquet file]")]
  subgraph system ["nayose [Software System] on a Windows PC"]
    cli["Command line [Container: Python and DuckDB]<br/>python -m nayose"]
    folder[("Run folder [Container: DuckDB file and Parquet files]<br/>run.duckdb, report.txt and matched/")]
  end
  reviewer(["Reviewer [Person]"])
  owner -->|"Starts a job [terminal]"| cli
  files -->|"Provides the customer records"| cli
  cli -->|"Writes the run's tables and report.txt"| folder
  folder -->|"Provides the match table [Parquet files in matched/]"| reviewer
  reviewer -->|"Returns the decisions [Parquet file]"| cli
```
<!-- /only -->
<!-- only: jenkins -->
On BigQuery, the procedures and functions hold the method, and two Python programs deploy them and call them. Jenkins
starts the **deploy** (`deploy/deploy.py`), which creates the procedures in the dataset. In prod, the deploy reads the
column mapping from Secret Manager. To start a job, Jenkins starts the **job runner** (`deploy/run.py`). The job runner
loads the job's files from the bucket into the input tables and then calls one procedure. The procedures read the input
tables and write the tables of the run.
<!-- only: dataform -->
The Dataform workflow creates the same procedures from `data/console/deploy.sql` and calls them itself.
<!-- /only -->

```mermaid
---
title: Containers of nayose on BigQuery
---
flowchart LR
  jenkins["Jenkins [Software System]"]
  subgraph system ["nayose [Software System] in a Google Cloud project"]
    secret[("Mapping [Container: Secret Manager]<br/>prod's mapping.sql")]
    deploy["Deploy [Container: Python]<br/>deploy/deploy.py"]
    runner["Job runner [Container: Python]<br/>deploy/run.py makes a job all or nothing"]
    bucket[("Input files [Container: Cloud Storage]<br/>in/ holds a job's Parquet files")]
    input[("Input tables [Container: BigQuery tables]<br/>input and given")]
%% only: dataform
    workflow["Workflow [Container: Dataform]<br/>definitions/nayose.js"]
%% /only
    procedures["Procedures [Container: BigQuery SQL, JavaScript and Python]<br/>build, match and decide with their functions"]
    tables[("Run [Container: BigQuery dataset]<br/>records, scored, gold, matched and others")]
  end
  jenkins -->|"Starts the deploy of main"| deploy
  secret -->|"Provides the column mapping in prod"| deploy
  deploy -->|"Creates the procedures [BigQuery API]"| procedures
  jenkins -->|"Starts a job [JOB and ARGS]"| runner
  bucket -->|"Provides the records or the decisions [load job]"| input
  runner -->|"Calls a procedure [BigQuery API]"| procedures
  input -->|"Provides the records or the decisions"| procedures
  procedures -->|"Write the scored pairs and the entities"| tables
%% Invisible links place the elements outside the frame to the left of it.
  jenkins ~~~ secret
  jenkins ~~~ bucket
%% only: dataform
  workflow -->|"Creates the procedures and calls them [deploy.sql]"| procedures
  jenkins ~~~ workflow
%% /only
```
<!-- /only -->

### Components of the method

Wherever nayose executes, the method is the same SQL, so its components are the same in every setup. A job first
executes `functions.sql`, which defines the SQL functions that the stages call, and then executes its stages in a fixed
order. Each stage passes its results to the next stage in tables, and the header of each stage file lists the tables
that the stage reads and writes. The table below lists the stages in the order of a build and names the step of
chapter 1 that each stage performs. [Data](data.md#the-runs-tables) gives the columns of each table.

| Stage | File | Step | Executed by | What the stage writes |
|---|---|---|---|---|
| Standardize | `records.sql`, which reads the input through `mapping.sql` | 1 | build, update<!-- only: pc jenkins --> and lookup<!-- /only --> | `records` with one row per standardized record, `set_aside` with the rows that nayose cannot use, and `placeholders` with the dummy values |
| Learn | `fit.sql` | 3 | build | `model` with the weight of each comparison level, and `fit` with the prior and the facts of the learning |
| Score | `score.sql` | 2 and 3 | build and update | `scored` with the kept pairs and their scores, and the key index (`every_key` and `rule_keys`) |
| Link | `decide.sql` | 5 | build, update and decide | `decisions` with people's decisions, and `gold` with each record's entity |
| Count | `report.sql` | none | build and update | the counts of the run in temporary tables such as `report_counts` |
| List | `match.sql` | 4 | match | `matched` with the open pairs at or above the review threshold, highest score first |
<!-- only: pc jenkins -->
| Look up | `lookup.sql` | none | lookup | nothing. It returns the entities that a record would join, highest score first |
<!-- /only -->

Some work is hard to express in SQL, so the stages call functions for it. These functions compute the string
distances, learn the model (`fit_model`), choose the key plan (`plan_keys`) and link the records into entities
(`entities_of`).
<!-- only: bigquery -->
On BigQuery, the Levenshtein distance is BigQuery's own function `EDIT_DISTANCE`, and the other string distances are
JavaScript functions (`comparisons.js`). The other three functions are Python functions, and each one holds the whole
source of its module.
<!-- /only -->
<!-- only: pc -->
On DuckDB, each of these functions is a function of the Python process (chapter 8).
<!-- /only -->

### Components of the Python package

<!-- only: pc jenkins -->
The Python package `nayose` executes a job's SQL on a database. The method component reads the stage files and the
values and passes each stage's statements to the jobs component. The jobs component sends the statements to the
engines component, which executes them on DuckDB or on BigQuery.
<!-- only: pc -->
On a PC, the command line belongs to the package and starts the jobs and the lookups.
<!-- /only -->
<!-- only: jenkins -->
On BigQuery, the job runner calls a procedure through the engines component, and it uses the package for lookups and
for `report.txt`.
<!-- /only -->
After a build or an update, the report component reads the counts of the run and writes `report.txt`.

```mermaid
---
title: Components of the nayose package when it executes a job
---
flowchart LR
  files[("Method files [Component: SQL and TOML]<br/>sql/*.sql, config.toml and mapping.sql")]
%% only: pc
  cli["Command line [Component: __main__.py]<br/>python -m nayose"]
%% /only
%% only: jenkins
  runner["Job runner [Container: deploy/run.py]"]
%% /only
  method["Method [Component: method.py]<br/>prepares a stage's statements and values"]
  jobs["Jobs [Component: __init__.py]<br/>build, update, match and decide"]
  lookup["Lookup [Component: lookup.py]<br/>works on temporary tables"]
  engines["Engines [Component: engines.py]<br/>DuckDB or BigQuery"]
  run[("Run [Container]")]
  reporting["Report [Component: reporting.py]"]
  report[("report.txt")]
  files -->|"Provide the stage files and the values"| method
  method -->|"Passes the statements and their parameters"| jobs
%% only: pc
  cli -->|"Starts a job with its input files"| jobs
  cli -->|"Asks about a record"| lookup
%% /only
%% only: jenkins
  runner -->|"Calls a procedure"| engines
  runner -->|"Asks about a record"| lookup
%% /only
  lookup -->|"Passes the record's statements"| jobs
  jobs -->|"Sends the statements"| engines
  engines -->|"Executes the SQL [DuckDB or BigQuery API]"| run
  run -->|"Provides the counts"| reporting
  reporting -->|"Writes the report"| report
```
<!-- /only -->
<!-- only: bigquery -->

On BigQuery, the package does not execute the jobs. Instead, it creates the objects that execute them: the deploy turns
each job's stages into one BigQuery procedure, and each function into a BigQuery function. The method component reads
the stage files and the values, the procedures component combines each job's statements with the sources of the
functions, and the deploy receives the resulting `CREATE` statements.
<!-- only: console dataform -->
For the SQL files in `data/console/`, `deploy/deploy.py --sql` writes these statements into
`data/console/deploy.sql`, and a test checks that this file matches the code.
<!-- /only -->

```mermaid
---
title: Components of the nayose package when it creates the procedures
---
flowchart LR
  files[("Method files [Component: SQL and TOML]<br/>sql/*.sql, config.toml and mapping.sql")]
  sources[("Function sources [Component: Python and JavaScript]<br/>fit_model.py, plan_keys.py,<br/>entities_of.py and comparisons.js")]
  method["Method [Component: method.py]<br/>prepares a stage's statements and values"]
  procedures["Procedures [Component: procedures.py]<br/>turns each job's stages into one procedure<br/>and computes the fingerprint"]
  deploy["Deploy [Container: deploy/deploy.py]"]
  files -->|"Provide the stage files and the values"| method
  method -->|"Passes the statements"| procedures
  sources -->|"Provide each module's source"| procedures
  procedures -->|"Passes the CREATE statements"| deploy
%% only: console dataform
  deploy -->|"Writes the statements [--sql]"| sql[("deploy.sql [Component: SQL]<br/>in data/console/")]
%% /only
%% only: jenkins
  deploy -->|"Creates the functions and procedures [BigQuery API]"| dataset[("Dataset of the run [Container: BigQuery]")]
%% /only
```
<!-- /only -->

### Code

The last level of the C4 model is the code itself. The README's [call tree](../README.md#the-call-tree) shows every
function that BigQuery executes and the functions that each one calls.

## 6. Runtime view

Chapter 5 showed the parts of nayose. This chapter shows them at work in the main scenarios. It starts with a build,
because a build performs most of the matching.

### A build, stage by stage

A build creates a run from all records. It executes its stages in order, and each stage reads the tables that the
stages before it wrote. The numbers in the diagram are the order of the stages in a build. Each paragraph below the
diagram has the same number as its stage.

```mermaid
---
title: A build, stage by stage
---
flowchart LR
  input[("Input table<br/>the records as given")]
  clean["1 Standardize<br/>records.sql"]
  records[("records")]
  learn["2 Learn<br/>fit.sql"]
  model[("model")]
  score["3 Score<br/>score.sql"]
  scored[("scored")]
  join["4 Link<br/>decide.sql"]
  gold[("gold")]
  input -->|"Provides each row through the column mapping"| clean
  clean -->|"Writes the standardized records"| records
  records -->|"Provides a training sample of 125,000 records"| learn
  learn -->|"Writes the weight of each comparison level"| model
  records -->|"Provides all records"| score
  model -->|"Provides the weights"| score
  score -->|"Writes the pairs that score −7 or more"| scored
  records -->|"Provides all records"| join
  join -->|"Writes each record's entity"| gold
  scored ~~~ join
```

1. The standardize stage (`records.sql`) reads each row of the input table. The **column mapping** (`mapping.sql`)
   tells it which input column holds each field. The stage writes each value in one form, as chapter 1 describes,
   treats dummy values as missing, and sets aside the rows that it cannot use, with the reason (`set_aside`).
2. The learn stage (`fit.sql`) has no labelled pairs, so it learns from the records themselves. On the training sample,
   it learns how often each comparison level occurs between two records of one customer (the m rates). On all records,
   it measures how often each level occurs by chance (the u rates). It counts the exact agreements in full and samples
   pairs for the other levels. It writes the weight of each level to `model`.
3. The score stage (`score.sql`) builds the blocking keys of each record, and the key plan keeps only the key types that
   the run needs. The large-block check lets a block of 64 records or more through only if a sample of the block holds
   a pair that scores −7 or more. The stage then gives each candidate pair its comparison levels and its score. It keeps
   the pairs that score −7 or more (`keep_from`) and the pairs that a strict rule finds in `scored`. It also keeps the
   blocking keys of every record (the key index), so that an update can find the candidate pairs of a new record without
   building all keys again.
4. The link stage (`decide.sql`) reads people's decisions so far and writes each record's entity to `gold`. A first
   build has no decisions yet, so each record is an entity by itself.
5. The count stage (`report.sql`) is not in the diagram. It writes the counts of the run.
<!-- only: console -->
   `run.sql` shows these counts as the **run summary**. They are in the temporary table `report_counts`, which exists
   only until the script ends.
<!-- /only -->
<!-- only: pc jenkins -->
   `report.txt` prints these counts.
<!-- /only -->

### Match and decide

After the first build, the run holds scored pairs but no decisions, so every record is still an entity by itself. The match and
decide jobs bring in people's decisions, which are steps 4 and 5 of chapter 1.

```mermaid
---
title: Match and decide
---
sequenceDiagram
  actor owner as Data owner
  participant run as Run
  actor reviewer as Reviewer
  owner->>run: Starts the match job with a review threshold
  run->>reviewer: Lists the open pairs at or above the threshold, highest score first
  reviewer->>reviewer: Enters match or no_match for each pair, with an optional reason
  reviewer->>owner: Returns the filled-in match table
  owner->>run: Uploads the table as given and starts the decide job
  run->>run: Stores each decision that changes the standing of its pair
  run->>run: Links the records into entities again
  Note over owner,reviewer: The next match job lists only the pairs that are still open.
```

<!-- only: console -->
In the console, the match job is `CALL match(threshold)`. The reviewer downloads the match table as a CSV file, and the
data owner uploads the filled-in file as the table `given` and then executes `CALL decide()`
([console](console.md#after-the-smoke-run-review-decisions-and-new-records)).
<!-- /only -->
<!-- only: pc -->
On a PC, the match job writes the match table as Parquet files to `matched/`, and the decide job reads the filled-in
table from a Parquet file.
<!-- /only -->
<!-- only: jenkins -->
With Jenkins, `JOB=match` writes the table `matched`, and `JOB=decide` loads the filled-in table from the bucket.
<!-- /only -->
The match table leaves out the pairs whose latest decision is `no_match` and the pairs whose records are already one
entity. The decide job refuses a file with errors and says what to fix ([data](data.md#peoples-decisions)). Because the
match table never lists a pair whose records are already one entity, a person who wants to separate such records gives
a `no_match` for the pair in a file of its own. That `no_match` separates only the records that this pair alone
connected.

### An update

New records arrive after the build. A new build would learn the weights again and score every pair again, so an update
adds the batch to the existing run instead. It executes the stages of a build except the learn stage, and each stage
does less work.
<!-- only: console -->
In the console, the data owner replaces the rows of `input_records` with the batch and then executes
`CALL build(FALSE)`.
<!-- /only -->

The standardize stage adds the batch to the records of the run. It sets aside a record whose ID is already in the run,
so a batch that arrives twice adds nothing the second time. The stage counts the dummy values again over all records,
and it standardizes again each record that holds a new dummy value. The learn stage does not execute. The update keeps
the build's weights. It adjusts the prior to the new size of the run, and the score stage counts the names again,
because the weight of the same name depends on how many records hold it. Pairs that were scored earlier keep their
scores. The score stage adds the blocking keys of
the batch and of the standardized-again records to the key index, and it scores only the pairs that involve one of
these records. A record that is standardized again first loses its old pairs from `scored`. Finally, the link stage
forms the entities again.
<!-- only: pc jenkins -->

### A lookup

A lookup answers a question without changing the run: which entities would a given record join?

```mermaid
---
title: A lookup
---
sequenceDiagram
  actor caller as Data owner
  participant lookup as Lookup
  participant run as Run, read only
  caller->>lookup: Asks about a record by its ID or its values
  lookup->>run: Standardizes the record into temporary tables and builds its blocking keys
  run-->>lookup: Returns the records that share a key, with their entities
  lookup->>run: Scores the record against these records and then executes lookup.sql
  lookup-->>caller: Returns the entities that the record would join, highest score first, as JSON
```

A lookup writes nothing to the run. Its tables are temporary tables with the same names as the run's tables, and a
statement reads a temporary table before a run table of the same name. In a block of 64 records or more, a lookup
reads the sample that the large-block check uses, and it reads the rest of the block only if the check lets the block
through.
<!-- only: jenkins -->
On BigQuery, the job runner writes the answer to the table `looked_up` instead of the Jenkins log, because the answer
holds values of records.
<!-- /only -->
<!-- /only -->

### How a job is executed

<!-- only: console -->
In the console, a job is a script of statements that execute in order. Nothing locks the run, and nothing undoes a
statement. When a statement fails, the script stops, and the statements before it keep their effect.

```mermaid
---
title: A build in the BigQuery console
---
sequenceDiagram
  actor owner as Data owner
  participant console as BigQuery console
  participant dataset as Dataset
  owner->>console: Pastes deploy.sql once and again after each new version
  console->>dataset: Creates the functions and the procedures build, match and decide
  owner->>console: Pastes run.sql
  console->>dataset: 1. Checks that each column that it reads exists
  console->>dataset: 2. Copies the first 100,000 records, or all records, into input_records
  console->>dataset: 3. Calls build(TRUE)
  dataset-->>owner: 4 and 5. Returns the run summary and the size of the training sample
  console->>dataset: 6. Calls match(-7.0)
  dataset-->>owner: Returns the 100,000 pairs with the highest scores, and matched holds every kept pair
  owner->>console: Pastes checks.sql
  dataset-->>owner: Returns the rows of each check, which are none for a sound run
```

A build creates every table of the run again except people's decisions, which it keeps. So executing `run.sql` again
repairs a build that failed. The
[console guide](console.md#when-something-goes-wrong) lists the error messages and what to do about each one.
<!-- /only -->
<!-- only: pc -->
On a PC, a job that writes to the run first takes the lock of the run folder and then works on a copy of
`run.duckdb`. So a run is never half written. If the job succeeds, its copy replaces the run. If the job fails, nayose
deletes the copy.

```mermaid
---
title: A job on a PC
---
sequenceDiagram
  actor owner as Data owner
  participant cli as python -m nayose
  participant folder as Run folder
  owner->>cli: Starts build, update or decide
  cli->>folder: Takes the lock
  alt another job holds the lock
    cli-->>owner: Exits with code 75, so that the owner tries again later
  else the lock is free
    cli->>folder: Copies run.duckdb to run.duckdb.new
    cli->>folder: Executes the stages on the copy
    alt the stages succeed
      cli->>folder: Replaces run.duckdb with the copy
      cli-->>owner: Prints one JSON object and exits with code 0
    else a stage fails
      cli->>folder: Deletes the copy
      cli-->>owner: Prints what is wrong and how to fix it, and exits with code 2
    end
  end
```

The operating system releases the lock when the process ends, even when the process crashes. A match job works on its
own copy, and a lookup reads the run without writing to it, so neither of them waits for a job.
<!-- /only -->
<!-- only: jenkins -->
On BigQuery, a job is one call of a procedure, and the job runner makes the job all or nothing. BigQuery cannot undo
changes to tables (DDL) inside a transaction. So before the job starts, the job runner puts a **mark** in the dataset
and makes a **clone** of each table that the job will write.

```mermaid
---
title: A job on BigQuery
---
sequenceDiagram
  autonumber
  actor owner as Data owner
  participant jenkins as Jenkins (Run stage)
  participant run as Job runner
  participant bq as Dataset of the run
  owner->>jenkins: Starts the pipeline with JOB and ARGS
  jenkins->>run: Executes python deploy/run.py PROJECT.DATASET JOB ARGS
  run->>bq: Asks whether the table job_running exists
  alt the mark of another job exists
    run-->>jenkins: Exits with code 75, so that the owner waits or undoes a job that died
  else no mark exists
    run->>bq: Creates the mark job_running with the job, its session and the dataset's tables
    run->>bq: Clones each table t that the job writes to before__t
    run->>bq: Loads the job's files into input (build and update) or given (decide)
    run->>bq: Calls build(TRUE), build(FALSE), match(threshold) or decide()
    alt the procedure succeeds
      run->>bq: Renames the mark so that no undo finds it, then drops input, given, the mark and the clones
      run-->>jenkins: Returns report.txt after a build or an update, and exits with code 0
    else the procedure fails
      run->>bq: Restores each table from its clone, then drops the new tables, the clones and the mark
      run-->>jenkins: Prints one JSON line with error and fix, and exits with code 1 or 2
    end
  end
```

A job whose process dies leaves its mark behind. `JOB=undo` then restores the tables, once no query of the job's
session is still active. The docstring of `deploy/run.py` lists the exit codes and how to respond to each one.
<!-- /only -->
<!-- only: dataform -->

Dataform executes the actions of its workflow in the order below, and it starts each action only after the actions
before it succeed. It locks nothing and undoes nothing. After an action fails, the whole workflow is executed again,
because a build creates every table of the run again except people's decisions.

```mermaid
---
title: The Dataform workflow
---
flowchart LR
  deploy["deploy<br/>deploy.sql"]
  columns["check_columns<br/>checks each column that is read"]
  input["input_records<br/>copies the records from the source tables"]
  build["build<br/>calls build(TRUE) and returns the counts"]
  matched["matched<br/>calls match(-7.0)"]
  checks["9 checks<br/>the queries of checks.sql as assertions"]
  columns -->|"Passes when each column exists"| input
  deploy -->|"Provides the procedures"| build
  input -->|"Provides the records"| build
  build -->|"Provides the run"| matched
  matched -->|"Provides the run and its pairs"| checks
```
<!-- /only -->

## 7. Deployment view

The containers of chapter 5 need a place to execute. This chapter shows the **nodes**, the machines and services that
each container is installed on, and the environments that nayose uses.

<!-- only: console -->
In this setup, nayose needs no server of its own. The console scripts travel from a web browser to BigQuery, and
everything else stays in the dataset that holds the records.

```mermaid
---
title: Deployment of nayose
---
flowchart LR
  console["BigQuery console [Node: web browser]"]
  subgraph dataset ["BigQuery dataset that holds the records [Node] in a Google Cloud project"]
    source[("Source tables [ext_tbl_…]")]
    procedures["Procedures and functions [Container]"]
    tables[("Run [Container]")]
  end
  console -->|"Sends the console scripts [HTTPS]"| procedures
  source -->|"Provides the customer records"| procedures
  procedures -->|"Write the scored pairs and the entities"| tables
  console ~~~ source
```

| Environment | Infrastructure | What executes there |
|---|---|---|
| CI | GitHub Actions on Linux for each pull request, and also on Windows for `main` | The lint and the tests, which use DuckDB |
| The project of the records | BigQuery, which bills the bytes that each query reads | The console scripts, which people execute by hand in the dataset that holds the records |

Nothing needs to be set up except the two roles of chapter 2. People can set a cap on the bytes that a query may bill
by hand ([console](console.md#capping-what-a-job-costs)).
<!-- /only -->
<!-- only: local -->
In this setup, everything happens on one Windows PC. The command line reads the records from a file on the PC and
writes the run to a folder on the same PC.

```mermaid
---
title: Deployment of nayose
---
flowchart LR
  subgraph pc ["Windows PC [Node] with Python and DuckDB"]
    files[("Records [Parquet file]")]
    cli["Command line [Container]"]
    folder[("Run folder [Container]")]
  end
  files -->|"Provides the customer records"| cli
  cli -->|"Reads and writes the run [DuckDB in the process]"| folder
```

| Environment | Infrastructure | What executes there |
|---|---|---|
| CI | GitHub Actions on Linux for each pull request, and also on Windows for `main` | The lint and the tests, which use DuckDB |
| A PC | Windows with Python and DuckDB | The command line, which works on a run folder |
<!-- /only -->
<!-- only: jenkins -->
In this setup, the containers are spread over three kinds of node. People can use the command line on a Windows PC.
A Jenkins agent executes the deploy and the job runner. Each Google Cloud project holds the secret, the bucket and the
BigQuery dataset `nayose`, which contains the procedures and the run.

```mermaid
---
title: Deployment of nayose
---
flowchart LR
  subgraph pc ["Windows PC [Node]"]
    cli["Command line [Container]"]
    folder[("Run folder [Container]")]
  end
  subgraph agent ["Jenkins agent [Node]"]
    deploy["Deploy [Container]"]
    runner["Job runner [Container]"]
  end
  subgraph project ["Google Cloud project [Node] for staging and another for prod"]
    secret[("Mapping [Container: Secret Manager]")]
    bucket[("Input files [Container: Cloud Storage]")]
%% only: dataform
    workflow["Workflow [Container: Dataform]"]
%% /only
    procedures["Procedures and functions [Container]<br/>in the BigQuery dataset nayose"]
    tables[("Run [Container]<br/>in the BigQuery dataset nayose")]
  end
  cli -->|"Reads and writes the run [DuckDB in the process]"| folder
  deploy -->|"Creates the procedures as nayose-deployer [BigQuery API]"| procedures
  runner -->|"Calls the procedures as nayose-runtime [BigQuery API]"| procedures
  bucket -->|"Provides the job's files [load job]"| tables
%% Invisible links place the nodes outside Google Cloud to the left of it.
  runner ~~~ secret
  runner ~~~ bucket
%% only: dataform
  workflow -->|"Executes the SQL of data/console"| procedures
  runner ~~~ workflow
%% /only
```

| Environment | Infrastructure | What executes there |
|---|---|---|
| A PC | Windows with Python and DuckDB | The command line, which works on a run folder |
| CI | GitHub Actions on Linux for each pull request, and also on Windows for `main` | The lint, the tests on DuckDB and `terraform validate` |
| Staging | A Google Cloud project of its own | After each merge to `main` and the checks of Jenkins, the deploy and then a smoke test that compares the results with DuckDB |
| Prod | A Google Cloud project of its own | After someone in `APPROVERS` approves, the deploy with the secret's column mapping, and then the jobs, one at a time |

The Terraform code in `deploy/terraform/` creates the resources of each project: the dataset, the bucket, the secret,
the service accounts, Workload Identity Federation and a budget with alerts at 50%, 90% and 100%. Workload Identity
Federation lets Jenkins act as a service account without holding a key. Both projects use the same code, and each
project has its own variables. In prod, the deploy reads the column mapping from the secret. In staging, the secret
stays empty, and the deploy uses the column mapping of the repository. [Operations](operations.md) explains how to set
up a project and how to release to it.
<!-- /only -->

## 8. Cross-cutting concepts

Some rules apply to all parts of nayose at once. This chapter explains them: the data model, the configuration, the way
that one SQL text serves two databases, and the measures for security, monitoring and errors.

### Data model and lineage

Every job reads and writes the tables of one run, so the data model connects all parts of nayose. The diagram shows the
main tables of a run, their keys and how they relate to each other. [Data](data.md#the-runs-tables) gives the columns of
each table.

```mermaid
---
title: Data model of a run
---
erDiagram
  records ||--|| gold : "gets its entity in"
  records ||--|| compared : "is compared through"
  records ||--o{ every_key : "has blocking keys in"
  records ||--o{ rule_keys : "has strict-rule keys in"
  planned_keys ||--o{ every_key : "selects the key types of"
  records }o--|| name_counts : "has its name counted in"
  records ||--o{ cands : "forms the latest batch's candidate pairs in"
  records ||--o{ scored : "forms kept pairs in"
  model ||--o{ scored : "gives the weights of"
  scored ||--o| matched : "is listed for review in"
  records ||--o{ decisions : "receives decisions in"
  records {
    STRING id PK
    STRING person_name
    STRING customer
    INT64 batch
  }
  gold {
    STRING id PK
    STRING entity
    STRING resolved_by
  }
  compared {
    STRING id PK
  }
  every_key {
    INT64 g FK
    STRING key
    STRING id FK
  }
  rule_keys {
    INT64 i
    STRING key
    STRING id FK
  }
  planned_keys {
    INT64 g PK
  }
  name_counts {
    STRING person_name PK
    INT64 n
  }
  cands {
    STRING l FK
    STRING r FK
  }
  scored {
    STRING id_l FK
    STRING id_r FK
    FLOAT64 points
  }
  model {
    STRING comparison PK
    INT64 gamma PK
    FLOAT64 bits
  }
  matched {
    STRING id_l FK
    STRING id_r FK
    STRING decision
  }
  decisions {
    STRING id_l FK
    STRING id_r FK
    STRING decision
    BOOL latest
  }
```

The tables `set_aside`, `placeholders`, `fit` and `method` have no relation to other tables.

The lineage diagram below shows which stage file writes each table (stage → table) and which stage files read it
(table → stage). A test draws this diagram from the SQL, so it always matches the code.
<!-- only: console dataform -->
In `data/console/deploy.sql`, the build reads `input_records` instead of `input`.
<!-- /only -->

<!-- lineage: tests/standards/test_code.py's lineage() draws it from the SQL; when the SQL changes, paste what it prints -->
```mermaid
---
title: Lineage of the run's tables
---
flowchart LR
  s_mapping["mapping.sql"]
  s_records["records.sql"]
  s_fit["fit.sql"]
  s_score["score.sql"]
  s_decide["decide.sql"]
  s_report["report.sql"]
  s_match["match.sql"]
  s_lookup["lookup.sql"]
  t_cands[("cands")]
  t_compared[("compared")]
  t_decisions[("decisions")]
  t_every_key[("every_key")]
  t_fit[("fit")]
  t_given[("given")]
  t_gold[("gold")]
  t_input[("input")]
  t_matched[("matched")]
  t_model[("model")]
  t_name_counts[("name_counts")]
  t_placeholders[("placeholders")]
  t_planned_keys[("planned_keys")]
  t_records[("records")]
  t_rule_keys[("rule_keys")]
  t_scored[("scored")]
  t_set_aside[("set_aside")]
  t_input --> s_mapping
  t_input --> s_records
  s_records --> t_placeholders
  s_records --> t_records
  s_records --> t_set_aside
  t_records --> s_fit
  s_fit --> t_compared
  s_fit --> t_fit
  s_fit --> t_model
  t_compared --> s_score
  t_fit --> s_score
  t_model --> s_score
  t_records --> s_score
  s_score --> t_cands
  s_score --> t_every_key
  s_score --> t_name_counts
  s_score --> t_planned_keys
  s_score --> t_rule_keys
  s_score --> t_scored
  t_given --> s_decide
  t_records --> s_decide
  s_decide --> t_decisions
  s_decide --> t_gold
  t_cands --> s_report
  t_decisions --> s_report
  t_gold --> s_report
  t_records --> s_report
  t_set_aside --> s_report
  t_decisions --> s_match
  t_gold --> s_match
  t_model --> s_match
  t_records --> s_match
  t_scored --> s_match
  s_match --> t_matched
  t_gold --> s_lookup
  t_model --> s_lookup
  t_records --> s_lookup
```
<!-- /lineage -->

The diagram leaves out the reads that no SQL file states. These are a stage's reads of a table that it writes itself:
the score stage reads the key index that it keeps, and the link stage reads the decisions that it adds to. The diagram
also leaves out the reads of `placeholders`, `model` and `fit` by the code that writes `report.txt`, the use of
`records.sql` and `score.sql` by a lookup on temporary tables, the lookup's reads of `every_key` and `rule_keys`, and
the table `method`, which a build writes last.

### Configuration

The SQL text is the same for every run, and what changes between runs is given to it as values. The file
`nayose/config.toml` holds these values, with one section per stage file: thresholds, seeds, lists and sizes. Each
stage reads them as `@name` parameters. The column mapping (`nayose/mapping.sql`) says which input column holds each
field ([data](data.md#the-mapping-columns-to-fields)). The key types and the strict rules are lists in `score.sql`, so
deleting a line removes one of them.
<!-- only: bigquery -->
On BigQuery, the deploy writes the values and the column mapping into the procedures. A change therefore reaches a
dataset only with a new deploy.
<!-- /only -->
<!-- only: jenkins -->
In prod, the deploy reads the column mapping from the secret `nayose-mapping`. In staging, it uses the column mapping
of the repository.
<!-- /only -->

A build stores the **method fingerprint** in the table `method`. The fingerprint is a hash of the stage files and the
column mapping without their comments, of the values as the stages read them, and of the functions. A job refuses to
change a run that a different method built, so all runs with the same fingerprint were built by the same method.
<!-- only: pc jenkins -->
`report.txt` prints the fingerprint on its second line.
<!-- /only -->

### One SQL text for two databases

<!-- only: bigquery -->
BigQuery executes the SQL as it is written, in one session per job, so the temporary tables disappear when the job
ends. The deploy turns the SQL into three procedures, `build(new_run)`, `match(threshold)` and `decide()`. Each
procedure holds the statements of its stages in order, and it declares the column mapping and the values at its top. A
procedure has no default dataset, so the deploy adds the dataset's name to each table of the run and to each function.
BigQuery reads a bare name as a table before it reads it as a column. So the SQL never reads a column by a bare name
where a table of the same name is in scope, and `tests/standards/test_code.py` checks this.

<!-- /only -->
Some statements are needed only in some situations. Such a statement has an **execution condition** in the comment
above it: `-- when: <condition>`, a SQL condition on the job's values and tables.
<!-- only: pc -->
On DuckDB, the job skips the statement when the condition is false.
<!-- /only -->
<!-- only: bigquery -->
On BigQuery, the deploy wraps the statement in `IF … THEN … END IF`, because BigQuery bills the data that a statement
reads, whatever the statement returns. The deploy decides a condition that depends on fixed values alone, and a
condition that several statements share is evaluated once.
<!-- /only -->

<!-- only: console -->
CI executes the same SQL on DuckDB after the library sqlglot translates it, and the tests hold the two databases to the
same results (chapter 10). A SQL form whose translation would give a different result is refused by name, with a hint
on what to write instead.
<!-- /only -->
<!-- only: pc -->
DuckDB executes the SQL after `duckdb_sql` translates it with the library sqlglot. A SQL form whose translation would
give a different result is refused by name, with a hint on what to write instead. `AVOID` in `nayose/engines.py` lists
these forms, for example `COUNTIF`, `GROUP BY ALL`, `UNPIVOT` and decimal literals. Other forms are rewritten so that
DuckDB gives BigQuery's result (`as_bigquery`).

The SQL calls each function by one name, and each database has its own version of the function:

| Function | Version on BigQuery (`procedures.functions`) | Version on DuckDB (`engines.DuckDB`) |
|---|---|---|
| `cl_levenshtein_cut` | BigQuery's own `EDIT_DISTANCE` | DuckDB's own function when both strings hold one-byte characters only, and rapidfuzz otherwise |
| `cl_jaro_winkler_cut`, `cl_damerau_levenshtein_cut` and `cl_hamming_cut` | JavaScript functions (`comparisons.js`) | The same JavaScript functions |
| `er_hash`, which every random draw and every ordering by hash uses | The first 15 hex digits of MD5 as a number | The same computation as a macro |
| `first_item`, which returns the first item of a list column that is not NULL | A subquery over `UNNEST … WITH OFFSET` | A macro over `list_any_value`, because a subquery would hold every column once per list |
| `row_hash`, which tells whether two rows are identical | `FARM_FINGERPRINT` of the row as JSON | `hash` of the row. The two hashes differ, and each one is compared within one run only |
| `nfkc` | `NORMALIZE(x, NFKC)` | Arrow's `utf8_normalize` |
| `fit_model`, `plan_keys` and `entities_of` | A Python function that holds its whole module | The function of the same module |
<!-- /only -->

### Security and privacy

The customer records are personal data, so the design limits where they go and who can reach them.

| Concern | Measure |
|---|---|
<!-- only: console -->
| Where the records are | Every step happens inside BigQuery, in the dataset that holds the records. The Python and JavaScript code also executes there, as functions. |
| Who has access | Each person uses their own roles: *BigQuery User* on the project and *BigQuery Data Editor* on the dataset. |
| The source tables | nayose reads the source tables and never writes to them. None of its tables has the name of a source table. |
<!-- /only -->
<!-- only: local -->
| Where the records are | The records stay on the PC that holds them, and nothing leaves that PC. |
| What a job prints | `report.txt` holds counts only. |
<!-- /only -->
<!-- only: jenkins -->
| Where the records are | On BigQuery, every step happens inside BigQuery, and the Python code executes there as functions. On a PC, nothing leaves the PC. |
| What leaves a job | `report.txt` holds counts only. A lookup's answer holds values of records, so on BigQuery it goes to the table `looked_up` and not to the Jenkins log. The tables that a job loads its files into (`input` and `given`) are dropped when the job ends. |
| Who has access | The service account `nayose-deployer` creates the functions and procedures. The service account `nayose-runtime` loads the inputs and calls the procedures (`deploy/terraform/iam.tf`). Workload Identity Federation lets Jenkins act as either account without a key. |
| The column mapping | In prod, the column mapping is a secret. It holds column names, never a record. |
| What the repository cannot set | The DevOps team decides the policies on keys, VPC Service Controls, encryption keys, audit logs and quotas ([operations](operations.md#what-the-devops-team-decides)). |
<!-- /only -->
<!-- only: dataform -->
| Who executes Dataform's workflows | A workflow started by hand executes with the rights of the person who starts it. A scheduled workflow executes as a service account with *BigQuery Job User* on the project and *BigQuery Data Editor* on the dataset. |
<!-- /only -->
| The repository | The repository holds no record and no project ID. |

### Monitoring

Nobody watches a job while it executes, so each job leaves evidence of what it did. The table lists where to look.

| To see | Where to look |
|---|---|
<!-- only: console -->
| What a build did | The results of `run.sql`: the run summary (the temporary table `report_counts`) and the size of the training sample (`fit`) |
| Whether a finished run is sound | The results of `checks.sql`. A sound run returns no rows from any check. |
| What a job cost | *Bytes billed* under *Job information* of the job |
<!-- /only -->
<!-- only: pc jenkins -->
| What a build or an update did | The sections of `report.txt` (SUMMARY, KEYS, COVERAGE and others), which hold counts |
| Which method built a run | The second line of `report.txt`, which shows the fingerprint from the table `method` |
<!-- /only -->
<!-- only: pc -->
| How a job on a PC progresses | A progress line in the terminal, the seconds of each stage as JSON lines on stderr, and `timings.json` |
<!-- /only -->
<!-- only: jenkins -->
| What each job read and cost | The label `nayose_job` on each BigQuery job that the job runner sends, in `INFORMATION_SCHEMA.JOBS` |
| Whether a job is active or died | The table `job_running`, which exists only while a job is active or after it died |
| How a job ended | One JSON line on stderr with its severity, `error` and `fix`, and the exit code |
| What is spent | The alerts of the budget |
<!-- /only -->
<!-- only: dataform -->
| Whether a run that Dataform built is sound | The assertions of the workflow, which are the queries of `checks.sql` |
<!-- /only -->

### Errors and undo

<!-- only: console -->
When a statement fails, the script stops and says what is wrong. The statements before it keep their effect, and
nothing undoes them. A build creates every table of the run again except people's decisions, which it keeps. So
executing `run.sql` again repairs a build that failed. An
update or a decide job that fails halfway cannot be repaired in this way, and chapter 11 lists this risk.
<!-- /only -->
<!-- only: pc -->
On a PC, a job either finishes or leaves the run as it found it. A job that writes takes the lock of the folder, works
on a copy (`run.duckdb.new`) and puts the copy in place when it is done. A refused job exits with code 2 and says in
`error` and `fix` what to correct. Exit code 75 means that another job holds the run
([operations](operations.md#running-on-a-pc)).
<!-- /only -->
<!-- only: jenkins -->
On BigQuery, a job either finishes or leaves the run as it found it, because the job runner marks the dataset and
clones the tables that the job will write (chapter 6). Exit code 2 means a refusal, with `error` and `fix`. Exit code 75
means that another job holds the run. Exit code 1 means a failure that the job runner has undone. The docstring of
`deploy/run.py` lists every outcome.
<!-- /only -->
<!-- only: dataform -->
A Dataform workflow undoes nothing. After an action fails, the whole workflow is executed again
([Dataform](dataform.md#when-an-action-is-red)).
<!-- /only -->

## 9. Architecture decisions

The structure that chapters 5 to 8 describe follows from a few decisions. This chapter lists each decision with its
reason and its cost. The source is the pull request, the commit or the file that records the decision. A decision keeps
its number in the document of every setup, so the document of a setup that lacks a decision skips its number.

| # | Decision | Reason | Cost | Source |
|---|---|---|---|---|
<!-- only: bigquery -->
| 1 | Every job executes on BigQuery, and BigQuery learns its own model. Python functions (UDFs) do the work that SQL cannot express simply: the model, the key plan and the entities. | The records stay in BigQuery, and nothing else needs to be operated. | A Python function takes 13 to 15 seconds to start. | f753e2c |
<!-- /only -->
| 2 | The SQL is written in one dialect, BigQuery's. DuckDB executes a translation of it in CI<!-- only: pc --> and on a PC<!-- /only -->. | There is one method, and it is tested without BigQuery. | SQL forms that DuckDB would answer differently are refused (`AVOID`) or rewritten. | `nayose/engines.py` |
<!-- only: console dataform -->
| 3 | nayose installs itself in the dataset that holds the records, and it keeps its run there. | No dataset needs to be created, and the roles of only one dataset need to be granted. | nayose's tables sit next to the source tables. nayose never writes to a source table, and none of its tables has the name of one. | #295 |
<!-- /only -->
<!-- only: bigquery -->
| 4 | A table that is read by one column is clustered by that column. No table is partitioned or has a search index, and the cost tuning of the update was reverted. | The run is read by ID or by key, never by date. BigQuery does not fill a search index on a table smaller than 10 GB. At a few million records, the cost tuning did not pay for its complexity. | An update reads the whole key index. | #299, #301, 01a325c |
<!-- /only -->
| 5 | A run keeps every pair that scores −7 or more (`keep_from`), and the large-block check uses the same bar (`search_floor`). | The run keeps the pairs that could belong to one customer, and people choose their review threshold later. | The run stores more pairs than people review. | #282 |
| 6 | The model is learned without labels, and no records are joined without a person's decision. | There are no labels, and a wrong join costs far more than a missed one. | People must review every match. | [guide](guide.md#the-task) |
<!-- only: jenkins -->
| 7 | Only one job at a time changes a run. A mark in the dataset shows that a job is active, and zero-copy clones of its tables let the job runner undo it. | BigQuery cannot undo changes to tables inside a transaction. | A second job must wait (exit code 75). | `deploy/run.py` |
<!-- /only -->
<!-- only: console -->
| 8 | The folder `data/console/` holds the SQL that people paste: `deploy.sql`, `run.sql` and `checks.sql`. | People can operate nayose without Python. | `deploy.sql` is generated (`deploy/deploy.py --sql`), and a test checks that it matches the code. | #311 |
<!-- /only -->
<!-- only: dataform -->
| 8 | The repository is a Dataform project, and `data/console/` holds the one SQL text that people paste and that Dataform executes. | There is one source, however a team operates nayose. | `deploy.sql` is generated (`deploy/deploy.py --sql`), and a test checks that it matches the code. | #311 |
<!-- /only -->
<!-- only: bigquery -->
| 9 | The Levenshtein distance is BigQuery's own `EDIT_DISTANCE`. The other distances (Jaro–Winkler, Damerau–Levenshtein and Hamming) are JavaScript functions in `comparisons.js`. | `EDIT_DISTANCE` is the only string distance that BigQuery has. | A statement that calls JavaScript takes 20 to 30 slot-seconds. Checks of the lengths and the letter masks skip the calls that cannot pass. | `nayose/engines.py` |
<!-- /only -->
| 10 | The column `CONT_ID` is a record's ID. The customer number (CIF) is evidence, never an ID. | CIF numbers are incomplete, and one customer often has several. | No strict rule pairs records on the customer number alone. Each rule also needs a name, a company name or a phone number. | `score.sql` |
<!-- only: local -->
| 11 | A lookup is not a job. Python sends the stages' own SQL on temporary tables. | A lookup changes nothing, so it needs no lock, and it can read the run while a job writes to a copy. | On Windows, a lookup copies the run first in order to read it. | `nayose/lookup.py` |
<!-- /only -->
<!-- only: jenkins -->
| 11 | A lookup is not a procedure. Python sends the stages' own SQL on temporary tables. | A lookup writes nothing, so it needs no mark and no clones. | On BigQuery, a lookup waits while a job is active (exit code 75). | `nayose/lookup.py` |
<!-- /only -->

## 10. Quality requirements

Chapter 1 set the quality goals, and chapter 4 explained how the design reaches them. This chapter states how each goal
is checked: a scenario that must hold, and the test or the measurement that checks it.

| Goal | Scenario | Checked by |
|---|---|---|
| 1 Correctness | After any job, the decisions and the entities of the run agree with each other. | `data/console/checks.sql`, which CI executes on runs that it breaks on purpose (`tests/functional/test_console.py`) |
| 2 Privacy | What a job reports holds no value of a record. | `tests/functional/test_report.py` |
<!-- only: console -->
| 3 Reproducibility | The same input gives the same tables on BigQuery and on DuckDB. | `tests/unit/test_functions.py` compares the JavaScript functions with DuckDB's versions. `tests/functional/test_results.py` compares the results with recorded digests. `tests/functional/test_deploy.py` checks the deploy's statements against a stand-in for BigQuery. On BigQuery itself, `deploy/bigquery_check.py` checks a sandbox. |
<!-- /only -->
<!-- only: local -->
| 3 Reproducibility | The same input gives the same tables on every PC. | `tests/functional/test_results.py` compares the results with recorded digests on Linux and on Windows. |
<!-- /only -->
<!-- only: jenkins -->
| 3 Reproducibility | The same input gives the same tables on BigQuery and on DuckDB. | `tests/unit/test_functions.py` compares the JavaScript functions with DuckDB's versions. `tests/functional/test_results.py` compares the results with recorded digests. `tests/functional/test_deploy.py` checks the deploy's statements against a stand-in for BigQuery. On BigQuery itself, `deploy/compare_engines.py` checks staging and `deploy/bigquery_check.py` checks a sandbox. |
<!-- /only -->
<!-- only: bigquery -->
| 4 Cost at scale | A build of 1.27 million records bills 11.1 GB, which costs about $0.06 at the US list price. An update of 9,839 records bills 3.2 GB. | [performance](performance.md#a-run-of-127-million-records) and `tests/performance/test_cost.py` |
<!-- /only -->
<!-- only: pc -->
| 4 Cost at scale | A build of 1.27 million records takes 24.7 seconds on a PC with 16 threads. | [performance](performance.md#a-run-of-127-million-records) |
<!-- /only -->
| 5 Understandability | The repository stays within a budget of files, and no chain of calls is deeper than 10. | `tests/standards/test_code.py` |
| 5 Understandability | The lineage and the table definitions match the code, and this document matches its template. | `tests/standards/test_code.py` and `tests/functional/test_jobs.py` |
<!-- only: pc jenkins -->
| Reliability | A job that fails leaves the run as it found it. | `tests/functional/test_jobs.py`<!-- only: jenkins --> and `tests/functional/test_deploy.py`<!-- /only --> |
<!-- /only -->

## 11. Risks and technical debt

Even with these checks, some things can still go wrong. This chapter lists the known risks, the most serious first,
with the effect of each risk and the measure against it.

| Risk | Effect | Measure |
|---|---|---|
<!-- only: dataform -->
| Dataform's deploy and the Jenkins deploy create the same procedures. | If both deploy to one dataset, the last deploy decides whether a build reads `input_records` (Dataform) or `input` (Jenkins), and whether it uses the repository's column mapping or the secret's. If each deploys to its own dataset (by default, Dataform to the dataset that holds the records and Jenkins to `nayose`), there are two runs, and people's decisions in one run are missing from the other. | Open. The team must decide which of the two deploys to the dataset, or give each its own dataset and decide which run holds people's decisions. |
<!-- /only -->
<!-- only: console -->
| Nothing undoes a job, and nothing prevents two jobs at once. | An update or a decide job that fails halfway leaves its tables half written. Two jobs at once can lose people's decisions. | One person executes one job at a time. A build creates the run again and keeps people's decisions. |
<!-- /only -->
<!-- only: dataform -->
| A Dataform workflow sets no mark and undoes nothing. | The workflow can execute while a Jenkins job is active, and the two can lose people's decisions. A workflow that fails halfway leaves the run half built. | Schedule the workflow apart from the Jenkins jobs. The next workflow builds the run again and keeps people's decisions. |
<!-- /only -->
<!-- only: bigquery -->
| nayose has not yet been executed in a billed project. | Nobody has observed the data changes (DML), the loads, the costs and the quotas there. | <!-- only: console -->Execute the build of the first 100,000 records first, which the console guide calls the smoke run ([console](console.md#the-smoke-run-two-files-in-this-order)).<!-- /only --><!-- only: jenkins -->Execute the smoke test in staging before prod ([operations](operations.md#what-only-a-billed-project-shows)).<!-- /only --> |
<!-- /only -->
| The blocking keys miss a true pair. This happens when no key type surely finds pairs of its kind and the pair misses the key type that nearly always does, when only a block of more than 2,000 records holds the pair, or when the large-block check does not let its block through. | The match table never lists the pair. | The key plan prefers key types that surely find a kind of pair, and the large-block check samples at the lowest kept score (−7), far below any review threshold.<!-- only: pc jenkins --> The sections COVERAGE, KEYS and MISSED of `report.txt` name and count such pairs.<!-- /only --> |
| A run outgrows its model. | An update keeps the u rates that the build measured. A pair's score therefore drifts from the score that a new build would give it, by about k × log₂(1 + growth), where k is the number of comparisons on which the pair agrees exactly. After the run grows by 1%, the drift is 0.014 points per comparison. | Build again once the run has grown by `[fit] rebuild_after`, which is a tenth (0.14 points per comparison).<!-- only: pc jenkins --> `report.txt` says when this is due.<!-- /only --><!-- only: console --> The console scripts do not say when this is due, so the data owner compares the size of the run with its size at the build.<!-- /only --> |
<!-- only: bigquery -->
| JavaScript is slow on BigQuery. | Each statement that calls JavaScript takes 20 to 30 slot-seconds, even when the job is small. | Checks of the lengths and the letter masks skip the calls that cannot pass. |
<!-- /only -->
| A diagram drawn by hand drifts away from the code. | A reader trusts a wrong picture. | The review of each pull request checks the diagrams. Tests check the lineage, the table definitions and that each document matches the template. |

The technical debt is recorded in the code. Each limit that was chosen on purpose carries the comment
`shortcut: <the limit>, <when to raise it>` ([CONTRIBUTING.md](../CONTRIBUTING.md)), and `git grep "shortcut:"` lists
all of them.

## 12. Glossary

This chapter collects the terms that the document defines, in alphabetical order, so that a reader can look each one up.
The [guide](guide.md#words) explains the terms of the method in more depth.

| Term | Meaning |
|---|---|
| batch | A group of new records that an update adds to a run. |
| block | The group of records that share one blocking key. nayose compares only the pairs inside a block. |
| blocking key | A value that nayose builds from a record's fields, for example the phone number. Records that share a blocking key are compared. |
| build | The job that creates a run from all records. |
| candidate pair | Two records in the same block. Only candidate pairs get a score. |
<!-- only: jenkins -->
| clone | A copy of a table as a job found it (`before__<table>`). The job runner restores the table from it when the job fails. |
<!-- /only -->
| column mapping | The file `mapping.sql`, which says which input column holds each field. |
| comparison | The test of how well two records agree on one kind of fact. There are six: name, company name, address, phone number, customer number and birth date. |
| comparison level | The result of a comparison, for example "exact", "one digit off" or "different". |
<!-- only: console -->
| console scripts | The three SQL files in `data/console/` that people paste into the BigQuery console: `deploy.sql`, `run.sql` and `checks.sql`. |
<!-- /only -->
| decide | The job that stores people's decisions and forms the entities again. |
| decision | A person's answer for one pair: `match` or `no_match`, with an optional reason. |
<!-- only: bigquery -->
| deploy | The step that creates or replaces nayose's functions and procedures in a BigQuery dataset. |
<!-- /only -->
| dummy value | A value that far more records share than any one customer could have. nayose treats it as missing. The tables call it a placeholder. |
| DuckDB | A database that works inside the Python process. <!-- only: pc -->nayose uses it on a PC and in the tests.<!-- /only --><!-- only: console -->The tests use it in place of BigQuery.<!-- /only --> |
| entity | The group of records that belong to one customer. Its ID is the smallest record ID among its records. |
| entity table | The table `gold`, which gives each record its entity. |
| execution condition | A comment `-- when: <condition>` above a SQL statement, which says when the statement must execute. |
| field | One fact in a record, such as a name, an address or a phone number. |
| input table | The table that a build or an update reads the records from<!-- only: console -->: `input_records`<!-- /only --><!-- only: pc -->: `input`<!-- /only -->. |
| job | One operation on a run: build, update, match or decide. |
| key plan | The choice of key types for a run: the cheapest set that still finds the pairs worth keeping. |
| key type | One of the 30 ways to build a blocking key. |
| large-block check | The check that compares all pairs of a block of 64 records or more only if a sample of the block holds a pair worth keeping. |
| lineage | The diagram that shows which stage writes and reads each table. |
| link | Step 5: forming the entities from the `match` decisions. |
<!-- only: pc jenkins -->
| lookup | A query that shows which entities a record would join. It changes nothing in the run. |
<!-- /only -->
| lowest kept score | The bar of −7. A run stores every pair that scores −7 or more. |
| m rate | How often two records of one customer agree at a comparison level. |
<!-- only: jenkins -->
| mark | The table `job_running`, which shows that a job is active or that its process died. |
<!-- /only -->
| match | The job that writes the match table. |
| match table | The table `matched`, which lists the open pairs at or above the review threshold for people to decide. |
| method fingerprint | A hash of everything that defines the method, stored in the table `method`. A job refuses a run that a different method built. |
| model | The weights of all comparison levels, and the prior. |
| prior | The starting value of every score. It reflects how rare a true pair is among all pairs. |
<!-- only: bigquery -->
| procedure | A BigQuery stored procedure that executes the stages of a job in order: `build` for a build or an update, `match` or `decide`. |
<!-- /only -->
| record | One row of the customer data. Its ID is in the column `CONT_ID`. |
| review threshold | The lowest score that people choose to review. |
<!-- only: console -->
| run | The set of tables that a build creates and that later jobs read and change, in the dataset that holds the records. |
<!-- /only -->
<!-- only: local -->
| run | The set of tables that a build creates and that later jobs read and change, in a folder on a PC. |
<!-- /only -->
<!-- only: jenkins -->
| run | The set of tables that a build creates and that later jobs read and change, in a BigQuery dataset or in a folder on a PC. |
<!-- /only -->
<!-- only: console -->
| run summary | The counts of records, pairs and entities after a build or an update, in the temporary table `report_counts`. |
<!-- /only -->
| score | The sum of a pair's weights and the prior, as a log₂ of the odds that the two records belong to one customer. The tables call it `points`. |
| setup | One of the four ways to operate nayose. The first paragraph of this document names them. |
| stage | One SQL file in `nayose/sql/`. A job executes its stages in a fixed order. |
| strict rule | One of 12 conditions that keep a pair whatever its score, because the two records share strong evidence. |
| training sample | The 125,000 records on which a build learns the m rates. |
| u rate | How often two records of different customers agree at a comparison level by chance. |
| update | The job that adds a batch to a run. It keeps the weights of the build. |
| weight | How much one comparison level raises or lowers a pair's score. The tables call it `bits`. |
