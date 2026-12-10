[← README](../README.md) · [Guide](guide/01-entity-resolution-and-our-task.md)

*Reference for the guide. Blocking costs are explained in [chapter 3](guide/03-far-too-many-pairs.md).*

# Performance

What a run costs, and how each figure is measured. BigQuery bills in one of two ways: on-demand bills the bytes a query reads, and capacity bills the slot time it uses. Locally, the cost is wall clock.

## Notation

| Symbol | Meaning |
|---|---|
| N | the run's records |
| Δ | the records in a batch (a build: Δ = N) |
| n | the records the model is fitted on (`[fit] fit_records`, 125,000; fixed) |
| S | the pairs u is sampled on (`u_max_pairs`, about 10⁷ on the file; `fit_u_max_pairs`, 10⁶ on the sample) |
| L | the characters in a name or an address |
| K | the comparisons in the model (6) |
| b | the pairs one record's keys list: the records of its blocks, every key's together |
| G | the keys a record has (one a generator, and L + 1 a deletion generator: 30 generators, 6 of them deletion ones) |
| ΣP | the pairs inside every generator's blocks, before they are deduplicated |
| C, C_Δ | the candidate pairs; those touching the batch |
| P_em | the pairs in EM's blocks (equal phone, equal address) within the sample |
| D | people's decisions |
| P, F | the pairs a match table holds; the fields it shows of each record |

## End to end: the cost of every step

| Job or stage | SQL | Grows like | Why |
|---|---|---|---|
| records | `records.sql` | O(Δ·L) + O(N) | each record of the batch is read and standardized; placeholders are counted over the whole run |
| fit (a build) | `fit.sql`, `em.py` | O(n + P_em·K) + O(N + S·K) | EM learns on a fixed sample. u is counted exactly for the equality and one-edit levels (by value counts, never pair by pair) and sampled for the rest |
| score | `score.sql` | O(Δ·L + N·L) + O(Δ·b + C_Δ·K·L²) | the batch's keys, and those of the records made again, join the key index; the index is scanned for the blocks the batch's keys name; then those blocks are joined and their pairs compared |
| decide | `decide.sql` | O(D + N) | connected components over the match decisions; then every record placed |
| match | `match.sql` | O(C + P·F) | a scan of the scored pairs; those kept are joined to their records |
| lookup | `lookup.sql` | O(G) + O(b + C·K·L²) | the record's keys made alone; the key index read by them; the record scored against its blocks' records alone |
| report | `report.sql` | O(N·F) + O(C) | each field's fill; the batch's pairs by band |

A build is O(N·L + n + S·K + ΣP + C·K·L²): linear in N while each generator's pairs per record stay flat as the file grows (report.txt's BLOCKS shows them). An update's expensive work grows with its batch. Its O(N) part is scans: the run's records for the placeholders, and the key index for the blocks its keys name.

## Measuring BigQuery's cost on DuckDB

`python scripts/estimate_cost.py FILE [FILE …]` builds each file on DuckDB, then runs a match at `keep_from`, recording every statement's plan:

```
billed   = Σ over statements, Σ over the tables t each scans: max(10 MB, Σ over the columns c it reads of t: bytes(c))
bytes(c) = Σ over t's rows: 2 + its UTF-8 length (a string), 8 (a number), 1 (a boolean), 0 (NULL)
dollars  = billed / 2⁴⁰ × p                p = $6.25 per TiB (PRICE_PER_TIB: the US multi-region list price)
rows     = Σ over statements: every plan operator's rows out   (DuckDB's total_intermediate_rows)
calls    = Σ over statements: JavaScript calls, every cl_* but cl_levenshtein (counted in the twins, row by row)
x(10⁹)   = x₂ · (10⁹ / n₂)^b, per statement, summed per stage  b = ln(x₂ / x₁) / ln(n₂ / n₁), from the two largest files
```

