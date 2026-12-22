"""report.txt: the run on a page, with no record's value in it, from report.sql's tables.

    report_text(engine, steps, job)   report.txt, after a build or an update has run report.sql
    report_reviewed(engine)           REVIEWED, report.txt's last section, made again by a decide (__main__.py)
On DuckDB a build's report.txt also shows what helps make better keys (report_keys), and every report people's
decisions by points (report_reviewed): the records' values are read in memory, and only counts are written.
"""

import collections
import itertools
import json
import math
import platform
import re
import subprocess
from collections.abc import Callable
from datetime import datetime
from typing import Any, cast

import duckdb
import pandas as pd
from rapidfuzz.distance import OSA, Editop, Levenshtein

import nayose
from nayose import method, plan_keys
from nayose.engines import DuckDB, Engine, quoted, sql_text
from nayose.method import COMPARISONS, HERE, Config

BLANK = "".join(ch for ch in map(chr, range(0x3001)) if ch.isspace())  # a blank value's characters: Python's whitespace
FIELDS = (  # a record's fields, as report.txt lists them
    "full_name",
    "person_name",
    "given_name",
    "company_name",
    "any_name",
    "address",
    "address_code",
    "postal_code",
    "prefecture",
    "town_code",
    "city",
    "phone",
    "customer_id",
    "birth_date",
)


def report_text(engine: Engine, steps: dict[str, float], job: str) -> str:
    """Return report.txt from report.sql's tables: the run on a page, with no record's value in it.

    `steps` holds each stage's seconds. The page has a section each: what ran, the summary, each field's fill and look,
    the input's columns no field reads, the batch's candidates by points and each band's commonest patterns, the
    entities' sizes, each stage and the slowest statements, each generator's pairs, the keys the score listed with,
    the model and the largest blocks;
    on DuckDB, after a build, what helps make better keys (report_keys), and last people's decisions by points
    (report_reviewed). O(F + C) over the report's tables.
    """
    c, values = method.config(), method.values_of("report")
    counts = engine.frame("SELECT counts.* FROM report").iloc[0]
    added = None if job == "build" else int(counts["added"])
    fill = {f: counts[f] / max(counts["records"], 1) for f in FIELDS}
    generators = engine.frame("SELECT x.* FROM report, UNNEST(generators) AS x ORDER BY x.pairs DESC, x.g")
    notes = json.loads(engine.value("SELECT notes FROM fit"))
    sections = [
        report_header(engine, steps, added),
        report_summary(engine, c, counts, added, fill),
        report_fields(engine, fill),
        report_unmapped(engine, c, json.loads(values["looks"])),
        report_scores(engine, values["edges"]),
        report_patterns(engine, values["floor"], values["patterns_shown"]),
        report_entities(engine),
        report_steps(counts, notes, steps),
        report_slowest(),
        report_generators(generators),
        report_coverage(engine, c),
        report_model(engine, c, notes),
        report_blocks(generators, counts),
        *(report_keys(engine, c) if isinstance(engine, DuckDB) and job == "build" else []),
        *([report_reviewed(engine)] if isinstance(engine, DuckDB) else []),
    ]  # last: a decide makes it again
    return "\n".join(line for section in sections for line in section) + "\n"


def number(x: float) -> str:
    """Return a count as people read it, with thousands separated: 12,345."""
    return f"{int(x):,}"


def number_of(counts: pd.Series) -> Callable[[str], str]:
    """Return n(column): that column of report.sql's counts as people read it (number)."""
    return lambda column: number(counts[column])


def percent(x: float | None) -> str:
    """Return a share as report.txt prints it, or a dash where there is none."""
    return "—" if x is None or pd.isna(x) else f"{x:.1%}"


def text_table(df: pd.DataFrame) -> list[str]:
    """Return `df` as the lines of a plain-text table: numbers right-aligned, text left, so the page stays narrow."""
    if not len(df):
        return ["  none"]
    rows = [list(map(str, df.columns)), *([str(v) for v in r] for r in df.itertuples(index=False))]
    columns = range(len(df.columns))
    width = [max(len(r[i]) for r in rows) for i in columns]
    numeric = [all(re.fullmatch(r"[-+]?[\d,.]+(%|e[-+]\d+)?|—", r[i]) for r in rows[1:]) for i in columns]
    return [
        "  "
        + "  ".join(v.rjust(w) if right else v.ljust(w) for v, w, right in zip(r, width, numeric, strict=True)).rstrip()
        for r in rows
    ]


def report_header(engine: Engine, steps: dict[str, float], added: int | None) -> list[str]:
    """Return the report's first lines: when, what ran, the code, the method the run was built by, the engine, the
    machine and the time taken."""
    if engine.name == "duckdb":
        threads, memory = engine.rows("SELECT current_setting('threads'), current_setting('memory_limit')")[0]
        engine_line = f"duckdb {duckdb.__version__}"
    else:
        threads, memory, engine_line = "—", "—", engine.name
    run = "build" if added is None else f"update of {added:,} new records"
    machine = f"{platform.system()} {platform.machine()}"
    built_by = engine.value("SELECT fingerprint FROM method")  # the build's, as the deploy hashed its mapping
    return [
        f"RUN REPORT · {datetime.now().astimezone():%Y-%m-%d %H:%M %z} · {run} · no record's value in it",
        f"code {code_version()} · method {built_by[:12]}",
        f"python {platform.python_version()} · {engine_line} · {machine}",
        f"{threads} threads · memory limit {memory} · took {sum(steps.values()):,.1f} s",
        "",
    ]


def report_summary(
    engine: Engine, c: Config, counts: pd.Series, added: int | None, fill: dict[str, float]
) -> list[str]:
    """Return the SUMMARY section: records, pairs scored, entities, and notes on placeholders and empty fields."""
    n = number_of(counts)
    placeholders = engine.rows("SELECT p.field, COUNT(*) FROM placeholders AS p GROUP BY p.field ORDER BY p.field")
    without = {f: int(counts["records"] - counts[f]) for f, _ in placeholders if f in counts}
    records_line = n("records") + (f", {added:,} of them new" if added is not None else "")
    if counts["set_aside"]:
        records_line += f"; {n('set_aside')} set aside (set_aside)"
    in_batch = " in this batch" if added is not None else ""
    least = c["records"]["placeholder_min"]
    summary = [
        ("records", records_line),
        (
            "scored",
            f"{n('scored')} pairs scored{in_batch}, {n('ruled')} of them a rule's too: "
            "scored, which a match run reads at its threshold (python -m nayose match)",
        ),
        (
            "entities",
            f"{n('entities')}; {n('by_people')} records joined by people's decisions; "
            f"the largest holds {n('largest')} record{'s' * bool(counts['largest'] != 1)}",
        ),
    ]
    for field, count in placeholders:
        if field in without:
            owner = "one entity" if field == "customer_id" else "evidence"
            note = (
                f"{field}: {count:,} value{'s' * bool(count != 1)} held by {least}+ records read as missing, "
                f"a placeholder and not {owner}'s ({without[field]:,} records without one)"
            )
            summary.append(("note", note))
    summary += [("note", f"{f} only {x:.1%} filled: check its mapping") for f, x in fill.items() if x < 0.05]
    return ["SUMMARY", *(f"  {what:<12} {value}" for what, value in summary), ""]


