# nayose: entity resolution for Japanese customer records

nayose finds the customer records that belong to one person or one company. This page is for everyone who works with
nayose. It says why nayose processes personal data, how it finds the records of one customer and which data it keeps.

## Purpose

Why does nayose need personal data to find the records of one customer? No single fact links all the records of one
customer, so nayose must compare the facts that describe the customer. A **record** is one row of the customer data,
and the column `CONT_ID` holds its ID. One customer often has several records, which can write one fact in different
ways. A record can also hold no customer number (CIF number) or several.

A **field** is one fact in a record. nayose compares five kinds of field: names in katakana, addresses, phone numbers,
customer numbers and birth dates. The records of one customer form an **entity**, which is the person or company
behind them.

nayose has four **setups**, which are ways to operate it, and two of them are in use. The **BigQuery setup** processes
these data inside BigQuery, in the dataset that holds the customer data. The **PC setup** processes them on a PC, from a
file that holds a copy of the customer data. In both, nayose never changes the customer data, and it joins two records
only when a person decides so.

## How nayose processes the data

How do the data move from the customer data to the entities? Both setups execute the same SQL, so they take the same
steps. Each step writes its result as a table, and these tables form a **run**. The two setups differ in where the
records come from and where the run is.

In the BigQuery setup, a user executes three SQL files, the **console scripts**, in the BigQuery console. The BigQuery
console is the web page of Google Cloud where people write and execute SQL. Every step then executes inside the BigQuery
dataset that holds the customer data, and the run stays in that dataset. The diagram shows this setup.

```mermaid
---
title: "Data-flow diagram: how nayose processes the data in BigQuery"
---
flowchart LR
  subgraph dataset ["BigQuery dataset that holds the customer data"]
    source[("Customer data<br/>the source tables ext_tbl_…")]
    copy["Copy<br/>input_records: the source columns"]
    clean["1 Standardize<br/>records: the standardized fields"]
    pairs["2 and 3 Find and score pairs<br/>scored_pairs: record IDs and scores"]
    review["4 Review<br/>open_pairs: both records of each open pair"]
    join["5 Link<br/>entities: each record's entity"]
  end
  user(["User [Person]<br/>decides each pair"])
  source -->|"Provides the source columns"| copy
  copy -->|"Passes each record"| clean
  clean -->|"Passes the standardized records"| pairs
  pairs -->|"Passes the scored pairs"| review
  review -->|"Shows the open pairs in the BigQuery console"| user
  user -->|"Loads the decisions into new_decisions"| join
```

In the PC setup, a user starts each job on a PC, in a page of the browser or with a command. The records come from a
Parquet file, which has one row per record. DuckDB, a database that works inside the Python process, executes the SQL.
The run stays in a folder on that PC, the **run folder**. The open pairs and people's decisions are Parquet files too.

In BigQuery, `run.sql` first copies the source columns of each record into the table `input_records`. On a PC, nayose
reads the file where it is. Then five steps follow, and they need no examples of known matches.

1. **Standardize.** nayose writes each value in one form, so that one fact written in two ways compares equal. It
   treats a **dummy value**, which far more records share than one customer could, as missing. The table `records`
   holds the standardized fields.

   ```text
   for each record:
       if it has no ID, its ID is already in the run, or another row gives its ID with other fields:
           set the record aside in set_aside, with the reason, and skip it
       for each field, apply the field's own chain of steps, for example:
           apply Unicode NFKC, so that full-width and half-width characters are equal
           write hiragana as katakana, and voiced or small kana as plain kana
           remove spaces, and the hyphens and brackets between digits, as in 03-1234-5678
           remove a legal form, such as 株式会社, from a company name
   for each value that at least 64 records hold, and that passes the other tests of a dummy value:
       read the value as missing in every record
   write each record that is not set aside to records
   ```

2. **Find candidate pairs.** One million records make 500 billion pairs, which is too many to compare. So nayose
   compares only the records that share a **blocking key**, such as a phone number. The records that share a key form
   a **block**, and the pairs of a block are the **candidate pairs**.

   ```text
   for each kind of blocking key that nayose uses, such as the phone number or the given name with the postal code:
       build the key of each record
   group the records that share a key into a block
   for each block:
       if it holds 64 records or more:
           score a sample of 64 of its records first
           skip the block if no sampled pair reaches 4 points, or if it holds more than 2,000 records
       list each pair of the block as a candidate pair, once
   ```

