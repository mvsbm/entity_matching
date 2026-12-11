"""Benchmark the method (nayose/sql/, nayose/config.toml) as it runs on real files: nayose's build, without labels, on
DuckDB. Writes reports/benchmark.md. Nothing is re-tuned.

    .venv/bin/python scripts/benchmark.py                 # scenarios and the cost curve up to 60,000 entities
    .venv/bin/python scripts/benchmark.py --entities 10000 800000 --memory-limit 8GB     # up to a million records

The report starts with the command that wrote it.

Quality: each scenario generates a population with scripts/generate.py (config/generator.toml, varied), fits λ and m on
its train split without labels, resolves its test split with u measured on it, and compares the entities at the
method's design threshold (accepted) with the truth.
Cost: populations of growing size, each resolved by `python -m nayose build` in a process of its own, so the peak memory
is that run's alone. Past the memory limit (--memory-limit) DuckDB spills to disk.
"""

import argparse
import json
import math
import resource
import shlex
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # this checkout's nayose and scripts

import nayose
from nayose import entities_of, method
from nayose.engines import DuckDB
from scripts.generate import Spec, generate, load_reference, load_spec, split_by_entity

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "artifacts" / "benchmark"
LINE = float(method.config()["lookup"]["likely_from"])  # the method's design threshold, in points
SPEC, SPLIT = load_spec()
PERSONS, COMPANIES, TOWNS = load_reference()


def population(spec: Spec) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return a population's records, and their labels (each record's entity and household). Past len(PERSONS) entities
    personas repeat: clones no matcher can tell apart."""
    copies = -(-spec.entities // len(PERSONS))  # rounded up
    g = generate(spec, pd.concat([PERSONS] * copies, ignore_index=True), COMPANIES, TOWNS)
    return g.df, g.truth


def accepted(engine: DuckDB) -> tuple[pd.Series, pd.Series, pd.DataFrame]:
    """Return the method's answer at its design threshold, as a match run there would offer it and people take it whole:
    each record's entity, its entity by the rules' pairs alone, and the model's pairs taken.

    Taken are every rule pair, and the model's pairs there or above with a name compared (named), from the run's scored.
    """
    scored = engine.frame("SELECT * FROM scored")
    model = scored[scored["generators"].notna() & scored["named"] & (scored["points"] >= LINE)]
    rules = scored.loc[scored["rule"].notna(), ["id_l", "id_r"]]
    ids = engine.frame("SELECT id FROM records ORDER BY id")["id"]
    return closure(pd.concat([rules, model[["id_l", "id_r"]]], ignore_index=True), ids), closure(rules, ids), model


def closure(edges: pd.DataFrame, ids: pd.Series) -> pd.Series:
    """Return each record of `ids` with its entity, the pairs `edges` (id_l, id_r) taken, by transitive closure
    (nayose.entities_of)."""
    pairs = [dict(l=left, r=right) for left, right in edges[["id_l", "id_r"]].itertuples(index=False)]
    joined = {x["id"]: x["entity"] for x in json.loads(entities_of.of(json.dumps({"pairs": pairs})))}
    return pd.Series([joined.get(x, x) for x in ids], index=ids.to_numpy())


THRESHOLDS = (0, 2, 4, 6, 8, 10, 12)  # points: match runs from keep_from up


def by_threshold(engine: DuckDB, truth: pd.DataFrame) -> pd.DataFrame:
    """Return what each threshold's match run gives (every scored pair at it or above, as match.sql lists them).

    It is decided by reviewers who take each true pair it lists and no other: the pairs they review, true, of two people
    of one household, or false, and the recall their decisions give, by transitive closure. The last row takes every
    true pair the keys or the rules found, whatever its points: what the scores lose below keep_from, and the most any
    threshold can reach.
    """
    true_entity, household = labelled(truth)
    ids = engine.frame("SELECT id FROM records ORDER BY id")["id"]
    e, h = true_entity.reindex(ids.to_numpy()), household.reindex(ids.to_numpy())
    scored = engine.frame("SELECT id_l, id_r, points, rule FROM scored")
    found = pd.concat(
        [engine.frame("SELECT l AS id_l, r AS id_r FROM cands"), scored.loc[scored["rule"].notna(), ["id_l", "id_r"]]]
    ).drop_duplicates()
    listed = {f"{t:g} points": scored[scored["points"] >= t] for t in THRESHOLDS} | {
        "every pair the keys or rules found": found
    }
    rows = []
    for name, pairs in listed.items():
        same = pairs["id_l"].map(true_entity).to_numpy() == pairs["id_r"].map(true_entity).to_numpy()
        false = false_pairs(pairs["id_l"], pairs["id_r"], household)
        rows.append(
            dict(
                listed=name,
                pairs=len(pairs),
                true=int(same.sum()),
                household=int((~same & ~false).sum()),
                false=int(false.sum()),
                recall=round(entity_metrics(closure(pairs[same], ids), e, h)["recall"], 4),
            )
        )
    return pd.DataFrame(rows)


# ---------- a run's entities against the truth ----------
#
# Each metric is a group-by over records or pairs: no pair is enumerated. Each record has its engine entity (the run's)
# and its true entity (the labels'). Where the labels name each record's household, a pair of two people of one
# household is neither true nor false: it is counted apart (`household`), and people decide it. A false pair joins two
# households.


def c2(counts: pd.Series) -> int:
    """Return the pairs inside groups of these sizes."""
    return int((counts * (counts - 1) // 2).sum())


def wilson(k: int, n: int) -> tuple[float, float]:
    """Return the 95% Wilson interval of a proportion k/n. Where k is 0 its upper end is about 4/n: no error seen only
    bounds the rate."""
    if n == 0:
        return 0.0, 1.0
    z = 1.96
    p, d = k / n, 1 + z * z / n
    centre, half = (p + z * z / (2 * n)) / d, z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, centre - half), min(1.0, centre + half)


def pair_metrics(engine_entity: pd.Series, true_entity: pd.Series, household: pd.Series) -> dict[str, Any]:
    """Return the pairwise TP/FP/FN of the engine's entities vs the true ones, from engine entity × true entity counts,
    the pairs of one household's people counted apart."""
    tp = c2(pd.DataFrame({"c": engine_entity.to_numpy(), "e": true_entity.to_numpy()}).value_counts())
    hh = c2(pd.DataFrame({"c": engine_entity.to_numpy(), "h": household.to_numpy()}).value_counts()) - tp
    predicted, actual = c2(engine_entity.value_counts()), c2(true_entity.value_counts())
    fp = predicted - tp - hh
    return dict(TP=tp, FP=fp, FN=actual - tp, household=hh, recall=tp / actual if actual else 1.0)