def report_fields(engine: Engine, fill: dict[str, float]) -> list[str]:
    """Return the FIELDS section: each field's fill, and how its values look on a sample."""
    shape = engine.frame("SELECT x.* FROM report, UNNEST(fields) AS x").set_index("field")
    rows = []
    for f in FIELDS:
        length, longest = shape.at[f, "length"], shape.at[f, "longest"]
        rows.append(
            dict(
                field=f,
                filled=percent(fill[f]),
                looks_right=percent(shape.at[f, "looks_right"]),
                top_value=percent(shape.at[f, "top_value"]),
                no_letters=percent(shape.at[f, "no_letters"]),
                length="" if pd.isna(length) else f"{length:.0f}",
                longest="" if pd.isna(longest) else number(longest),
            )
        )
    sample = int(method.config()["report"]["sample_records"])
    return [
        f"FIELDS  (looks right, top value, no letters, length: on a sample of {sample:,} records)",
        *text_table(pd.DataFrame(rows)),
        "",
    ]


def report_unmapped(engine: Engine, c: Config, looks: dict[str, str]) -> list[str]:
    """Return the COLUMNS NOT MAPPED section, on DuckDB only, where the input's own columns can be read by name."""
    columns = unmapped(engine, c, looks) if isinstance(engine, DuckDB) else None
    if columns is None or not len(columns):
        return []
    shown = columns.head(30)
    share = [percent(x) if f else "" for f, x in zip(shown["looks_like"], shown["share"], strict=True)]
    table = pd.DataFrame(
        dict(
            column=shown["column"],
            filled=shown["filled"].map(percent),
            distinct=shown["distinct"].map(percent),
            looks_like=shown["looks_like"],
            share=share,
        )
    )
    more = [f"  and {len(columns) - len(shown):,} more"] if len(columns) > len(shown) else []
    return [
        "COLUMNS NOT MAPPED  (no field reads them; filled, distinct and the field their values look most like: "
        f"on the first {int(c['report']['sample_records']):,} records)",
        *text_table(table),
        *more,
        "",
    ]


def report_scores(engine: Engine, edges: list[float]) -> list[str]:
    """Return the SCORES section: the candidates scored, by bands of points between `edges`."""
    scored: dict[int, int] = dict(engine.rows("SELECT x.band, x.pairs FROM report, UNNEST(scores) AS x"))
    rows = [dict(points=band_label(edges, i), candidates=f"{scored[i]:,}") for i in sorted(scored) if scored[i]]
    return ["SCORES  (the candidates scored, by points)", *text_table(pd.DataFrame(rows)), ""]


def band_label(edges: list[float], i: int) -> str:
    """Return band i of points as people read it: band i holds the points at i of `edges` or more (band_sql)."""
    if i == -1:
        return "under keep_from"
    if i == 0:
        return f"below {edges[0]:g}"
    if i == len(edges):
        return f"{edges[-1]:g} and up"
    return f"{edges[i - 1]:g} to {edges[i]:g}"


def band_sql(edges: list[float]) -> str:
    """Return a pair's band of points in DuckDB's SQL, as report.sql's scores give it: the edges at or below."""
    return " + ".join(f"(points >= {e!r})::INT" for e in edges)


def report_patterns(
    engine: Engine, floor: float, shown: int, table: str = "(SELECT x.* FROM report, UNNEST(patterns) AS x)"
) -> list[str]:
    """Return the PATTERNS BY SCORE section: each band's `shown` most common patterns of levels, below and from
    `floor` (report.sql's patterns, or a table like it)."""
    label_of = {
        (comparison, gamma): label
        for comparison, gamma, label in engine.rows("SELECT comparison, gamma, label FROM model")
    }
    patterns = engine.frame(f"SELECT * FROM {table} ORDER BY up DESC, nth")

    def band(up: bool) -> str:
        return f"{floor:g} and up" if up else f"below {floor:g}"

    def level(x: pd.Series, k: str) -> str:
        gamma = x[f"gamma_{k}"]
        return "missing" if pd.isna(gamma) or gamma < 0 else label_of[k, int(gamma)]

    rows = [
        dict(
            band=band(x["up"]),
            pairs=number(x["n"]),
            points=f"{x['mean_points']:.1f}",
            **{k: level(x, k) for k in COMPARISONS},
        )
        for _, x in patterns.iterrows()
    ]
    more = []  # a band with more than the patterns shown: how many more, and their pairs
    for up, band_rows in patterns.groupby("up", sort=False):
        if band_rows["patterns"].iloc[0] > shown:
            pairs = int(band_rows["total"].iloc[0]) - int(band_rows["n"].sum())
            more.append(f"  {band(up)}: {int(band_rows['patterns'].iloc[0]) - shown:,} patterns more, {pairs:,} pairs")
    return [
        "PATTERNS BY SCORE  (the keys' pairs the run keeps, below and from the review floor: "
        f"each band's {shown} most common levels)",
        *text_table(pd.DataFrame(rows)),
        *more,
        "",
    ]


def report_entities(engine: Engine) -> list[str]:
    """Return the ENTITIES section: how many entities hold each number of records."""
    sizes: dict[int, int] = dict(engine.rows("SELECT x.size, x.entities FROM report, UNNEST(entities) AS x"))
    bins = [("1", 1, 1), ("2", 2, 2), ("3", 3, 3), ("4", 4, 4), ("5–9", 5, 9), ("10–49", 10, 49), ("50+", 50, math.inf)]
    counted = []
    for name, low, high in bins:
        if total := sum(v for k, v in sizes.items() if low <= k <= high):
            counted.append(f"{name}: {total:,}")
    return ["ENTITIES  (size: how many)", "  " + " · ".join(counted), ""]


def report_steps(counts: pd.Series, notes: dict[str, Any], steps: dict[str, float]) -> list[str]:
    """Return the STEPS section: each stage's seconds, with what it made."""
    n = number_of(counts)
    facts = dict(
        records=f"added {n('added')} · set_aside {n('set_aside')}",
        fit=f"fit_records {notes['fit_records']:,}",
        score=f"candidates {n('candidates')} · scored {n('scored')} · rule pairs {n('ruled')} · "
        f"oversized_listed {n('oversized_listed')} · oversized_skipped {n('oversized_skipped')}",
        decide=f"decided {n('decided')} · entities {n('entities')}",
    )
    rows = [dict(step=s, seconds=f"{x:.2f}", facts=facts.get(s, "")) for s, x in steps.items()]
    return ["STEPS", *text_table(pd.DataFrame(rows)), ""]


