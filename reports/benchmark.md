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
| as reported (seed 0) | 0.096 | 0.4749 | 0.455–0.495 | 1 | 0.50% | 19 | 1069 | 0.99 | 1 |
| seed 1 | 0.1095 | 0.4814 | 0.461–0.502 | 0 | 0.34% | 17 | 1069 | 0.95 | 0 |
| seed 2 | 0.1035 | 0.484 | 0.464–0.504 | 0 | 0.34% | 12 | 1076 | 1.71 | 0 |
| typos doubled | 0.0921 | 0.4277 | 0.408–0.448 | 0 | 0.38% | 9 | 961 | 1.49 | 0 |
| fields emptier (last column 45% filled) | 0.0786 | 0.4384 | 0.418–0.459 | 0 | 0.37% | 14 | 993 | 0.95 | 0 |

## Quality: by threshold

The first scenario's test split, as a match run at each threshold lists its pairs (every scored pair at it or above),
where each true pair it lists is decided a match and no other pair is. `pairs` is what it lists: `true` pairs,
`household` pairs (two people of one household) and `false` ones. `recall` is what those decisions give, by transitive
closure. The last row takes every true pair the keys or the rules found, whatever its points: what the scores lose below
`keep_from` (-3 points), where the run keeps no pair, and the most any threshold can reach; the rest of the
true pairs no key or rule finds.

| listed | pairs | true | household | false | recall |
| --- | --- | --- | --- | --- | --- |
| 0 points | 1514 | 1316 | 106 | 92 | 0.5858 |
| 2 points | 1325 | 1237 | 78 | 10 | 0.548 |
| 4 points | 1147 | 1125 | 18 | 4 | 0.4983 |
| 6 points | 1087 | 1074 | 9 | 4 | 0.4749 |
| 8 points | 1064 | 1051 | 9 | 4 | 0.4635 |
| 10 points | 841 | 832 | 9 | 0 | 0.37 |
| 12 points | 498 | 497 | 1 | 0 | 0.215 |
| every pair the keys or rules found | 709007 | 1962 | 222 | 706823 | 0.853 |

## Quality: files of growing size

Each file is resolved by `python -m nayose build` in a process of its own, fitted on the file itself; DuckDB memory
limit: nayose's default (a quarter of the machine's memory). Above 60,000 entities personas repeat, so those rows give no recall.

| records | recall | false_merges | fp_rate_at_most | false_links | model_links | expected_false |
| --- | --- | --- | --- | --- | --- | --- |
| 13019 | 0.4829 | 2 | 0.51% | 1 | 1373 | 1.49 |
| 25947 | 0.484 | 0 | 0.14% | 0 | 2664 | 4.82 |
| 52115 | 0.4781 | 7 | 0.25% | 6 | 5429 | 6.76 |
| 77926 | 0.4702 | 21 | 0.39% | 16 | 7882 | 8.79 |
