# Benchmark

Written by `scripts/benchmark.py`: the method (`nayose/sql/`, `nayose/config.toml`) through nayose's build, the run without labels
on DuckDB, on generated populations. Nothing is re-tuned. A run merges nothing by itself; each is measured at the
method's design threshold (6 points), as people would take a match run there whole: every rule pair, and the
model's pairs at it or above with a name compared, joined by transitive closure.

## Quality: scenarios

Each population's test split, with λ and m fitted on its train split without labels and u measured on the test split, as
a run does. `false_merges` are pairs of records in one of the run's entities that are two true entities; `false_links`
are the model's links between two true entities, and `expected_false` the false links the model expects among its own
(the sum of 1 − match probability), known without labels.

| scenario | rules_recall | recall | interval | false_merges | fp_rate_at_most | household_merges | model_links | expected_false | false_links |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| as reported (seed 0) | 0.096 | 0.4979 | 0.478–0.518 | 1 | 0.48% | 48 | 1150 | 1.88 | 1 |
| seed 1 | 0.1095 | 0.4996 | 0.479–0.520 | 0 | 0.33% | 52 | 1147 | 1.82 | 0 |
| seed 2 | 0.1035 | 0.5092 | 0.489–0.529 | 3 | 0.74% | 57 | 1183 | 1.41 | 2 |
| typos doubled | 0.0921 | 0.4624 | 0.442–0.483 | 1 | 0.52% | 36 | 1076 | 1.66 | 1 |
| fields emptier (last column 45% filled) | 0.0786 | 0.4545 | 0.435–0.475 | 0 | 0.36% | 39 | 1049 | 1.5 | 0 |

## Quality: by threshold

The first scenario's test split, as a match run at each threshold lists its pairs (every scored pair at it or above),
decided by reviewers who take each true pair it lists and no other. `pairs` is what they review: `true` pairs,
`household` pairs (two people of one household) and `false` ones. `recall` is what their decisions give, by transitive
closure. The last row takes every true pair the keys or the rules found, whatever its points: what the scores lose below
`keep_from` (-7 points), where the run keeps no pair, and the most any threshold can reach; the rest of the
true pairs no key or rule finds.

| listed | pairs | true | household | false | recall |
| --- | --- | --- | --- | --- | --- |
| 0 points | 1560 | 1330 | 129 | 101 | 0.5909 |
| 2 points | 1434 | 1289 | 124 | 21 | 0.5705 |
| 4 points | 1314 | 1204 | 99 | 11 | 0.5344 |
| 6 points | 1168 | 1131 | 33 | 4 | 0.5038 |
| 8 points | 990 | 967 | 19 | 4 | 0.4333 |
| 10 points | 762 | 746 | 16 | 0 | 0.3326 |
| 12 points | 492 | 483 | 9 | 0 | 0.2086 |
| every pair the keys or rules found | 709007 | 1962 | 222 | 706823 | 0.853 |

## Cost: files of growing size (time grows like N^0.59)

Each file is resolved by `python -m nayose build` in a process of its own, fitted on the file itself; DuckDB memory
limit: nayose's default (a quarter of the machine's memory). Peak memory is the process's, Python included. Each stage's seconds: its own column. `fit` (on
125,000 records) and the u sample of the file inside it (10,000,000 pairs) grow far slower than the file
(the fit's sample is fixed; only u's exact counts read every record), so at these sizes the total grows far slower than
N. Above 60,000 entities personas repeat, so those rows measure cost only.

| records | seconds | peak_memory_gb | records s | fit s | score s | decide s | recall | false_merges | fp_rate_at_most | false_links | model_links | expected_false |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 13019 | 7.3 | 2.51 | 0.99 | 4.75 | 1.55 | 0.05 | 0.4893 | 2 | 0.50% | 1 | 1425 | 1.84 |
| 25947 | 10.6 | 2.51 | 1.27 | 4.77 | 4.52 | 0.06 | 0.4946 | 0 | 0.13% | 0 | 2799 | 3.93 |
| 52115 | 16.0 | 2.51 | 1.87 | 5.1 | 9.01 | 0.06 | 0.4886 | 14 | 0.40% | 11 | 5746 | 9.07 |
| 77926 | 21.1 | 3.05 | 2.45 | 5.44 | 13.13 | 0.06 | 0.4776 | 22 | 0.40% | 16 | 8223 | 11.9 |