def report_slowest() -> list[str]:
    """Return the SLOWEST STATEMENTS section: the job's statements that took longest, from TIMES (__init__.py).

    None where the job's statements ran where its process doesn't see them (BigQuery's procedures).
    """
    slowest = sorted(nayose.TIMES.items(), key=lambda kv: -kv[1])[:10]  # shortcut: the 10 slowest
    if not slowest:
        return []
    return [
        "SLOWEST STATEMENTS  (seconds · the stage file and the table the statement makes)",
        *(f"  {seconds:7.2f}  {label}" for label, seconds in slowest),
        "",
    ]


def report_generators(generators: pd.DataFrame) -> list[str]:
    """Return the GENERATORS section: the pairs each generator's keys list, most first."""
    table = pd.DataFrame(dict(generator=generators["name"], pairs=generators["pairs"].map(number)))
    return ["GENERATORS  (pairs each lists, most first)", *text_table(table), ""]


def report_coverage(engine: Engine, c: Config) -> list[str]:
    """Return the COVERAGE section, from score.sql's key_plan (plan_keys.py): the patterns of levels whose points reach
    keep_from at the run's size, the generators that listed them (each pattern by its cheapest key that surely lists
    its pairs), those left out, and the patterns that no key lists for sure (likely) or at all (holes)."""
    plan = json.loads(engine.value("SELECT plan FROM key_plan"))
    head = (
        f"COVERAGE  ({plan['patterns']:,} patterns of levels reach keep_from, {float(c['score']['keep_from']):g} "
        "points; each is listed by its cheapest key that surely shares its pairs)"
    )
    most_first = sorted(plan["cheapest"].items(), key=lambda x: -x[1])
    table = pd.DataFrame(dict(generator=[g for g, _ in most_first], patterns=[f"{n:,}" for _, n in most_first]))
    left_out = ", ".join(plan["left_out"]) or "none"
    shown = [
        f"  likely only ({', '.join(x['keys'])}): {' · '.join(x['levels'])} ({x['points']:+.1f})"
        for x in plan["likely"]
    ]
    shown += [f"  no key: {' · '.join(x['levels'])} ({x['points']:+.1f})" for x in plan["holes"]]
    return [head, *text_table(table), f"  left out, as a cheaper key lists their pairs: {left_out}", *shown, ""]


def report_model(engine: Engine, c: Config, notes: dict[str, Any]) -> list[str]:
    """Return the MODEL section: the prior, what EM learned from, and each level's m, u and bits."""
    fit_row = engine.frame("SELECT * FROM fit").iloc[0]
    levels = engine.frame("SELECT comparison, label, file_m, file_u, bits FROM model ORDER BY position, gamma DESC")
    prior = json.loads(fit_row["fitted"])["prior_bits"]
    skipped = f"; no pair shares {', '.join(notes['skipped'])}" if notes.get("skipped") else ""
    anchors = notes.get("prior") or {}
    counted = (
        f" from {anchors['agree']:,} pairs equal on name and {anchors['anchor']} ({anchors['chance']:,.0f} by chance)"
        if anchors
        else ""
    )
    head = (
        f"MODEL  (prior {prior:.2f} bits at the build's {number(fit_row['records'])} records{counted}; "
        f"fitted on {number(fit_row['fit_records'])} records{skipped})"
    )
    grown = engine.value("SELECT COUNT(*) FROM records") / max(int(fit_row["records"]), 1) - 1
    if grown >= float(c["fit"]["rebuild_after"]):  # a pair drifts k·log2(1 + grown) bits: k exact levels
        head += f"\n  the run has grown {grown:.0%} since its build, whose u it scores with: build again"
    learned = []
    if notes.get("em_pairs"):
        learned.append("  EM learned from: " + " · ".join(f"{k} {v:,} pairs" for k, v in notes["em_pairs"].items()))
    table = pd.DataFrame(
        dict(
            comparison=levels["comparison"],
            level=levels["label"],
            m=levels["file_m"].map(lambda x: f"{x:.4f}" if x >= 1e-3 else f"{x:.2e}"),
            u=levels["file_u"].map(lambda x: f"{x:.2e}"),
            bits=levels["bits"].map(lambda x: f"{x:.2f}"),
        )
    )
    adjusted = [f"  {k} {lv}: {why} (EM said {was:+.2f} bits)" for k, lv, why, was in notes.get("file_adjusted", [])]
    most, commonest, held = engine.rows(
        "SELECT w.name_most, w.name_most - LOG(GREATEST(MAX(c.n), 2) - 1, 2), MAX(c.n) "
        "FROM level_bits AS w, name_counts AS c GROUP BY w.name_most"
    )[0]
    named = [
        f"  name exact weighs by its name: {most:.2f} bits for a name two records hold, {commonest:.2f} for the "
        f"commonest, held by {number(held)}; the level's bits above are its average"
    ]
    return [head, *learned, *text_table(table), *adjusted, *named, ""]


def report_blocks(generators: pd.DataFrame, counts: pd.Series) -> list[str]:
    """Return the BLOCKS section: the generators with oversized blocks, and the six that list the most pairs a
    record."""
    blocks = generators.assign(per_record=generators["pairs"] / max(int(counts["records"]), 1))
    busiest = blocks.nlargest(6, "per_record")["name"]
    shown = blocks[(blocks["oversized"] > 0) | blocks["name"].isin(busiest)]
    shown = shown.sort_values("per_record", ascending=False, kind="stable")
    table = pd.DataFrame(
        dict(
            generator=shown["name"],
            per_record=shown["per_record"].map(lambda x: f"{x:.2f}"),
            largest=shown["largest"].map(number),
            oversized=shown["oversized"].map(number),
        )
    )
    return [
        f"BLOCKS  ({number(generators['pairs'].sum())} pairs the generators' keys list, before dedupe)",
        *text_table(table),
    ]


