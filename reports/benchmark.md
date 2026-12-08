# Benchmark

Written by `scripts/benchmark.py`: the method (`nayose/sql/`, `nayose/config.toml`) through nayose's build, the run without labels on DuckDB, on generated populations. Nothing is re-tuned. A run merges nothing by itself; each is measured at the method's design threshold (6 points), as people would take a match run there whole: every rule pair, and the model's pairs at it or above with a name compared, joined by transitive closure.

## Quality: scenarios

Each population's test split, with λ and m fitted on its train split without labels and u measured on the test split, as a run does. `false_merges` are pairs of records in one of the run's entities that are two true entities; `false_links` are the model's links between two true entities, and `expected_false` the false links the model expects among its own (the sum of 1 − match probability), known without labels.

| scenario | rules_recall | recall | interval | false_merges | fp_rate_at_most | household_merges | model_links | expected_false | false_links |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| as reported (seed 0) | 0.096 | 0.497 | 0.477–0.517 | 0 | 0.26% | 47 | 1149 | 1.1 | 0 |
| seed 1 | 0.1095 | 0.4983 | 0.478–0.519 | 0 | 0.26% | 50 | 1144 | 1.11 | 0 |
| seed 2 | 0.1035 | 0.5083 | 0.488–0.529 | 2 | 0.53% | 55 | 1178 | 0.85 | 1 |
| typos doubled | 0.0921 | 0.4573 | 0.437–0.477 | 0 | 0.28% | 33 | 1063 | 1.11 | 0 |
| fields emptier (last column 45% filled) | 0.0786 | 0.4533 | 0.433–0.473 | 0 | 0.28% | 37 | 1045 | 0.7 | 0 |

## Quality: by threshold

The first scenario's test split, as a match run at each threshold lists its pairs (every scored pair at it or above), decided by reviewers who take each true pair it lists and no other. `pairs` is what they review: `true` pairs, `household` pairs (two people of one household) and `false` ones. `recall` is what their decisions give, by transitive closure. The last row takes every true pair the keys or the rules found, whatever its points: what the scores lose below `keep_from` (0 points), where the run keeps no pair, and the most any threshold can reach; the rest of the true pairs no key or rule finds.

| listed | pairs | true | household | false | recall |
| --- | --- | --- | --- | --- | --- |
| 0 points | 1458 | 1316 | 127 | 15 | 0.5833 |
| 2 points | 1427 | 1291 | 123 | 13 | 0.5722 |
| 4 points | 1304 | 1202 | 98 | 4 | 0.5336 |
| 6 points | 1165 | 1132 | 32 | 1 | 0.503 |
| 8 points | 1107 | 1088 | 18 | 1 | 0.483 |
| 10 points | 938 | 922 | 16 | 0 | 0.4104 |
| 12 points | 579 | 570 | 9 | 0 | 0.2468 |
| every pair the keys or rules found | 2717 | 1882 | 208 | 627 | 0.8161 |

## Cost: files of growing size (time grows like N^0.12)

Each file is resolved by `python -m nayose build` in a process of its own, fitted on the file itself; DuckDB memory limit: DuckDB's default (80% of RAM). Peak memory is the process's, Python included. Each stage's seconds: its own column. `fit` (on 125,000 records) and the u sample of the file inside it (10,000,000 pairs) grow far slower than the file (the fit's sample is fixed; only u's exact counts read every record), so at these sizes the total grows far slower than N. Above 60,000 entities personas repeat, so those rows measure cost only.

| records | seconds | peak_memory_gb | records s | fit s | score s | decide s | recall | false_merges | fp_rate_at_most | model_links | expected_false | false_links |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 13019 | 6.6 | 2.35 | 0.84 | 4.98 | 0.7 | 0.05 | 0.4887 | 2 | 0.44% | 1427 | 0.95 | 1 |
| 25947 | 6.7 | 2.35 | 1.08 | 4.74 | 0.83 | 0.05 | 0.4947 | 0 | 0.10% | 2800 | 1.88 | 0 |
| 52115 | 7.9 | 2.35 | 1.64 | 5.13 | 1.07 | 0.06 | 0.4868 | 5 | 0.18% | 5718 | 5.4 | 4 |
| 77926 | 8.0 | 2.35 | 2.19 | 4.45 | 1.3 | 0.06 | 0.4771 | 6 | 0.14% | 8196 | 6.41 | 5 |