- **Bytes billed:** each scan's table and columns (its projections and filters) come from DuckDB's plan. A `WHERE` or a `LIMIT` cuts nothing, as on BigQuery, and an `UPDATE` bills every column of its table.
- **Slot work:** BigQuery's slot time is not measured here. Rows and calls stand in for it, reported apart: each call is a JavaScript call on BigQuery, the costliest work per row. `cl_levenshtein` is BigQuery's own `EDIT_DISTANCE`, so it isn't counted.
- **Too low where:** a scan that DuckDB proves empty from its statistics is never planned, so it isn't counted; BigQuery would bill it at least 10 MB. DuckDB's plans are not BigQuery's.
- **The input:** on DuckDB it is a view over its Parquet files, read in place. Each scan of it is billed as BigQuery
  bills its table: the columns read, a list its items' bytes. The statements only DuckDB runs (the input's sample kept
  for report.txt, the spent tables dropped) aren't counted.

## A build at a million records

Billed, rows and calls: `scripts/estimate_cost.py` on 1M generated records. Wall clock: `scripts/benchmark.py`'s build of 1,039,995 generated records on a 10-thread laptop, an 8 GB memory limit. Measured before #274, which counts λ on the whole file (three more scans of the name, birth date and phone), runs EM four times and adds two keys: the fit and the keys cost somewhat more now.