def unmapped(engine: DuckDB, c: Config, looks: dict[str, str]) -> pd.DataFrame | None:
    """Return the input's columns that no field reads (config.toml's [input] columns), on its first rows.

    For each column: the share filled, the share of filled values held once, and the field whose look ([report.looks])
    its values have most, with that share; best fit first. DuckDB only: it reads the file's own columns by
    their names. O(sample · columns · fields).
    """
    read = {x.casefold() for x in c["input"]["columns"]}
    columns = [x for x, _ in engine.columns("input") if x.casefold() not in read]
    if not columns:
        return None
    con = engine.con
    cast = ", ".join(f"CAST({quoted(x)} AS VARCHAR) AS {quoted(x)}" for x in columns)
    sample = int(c["report"]["sample_records"])
    con.execute(f"CREATE OR REPLACE TEMP TABLE nayose_sample AS SELECT {cast} FROM input LIMIT {sample}")
    n = max(1, con.execute("SELECT COUNT(*) FROM nayose_sample").fetchall()[0][0])
    con.execute(
        "CREATE OR REPLACE TEMP TABLE nayose_values AS SELECT * FROM "  # a table, read by every thread
        "(UNPIVOT nayose_sample ON COLUMNS(*) INTO NAME c VALUE v)"
    )
    shares = "".join(f", AVG(regexp_matches(v, {sql_text(regex)})::INT)" for regex in looks.values())
    counted = con.execute(
        f"SELECT c, COUNT(*), COUNT(DISTINCT v){shares} "  # one pass over the sample: every look
        "FROM nayose_values WHERE trim(v, ?) <> '' GROUP BY c",
        [BLANK],
    ).fetchall()
    con.execute("DROP TABLE nayose_values")
    shape = {x: (k / n, d / max(1, k)) for x, k, d, *_ in counted}
    fits: dict[str, dict[str, float]] = {x: {} for x in columns}
    fits |= {x: dict(zip(looks, matched, strict=True)) for x, _, _, *matched in counted}
    best = {x: max(fits[x].items(), key=lambda kv: kv[1], default=("", 0.0)) for x in columns}
    rows = [
        dict(
            column=x,
            filled=shape.get(x, (0.0, 0.0))[0],
            distinct=shape.get(x, (0.0, 0.0))[1],
            looks_like=best[x][0] if best[x][1] > 0 else "",
            share=best[x][1],
        )
        for x in columns
    ]
    return pd.DataFrame(rows).sort_values(["share", "filled"], ascending=False, kind="stable", ignore_index=True)


def code_version() -> str:
    """Return the commit the code is at, with a + when this copy's tracked files differ from it."""

    def git(*args: str) -> str:
        # outside a repository: no output, so "unknown"
        done = subprocess.run(["git", "-C", str(HERE), *args], capture_output=True, text=True, timeout=10, check=False)
        return done.stdout.strip()

    try:
        head, dirty = git("rev-parse", "--short", "HEAD"), git("status", "--porcelain", "--untracked-files=no")
        return (head or "unknown") + ("+" if dirty else "")
    except (OSError, subprocess.SubprocessError):
        return "unknown"


# ---------- what helps make better keys: on DuckDB, counts alone ----------

KEYED = {  # each field a key or a comparison reads: its column as records holds it, and as the keys read it
    "name": ("person_name", "person_name__kana_fold"),
    "given": ("given_name", "given_name__kana_fold"),
    "company": ("company_name", "company_name__nfkc_strip_legal_form_kana_fold"),
    "address": ("address", "addresses__address"),
    "addr_code": ("address_code", "address_codes"),
    "postal": ("postal_code", "postal_codes"),
    "phone": ("phone", "phones"),
    "cif": ("customer_id", "customer_ids"),
    "birth": ("birth_date", "birth_date"),
}
KINDS = (
    "same",
    "same once folded",
    "missing, one",
    "missing, both",
    "1 replaced, start",
    "1 replaced, middle",
    "1 replaced, end",
    "1 added or dropped, start",
    "1 added or dropped, middle",
    "1 added or dropped, end",
    "2 neighbours swapped",
    "same letters, reordered",
    "one inside the other",
    "2 edits",
    "3 or more edits",
)
LISTED = ("address", "addr_code", "postal", "phone", "cif")  # those of KEYED that the keys read from a record's list
# MISSED's probe: each field alone, wider than any key, and where a record's values of it are
WIDE = {
    "postal_code": "UNNEST(postal_codes)",
    "phone": "UNNEST(phones)",
    "address_code": "UNNEST(address_codes)",
    "birth_date": "UNNEST([birth_date])",
}
READ = 20_000  # shortcut: DIFFERENCES reads this many matches, by hash; raise it if a kind's share is too rough
AT_LEAST = 20  # shortcut: a shape or a confusion shown needs this many values, so none points to a record; never lower
SHOWN = 12  # shortcut: the most sets, patterns and confusions a section lists; raise it if the rest matter
# D a digit, K katakana, H hiragana, C kanji, A a Latin letter, _ a space; Ｄ, Ａ, ＿ full width; ｋ half width
CHARACTER_KINDS = (
    ("0", "9", "D"),
    ("０", "９", "Ｄ"),
    ("ァ", "ヺ", "K"),
    ("ｦ", "ﾝ", "ｋ"),
    ("ぁ", "ゖ", "H"),
    ("一", "鿿", "C"),
    ("㐀", "䶿", "C"),
    ("々", "々", "C"),
    ("A", "Z", "A"),
    ("a", "z", "A"),
    ("Ａ", "Ｚ", "Ａ"),
    ("ａ", "ｚ", "Ａ"),
    (" ", " ", "_"),
    ("　", "　", "＿"),
)


def report_keys(engine: DuckDB, c: Config) -> list[list[str]]:
    """Return the sections that help make better keys, after a build on DuckDB, in its session (score.sql's functions,
    generators and level_bits): FILLED TOGETHER, SHAPES, KEYS, TRIAL KEYS, MISSED, DIFFERENCES and CONFUSED. A match
    is a pair scored at [lookup] likely_from or more with a name compared, or a rule's pair."""
    points = float(c["lookup"]["likely_from"])
    engine.con.execute(
        "CREATE OR REPLACE TEMP TABLE key_matches AS SELECT id_l, id_r, rule IS NOT NULL AS ruled, "
        "string_split(COALESCE(generators, ''), '+') AS generators FROM scored "
        "WHERE rule IS NOT NULL OR (points >= ? AND named)",
        [points],
    )
    sample = int(c["report"]["sample_records"])
    return [
        report_filled(engine),
        report_shapes(engine, sample),
        report_key_table(engine, c),
        report_trials(engine, c, sample, points),
        report_missed(engine, sample, points),
        *report_differences(engine),
    ]


