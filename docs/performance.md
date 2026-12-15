[← README](../README.md) · [Guide](guide.md) · [Architecture](architecture.md)

# Performance

This reference is for users who plan what nayose costs, and for developers who change the SQL. It gives the cost of
each job, says how the cost is estimated, and lists what keeps it low. BigQuery bills the bytes that a query reads (on
demand) or the slot time that it uses (capacity). On a PC, the cost is time and memory.

## A run of 1.27 million records

The table gives estimates for a generated file shaped as the real input: 1,270,000 records and 184 columns, 174 of
them lists. `scripts/estimate_cost.py` estimated the bytes, rows and calls on DuckDB, and the seconds are DuckDB's on a
PC with 16 threads and `memory_limit=8GB`. They were measured for commit 8f4bb82, on 2026-12-11.

| Stage | BigQuery would bill (estimate) | Rows handled | JavaScript calls | On the PC |
|---|---|---|---|---|
| records | 0.90 GB | 153M | 0 | 6.0 s |
| fit | 0.89 GB | 651M | 0.32M | 7.6 s |
| score | 9.23 GB | 1,489M | 0.54M | 11.0 s |
| decide | 0.04 GB | 8M | 0 | 0.2 s |
| **build** | **11.1 GB** | **2,300M** | **0.86M** | **24.7 s** |
| match from −7 points | 0.29 GB | 24M | 0.001M | 1.2 s |
| update, 9,839 new records | 3.2 GB | 163M | 0.01M | 3.4 s |

At $6.25 a TiB, the US list price (a region's price differs), that build would cost about $0.06, the match $0.002 and
the update $0.02. By the same estimate, a build and a match of 100,000 records would bill about 1.5 GB.

- **A build grows more slowly than the file** at the sizes of [the benchmark](../reports/benchmark.md), because the fit
  hardly grows. From 13,019 to 77,926 records, the fit took 4.75 s and then 5.44 s, while the scores grew with the
  pairs.
- **An update is cheap in work, less so in bytes.** Only the pairs touching its batch are scored, but BigQuery reads the
  whole key index to find them.
- **A lookup** takes about a second on the PC. On BigQuery it bills little for its record, but at least 10 MB for each
  table a statement reads.

## Memory and disk on a PC

The table below was measured for commit 8f4bb82 too.

| `memory_limit` | Build, with its report | Peak memory |
|---|---|---|
| 8 GB | 33 s | 6.4 GB |
| 4 GB | 41 s | 4.5 GB |
| 2 GB | 47 s | 2.6 GB |

Each build read the same 1.26 million records. Without `--compute memory_limit=…`, the limit is a quarter of the
machine's memory. Past the limit, DuckDB spills to `temp_directory`, so a smaller limit makes a build slower.
`run.duckdb` took 1.1 GB, and most jobs need room for one more copy of it. The input is read in place, never copied.

## On BigQuery itself

Runs on a BigQuery sandbox showed what the bytes don't (commit 9741707, on 2026-11-25):

- **A small job's time is the time of its statements.** Each statement waits about 1.2 s to be scheduled. So a build
  took 3 to 4 minutes, whether it held 386 records or 37,619. An update took about two and a half minutes, a decide
  half a minute and a match 6 seconds.
- **A Python function takes 13 to 15 s to start:** the model's in a build, the entities' in a decide.
- **A statement that calls the JavaScript comparisons takes 20 to 30 slot-seconds** whatever it compares, then about
  1.6 ms a pair.
- **`scripts/estimate_cost.py` was 4% above** what BigQuery billed, on one build of 37,619 records with report.sql left
  out: 1,198 MB estimated against 1,150 MB billed. The estimator has changed since.

## The symbols

| Symbol | Meaning |
|---|---|
| N, Δ | the run's records; the batch's (a build: Δ = N) |
| n | the records the model is learned on (`[fit] fit_records`, 125,000) |
| S | the pairs u is sampled on (`[fit] u_max_pairs`, about 10 million) |
| L | the characters in a name or an address |
| K | the comparisons (6) |
| F | the fields |
| G | the keys a record has: one a generator, and L + 1 a deletion generator |
| b | the pairs one record's keys list |
| C, C_Δ | the candidate pairs; those touching the batch |
| P_em | the pairs EM learns from: the sample's that share a phone, an address, a birth date or a name |
| D, P | people's decisions; the pairs a match table holds |

| Stage | Grows like | Why |
|---|---|---|
| records | O(Δ·L) + O(N) | each new record is standardized; placeholders are counted over the run |
| fit | O(n + P_em·K) + O(N + S·K) | EM on a fixed sample; u counted on the file, or sampled |
| score | O(Δ·b + C_Δ·K·L²) + O(N·L) | the batch's blocks are joined and their pairs compared; the key index is read |
| decide | O(D + N) | connected components, then every record placed |
| match | O(C + P·F) | the scored pairs read, those kept joined to their records |
| lookup | O(G) + O(b + C·K·L²) | one record's keys, its blocks' records, its scores |
| report | O(N·F) + O(C) | each field's fill; the pairs by band |

## Measuring BigQuery's cost on DuckDB

`python scripts/estimate_cost.py FILE` builds the file on DuckDB, then runs a match, and reads each statement's plan:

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
- **The tables a job reads by key are clustered by it** (`every_key`, `rule_keys` by key; `records`, `gold` by ID).
- **On DuckDB,** three more things keep the cost down. DuckDB's own functions compare two strings that hold one byte
  per character. A comparison stops once its threshold is decided. Each large temporary table is dropped after its last
  use (`SPENT` in `nayose/__init__.py`).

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
- **REVIEWED:** how often people called each band of points a match. `match --threshold -7 --sample N` lists N pairs of
  each band to decide, and `decide` writes this section again.
