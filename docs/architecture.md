[← README](../README.md) · [Guide](guide.md) · [Data](data.md)

# Architecture

This document describes the setup **BigQuery only** (`bigquery`), which is in use today. nayose has three other setups: `local`, `local-bigquery-jenkins` and `local-bigquery-dataform-jenkins`. All four documents come from one template, [architecture.template.md](architecture.template.md). To change this document, edit the template and then execute `python scripts/design.py bigquery`.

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
The [guide](guide.md) explains each step in more detail, with numbers.

### Where nayose operates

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

### Quality goals

The design must achieve five quality goals, in this order. Chapter 4 explains how the design reaches each goal, and
chapter 10 explains how each goal is measured.

| # | Goal | What the goal means for nayose |
|---|---|---|
| 1 | Correctness | A higher score means a more likely match, and no record joins another record without a person's decision. |
| 2 | Privacy | The records never leave BigQuery. Every step happens there, including the learning of the weights. |
| 3 | Reproducibility | The same SQL gives the same tables on BigQuery and on DuckDB, the database that the tests use in place of BigQuery. Each run records which version of the method built it. |
| 4 | Cost at scale | A run of a few million records costs little, measured in the bytes that BigQuery bills. |
| 5 | Understandability | Each stage is one SQL file that reads from top to bottom, and the code has few files and short chains of calls. |

### Stakeholders

Several groups of people depend on nayose, and each group expects something different from it.

| Role | What the role expects |
|---|---|
| Data owner | To build and update runs by pasting the console scripts, and to receive each record's entity in the table `gold`. |
| Reviewer | To read the pairs to decide, the most likely pair first, with the two records side by side. |
| Developer | To change the SQL or `config.toml`, to measure the effect of a change on generated records, and to deliver the change through a pull request. |

## 2. Constraints

The five steps of chapter 1 must work within limits that the team cannot change. This chapter lists these limits and
the reason for each one.

| Constraint | Reason |
|---|---|
| Every step happens inside BigQuery, including the learning of the weights. | The records must not leave BigQuery. |
| A Python function that BigQuery executes uses only the standard library of Python 3.11. | BigQuery receives the source code of a Python function as one text, without packages. |
| People need only a web browser and two roles: *BigQuery User* on the project and *BigQuery Data Editor* on the dataset. | People operate nayose by hand, without Python, Terraform or a service account. |
| The method is one SQL text in BigQuery's dialect, and DuckDB can execute it too. | CI tests the method without BigQuery. |
| The repository holds no project ID, no company name and no record. | The repository is public, so `YOUR_PROJECT` stands for the project ID. |
| No pair of records comes with a known answer. | The customer data holds no labels, so nayose must learn its weights without them. |
| The code follows the rules of [CONTRIBUTING.md](../CONTRIBUTING.md). | The rules keep the code easy to read: one file per stage, a name for every limit, a fixed number of files and tests by kind. |

## 3. Context and scope

Within these limits, nayose exchanges data with people and with other systems. This chapter treats nayose as one box
and shows who sends what into it and who receives what from it.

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

## 4. Solution strategy

Chapter 1 set five quality goals. This chapter states the main approach that reaches each goal, and the later chapters
show the details.

For correctness, nayose scores each pair with a Fellegi–Sunter model, which weighs how the fields of two records agree.
People decide every match, and the entities follow from their decisions alone.

For privacy, every step happens inside BigQuery. The stages are SQL, and BigQuery itself executes the JavaScript and
Python functions that do the work that SQL cannot express simply.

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

### Components of the method