def report_filled(engine: DuckDB) -> list[str]:
    """Return FILLED TOGETHER: the commonest sets of fields a record has filled. A key reaches only the records that
    fill every field it reads."""
    flags = ", ".join(f"{column} IS NOT NULL AS {k}" for k, (column, _) in KEYED.items())
    sets = engine.con.execute(f"SELECT {flags}, COUNT(*) AS n FROM records GROUP BY ALL ORDER BY n DESC").df()
    shown, total = sets.head(SHOWN), max(int(sets["n"].sum()), 1)
    rows = [
        dict(records=number(r["n"]), share=percent(r["n"] / total), **{k: "x" if r[k] else "" for k in KEYED})
        for _, r in shown.iterrows()
    ]
    rest = len(sets) - len(shown)
    more = [f"  {rest:,} sets more, {total - int(shown['n'].sum()):,} records"] * (rest > 0)
    return [
        "FILLED TOGETHER  (the commonest sets of fields filled, x a field filled)",
        *text_table(pd.DataFrame(rows)),
        *more,
        "",
    ]


def runs(kinds: str) -> str:
    """Return text of characters' kinds as its runs: each run's kind, with its length past one (DD-DDDD → D2-D4)."""
    counted = ((kind, len(list(run))) for kind, run in itertools.groupby(kinds))
    return "".join(kind + (str(n) if n > 1 else "") for kind, n in counted)


def kinds_sql(x: str) -> str:
    """Return DuckDB SQL giving the text `x` with each character its kind (CHARACTER_KINDS), any other character
    itself. A Latin letter's ranges go first: the other kinds are letters themselves, which a later range must not read
    again."""
    ranges: dict[str, str] = {}  # each kind's ranges, one regex a kind
    for low, high, kind in sorted(CHARACTER_KINDS, key=lambda k: k[2] not in ("A", "Ａ")):
        ranges[kind] = ranges.get(kind, "") + f"{low}-{high}"
    for kind, chars in ranges.items():
        x = f"regexp_replace({x}, '[{chars}]', '{kind}', 'g')"
    return x


def report_shapes(engine: DuckDB, sample: int) -> list[str]:
    """Return SHAPES: each input column's commonest shapes, mapped or not, on the input's first `sample` rows.

    DuckDB reads the characters' kinds (kinds_sql) and counts each column's distinct texts of kinds: Python makes
    each distinct one a shape, never a value. A tie is broken as the values come, by the row a shape is first in.
    """
    con, columns = engine.con, [x for x, _ in engine.columns("input")]
    read = con.execute(f"SELECT COUNT(*) FROM (SELECT 1 FROM input LIMIT {sample})").fetchall()[0][0]
    # a table, read by every thread: the sample alone is one row group, one thread
    con.execute(
        "CREATE OR REPLACE TEMP TABLE nayose_values AS SELECT * FROM (UNPIVOT (SELECT rowid AS nayose_row, "
        f"CAST(COLUMNS(*) AS VARCHAR) FROM input LIMIT {sample}) ON COLUMNS(* EXCLUDE (nayose_row)) "
        "INTO NAME c VALUE v)"
    )
    counted = con.execute(
        f"SELECT c, {kinds_sql('v')} AS k, COUNT(*), MIN(nayose_row) FROM nayose_values "
        "WHERE trim(v, ?) <> '' GROUP BY c, k",
        [BLANK],
    ).fetchall()
    con.execute("DROP TABLE nayose_values")
    found: dict[str, dict[str, list[int]]] = {x: {} for x in columns}  # each column's shapes: [values, the first row]
    for x, kinds, n, first in counted:
        held = found[x].setdefault(runs(kinds), [0, first])
        held[0], held[1] = held[0] + n, min(held[1], first)
    rows = []
    for column, shapes in found.items():
        values = sum(n for n, _ in shapes.values())
        commonest = sorted(shapes.items(), key=lambda kv: (-kv[1][0], kv[1][1]))[:4]  # shortcut: 4 a column
        top = [f"{s} {n / values:.0%}" for s, (n, _) in commonest if n >= AT_LEAST]
        rows.append(
            dict(
                column=column,
                filled=percent(values / max(read, 1)),
                shapes=number(len(shapes)),
                commonest=" · ".join(top),
            )
        )
    return [
        f"SHAPES  (each input column's commonest shapes, on its first {sample:,} rows: D a digit, K katakana, "
        f"H hiragana, C kanji, A a letter, _ a space, Ｄ Ａ ＿ ｋ full or half width; {AT_LEAST}+ values a shape)",
        *text_table(pd.DataFrame(rows)),
        "",
    ]


def report_key_table(engine: DuckDB, c: Config) -> list[str]:
    """Return KEYS: each generator's candidates, its matches, those only it finds, its index rows, its biggest block
    and its blocks of [score] oversized records or more (gated); then the generators that can go together losing no
    match. O(C + K) for C candidates and K index rows."""
    con = engine.con
    table = con.execute(f"""
      WITH listed AS (SELECT g, COUNT(*) AS candidates
                      FROM (SELECT UNNEST(string_split(generators, '+')) AS g FROM cands) GROUP BY g),
      found AS (SELECT g, COUNT(*) AS matches, COUNT(CASE WHEN NOT ruled AND len(generators) = 1 THEN 1 END) AS only_it
                FROM (SELECT UNNEST(generators) AS g, generators, ruled FROM key_matches) GROUP BY g),
      blocks AS (SELECT g, SUM(n) AS index_rows, MAX(n) AS largest,
                        COUNT(CASE WHEN n >= {int(c["score"]["oversized"])} THEN 1 END) AS gated
                 FROM (SELECT g, COUNT(*) AS n FROM every_key GROUP BY g, key) GROUP BY g)
      SELECT name AS generator, COALESCE(candidates, 0) AS candidates, COALESCE(matches, 0) AS matches,
             COALESCE(only_it, 0) AS only_it, COALESCE(index_rows, 0) AS index_rows, COALESCE(largest, 0) AS largest,
             COALESCE(gated, 0) AS gated
      FROM (SELECT UNNEST(key_generators(), recursive := true)) AS n LEFT JOIN listed ON listed.g = n.name
      LEFT JOIN found ON found.g = n.name LEFT JOIN blocks ON blocks.g = n.g
      ORDER BY only_it DESC, candidates DESC, name""").df()

    sets = [
        (set(g), n)
        for g, n in con.execute(  # the matches no rule finds, by their generators: read once
            "SELECT generators, COUNT(*) FROM key_matches WHERE NOT ruled AND generators <> [''] GROUP BY generators"
        ).fetchall()
    ]

    def lost(drop: list[str]) -> int:  # the matches each of whose generators would go, which no rule finds
        return sum(n for g, n in sets if g <= set(drop))

    drop = list(table.loc[table["only_it"] == 0, "generator"])
    while lost(drop):
        drop.remove(min(drop, key=lambda k: lost([x for x in drop if x != k])))
    ((only, every),) = con.execute(
        "SELECT COUNT(CASE WHEN list_has_all(?, string_split(generators, '+')) THEN 1 END), COUNT(*) FROM cands", [drop]
    ).fetchall()
    index = int(table.loc[table["generator"].isin(drop), "index_rows"].sum()), int(table["index_rows"].sum())
    found = zip(table["matches"], table["candidates"], strict=True)
    shown = table.assign(share=[percent(m / n) if n else "—" for m, n in found])
    counted = ["candidates", "matches", "only_it", "index_rows", "largest", "gated"]
    shown[counted] = shown[counted].map(number)
    return [
        "KEYS  (each generator: the pairs its keys list, the matches among them and those only it finds, its index "
        "rows, its biggest block and its gated blocks)",
        *text_table(shown[["generator", *counted[:2], "share", *counted[2:]]]),
        f"  can go together, losing no match: {', '.join(sorted(drop)) or 'none'}; their index rows "
        f"{index[0]:,} of {index[1]:,}, the candidates only they list {only:,} of {every:,}",
        "",
    ]


