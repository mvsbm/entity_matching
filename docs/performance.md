[← README](../README.md) · [Guide](guide.md) · [Architecture](architecture.md)

# Performance

This reference is for users who plan the BigQuery resources of nayose, and for developers who change the SQL. It says
how the work of each stage grows with the records, and which part of that work more slots can shorten. It gives no
bytes, seconds or prices. Those depend on the keys and the pairs that the real records make, and generated records
make other keys and pairs.

## How the work grows

How much work does each stage do? The second table gives it in big-O notation, with the symbols of the first table.

| Symbol | Meaning |
|---|---|
| N, Δ | the records of the run, and those of the batch (in a build, Δ = N) |
| n | the records that the model is learned on (`[fit] fit_records`) |
| S | the pairs that u is sampled on (`[fit] u_max_pairs`) |
| L | the characters in a name or an address |
| K | the comparisons of a pair: name, company, address, phone, CIF number and birth date |
| F | the fields |
| G | the keys of one record: one per generator, and L + 1 per deletion generator |
| b | the pairs that one record's keys list |
| C, C_Δ | the candidate pairs, and those that touch the batch |
| P_em | the pairs that EM learns from: the sample's pairs that share a phone, an address, a birth date or a name |
| D, P | the match decisions of people, and the pairs that a match table holds |
| R | the passes that link the entities: at most one more than the longest of the shortest paths between two records of one entity, in pairs decided a match |
| p | the slots that a statement gets |

| Stage | Grows like | Why |
|---|---|---|
| records | O(Δ·L) + O(N) | Each new record is standardized, and placeholders are counted over the whole run. |
| fit | O(n + P_em·K) + O(N + S·K) | EM learns on a sample of fixed size. u is counted on the file, or on a sample of pairs. |
| score | O(Δ·b + C_Δ·K·L²) + O(N·G) | The batch's blocks are joined, and their pairs are compared. The whole key index is read. |
| decide | O(R·D) + O(N) | The match decisions are linked into entities, pass by pass, and then every record is placed. |
| match | O(C + P·F) | The scored pairs are read, and those kept are joined to their records. |
| lookup | O(G + b·K·L²) | One record's keys find the records of its blocks, and each of those is compared with it. |
| report | O(N·F) + O(C) | Each field's fill is counted, and so are the pairs of each band of points. |

## What more slots shorten