3. **Score.** The **score** of a candidate pair adds up how much the agreement of each field counts. nayose learns these
   weights from the records, and the table `model` holds only the weights. A **strict rule**, such as the same customer
   number and a close name, keeps a pair whatever its score. The table `scored_pairs` holds the two record IDs and the
   score of each pair that nayose keeps. The comparisons measure how similar two texts are with the Jaro–Winkler
   similarity and the Levenshtein, Damerau–Levenshtein and Hamming distances. These text similarity algorithms are not
   final yet.

   ```text
   for each candidate pair, and each pair that a strict rule finds:
       score = the prior, which reflects how rare a true pair is
       for each comparison: name, company name, address, phone number, customer number and birth date:
           find how closely the two records agree, such as "the same" or "one digit apart"
           add the weight of that agreement to the score
           (a shared name weighs more when fewer records hold it)
       if score >= 4, or a strict rule finds the pair:
           keep the pair in scored_pairs, with its score
   ```

4. **Review.** People choose a **review threshold**, and nayose lists the **open pairs** at or above it in the table
   `open_pairs`, with the values of both records. An open pair is a pair whose records are not one entity yet and that
   nobody has called `no_match`. People look at the pairs and decide each one, as `match` or `no_match`. In BigQuery,
   they load their decisions from a CSV file into the table `new_decisions`.

   ```text
   for each pair of scored_pairs whose score >= the review threshold:
       skip the pair if its records are one entity already, or if its latest decision is no_match
       write the pair to open_pairs, with both records' fields side by side and how they agree
   people fill in match or no_match for each pair that they decide
   ```

5. **Link.** nayose stores the decisions, and the records that `match` decisions connect form one entity. The table
   `entities` holds each record's ID and the ID of its entity. In BigQuery, the user then drops the table
   `new_decisions`.

nayose never joins two records by itself, because only a `match` decision links them. The numbers 64, 2,000 and 4
are settings in `nayose/config.toml`.

## Personal data

Which personal data does nayose read, and where does it keep them? Both setups read the source columns below, and each
one keeps the data where it processes them:

- **In BigQuery,** nayose reads the external tables `ext_tbl_…`. It processes them inside BigQuery, in the dataset
  `cif_dm_masked_data` of the project `aig-sonpo-data-x`. The dataset is in the region asia-northeast1, which is Tokyo
  ([BigQuery locations](https://cloud.google.com/bigquery/docs/locations)). The functions that nayose writes in Python
  and JavaScript execute inside BigQuery too.
- **On a PC,** nayose reads a Parquet file that holds a copy of the customer data. It processes the records on that PC,
  and it sends them nowhere. It keeps them in the run folder and, while a job works, in temporary files of DuckDB.

| Field | Source columns |
|---|---|
| Record ID | `CONT_ID` |
| Name in katakana, of a person or a company | `FULL_NAME_KANA`, `LAST_NAME_KANA`, `GIVEN_NAME_KANA`, `O_PERSON_NAME_KANA`, `NYS_CNV_P_NAME_KANA`, `NYS_CNV_O_NAME_KANA`, `ORG_NAME_KANA`, `PERSON_ORG_CODE` |
| Address | `STD_ADDRESS`, `ORIGINAL_ADDRESS`, `POST_CD`, `POST_CD_KANA`, `SOURCE_ADDR_CD` |
| Phone number | `PHONE_NUM` |
| Customer number | `CIF_ID` |
| Birth date | `BIRTH_DT`, as a date without a time |

nayose identifies each record by `CONT_ID`. It compares the other fields and builds blocking keys from them.
`PERSON_ORG_CODE` says whether a name is a person's or a company's. The customer number is evidence only, and never a
record's ID.

On a PC, the GUI also shows the policies and claims of a record: `POLICY_NO`, `INCEPTION_DATE`, `EXPIRATION_DATE`,
`PROD_TP_CD`, `STRUCTURE_NM_2LNG`, `CONTRACT_ST_TP_CD`, `NEW_RENEW`, `CLAIM_NO`, `LOSS_DT` and `PRODUCT_1_CD`. nayose
doesn't compare them. It reads them from the Parquet file each time it shows a record. The file `sources.json` of the
run folder holds the path of that Parquet file.

nayose never writes to the source tables or to the Parquet file, and none of its tables has the name of a source table.
The tables below hold values of these fields. The tables `blocking_keys`, `chosen_keys`, `scored_pairs`, `model`, `fit`
and `method` hold at most record IDs, hashes, scores and counts. `report` is a temporary table, which disappears
when the session that made it ends.

| Table | What it holds |
|---|---|
| `input_records` | It holds one row per record, with the source columns above. A console script copies them into it. |
| `records` and its views `compared` and `run_facts` | They hold the standardized fields of each record. |
| `set_aside` | It holds the rows that nayose cannot use, as given. |
| `dummy_values` | It holds the dummy values of each field. |
| `name_counts` | It holds each personal name, with the number of records that hold it. |
| `open_pairs` | It holds both records of each open pair, side by side. |
| `new_decisions`, `decisions` | They hold record IDs, people's decisions and their reasons. |
| `entities` | It holds each record's ID and the ID of its entity. |

On a PC, the file `run.duckdb` of the run folder holds the same tables, apart from `input_records`, `new_decisions` and
`open_pairs`. There, `set_aside` holds every column of the Parquet file, even the columns that nayose does not read. The
open pairs are Parquet files in the folder `matched/` of the run folder. A match works on a copy of `run.duckdb` in the
PC's temporary folder, and it deletes the copy when it ends. On Windows, the lookup command does so too. The page keeps
the answers that a person has not applied yet in `answers.parquet`, and only that PC can open the page.

In BigQuery, each table stays in the dataset until the user executes `run.sql` again. That creates every table anew, but
it keeps people's decisions. When the user adds new records, they replace the rows of `input_records`. On a PC, the run
folder stays until the user deletes it, and a new build replaces `run.duckdb` but keeps people's decisions.

Each person reaches the tables in BigQuery with their own roles: *BigQuery User* on the project and *BigQuery Data
Editor* on the dataset. On a PC, whoever can open the run folder can read them. The repository holds no customer record.
Its file `nayose/config.toml` names the project, the dataset and the source columns.

## Setups

Which setups are there, and which page serves each? The method is BigQuery SQL, with one file per stage in
`nayose/sql/`. BigQuery executes the SQL as it is written, and DuckDB executes it after sqlglot translates it. So a run
is a set of tables in a BigQuery dataset or in a DuckDB file.

| Setup | How the jobs start | Status | Page |
|---|---|---|---|
| BigQuery console | A user pastes the SQL files of `data/console/` into the BigQuery console. | In use | [Console guide](docs/console.md) |
| PC | A user opens the GUI on a PC, or runs `python -m nayose` there, and DuckDB executes the SQL. | In use | [Operations](docs/operations.md#running-on-a-pc) |
| Jenkins | Jenkins deploys nayose to BigQuery and runs each job that a user starts. | Planned | [Operations](docs/operations.md) |
| Dataform | A Dataform workflow executes the SQL files of `data/console/`. | Planned | [Dataform guide](docs/dataform.md) |

The code of every setup is in this repository. Each setup has its own design document, which
`python scripts/design.py SETUP` writes. The repository holds the design document of the BigQuery setup,
[architecture.md](docs/architecture.md).

## Which page to read

Which page answers your question? Each page serves one need. A how-to guide gives the steps of a task, a reference
lists facts to look up, and an explanation says how something works and why.

| To | Read | Kind |
|---|---|---|
| operate nayose in the BigQuery console, and review and decide pairs | [Console guide](docs/console.md) | How-to guide |
| understand how nayose matches records, and why it works this way | [Guide](docs/guide.md) | Explanation |
| know what a word means, how the objects belong together and which states they have | [Domain](docs/domain.md) | Reference |
| look up the input's columns, the tables of a run or the format of the decisions | [Data](docs/data.md) | Reference |
| look up how each job's work grows, and what more BigQuery slots shorten | [Performance](docs/performance.md) | Reference |
| see the quality that nayose reaches on generated records | [Benchmark](reports/benchmark.md) | Reference |
| understand how nayose is built and why | [Architecture](docs/architecture.md) | Explanation |
| try nayose on generated records, find a file, or change the method or the code | [CONTRIBUTING.md](CONTRIBUTING.md) | How-to guide |
| set up the planned Jenkins setup, or operate nayose on a PC | [Operations](docs/operations.md) | How-to guide |
| set up the planned Dataform setup | [Dataform guide](docs/dataform.md) | How-to guide |
| know where the names and addresses of the generated records come from | [Sources](data/reference/SOURCES.md) | Reference |