def deletions(x: str, rest: str | None = None) -> str:
    """Return the SQL of a deletion key of the column `x` (and `rest` before it), from records, as score.sql's
    made_keys makes one: `x` with one character dropped, or none, a key each."""
    key, read = ("rest || CHR(31) || ", f", {rest} AS rest") if rest else ("", "")
    return (
        f"SELECT {key}SUBSTR(x, 1, i - 1) || SUBSTR(x, i + 1) AS key, id "
        f"FROM (SELECT {x} AS x{read}, id FROM records WHERE {x} IS NOT NULL), "
        "UNNEST(GENERATE_ARRAY(1, LENGTH(x) + 1)) AS i "
        "WHERE i = 1 OR i > LENGTH(x) OR SUBSTR(x, i - 1, 1) <> SUBSTR(x, i, 1)"
    )


def pair_key(*columns: str) -> str:
    """Return the SQL of a key of `columns` joined, from records, as score.sql's made_keys makes one."""
    return f"SELECT {' || CHR(31) || '.join(columns)} AS key, id FROM records"


# TRIAL KEYS: keys no generator makes yet, tried on a build before they list a pair. Each: its key from records, in
# BigQuery's SQL as score.sql's made_keys writes one (a key used moves there), and what two records sharing it share, as
# score.sql's generators say it. They lean on the names, the field filled most often.
TRIALS = {
    "name_deletions": (deletions("person_name__kana_fold"), "name_fold_del1"),  # a typo in the name, whatever else
    "name_deletions_prefecture": (deletions("person_name__kana_fold", "prefecture"), "name_fold_del1+prefecture"),
    "name_reading_city": (pair_key("person_name__kana_fold_long_vowel", "city"), "name_reading+city"),
    "name_reading_town_code": (pair_key("person_name__kana_fold_long_vowel", "town_code"), "name_reading+town_code"),
    "name_letters": (  # the reading's letters in order: a family and a given name swapped, or two letters
        "SELECT ARRAY_TO_STRING(ARRAY(SELECT ch FROM UNNEST(SPLIT(person_name__kana_fold_long_vowel, '')) AS ch "
        "ORDER BY ch), '') AS key, id FROM records WHERE person_name__kana_fold_long_vowel IS NOT NULL",
        "name_letters",
    ),
    "given_name_city": (pair_key("given_name__kana_fold", "city"), "given+city"),  # a family name changed
}


def report_trials(engine: DuckDB, c: Config, sample: int, points: float) -> list[str]:
    """Return TRIAL KEYS: what each of TRIALS would add, measured on the run. Its keys are made for every record;
    `sample` records by hash are each paired with every record sharing one of a trial's keys in a block of fewer than
    [score] oversized records (a bigger one the gate would sample), and the pairs scored as the run scores them. For
    each trial: its pairs a record, those at keep_from or more and the matches among them (`points` or more, a name
    compared), and how many of each the run didn't keep (new); and, from plan_keys.py, the patterns of levels at
    keep_from that it would surely list and no generator used surely lists.
    O(K + S·B) for K trial keys and B records a block."""
    keys = " UNION ALL ".join(f"SELECT '{name}' AS trial, key, id FROM ({sql})" for name, (sql, _) in TRIALS.items())
    engine.run(f"CREATE OR REPLACE TEMP TABLE trial_keys AS SELECT * FROM ({keys}) WHERE key IS NOT NULL")
    keep_from, oversized = float(c["score"]["keep_from"]), int(c["score"]["oversized"])
    sample = min(sample, engine.value("SELECT COUNT(*) FROM records"))
    engine.run(
        """CREATE OR REPLACE TEMP TABLE trial_pairs AS
      WITH sized AS (SELECT trial, key, id, COUNT(*) OVER (PARTITION BY trial, key) AS n FROM trial_keys),
      s AS (SELECT id FROM records ORDER BY er_hash(id) LIMIT @sample),
      p AS (SELECT DISTINCT a.trial, LEAST(a.id, b.id) AS l, GREATEST(a.id, b.id) AS r
            FROM sized AS a JOIN s USING (id) JOIN sized AS b ON b.trial = a.trial AND b.key = a.key AND b.id <> a.id
            WHERE a.n < @oversized),
      levelled AS (
        SELECT q.l, q.r, name_level(x, y, name_score(x, y)) AS gamma_name, nc.n AS name_held,
               gamma_company(x, y) AS gamma_company,
               gamma_address(x, y) AS gamma_address, gamma_phone(x, y) AS gamma_phone, gamma_cif(x, y) AS gamma_cif,
               gamma_birth(x, y) AS gamma_birth
        FROM (SELECT DISTINCT l, r FROM p) AS q JOIN compared AS x ON x.id = q.l JOIN compared AS y ON y.id = q.r
        LEFT JOIN name_counts AS nc ON nc.person_name = x.person_name),
      weighed AS (
        SELECT l, r, gamma_name >= 0 OR gamma_company >= 0 AS named,
               points_of(gamma_name, name_held, gamma_company, gamma_address, gamma_phone, gamma_cif, gamma_birth,
                         w) AS points
        FROM levelled CROSS JOIN level_bits AS w)
      SELECT p.trial, p.l, p.r, w.points, w.named,
             s.id_l IS NOT NULL AS kept
      FROM p LEFT JOIN weighed AS w USING (l, r) LEFT JOIN scored AS s ON s.id_l = p.l AND s.id_r = p.r""",
        {"sample": sample, "oversized": oversized},
    )
    table = engine.con.execute(
        """
      WITH blocks AS (SELECT trial, SUM(n) AS index_rows, MAX(n) AS largest, COUNT(CASE WHEN n >= ? THEN 1 END) AS gated
                      FROM (SELECT trial, COUNT(*) AS n FROM trial_keys GROUP BY trial, key) GROUP BY trial),
      found AS (SELECT trial, COUNT(*) AS pairs, COUNT(CASE WHEN points >= ? THEN 1 END) AS at_floor,
                       COUNT(CASE WHEN points >= ? AND NOT kept THEN 1 END) AS new_at_floor,
                       COUNT(CASE WHEN points >= ? AND named THEN 1 END) AS matches,
                       COUNT(CASE WHEN points >= ? AND named AND NOT kept THEN 1 END) AS new_matches
                FROM trial_pairs GROUP BY trial)
      SELECT t.trial, COALESCE(pairs, 0) / ? AS per_record, COALESCE(at_floor, 0) AS at_floor,
             COALESCE(new_at_floor, 0) AS new_at_floor, COALESCE(matches, 0) AS matches,
             COALESCE(new_matches, 0) AS new_matches, COALESCE(index_rows, 0) AS index_rows,
             COALESCE(largest, 0) AS largest, COALESCE(gated, 0) AS gated
      FROM (SELECT UNNEST(?) AS trial) AS t LEFT JOIN blocks USING (trial) LEFT JOIN found USING (trial)
      ORDER BY new_matches DESC, new_at_floor DESC, trial""",
        [oversized, keep_from, keep_from, points, points, max(sample, 1), list(TRIALS)],
    ).df()
    gains = trial_gains(engine, keep_from)
    table["patterns"] = table["trial"].map(lambda n: number(gains.get(n, 0)))
    table["per_record"] = table["per_record"].map(lambda x: f"{x:.2f}")
    counted = ["at_floor", "new_at_floor", "matches", "new_matches", "index_rows", "largest", "gated"]
    table[counted] = table[counted].map(number)
    runs = engine.value("SELECT COUNT(*) FROM cands") * 2 / max(engine.value("SELECT COUNT(*) FROM records"), 1)
    return [
        f"TRIAL KEYS  (keys no generator makes yet, tried on {sample:,} records by hash: each one's pairs through "
        f"a trial's blocks of fewer than {oversized} records; new: the run didn't keep the pair. The run's own "
        f"keys list {runs:.2f} pairs a record. patterns: at keep_from, those it would surely list and no key "
        f"used surely lists)",
        *text_table(table[["trial", "per_record", *counted[:4], "patterns", *counted[4:]]]),
        "",
    ]