Wherever nayose executes, the method is the same SQL, so its components are the same in every setup. A job first
executes `functions.sql`, which defines the SQL functions that the stages call, and then executes its stages in a fixed
order. Each stage passes its results to the next stage in tables, and the header of each stage file lists the tables
that the stage reads and writes. The table below lists the stages in the order of a build and names the step of
chapter 1 that each stage performs. [Data](data.md#the-runs-tables) gives the columns of each table.

| Stage | File | Step | Executed by | What the stage writes |
|---|---|---|---|---|
| Standardize | `records.sql`, which reads the input through `mapping.sql` | 1 | build, update | `records` with one row per standardized record, `set_aside` with the rows that nayose cannot use, and `placeholders` with the dummy values |
| Learn | `fit.sql` | 3 | build | `model` with the weight of each comparison level, and `fit` with the prior and the facts of the learning |
| Score | `score.sql` | 2 and 3 | build and update | `scored` with the kept pairs and their scores, and the key index (`every_key` and `rule_keys`) |
| Link | `decide.sql` | 5 | build, update and decide | `decisions` with people's decisions, and `gold` with each record's entity |
| Count | `report.sql` | none | build and update | the counts of the run in temporary tables such as `report_counts` |
| List | `match.sql` | 4 | match | `matched` with the open pairs at or above the review threshold, highest score first |

Some work is hard to express in SQL, so the stages call functions for it. These functions compute the string
distances, learn the model (`fit_model`), choose the key plan (`plan_keys`) and link the records into entities
(`entities_of`).
On BigQuery, the Levenshtein distance is BigQuery's own function `EDIT_DISTANCE`, and the other string distances are
JavaScript functions (`comparisons.js`). The other three functions are Python functions, and each one holds the whole
source of its module.

### Components of the Python package


On BigQuery, the package does not execute the jobs. Instead, it creates the objects that execute them: the deploy turns
each job's stages into one BigQuery procedure, and each function into a BigQuery function. The method component reads
the stage files and the values, the procedures component combines each job's statements with the sources of the
functions, and the deploy receives the resulting `CREATE` statements.
For the SQL files in `data/console/`, `deploy/deploy.py --sql` writes these statements into
`data/console/deploy.sql`, and a test checks that this file matches the code.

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
  deploy -->|"Writes the statements [--sql]"| sql[("deploy.sql [Component: SQL]<br/>in data/console/")]
```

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
   `run.sql` shows these counts as the **run summary**. They are in the temporary table `report_counts`, which exists
   only until the script ends.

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

In the console, the match job is `CALL match(threshold)`. The reviewer downloads the match table as a CSV file, and the
data owner uploads the filled-in file as the table `given` and then executes `CALL decide()`
([console](console.md#after-the-smoke-run-review-decisions-and-new-records)).
The match table leaves out the pairs whose latest decision is `no_match` and the pairs whose records are already one
entity. The decide job refuses a file with errors and says what to fix ([data](data.md#peoples-decisions)). Because the
match table never lists a pair whose records are already one entity, a person who wants to separate such records gives
a `no_match` for the pair in a file of its own. That `no_match` separates only the records that this pair alone
connected.

### An update

New records arrive after the build. A new build would learn the weights again and score every pair again, so an update
adds the batch to the existing run instead. It executes the stages of a build except the learn stage, and each stage
does less work.
In the console, the data owner replaces the rows of `input_records` with the batch and then executes
`CALL build(FALSE)`.

The standardize stage adds the batch to the records of the run. It sets aside a record whose ID is already in the run,
so a batch that arrives twice adds nothing the second time. The stage counts the dummy values again over all records,
and it standardizes again each record that holds a new dummy value. The learn stage does not execute. The update keeps
the build's weights. It adjusts the prior to the new size of the run, and the score stage counts the names again,
because the weight of the same name depends on how many records hold it. Pairs that were scored earlier keep their
scores. The score stage adds the blocking keys of
the batch and of the standardized-again records to the key index, and it scores only the pairs that involve one of
these records. A record that is standardized again first loses its old pairs from `scored`. Finally, the link stage
forms the entities again.

### How a job is executed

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

## 7. Deployment view

The containers of chapter 5 need a place to execute. This chapter shows the **nodes**, the machines and services that
each container is installed on, and the environments that nayose uses.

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
In `data/console/deploy.sql`, the build reads `input_records` instead of `input`.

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
On BigQuery, the deploy writes the values and the column mapping into the procedures. A change therefore reaches a
dataset only with a new deploy.

A build stores the **method fingerprint** in the table `method`. The fingerprint is a hash of the stage files and the
column mapping without their comments, of the values as the stages read them, and of the functions. A job refuses to
change a run that a different method built, so all runs with the same fingerprint were built by the same method.

### One SQL text for two databases

BigQuery executes the SQL as it is written, in one session per job, so the temporary tables disappear when the job
ends. The deploy turns the SQL into three procedures, `build(new_run)`, `match(threshold)` and `decide()`. Each
procedure holds the statements of its stages in order, and it declares the column mapping and the values at its top. A
procedure has no default dataset, so the deploy adds the dataset's name to each table of the run and to each function.
BigQuery reads a bare name as a table before it reads it as a column. So the SQL never reads a column by a bare name
where a table of the same name is in scope, and `tests/standards/test_code.py` checks this.

Some statements are needed only in some situations. Such a statement has an **execution condition** in the comment
above it: `-- when: <condition>`, a SQL condition on the job's values and tables.
On BigQuery, the deploy wraps the statement in `IF … THEN … END IF`, because BigQuery bills the data that a statement
reads, whatever the statement returns. The deploy decides a condition that depends on fixed values alone, and a
condition that several statements share is evaluated once.

CI executes the same SQL on DuckDB after the library sqlglot translates it, and the tests hold the two databases to the
same results (chapter 10). A SQL form whose translation would give a different result is refused by name, with a hint
on what to write instead.

### Security and privacy

The customer records are personal data, so the design limits where they go and who can reach them.

| Concern | Measure |
|---|---|
| Where the records are | Every step happens inside BigQuery, in the dataset that holds the records. The Python and JavaScript code also executes there, as functions. |
| Who has access | Each person uses their own roles: *BigQuery User* on the project and *BigQuery Data Editor* on the dataset. |
| The source tables | nayose reads the source tables and never writes to them. None of its tables has the name of a source table. |
| The repository | The repository holds no record and no project ID. |

### Monitoring

Nobody watches a job while it executes, so each job leaves evidence of what it did. The table lists where to look.

| To see | Where to look |
|---|---|
| What a build did | The results of `run.sql`: the run summary (the temporary table `report_counts`) and the size of the training sample (`fit`) |
| Whether a finished run is sound | The results of `checks.sql`. A sound run returns no rows from any check. |
| What a job cost | *Bytes billed* under *Job information* of the job |

### Errors and undo

When a statement fails, the script stops and says what is wrong. The statements before it keep their effect, and
nothing undoes them. A build creates every table of the run again except people's decisions, which it keeps. So
executing `run.sql` again repairs a build that failed. An
update or a decide job that fails halfway cannot be repaired in this way, and chapter 11 lists this risk.

## 9. Architecture decisions

The structure that chapters 5 to 8 describe follows from a few decisions. This chapter lists each decision with its
reason and its cost. The source is the pull request, the commit or the file that records the decision. A decision keeps
its number in the document of every setup, so the document of a setup that lacks a decision skips its number.

| # | Decision | Reason | Cost | Source |
|---|---|---|---|---|
| 1 | Every job executes on BigQuery, and BigQuery learns its own model. Python functions (UDFs) do the work that SQL cannot express simply: the model, the key plan and the entities. | The records stay in BigQuery, and nothing else needs to be operated. | A Python function takes 13 to 15 seconds to start. | f753e2c |
| 2 | The SQL is written in one dialect, BigQuery's. DuckDB executes a translation of it in CI. | There is one method, and it is tested without BigQuery. | SQL forms that DuckDB would answer differently are refused (`AVOID`) or rewritten. | `nayose/engines.py` |
| 3 | nayose installs itself in the dataset that holds the records, and it keeps its run there. | No dataset needs to be created, and the roles of only one dataset need to be granted. | nayose's tables sit next to the source tables. nayose never writes to a source table, and none of its tables has the name of one. | #295 |
| 4 | A table that is read by one column is clustered by that column. No table is partitioned or has a search index, and the cost tuning of the update was reverted. | The run is read by ID or by key, never by date. BigQuery does not fill a search index on a table smaller than 10 GB. At a few million records, the cost tuning did not pay for its complexity. | An update reads the whole key index. | #299, #301, 01a325c |
| 5 | A run keeps every pair that scores −7 or more (`keep_from`), and the large-block check uses the same bar (`search_floor`). | The run keeps the pairs that could belong to one customer, and people choose their review threshold later. | The run stores more pairs than people review. | #282 |
| 6 | The model is learned without labels, and no records are joined without a person's decision. | There are no labels, and a wrong join costs far more than a missed one. | People must review every match. | [guide](guide.md#the-task) |
| 8 | The folder `data/console/` holds the SQL that people paste: `deploy.sql`, `run.sql` and `checks.sql`. | People can operate nayose without Python. | `deploy.sql` is generated (`deploy/deploy.py --sql`), and a test checks that it matches the code. | #311 |
| 9 | The Levenshtein distance is BigQuery's own `EDIT_DISTANCE`. The other distances (Jaro–Winkler, Damerau–Levenshtein and Hamming) are JavaScript functions in `comparisons.js`. | `EDIT_DISTANCE` is the only string distance that BigQuery has. | A statement that calls JavaScript takes 20 to 30 slot-seconds. Checks of the lengths and the letter masks skip the calls that cannot pass. | `nayose/engines.py` |
| 10 | The column `CONT_ID` is a record's ID. The customer number (CIF) is evidence, never an ID. | CIF numbers are incomplete, and one customer often has several. | No strict rule pairs records on the customer number alone. Each rule also needs a name, a company name or a phone number. | `score.sql` |

## 10. Quality requirements

Chapter 1 set the quality goals, and chapter 4 explained how the design reaches them. This chapter states how each goal
is checked: a scenario that must hold, and the test or the measurement that checks it.

| Goal | Scenario | Checked by |
|---|---|---|
| 1 Correctness | After any job, the decisions and the entities of the run agree with each other. | `data/console/checks.sql`, which CI executes on runs that it breaks on purpose (`tests/functional/test_console.py`) |
| 2 Privacy | What a job reports holds no value of a record. | `tests/functional/test_report.py` |
| 3 Reproducibility | The same input gives the same tables on BigQuery and on DuckDB. | `tests/unit/test_functions.py` compares the JavaScript functions with DuckDB's versions. `tests/functional/test_results.py` compares the results with recorded digests. `tests/functional/test_deploy.py` checks the deploy's statements against a stand-in for BigQuery. On BigQuery itself, `deploy/bigquery_check.py` checks a sandbox. |
| 4 Cost at scale | A build of 1.27 million records bills 11.1 GB, which costs about $0.06 at the US list price. An update of 9,839 records bills 3.2 GB. | [performance](performance.md#a-run-of-127-million-records) and `tests/performance/test_cost.py` |
| 5 Understandability | The repository stays within a budget of files, and no chain of calls is deeper than 10. | `tests/standards/test_code.py` |
| 5 Understandability | The lineage and the table definitions match the code, and this document matches its template. | `tests/standards/test_code.py` and `tests/functional/test_jobs.py` |

## 11. Risks and technical debt

Even with these checks, some things can still go wrong. This chapter lists the known risks, the most serious first,
with the effect of each risk and the measure against it.

| Risk | Effect | Measure |
|---|---|---|
| Nothing undoes a job, and nothing prevents two jobs at once. | An update or a decide job that fails halfway leaves its tables half written. Two jobs at once can lose people's decisions. | One person executes one job at a time. A build creates the run again and keeps people's decisions. |
| nayose has not yet been executed in a billed project. | Nobody has observed the data changes (DML), the loads, the costs and the quotas there. | Execute the build of the first 100,000 records first, which the console guide calls the smoke run ([console](console.md#the-smoke-run-two-files-in-this-order)). |
| The blocking keys miss a true pair. This happens when no key type surely finds pairs of its kind and the pair misses the key type that nearly always does, when only a block of more than 2,000 records holds the pair, or when the large-block check does not let its block through. | The match table never lists the pair. | The key plan prefers key types that surely find a kind of pair, and the large-block check samples at the lowest kept score (−7), far below any review threshold. |
| A run outgrows its model. | An update keeps the u rates that the build measured. A pair's score therefore drifts from the score that a new build would give it, by about k × log₂(1 + growth), where k is the number of comparisons on which the pair agrees exactly. After the run grows by 1%, the drift is 0.014 points per comparison. | Build again once the run has grown by `[fit] rebuild_after`, which is a tenth (0.14 points per comparison). The console scripts do not say when this is due, so the data owner compares the size of the run with its size at the build. |
| JavaScript is slow on BigQuery. | Each statement that calls JavaScript takes 20 to 30 slot-seconds, even when the job is small. | Checks of the lengths and the letter masks skip the calls that cannot pass. |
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
| column mapping | The file `mapping.sql`, which says which input column holds each field. |
| comparison | The test of how well two records agree on one kind of fact. There are six: name, company name, address, phone number, customer number and birth date. |
| comparison level | The result of a comparison, for example "exact", "one digit off" or "different". |
| console scripts | The three SQL files in `data/console/` that people paste into the BigQuery console: `deploy.sql`, `run.sql` and `checks.sql`. |
| decide | The job that stores people's decisions and forms the entities again. |
| decision | A person's answer for one pair: `match` or `no_match`, with an optional reason. |
| deploy | The step that creates or replaces nayose's functions and procedures in a BigQuery dataset. |
| dummy value | A value that far more records share than any one customer could have. nayose treats it as missing. The tables call it a placeholder. |
| DuckDB | A database that works inside the Python process. The tests use it in place of BigQuery. |
| entity | The group of records that belong to one customer. Its ID is the smallest record ID among its records. |
| entity table | The table `gold`, which gives each record its entity. |
| execution condition | A comment `-- when: <condition>` above a SQL statement, which says when the statement must execute. |
| field | One fact in a record, such as a name, an address or a phone number. |
| input table | The table that a build or an update reads the records from: `input_records`. |
| job | One operation on a run: build, update, match or decide. |
| key plan | The choice of key types for a run: the cheapest set that still finds the pairs worth keeping. |
| key type | One of the 30 ways to build a blocking key. |
| large-block check | The check that compares all pairs of a block of 64 records or more only if a sample of the block holds a pair worth keeping. |
| lineage | The diagram that shows which stage writes and reads each table. |
| link | Step 5: forming the entities from the `match` decisions. |
| lowest kept score | The bar of −7. A run stores every pair that scores −7 or more. |
| m rate | How often two records of one customer agree at a comparison level. |
| match | The job that writes the match table. |
| match table | The table `matched`, which lists the open pairs at or above the review threshold for people to decide. |
| method fingerprint | A hash of everything that defines the method, stored in the table `method`. A job refuses a run that a different method built. |
| model | The weights of all comparison levels, and the prior. |
| prior | The starting value of every score. It reflects how rare a true pair is among all pairs. |
| procedure | A BigQuery stored procedure that executes the stages of a job in order: `build` for a build or an update, `match` or `decide`. |
| record | One row of the customer data. Its ID is in the column `CONT_ID`. |
| review threshold | The lowest score that people choose to review. |
| run | The set of tables that a build creates and that later jobs read and change, in the dataset that holds the records. |
| run summary | The counts of records, pairs and entities after a build or an update, in the temporary table `report_counts`. |
| score | The sum of a pair's weights and the prior, as a log₂ of the odds that the two records belong to one customer. The tables call it `points`. |
| setup | One of the four ways to operate nayose. The first paragraph of this document names them. |
| stage | One SQL file in `nayose/sql/`. A job executes its stages in a fixed order. |
| strict rule | One of 12 conditions that keep a pair whatever its score, because the two records share strong evidence. |
| training sample | The 125,000 records on which a build learns the m rates. |
| u rate | How often two records of different customers agree at a comparison level by chance. |
| update | The job that adds a batch to a run. It keeps the weights of the build. |
| weight | How much one comparison level raises or lowers a pair's score. The tables call it `bits`. |