A **slot** is a unit of compute in BigQuery. BigQuery splits a statement into stages, and it spreads the units of work
of a stage over the slots that it has ([slots](https://cloud.google.com/bigquery/docs/slots)). So with p slots, the
work that the slots share takes at best 1/p of the time that one slot would take. Three parts of a job don't get
shorter with more slots:

- **The wait of each statement.** A job runs its statements one after another, and each statement waits to be
  scheduled. On a BigQuery sandbox, this wait made up most of the time of a job on few records (commit 9741707).
- **The start of a Python function.** A Python function takes time to start, whatever its input (commit 9741707).
- **The work of one call.** Each Python function is called once, on one row that holds its whole input. So one worker
  does that work.

| Stage | Work that the slots share | Work of one call | Time with p slots |
|---|---|---|---|
| records | All of the work. | None. | O((Δ·L + N) / p) |
| fit | The sample, the pairs and the counts of their levels. | `fit_model` runs EM on the counts of each pattern of levels. That number doesn't grow with the records. | O((n + P_em·K + N + S·K) / p), plus a part that doesn't grow |
| score | The keys, the blocks, the candidate pairs and their comparisons. | `plan_keys` chooses keys from the model's levels and the generators. Their number doesn't grow with the records. | O((Δ·b + C_Δ·K·L² + N·G) / p), plus a part that doesn't grow |
| decide | Linking the match decisions, and placing every record. | None. | O((R·D + N) / p), plus the wait of each of the R passes |
| match | Reading the pairs, and joining them to their records. | None. | O((C + P·F) / p) |
| report | All of the work. | None. | O((N·F + C) / p) |

So the slots share the work that grows with the records and the pairs. Each pass of the linking is a statement of
its own, so each pass also waits to be scheduled.

The match job leaves its table unsorted. Google advises against a sort of a very large result without a `LIMIT`,
because the query can fail with *Resources exceeded*
([compute](https://cloud.google.com/bigquery/docs/best-practices-performance-compute)). So whatever reads the table
sorts it: `run.sql` sorts it with a `LIMIT`, and on a PC the match job sorts the file that it writes.

How does a project get more slots? With on-demand pricing, BigQuery chooses how many slots a query uses, up to a limit
per project, and nobody can add more. With capacity pricing, a reservation sets the slots: a baseline that is always
there, and a maximum up to which autoscaling adds slots ([slots](https://cloud.google.com/bigquery/docs/slots)).
Running two jobs at once is no way to go faster, because two jobs at once can lose people's decisions
([console](console.md#run-one-job-at-a-time)).

## What a job bills

On-demand pricing bills the data in the columns that each statement reads
([pricing](https://cloud.google.com/bigquery/pricing)). So more slots change the time of a job, but not its bill. A
statement's bytes grow with the tables that it reads, not with the work that it does. For example, an update reads the
whole key index, O(N·G), even for a small batch. Capacity pricing bills the slots of the reservation over time instead.
There, each statement that calls the JavaScript comparisons uses slot time, even when it compares few pairs
(commit 9741707).

## Memory and disk on a PC

Without `--compute memory_limit=…`, DuckDB's memory limit is a quarter of the machine's memory (`MEMORY_LIMIT` in
`nayose/engines.py`). Past the limit, DuckDB spills to `temp_directory`, so a smaller limit makes a
build slower (commit 8f4bb82). Most jobs need disk for one more copy of `run.duckdb`. The input is read in place, and
never copied.

## Measuring BigQuery's cost on DuckDB

`python scripts/estimate_cost.py FILE` builds the file on DuckDB, then runs a match. It runs the statements of the
deployed procedures, and reads each one's plan:

```
billed = Σ over statements, Σ over the tables each reads: max(10 MB, the bytes of the columns it reads)
rows   = Σ over statements: the rows every step of the plan hands on
calls  = the comparisons BigQuery runs in JavaScript
```

The estimate counts no bytes saved by a `WHERE` or a `LIMIT`, and it bills an `UPDATE` for every column of its table.
BigQuery does skip the blocks of a clustered table when the filter's value is known before the query runs (commit
0ab2f6f). So the estimate can be high there. Rows and calls stand for slot time, which can't be measured on DuckDB. A
pull request that changes SQL quotes these before and after ([contributing](../CONTRIBUTING.md#running-the-tests)).

## What keeps the cost down

- **The model is learned on a sample of fixed size,** so the fit hardly grows with the file.
- **Only the keys that are needed.** For each pattern of levels that reaches the floor, the key plan keeps the
  cheapest generator that lists it. The index holds only the keys of those generators.
- **Big blocks are checked first.** A block of 64 records or more is listed only if a sample of its pairs holds a good
  one. A block of more than 2,000 records is never listed. Placeholders are read as missing, so a dummy phone makes no
  block.
- **Cheap tests before a letter-by-letter comparison:** equality, the lengths, the first letters and which letters both
  names hold. Most pairs never reach the JavaScript.
- **Only the columns needed are read,** because BigQuery bills whole columns. The comparisons read the view
  `compared`, and the gate reads a table of the big blocks alone.
- **A statement that isn't needed isn't run** (`-- when:`), as BigQuery bills its scans whatever it returns.
- **BigQuery runs fewer statements than the stage files hold.** The deploy makes a temporary table part of the statement
  that reads it, where that statement names it once ([design](architecture.md#one-sql-text-for-two-databases)). So
  BigQuery waits for fewer statements, and bills fewer small tables at their minimum of 10 MB.
- **Constant lists are functions, not tables** (`rule_names`, `key_generators` and `level_atoms` in `score.sql`), as
  reading a function bills nothing.
- **A pair is sampled for u only in the comparisons that both of its records fill.** Where few records hold an address
  or a phone, most pairs then need the name's comparison alone.
- **The tables a job reads by key are clustered by it** (`every_key`, `rule_keys` by key; `records`, `gold` by ID).
- **On DuckDB,** three more things keep the cost down. DuckDB's own functions compare two strings that hold one byte
  per character. A comparison stops once its threshold is decided. Each large temporary table is dropped after its last
  use (`SPENT` in `nayose/__init__.py`). DuckDB also runs each statement of the stage files by itself, as one large
  statement needs more memory at once.

## Better keys: what report.txt shows

A build on a PC ends its report.txt with what helps choose keys on real records, as counts alone. A match here is a pair
of 6 points or more with a name compared, or a rule's pair.

- **FILLED TOGETHER:** which fields records fill together. A key reaches only the records that fill its fields.
- **SHAPES:** each input column's commonest shapes, such as `D3-D4` for 123-4567.
- **KEYS:** each generator's candidates, its matches, those only it finds, and its biggest block.
- **TRIAL KEYS:** keys no generator makes yet (`TRIALS` in `nayose/reporting.py`), tried on 10,000 records. One that
  finds new matches at few pairs a record is worth adding to `score.sql`.
- **MISSED:** 10,000 records paired with every record that shares their postal code, phone, address code or birth date.
  It counts the matches among them that the run didn't list.
- **DIFFERENCES** and **CONFUSED:** how the two records of a match differ, field by field, and which characters replace
  each other.
- **REVIEWED:** how often people called each band of points a match. `match --threshold -3 --sample N` lists N pairs of
  each band to decide, and `decide` writes this section again.