def trial_gains(engine: DuckDB, keep_from: float) -> dict[str, int]:
    """Return, for each of TRIALS, the patterns of levels at `keep_from` it would surely list and no generator
    surely lists (plan_keys.py, given the run's model and prior, key_generators and level_atoms)."""
    rows = engine.con.execute
    given = dict(
        model=[
            dict(comparison=c, gamma=g, label=lb, bits=b)
            for c, g, lb, b in rows(
                "SELECT comparison, gamma, label, IF(comparison = 'name' AND gamma = 6, "  # as
                "(SELECT name_most FROM level_bits), bits) FROM model"
            ).fetchall()
        ],  # key_plan
        prior_bits=engine.value("SELECT prior_bits FROM level_bits"),
        floor=keep_from,
        generators=[
            *(
                dict(name=n, shares=s, cost=0)
                for n, s in engine.rows("SELECT x.name, x.shares FROM UNNEST(key_generators()) AS x")
            ),
            *(dict(name=n, shares=[s], cost=0, used=False) for n, (_, s) in TRIALS.items()),
        ],
        levels=[
            dict(comparison=c, gamma=g, sure=s, likely=lk)
            for c, g, s, lk in engine.rows(
                "SELECT x.comparison, x.gamma, x.sure, x.likely FROM UNNEST(level_atoms()) AS x"
            )
        ],
    )
    gains: dict[str, int] = json.loads(plan_keys.plan(json.dumps(given)))["trials"]
    return gains


def report_missed(engine: DuckDB, sample: int, points: float) -> list[str]:
    """Return MISSED: the matches a probe finds that the keys and rules didn't list. The probe pairs `sample` records
    by hash with every record sharing a field of WIDE, and levels and scores the pairs as score.sql does. A missed
    match a key holds sits in a block the gate skipped; the others no key holds, by their levels. O(S·B) for B
    records a WIDE block."""
    keys = " UNION ALL ".join(
        f"SELECT '{f}' AS wide, key, id FROM records, {values} AS key WHERE key IS NOT NULL"
        for f, values in WIDE.items()
    )
    engine.run(
        f"""CREATE OR REPLACE TEMP TABLE probe AS
      WITH k AS ({keys}), s AS (SELECT id FROM records ORDER BY er_hash(id) LIMIT @sample),
      p AS (SELECT LEAST(a.id, b.id) AS l, GREATEST(a.id, b.id) AS r,
                   STRING_AGG(DISTINCT a.wide, '+' ORDER BY a.wide) AS wide
            FROM k AS a JOIN s USING (id) JOIN k AS b ON b.wide = a.wide AND b.key = a.key AND b.id <> a.id
            GROUP BY 1, 2),
      levelled AS (
        SELECT l, r, wide, name_level(x, y, name_score(x, y)) AS gamma_name, nc.n AS name_held,
               gamma_company(x, y) AS gamma_company,
               gamma_address(x, y) AS gamma_address, gamma_phone(x, y) AS gamma_phone, gamma_cif(x, y) AS gamma_cif,
               gamma_birth(x, y) AS gamma_birth
        FROM p JOIN compared AS x ON x.id = p.l JOIN compared AS y ON y.id = p.r
        LEFT JOIN name_counts AS nc ON nc.person_name = x.person_name),
      weighed AS (
        SELECT lv.*,
               points_of(gamma_name, name_held, gamma_company, gamma_address, gamma_phone, gamma_cif, gamma_birth,
                         w) AS points
        FROM levelled AS lv CROSS JOIN level_bits AS w WHERE gamma_name >= 0 OR gamma_company >= 0)
      SELECT m.*, s.id_l IS NOT NULL AS listed FROM weighed AS m LEFT JOIN scored AS s ON s.id_l = m.l AND s.id_r = m.r
      WHERE m.points >= @points""",
        {"sample": sample, "points": points},
    )
    con = engine.con
    con.execute("""CREATE OR REPLACE TEMP TABLE missed_pairs AS WITH m AS (SELECT * FROM probe WHERE NOT listed),
      keyed AS (SELECT DISTINCT m.l, m.r FROM m JOIN every_key AS a ON a.id = m.l
                JOIN every_key AS b ON b.id = m.r AND b.g = a.g AND b.key = a.key)
      SELECT m.*, k.l IS NOT NULL AS keyed FROM m LEFT JOIN keyed AS k USING (l, r)""")
    ((found, keyed, lost),) = con.execute(
        "SELECT (SELECT COUNT(*) FROM probe), COUNT(CASE WHEN keyed THEN 1 END), "
        "COUNT(CASE WHEN NOT keyed THEN 1 END) FROM missed_pairs"
    ).fetchall()
    by_key = con.execute(
        "SELECT wide AS probe_key, COUNT(*) AS pairs FROM missed_pairs WHERE NOT keyed "
        "GROUP BY wide ORDER BY pairs DESC, wide"
    ).df()
    counted, best = (method.with_query("report", "report", name) for name in ("levels_counted", "patterns"))
    engine.run(
        f"CREATE OR REPLACE TEMP TABLE missed_patterns AS WITH levels_counted AS ({counted}) {best}".replace(
            "batch_scored", "(SELECT * FROM missed_pairs WHERE NOT keyed)"
        ),
        {"floor": points, "keep_from": float(method.config()["score"]["keep_from"]), "patterns_shown": SHOWN},
    )
    return [
        f"MISSED  ({sample:,} records by hash, each paired with every record sharing its {', '.join(WIDE)}: "
        f"the matches among them)",
        f"  {found:,} matches; the run listed {found - keyed - lost:,}; a key holds {keyed:,} but its block was "
        f"gated; no key or rule: {lost:,}",
        "  no key or rule, by the probe's key that found them:",
        *text_table(by_key),
        "  no key or rule, by their levels:",
        *report_patterns(engine, points, SHOWN, "missed_patterns")[1:],
    ]