def entity_metrics(engine_entity: pd.Series, true_entity: pd.Series, household: pd.Series) -> dict[str, Any]:
    """Return pair_metrics, with recall's Wilson interval and the false-pair rate's upper end."""
    m = pair_metrics(engine_entity, true_entity, household)
    lo, hi = wilson(m["TP"], m["TP"] + m["FN"])
    return dict(**m, recall_lo=lo, recall_hi=hi, fp_rate_hi=wilson(m["FP"], m["TP"] + m["FP"])[1])


def false_pairs(left: pd.Series, right: pd.Series, household: pd.Series) -> pd.Series:
    """Return whether each pair (its IDs on the left and the right) is false: of two households."""
    return left.map(household).ne(right.map(household))


def labelled(truth: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """Return each record's true entity, and its household, by its ID."""
    t = truth.set_index("CONT_ID")
    return t["ENTITY_ID"], t["HOUSEHOLD_ID"]


# ---------- what is measured ----------


def links(model: pd.DataFrame) -> dict[str, Any]:
    """The model's links taken, and the false ones the model expects among them (the sum of 1 − match probability)."""
    return dict(model_links=len(model), expected_false=round(float((1 - model["match_probability"]).sum()), 2))


def quality(engine: DuckDB, truth: pd.DataFrame) -> dict[str, Any]:
    """A run's entities at the design threshold (accepted) against the truth: after the rules, and at the end; and its
    model links that are false. Pairs of two people of one household are counted apart (household_merges)."""
    engine_entity, rules, model = accepted(engine)
    true_entity, household = labelled(truth)
    e, h = true_entity.reindex(engine_entity.index), household.reindex(engine_entity.index)
    m = entity_metrics(engine_entity, e, h)
    return dict(
        rules_recall=round(pair_metrics(rules, e, h)["recall"], 4),
        recall=round(m["recall"], 4),
        interval=f"{m['recall_lo']:.3f}–{m['recall_hi']:.3f}",
        false_merges=int(m["FP"]),
        fp_rate_at_most=f"{m['fp_rate_hi']:.2%}",
        household_merges=int(m["household"]),
        **links(model),
        false_links=int(false_pairs(model["id_l"], model["id_r"], household).sum()),
    )


def scenarios() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return each scenario's quality, and the first one's by threshold."""
    typos = {k: 2 * getattr(SPEC, k) for k in ("name_typo_rate", "phone_typo_rate", "address_typo_rate")}
    specs = {
        "as reported (seed 0)": SPEC,
        "seed 1": replace(SPEC, seed=1),
        "seed 2": replace(SPEC, seed=2),
        "typos doubled": replace(SPEC, **typos),
        "fields emptier (last column 45% filled)": replace(SPEC, rate_end=0.45),
    }
    rows, thresholds = [], pd.DataFrame()
    for i, (name, spec) in enumerate(specs.items()):
        records, truth = population(spec)
        part = split_by_entity(truth, SPLIT).to_numpy()
        folder = OUT / f"population_{i}"
        folder.mkdir(parents=True, exist_ok=True)
        for half in ("train", "test"):
            records[part == half].to_parquet(folder / f"{half}.parquet", index=False)
        train, test = DuckDB(), DuckDB()
        nayose.build(train, [folder / "train.parquet"])  # the model fitted on train, as a run fits it
        nayose.build(test, [folder / "test.parquet"], model=train.value("SELECT fitted FROM fit"))
        rows.append(dict(scenario=name, **quality(test, truth)))
        print(rows[-1], flush=True)
        if spec is SPEC:
            thresholds = by_threshold(test, truth)
            print(thresholds, flush=True)
        train.close()
        test.close()
    return pd.DataFrame(rows), thresholds


def cost(entities: list[int], memory_limit: str) -> pd.DataFrame:
    """Return what a build of each population costs, its model fitted on the file itself, as a real run's is."""
    rows = []
    for n in entities:
        records, truth = population(replace(SPEC, entities=n))
        folder = OUT / f"cost_{n}"
        folder.mkdir(parents=True, exist_ok=True)
        records.to_parquet(folder / "records.parquet", index=False)
        size = len(records)
        del records  # the build's process needs the memory
        rows.append(dict(records=size, **one_build(folder, truth if n <= len(PERSONS) else None, memory_limit)))
        print(rows[-1], flush=True)
    return pd.DataFrame(rows)


def one_build(folder: Path, truth: pd.DataFrame | None, memory_limit: str) -> dict[str, Any]:
    """Build the folder's records.parquet with `python -m nayose build`, in a process of its own, so that the peak
    memory is the build's; return its seconds, that peak, and its quality where the labels are given."""
    shutil.rmtree(folder / "run", ignore_errors=True)  # a fresh folder: the run measured whole
    command = [sys.executable, "-m", "nayose", "build", str(folder / "records.parquet"), "--out", str(folder / "run")]
    command += ["--compute", f"temp_directory={OUT / 'spill'}"]
    command += [f"memory_limit={memory_limit}"] if memory_limit else []
    done = subprocess.run(command, cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", check=False)
    if done.returncode:  # a row too: how far a size gets
        print(f"failed: {done.stderr[-2000:]}", flush=True)
        return dict(seconds="failed: " + done.stdout.strip().splitlines()[-1][:120])
    # the largest build's yet, as they grow: in bytes on macOS, in KB elsewhere
    peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / (1e9 if sys.platform == "darwin" else 1e6)
    said = json.loads(done.stdout.strip().splitlines()[-1])
    engine = DuckDB(folder / "run" / "run.duckdb")
    unknown = dict.fromkeys(("recall", "false_merges", "fp_rate_at_most", "false_links"), "—")
    found = quality(engine, truth) if truth is not None else unknown | links(accepted(engine)[2])
    engine.close()
    return dict(
        seconds=said["seconds"],
        peak_memory_gb=round(peak, 2),
        **{f"{stage} s": seconds for stage, seconds in said["steps"].items()},
        **{k: found[k] for k in (*unknown, "model_links", "expected_false")},
    )


def growth(curve: pd.DataFrame) -> float | None:
    """Return the exponent the seconds grow by with the records, N^a, or None with fewer than two builds that ended."""
    ended = curve[pd.to_numeric(curve["seconds"], errors="coerce").notna()]
    if len(ended) < 2:
        return None
    return round(float(np.polyfit(np.log(ended["records"]), np.log(ended["seconds"].astype(float)), 1)[0]), 2)


def markdown(df: pd.DataFrame) -> str:
    """Return a table as GitHub writes one."""
    rows = [df.columns, ["---"] * len(df.columns), *df.itertuples(index=False)]
    return "\n".join("| " + " | ".join(map(str, row)) + " |" for row in rows)


REPORT = """# Benchmark

Written by `{command}`: the method (`nayose/sql/`, `nayose/config.toml`) through nayose's build, the run without labels
on DuckDB, on generated populations. Nothing is re-tuned. A run merges nothing by itself; each is measured at the
method's design threshold ({line:g} points), as people would take a match run there whole: every rule pair, and the
model's pairs at it or above with a name compared, joined by transitive closure.

## Quality: scenarios

Each population's test split, with λ and m fitted on its train split without labels and u measured on the test split, as
a run does. `false_merges` are pairs of records in one of the run's entities that are two true entities; `false_links`
are the model's links between two true entities, and `expected_false` the false links the model expects among its own
(the sum of 1 − match probability), known without labels.

{robust}

## Quality: by threshold

The first scenario's test split, as a match run at each threshold lists its pairs (every scored pair at it or above),
decided by reviewers who take each true pair it lists and no other. `pairs` is what they review: `true` pairs,
`household` pairs (two people of one household) and `false` ones. `recall` is what their decisions give, by transitive
closure. The last row takes every true pair the keys or the rules found, whatever its points: what the scores lose below
`keep_from` ({keep_from:g} points), where the run keeps no pair, and the most any threshold can reach; the rest of the
true pairs no key or rule finds.

{thresholds}

## Cost: files of growing size (time grows like N^{growth})

Each file is resolved by `python -m nayose build` in a process of its own, fitted on the file itself; DuckDB memory
limit: {limit}. Peak memory is the process's, Python included. Each stage's seconds: its own column. `fit` (on
{fit_records:,} records) and the u sample of the file inside it ({u_max_pairs:,.0f} pairs) grow far slower than the file
(the fit's sample is fixed; only u's exact counts read every record), so at these sizes the total grows far slower than
N. Above {personas:,} entities personas repeat, so those rows measure cost only.

{curve}
"""


def main() -> None:
    """Measure the quality and the cost, and write reports/benchmark.md."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument(
        "--entities",
        type=int,
        nargs="+",
        default=[10_000, 20_000, 40_000, 60_000],
        help="population sizes of the cost curve",
    )
    parser.add_argument("--memory-limit", default="", help="DuckDB's, e.g. 8GB (default: DuckDB's own, 80%% of RAM)")
    args = parser.parse_args()
    (robust, thresholds), curve = scenarios(), cost(args.entities, args.memory_limit)
    config = method.config()
    report = REPORT.format(
        command=shlex.join(["scripts/benchmark.py", *sys.argv[1:]]),
        line=LINE,
        keep_from=float(config["score"]["keep_from"]),
        robust=markdown(robust),
        thresholds=markdown(thresholds),
        growth=growth(curve),
        limit=args.memory_limit or "nayose's default (a quarter of the machine's memory)",
        fit_records=int(config["fit"]["fit_records"]),
        u_max_pairs=float(config["fit"]["u_max_pairs"]),
        personas=len(PERSONS),
        curve=markdown(curve),
    )
    path = ROOT / "reports" / "benchmark.md"
    path.parent.mkdir(exist_ok=True)
    path.write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