| Stage | Billed | Rows | JavaScript calls | Wall clock |
|---|---|---|---|---|
| records | 2,144 MB | 302M | 0 | 9.4 s |
| fit | 1,167 MB | 517M | 0.41M | 5.5 s |
| score | 4,684 MB | 640M | 1.11M | 9.0 s |
| decide (the build's) | 161 MB | 15M | 0 | 0.18 s |
| **build** | **8,156 MB** | **1,474M** | **1.52M** | **24.1 s** |
| match at `keep_from` | 199 MB | 4.1M | 205k | 0.6 s, as its own job |

```
dollars(build) = 8,156 × 10⁶ B / 2⁴⁰ × $6.25 = 0.0074 TiB × $6.25 ≈ $0.05
dollars(match) =    199 × 10⁶ B / 2⁴⁰ × $6.25 = 0.0002 TiB × $6.25 ≈ $0.001
```

These use the US list price; the region's price differs (`asia-northeast1` is the Terraform default). Score bills over half of the build's bytes. For each stage, the estimator lists the five costliest statements, by their shares of bytes, rows and calls together.

- **On a file shaped as the real one** (1,270,000 records, 184 columns, 174 of them lists: 2.0 GB as BigQuery counts
  bytes), a build and a match at `keep_from` bill 9.9 GB: records 0.86 GB, fit 0.9 GB, score 7.8 GB, decide 0.04 GB,
  match 0.28 GB. Score makes 0.55M JavaScript calls, fit 0.32M and match 1,107. Records reads the mapped columns once:
  it compares an ID's rows as mapped, and reads the input whole again only if a row is set aside, to keep it as
  given (`set_aside`). It read the input whole twice before, 4.0 GB of 4.7: to hash every row, and for `set_aside`
  even when it set nothing aside. Two changes took the total from 15.2 GB: the gate and the candidates read the oversized blocks
  from a table of their own (score 9.2 → 7.8 GB), and match's household label tests equalities and lengths before an
  edit distance (match's JavaScript calls 981,855 → 1,107). Every table is as it was.
  With `keep_from` at -7 points (it was 0), score bills 8.3 GB: 8.0 GB with every generator listing, and the key
  plan's reading of each block's size (0.34 GB) is most of the difference; its candidates are 3% fewer. On the same
  file with its truth, a build at -7 finds 750,092 of its true pairs, 71 more than every generator before the four
  that pair a birth date or a phone with nothing else (`phone`, `birth_postal`, `birth_address_code`,
  `birth_address`), in 21.1 s on DuckDB (21.9 s).
- **At 1B records** (each statement's a·N^b, b from 250k and 1.27M): score 97 TiB with the key plan at -7 points, 123 TiB with every generator listing (112 TiB at 0 points). No power law fitted at that size sees a block grow past `largest_listed`, which the gate then never lists. Before (b from 200k and 1M): records 1.2 TiB (0.3 TiB since it reads the input once, b from 250k and 1.27M: 2.9 TiB before), fit 0.3 TiB, decide and match under 0.1 TiB. Score's projection, 5,487 TiB, is no estimate: a phone generator's blocks grow with the square of the file only until the gate caps them at 64 records, which no power law fitted between 200k and 1M sees.
- **On BigQuery itself:** see the next section.

## On BigQuery itself

Measured on a BigQuery sandbox (`deploy/bigquery_check.py --plans`, asia-northeast1, on-demand). A build is its
procedure's wall clock and BigQuery's own sums over the statements it ran; the update adds the second half of the
file. These are the parity scenario's runs (two crowds of 70, a placeholder the update finds):

| Records (build → after update) | build: wall clock, statements, billed | update: wall clock, statements, billed | decide | match |
|---|---|---|---|---|
| 386 → 702 | 185 s (3 runs: 181–188), 81, 1,227 MB | 124 s (122–127), 56, 1,049 MB | 29 s | 6 s |
| 2,734 → 5,198 | 201 s, 79, 1,216 MB | 127 s, 54, 1,038 MB | 25 s | 6 s |
| 37,619 → 75,169, with 94 and 70 statements | 246 s, 1,318 MB | 154 s, 1,145 MB | 34 s | 8 s |

The last row's procedures ran more statements (94 in a build, 70 in an update), about 1.2 s each. Up to 75k records,
a job's cost hardly depends on its size: it is the fixed cost of each statement.

- **Each statement waits about 1.2 s** to be scheduled, besides its own run: 113 of a build's 246 s, for 94
  statements. An update of a few records takes about 2 minutes.
- **A statement that calls the JavaScript comparisons costs 20–30 slot-seconds** whatever it compares: the update's
  `gated` read one row for 26. Past that, a scored pair costs about 1.6 ms (`batch_scored`, 16,298 pairs in 27
  slot-seconds). On-demand billing charges bytes, not slots.
- **A Python function takes 13–15 s** to start: the fit (`learned`, in a build) and the entities (`joined`, in a
  build, an update and a decide).
- **The fit's u sample** (`u_patterns`) was the longest statement, 36–59 s: BigQuery made and compared all its pairs
  on one worker, as it gives a stage that reads a small table one worker (the query plan's parallel inputs). Its
  pairs are now grouped before they are compared, so the comparisons spread over about 10 workers: 146 s against
  21 s on a sample of 5,876 records, the same slot time and bytes, and 59 s against 14 s in a build of 250,000
  prod-shaped records (its procedure 282 s against 230 s, the same 2,740 MB billed and the same tables). The
  sample's size is fixed (`[fit] fit_records`), so this cost doesn't grow with N.
- **Bytes billed are mostly BigQuery's 10 MB minimum** a table read: 49 of the build's 52 billing statements billed a
  multiple of it at 37,619 records, 1,318 MB billed for 333 MB processed.
- **`scripts/estimate_cost.py` is calibrated:** for that build it estimates 1,198 MB billed for records, fit, score
  and decide, and BigQuery billed 1,150 MB for them (report.sql's 168 MB aside): within 4%, above.
- **The index holds only the keys planned:** the build plans before it indexes, costing each generator from the keys it made (`key_costs`), and indexes, blocks and gates only the kept generators' keys (`planned_keys`); every later job makes only those. A generator left out costs an update nothing, where it was read by every update's scan of the index before.
- **An update reads records as few times as it can:** BigQuery bills each column of a table a statement names once,
  whole, whatever a join or a subquery keeps of it. So records.sql keeps the rows it writes (`written`), from which
  score.sql makes their keys, and score.sql reads the compared columns of the batch's blocks once (`involved`), for the
  three statements that score pairs. An update of 10,000 records onto 1.26M bills 2,171 MB, against 2,549 MB when each
  of these read records itself (`scripts/estimate_cost.py`'s method). What is left is mostly the key index, below.
- **A small update reads a small part of the key index:** key_blocks reads every_key, and rule_blocks rule_keys, to
  count the blocks of the batch's keys. Both are clustered by key, and BigQuery skips a storage block for a value it
  knows before the query runs, never for a join or a subquery. So the procedure puts the batch's keys in a variable
  (`batch_keys`), and the two statements filter by it. Run on the sandbox on an index of 60M rows (2,281 MB): 45 MB
  for 3 keys, 434 MB for 30, 2,005 MB for 300. That is what keys falling at random in blocks of about 16 MB read, and
  on an index of 6.8M rows a block was about 14 MB. A bigger index has more blocks, so a batch's share of it shrinks.
  At 1B records the index is about 0.8 TB (1.0 GB at 1.27M), and if blocks keep that size an update would read:

  | Records in the batch | Of the index, at 1B | On demand |
  |---|---|---|
  | 1 | 0.3 GB | under $0.01 |
  | 100 | 27 GB | $0.15 |
  | 1,000 | 229 GB | $1.30 |
  | 3,000 or more | all of it, about 790 GB | $4.50 |

  A variable holds 1 MiB, the keys of about 2,900 records; a bigger batch reads the index whole, as it would nearly
  do anyway. Partitioning the index by a hash of its key was tried and left out: it skips less (at most 4,000
  partitions a job may write, against about 50,000 blocks at 1B), bills a column more, and writing 4,000 partitions
  took 5,229 slot-seconds, against 506 for the same 60M rows clustered alone.

A sandbox stores 10 GiB in its life, so a build of a million records (about 8 GB written) is left to staging,
where the scale rehearsal measures what grows with N ([roadmap](roadmap.md)).

## An update, a decision, a lookup

| Job | Records | Wall clock |
|---|---|---|
| update | a batch of 10,161 onto 189,839 | 4.3 s |
| decide, as its own job | a run of 1M | 0.6 s |
| lookup, as its own job | 200k | 1.2 s |

A lookup reads the key index by its keys, and the records it touches by ID. Of an oversized block it reads the gate's sample alone (65 records), so it reads at most about 65 records a block key whatever the run's size (a rule key's records it reads whole): at 1M, 69 at the median and 160 at p99; at 1B, without the sample, a lookup would read whole blocks of thousands. 1.3 s at 1,039,995 records as a job of its own, the run read in place, read-only. On BigQuery, 48 statements for a stored record and 78 for typed values: Python's statements call the functions the deploy made, never making them again. Each is billed at least 10 MB a table it reads: about 0.4 GB, whatever the run's size, plus the index's blocks its keys fall in (`scripts/estimate_cost.py` can't tell those from the whole index, 1.7 GB at 1M). `scripts/estimate_cost.py` doesn't measure an update's bytes.

## Memory and disk

The run's tables are DuckDB's. Past `memory_limit` (a quarter of the machine's memory, or `--compute memory_limit=8GB`), DuckDB spills to `temp_directory`. The input is read in place from its Parquet files, never copied: the mapping reads its fields' columns once, a row group at a time, and records.sql reads every column only if a row is set aside, to keep it as given. On a file of 400,000 rows and 184 columns, 174 of them lists, at 4 threads and a 4 GB limit, that took the records step from 40.2 s to 6.0 s and the build's peak from 4.4 GB to 2.7 GB. report.txt, written after the build, reads its sample of the input once, unpivoted into one table that every thread reads: 31.3 s to 5.6 s on that file. A build drops each of its largest temporary tables after the statement that reads it last (`SPENT` in `nayose/__init__.py`), as DuckDB would hold it, or spill it, to the job's end: at 1.27M records and a 4 GB limit, the temporary rows alive after score went from 94.7M to 50.1M, the spill from 3.2 GB to 1.1 GB, the peak from 4.97 GB to 4.51 GB and build and report from 31.8 s to 27.8 s. A process's peak is about its `memory_limit` plus 0.5 GB: 2, 4 and 6 GB gave 35.0 s, 27.8 s and 25.5 s there. Python holds only small results: the fit's counts, the model and report.txt's numbers. Peak memory and `run.duckdb`'s size at 1M: 6.4 GB and 1.14 GB at 1,039,995 records, 0.75 GB of it the key index (`every_key`, `rule_keys`: 43.5M rows; about 1.7 TB at 1B in BigQuery's bytes). For files of growing size, `scripts/benchmark.py` builds each one in a process of its own and writes `reports/benchmark.md`: [reports/benchmark.md](../reports/benchmark.md): a build grows like N^0.37 between 13,019 and 1,039,995 records, 5.1 s to 24.1 s, 1.29 GB to 6.4 GB at peak. A small file's build is mostly the fit's u sample, about ten million pairs at any size.

## Each generator's worth, and the matches no key finds

A build on DuckDB ends its report.txt with what helps make better keys (`nayose/reporting.py`'s `report_keys`), as
counts alone, so a run on real records can be read anywhere. A match is a pair at 6 points or more with a name
compared, or a rule's pair.

- **FILLED TOGETHER:** the commonest sets of fields a record fills. A key reaches only the records that fill its fields.
- **SHAPES:** each input column's commonest shapes (`D3-D4`, `K4＿K3`), mapped or not, each held by 20 values or more.
- **KEYS:** each generator's candidates, its matches, those only it finds, its index rows, its biggest block and its
  gated blocks (`oversized` records or more); then the generators that can go together losing no match. On 1M
  generated records, 9 of an earlier version's 22 generators could go together: 19% of `every_key`'s rows and 25%
  of the candidates.
- **TRIAL KEYS:** the keys `reporting.py`'s `TRIALS` lists, which no generator makes yet, tried on the run
  before they list a pair: their keys made for every record, and 10,000 records by hash paired with every record
  sharing one in a block of fewer than `oversized` records, scored as score.sql scores. For each: its pairs a record,
  those at `keep_from` or more and the matches among them, how many of each the run didn't keep, and the patterns of
  levels at `keep_from` it would surely list that no key used surely lists (the key plan's). A trial that finds new
  matches at few pairs a record is worth using. The trials are a name with one character dropped, alone or with the
  prefecture; a name's reading with the city or the town code; a reading's letters in order (a swapped family and given
  name); and a given name with the city. A phone with one digit dropped (`phone_deletions`) and every number of a phone
  list (`every_phone`) were trials until the prod report of 2026-12-09; they are generators now.
- **MISSED:** 10,000 records by hash (`[report] sample_records`), each paired with every record sharing its postal
  code, phone, address code or birth date, scored as score.sql scores. The matches among them the run didn't list:
  those a key holds whose block the gate skipped, and those no key holds, by their levels. On 1M generated records it
  takes 4 s and finds none missed.
- **DIFFERENCES:** how the two records of a match differ, field by field, as the keys read them: the same, the same
  once folded, one character replaced, added or dropped (at the start, the middle or the end), two neighbours
  swapped, one value inside the other, more. For 20,000 matches by hash, and the missed matches no key holds.
- **CONFUSED:** the characters that replace each other in those one-character differences, 20 times or more.

Every report on DuckDB ends with **REVIEWED**: people's latest decisions on the scored pairs, by band of points, so
each band's share of true matches is measured. `python -m nayose match --threshold -7 --sample N` lists N pairs
from each band for people to decide, and `decide` makes REVIEWED again.

## What keeps the cost down

Every speed-up keeps every table the same: `tests/test_parity.py` holds each job's tables to recorded digests (`tests/fixtures/`).

- **A fitting sample of fixed size:** whole postal areas by hash, so households stay together, and the fit's cost doesn't grow with the file.
- **A rarer name weighs more:** a pair of the same name weighs by how many records hold it (`name_counts`, counted again from `records` each job: a scan of every name, O(N)). On the prod-shaped file with one CIF per record, with its truth, against equal weights: at -3 points 465,728 true pairs found (70.1% precise) for 249,019; at 0, 293,103 (96.6%) for 249,014; at 12, 180,890 for 31,670; at 6, 236,962 for 237,413. 950,112 pairs of common names fall under -7 and leave (3,420 of them true, 0.36%), so the build scores 4.30M pairs for 5.25M, the gate skips 94 crowded names' blocks, and BigQuery's score bills 7,691 MB for 7,890.
- **u counted, not sampled, where it can be:** equality and one edit come from how many records hold each value, never from listing pairs, and a sample would miss an agreement rarer than one pair in a billion.
- **Only the columns compared are read:** fit and score read records through `fit.sql`'s view `compared`, so only those columns are billed.
- **Only the keys the floor needs:** each pattern of levels that reaches `keep_from` at the run's size keeps its cheapest generator whose key its pairs surely share, and the others list nothing (`key_plan`). As a run grows its prior falls and the plan leaves out more: a birth date's own blocks, which at a billion records hold about 27,000 records each, give way to the keys pairing it with a postal code, an address or a phone.
- **A field with no evidence keys nothing:** a comparison whose agreeing levels weigh 0 bits (m = u) lends no key its atoms. On prod (2026-12-09) the CIF was one a record, near-sequential: its deletion key listed 102M of 122.7M candidates (0.1% matches, none only it found) and score took 1,396 s of a 1,486 s build. On the prod-shaped file with one sequential CIF a record: 80.7M candidates to 15.1M, the build 82.3 s to 33.0 s, the 7 pairs lost all address-only at -5.82 points, which no key lists (the CIF's neighbours found them by chance).
- **Twin blocks listed once:** oversized blocks holding the same records under two generators (a name's and its reading's, on a file of kana names) are gated once and list their pairs once (`twins`). On prod the reading's 21.2M pairs before dedupe were the name's again, its 679 oversized blocks among them. Only oversized blocks are compared, read from `big_blocks`: comparing every block read `key_blocks` whole, 848 MB more on the prod-shaped file, where twins save little.
- **Oversized blocks checked first:** a block of `oversized` (64) records or more is listed only if a sample of its pairs holds one at `search_floor` or more. A rule leaves out a value held that often. A block of more than `largest_listed` (2,000) records is never listed whole.
- **Placeholders read as missing,** so a dummy phone's block never forms.
- **A bound before the comparisons:** a pair is compared in full only if the most points its equalities allow reach `keep_from`; every rule pair is compared whatever its bound.
- **Cheap tests before a comparison call:** an edit distance is never less than the two lengths' difference, nor less than the distance between the values' `one_byte_hash` copies. A Jaro–Winkler is never more than the lengths and the common start allow (`jaro_winkler_most`), nor, for two katakana names, more than the letters both hold allow (`name_jw_most`, from each record's letter bits). Those are tested first, so many pairs never reach the JavaScript (or, on DuckDB, rapidfuzz). match.sql's household label tests equality and `may_be_one_edit` before its edit distances, as `gamma_birth` does.
- **The oversized blocks in a table of their own:** the gate and the candidates read `big_blocks`, the rows of the blocks of `oversized` records or more, not `key_blocks`, which BigQuery bills whole whatever a `WHERE` keeps.
- **On DuckDB, its own functions** where both strings are one byte per character, and a comparison told its threshold stops once the answer is known (`cl_*_cut`). BigQuery computes it in full.
- **A row a function reads comes from a narrow table:** `compared`, or a match's own columns. BigQuery may bill a row passed whole as every column of its table (`records` has 35), so `tests/test_sql.py` refuses a row of `records` passed to a function.
- **An update touches its batch:** only the pairs touching it are scored, with the model the build left (the fit doesn't run), and a batch that brings no new placeholder reads no record to make again: a 1% update at 1M bills about 3,460 MB, makes 35,584 comparison calls and takes 3.4 s on DuckDB. A statement an update needn't run says so (`-- when:`), and isn't run, since BigQuery bills a statement's scans whatever it returns.