def difference(a: str | None, b: str | None, x: str, y: str) -> tuple[str, tuple[str, str] | None]:
    """Return how two records' values of a field differ, as standardized (a, b) and as the keys read them (x, y, ''
    for none), one of KINDS; and the two characters where one replaced the other."""
    if missing := pd.isna(a) + pd.isna(b):
        return ("missing, one", "missing, both")[missing - 1], None
    if a == b:
        return "same", None
    if x == y:
        return "same once folded", None
    if sorted(x) == sorted(y):
        return ("same letters, reordered", "2 neighbours swapped")[OSA.distance(x, y) == 1], None
    edits = Levenshtein.editops(x, y)
    if len(edits) > 1:
        inside = x in y or y in x
        return "one inside the other" if inside else {2: "2 edits"}.get(len(edits), "3 or more edits"), None
    edit = cast(Editop, edits[0])  # its type stub says a slice's type too
    at = edit.src_pos  # the same in y: both begin alike up to the one edit
    where = {max(len(x), len(y)) - 1: "end", 0: "start"}.get(at, "middle")
    return (f"1 replaced, {where}", (x[at], y[at])) if edit.tag == "replace" else (f"1 added or dropped, {where}", None)


def report_differences(engine: DuckDB) -> list[list[str]]:
    """Return DIFFERENCES: how the two records of a match differ, field by field (READ matches by hash, and the missed
    matches no key holds); and CONFUSED: the characters that replace each other in them, as the keys read them."""
    columns = ", ".join(
        # a value both hold is the same; else the first of each record's values stands for them
        f"x.{a} AS {k}_a, IF(list_has_any(x.{b}, y.{b}), x.{a}, y.{a}) AS {k}_b, "
        f"COALESCE(x.{b}[1], '') AS {k}_x, COALESCE(y.{b}[1], '') AS {k}_y"
        if k in LISTED
        else f"x.{a} AS {k}_a, y.{a} AS {k}_b, COALESCE(x.{b}, '') AS {k}_x, COALESCE(y.{b}, '') AS {k}_y"
        for k, (a, b) in KEYED.items()
    )
    pairs = engine.con.execute(f"""
      SELECT 'matches' AS among, {columns}
      FROM (SELECT id_l, id_r FROM key_matches ORDER BY hash(id_l, id_r) LIMIT {READ}) AS p
      JOIN records AS x ON x.id = p.id_l JOIN records AS y ON y.id = p.id_r
      UNION ALL
      SELECT 'missed, no key', {columns}
      FROM missed_pairs AS p JOIN records AS x ON x.id = p.l JOIN records AS y ON y.id = p.r WHERE NOT p.keyed""").df()
    kinds: collections.Counter[tuple[str, str, str]] = collections.Counter()
    confused: collections.Counter[tuple[str, ...]] = collections.Counter()
    for row in pairs.to_dict("records"):
        for k in KEYED:
            kind, swapped = difference(row[f"{k}_a"], row[f"{k}_b"], row[f"{k}_x"], row[f"{k}_y"])
            kinds[row["among"], k, kind] += 1
            confused.update([(k, *sorted(swapped))] if swapped else [])
    lines = [
        "DIFFERENCES  (how the two records of a match differ, field by field, as the keys read them: "
        "a share of the pairs)"
    ]
    for among, n in pairs["among"].value_counts().items():
        rows = [
            dict(kind=kind, **{k: percent(kinds[among, k, kind] / n) if kinds[among, k, kind] else "" for k in KEYED})
            for kind in KINDS
            if any(kinds[among, k, kind] for k in KEYED)
        ]
        lines += [f"  {among} ({n:,} pairs)", *text_table(pd.DataFrame(rows))]
    top = [
        dict(field=k, one=one, other=other, times=number(n))
        for (k, one, other), n in confused.most_common(SHOWN)
        if n >= AT_LEAST
    ]
    return [
        [*lines, ""],
        [
            f"CONFUSED  (the characters that replace each other in a one-character difference above, "
            f"as the keys read them: {AT_LEAST}+ times)",
            *text_table(pd.DataFrame(top)),
            "",
        ],
    ]


def report_reviewed(engine: DuckDB) -> list[str]:
    """Return REVIEWED, report.txt's last section: people's latest decisions on the scored pairs, by the pair's band of
    points, so each band's share of true matches is measured, not the model's."""
    edges = method.values_of("report")["edges"]
    rows = [
        dict(
            points=band_label(edges, band),
            decided=number(n),
            match=number(m),
            no_match=number(n - m),
            match_share=percent(m / n),
        )
        for band, n, m in engine.con.execute(
            f"SELECT {band_sql(edges)} AS band, COUNT(*), COUNT(CASE WHEN d.decision = 'match' THEN 1 END) "
            "FROM decisions AS d JOIN scored AS s USING (id_l, id_r) WHERE d.latest GROUP BY band ORDER BY band"
        ).fetchall()
    ]
    keep_from = method.config()["score"]["keep_from"]  # the floor config.toml sets, never a number of the report's
    none = [
        f"  none yet: python -m nayose match --out RUN --threshold {keep_from:g} --sample N lists N pairs "
        "across the bands for people to decide; python -m nayose decide FILE --out RUN reads them back"
    ]
    return [
        "REVIEWED  (people's latest decisions on the scored pairs, by their points)",
        *(text_table(pd.DataFrame(rows)) if rows else none),
        "",
    ]
