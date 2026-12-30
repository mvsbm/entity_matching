"""report.txt: the run on a page, with no record's value in it, from report.sql's tables.

    report_text(run, steps, job)   report.txt, after a build or an update has run report.sql
    report_reviewed(engine)        REVIEWED, report.txt's last section, made again by a decide (__main__.py)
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
from datetime import datetime
from typing import cast

import duckdb
import pandas as pd
from rapidfuzz.distance import OSA, Editop, Levenshtein

from nayose import method
from nayose.engines import DuckDB, Engine, quoted, sql_text
from nayose.method import HERE, Config
from nayose.run import Run

BLANK = "".join(ch for ch in map(chr, range(0x3001)) if ch.isspace())  # a blank value's characters: Python's whitespace


def report_text(run: Run, steps: dict[str, float], job: str) -> str:
    """Return report.txt from report.sql's tables: the run on a page, with no record's value in it.

    `steps` holds each stage's seconds. Each function below gives a section. On DuckDB, a build's page also has what
    helps make better keys (report_keys), and last stand people's decisions by points, which a decide makes again."""
    engine, c, values = run.engine, method.config(), method.values_of("report")
    counts = engine.frame("SELECT counts.* FROM report").iloc[0]
    kinds = engine.frame("SELECT x.* FROM report, UNNEST(kinds) AS x ORDER BY x.pairs DESC, x.kind")
    added = None if job == "build" else int(counts["added"])
    sections = [
        report_header(engine, steps, added),
        report_summary(engine, c, counts, added),
        report_fields(engine, c, counts),
        report_unmapped(engine, c),
        report_scores(engine, values["edges"]),
        report_patterns(engine, values["floor"], values["patterns_shown"]),
        report_sizes(engine),
        report_steps(run, counts, steps),
        report_coverage(engine, c, kinds),
        report_model(engine, c),
        *(report_keys(engine, c) if isinstance(engine, DuckDB) and job == "build" else []),
        *([report_reviewed(engine)] if isinstance(engine, DuckDB) else []),
    ]
    return "\n".join(line for section in sections for line in section) + "\n"


def number(x: float) -> str:
    """Return a count as people read it, with thousands separated: 12,345."""
    return f"{int(x):,}"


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
    engine_line = engine.name
    if isinstance(engine, DuckDB):
        threads, memory = engine.rows("SELECT current_setting('threads'), current_setting('memory_limit')")[0]
        engine_line = f"duckdb {duckdb.__version__} · {threads} threads · memory limit {memory}"
    run = "build" if added is None else f"update of {added:,} new records"
    return [
        f"RUN REPORT · {datetime.now().astimezone():%Y-%m-%d %H:%M %z} · {run} · no record's value in it",
        f"code {code_version()} · method {engine.value('SELECT fingerprint FROM method')[:12]}",
        f"python {platform.python_version()} · {engine_line} · {platform.system()} {platform.machine()}",
        f"took {sum(steps.values()):,.1f} s",
        "",
    ]


def report_summary(engine: Engine, c: Config, counts: pd.Series, added: int | None) -> list[str]:
    """Return the SUMMARY section: the records, the pairs kept, the entities, and the dummy values of each field."""
    n = {k: number(v) for k, v in counts.items()}
    aside = f"; {n['set_aside']} set aside (set_aside)" if counts["set_aside"] else ""
    dummies = engine.rows("SELECT d.field, COUNT(*), SUM(d.n) FROM dummy_values AS d GROUP BY d.field ORDER BY d.field")
    least = c["records"]["dummy_min"]
    return [
        "SUMMARY",
        f"  records      {n['records']}{'' if added is None else f', {added:,} of them new'}{aside}",
        f"  pairs kept   {n['kept']}{'' if added is None else ' in this batch'}, {n['ruled']} of them by a strict rule "
        "too: scored_pairs, which a match lists for people (python -m nayose match)",
        f"  entities     {n['entities']}; {n['joined']} records joined by people's decisions; "
        f"the largest holds {n['largest']}",
        *(
            f"  dummy value  {field}: {values:,} held by {least}+ records, read as missing in {number(held)} of them"
            for field, values, held in dummies
        ),
        "",
    ]


def report_fields(engine: Engine, c: Config, counts: pd.Series) -> list[str]:
    """Return the FIELDS section: how many records fill each field, and how its values look on a sample."""
    fields = engine.frame("SELECT x.* FROM report, UNNEST(fields) AS x")
    order = list(c["report"]["looks"])
    rows = [
        dict(
            field=x["field"],
            filled=percent(x["filled"] / max(counts["records"], 1)),
            looks_right=percent(x["looks_right"]),
            top_value=percent(x["top_value"]),
            no_letters=percent(x["no_letters"]),
            length="" if pd.isna(x["length"]) else f"{x['length']:.0f}",
            longest="" if pd.isna(x["longest"]) else number(x["longest"]),
        )
        for x in sorted(fields.to_dict("records"), key=lambda x: order.index(x["field"]))
    ]
    sample = int(c["report"]["sample_records"])
    head = f"FIELDS  (looks right, top value, no letters, length: on a sample of {sample:,} records)"
    return [head, *text_table(pd.DataFrame(rows)), ""]


def report_unmapped(engine: Engine, c: Config) -> list[str]:
    """Return the COLUMNS NOT MAPPED section, on DuckDB only, where the input's own columns can be read by name."""
    columns = unmapped(engine, c) if isinstance(engine, DuckDB) else None
    if columns is None or not len(columns):
        return []
    shown = columns.head(30)
    share = [percent(x) if f else "" for f, x in zip(shown["looks_like"], shown["share"], strict=True)]
    shares = {k: shown[k].map(percent) for k in ("filled", "distinct")}
    table = pd.DataFrame(dict(column=shown["column"], **shares, looks_like=shown["looks_like"], share=share))
    return [
        "COLUMNS NOT MAPPED  (no field reads them; filled, distinct and the field their values look most like: "
        f"on the first {int(c['report']['sample_records']):,} records)",
        *text_table(table),
        *[f"  and {len(columns) - len(shown):,} more"] * (len(columns) > len(shown)),
        "",
    ]


def report_scores(engine: Engine, edges: list[float]) -> list[str]:
    """Return the SCORES section: the candidates, by bands of points between `edges`."""
    scored: dict[int, int] = dict(engine.rows("SELECT x.band, x.pairs FROM report, UNNEST(scores) AS x"))
    rows = [dict(points=band_label(edges, i), candidates=f"{scored[i]:,}") for i in sorted(scored) if scored[i]]
    return ["SCORES  (the candidates, by points)", *text_table(pd.DataFrame(rows)), ""]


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
    """Return the AGREEMENTS section: the `shown` commonest ways that pairs agree, from `floor` up and below it
    (report.sql's patterns, or a table like it)."""
    words = {(c, level): said for c, level, said in engine.rows("SELECT comparison, level, words FROM model")}
    names = (
        engine.value("SELECT comparisons()") if isinstance(engine, DuckDB) else list(dict.fromkeys(c for c, _ in words))
    )
    patterns = engine.frame(f"SELECT * FROM {table} ORDER BY up DESC, nth")
    lines = []
    for up, rows in patterns.groupby("up", sort=False):
        lines.append(f"  {'from' if up else 'below'} {floor:g} points:")
        for _, x in rows.iterrows():
            agreed = ((name, level) for name, level in zip(names, x["agreement"], strict=True) if level >= 0)
            said = " · ".join(f"{name}: {words[name, level]}" for name, level in agreed)
            lines.append(f"  {number(x['n']):>12}  {x['mean_points']:6.1f}  {said}")
        if (rest := int(rows["patterns"].iloc[0]) - len(rows)) > 0:
            lines.append(f"  {rest:,} ways more, {int(rows['total'].iloc[0]) - int(rows['n'].sum()):,} pairs")
    head = f"AGREEMENTS  (how the pairs kept agree: the pairs, their mean points, the {shown} commonest ways of a band)"
    return [head, *(lines or ["  none"]), ""]


def report_sizes(engine: Engine) -> list[str]:
    """Return the ENTITIES section: how many entities hold each number of records."""
    sizes: dict[int, int] = dict(engine.rows("SELECT x.size, x.entities FROM report, UNNEST(sizes) AS x"))
    bins = [("1", 1, 1), ("2", 2, 2), ("3", 3, 3), ("4", 4, 4), ("5–9", 5, 9), ("10–49", 10, 49), ("50+", 50, math.inf)]
    counted = {name: sum(v for k, v in sizes.items() if low <= k <= high) for name, low, high in bins}
    return ["ENTITIES  (size: how many)", "  " + " · ".join(f"{name}: {n:,}" for name, n in counted.items() if n), ""]


def report_steps(run: Run, counts: pd.Series, steps: dict[str, float]) -> list[str]:
    """Return the STEPS section: each stage's seconds, what the pairs stage found, and the ten slowest statements, if
    they ran where this process sees them (not in BigQuery's procedures)."""
    slowest = sorted(run.times.items(), key=lambda kv: -kv[1])[:10]  # shortcut: the 10 slowest
    return [
        "STEPS  (seconds)",
        "  " + " · ".join(f"{step} {seconds:.1f}" for step, seconds in steps.items()),
        f"  {number(counts['candidates'])} candidates; {number(counts['big_listed'])} big blocks listed, "
        f"{number(counts['big_skipped'])} skipped",
        *(f"  {seconds:7.2f}  {label}" for label, seconds in slowest),
        "",
    ]


def report_coverage(engine: Engine, c: Config, kinds: pd.DataFrame) -> list[str]:
    """Return the KEYS section: the kinds of blocking key that list the pairs, with their pairs and their blocks, those
    left out, and the agreements that no key lists for sure (key_plan). An update lists with its build's keys, so it has
    no plan of its own."""
    plan = json.loads(engine.value("SELECT plan FROM key_plan") or "null")
    columns = ("pairs", "largest", "big")
    lines = text_table(pd.DataFrame(dict(key=kinds["name"], **{k: kinds[k].map(number) for k in columns})))
    if plan is None:
        return ["KEYS  (the pairs that each kind of key lists, its largest block and its big blocks)", *lines, ""]
    unsure = [(x, f"likely only ({', '.join(x['keys'])})") for x in plan["likely"]]
    unsure += [(x, "no key") for x in plan["holes"]]
    return [
        f"KEY PLAN  ({plan['patterns']:,} ways to agree reach {float(c['pairs']['keep_from']):g} points, and these are "
        "the cheapest keys that list them all: the pairs of each, its largest block and its big blocks)",
        *text_table(pd.DataFrame([row for row in _rows(kinds, columns) if row["key"] in plan["lists"]])),
        f"  left out, as the others list their pairs: {', '.join(plan['left_out']) or 'none'}",
        *(f"  {why}: {' · '.join(x['levels'])} ({x['points']:+.1f})" for x, why in unsure),
        "",
    ]


def _rows(kinds: pd.DataFrame, columns: tuple[str, ...]) -> list[dict[str, str]]:
    """Return a row for each kind of key, its counts as people read them."""
    return [dict(key=x["name"], **{k: number(x[k]) for k in columns}) for x in kinds.to_dict("records")]


def report_model(engine: Engine, c: Config) -> list[str]:
    """Return the MODEL section: the prior, what it was learned from, and what each level is worth."""
    fit = engine.frame("SELECT * FROM fit").iloc[0]
    notes, records = json.loads(fit["notes"]), int(fit["records"])
    levels = pd.DataFrame(json.loads(fit["fitted"])["levels"])  # in the comparisons' order, the closest level first
    size = f"{number(records)} records; learned on {number(fit['fit_records'])}"
    lines = [f"MODEL  (prior {fit['prior_bits']:.2f} bits at {size})"]
    if anchor := notes.get("prior"):
        lines.append(
            f"  the prior comes from {anchor['agree']:,} pairs equal on name and {anchor['anchor']}, "
            f"{anchor['chance']:,.0f} of them by chance"
        )
    grown = engine.value("SELECT COUNT(*) FROM records") / max(records, 1) - 1
    if grown >= float(c["model"]["rebuild_after"]):
        lines.append(f"  the run has grown {grown:.0%} since its build, whose model it scores with: build again")
    if notes.get("em_pairs"):
        lines.append("  learned from: " + " · ".join(f"{k} {v:,} pairs" for k, v in notes["em_pairs"].items()))
    if notes.get("skipped"):
        lines.append(f"  no pair shares {', '.join(notes['skipped'])}")
    table = pd.DataFrame(
        dict(
            comparison=levels["comparison"],
            level=levels["words"],
            m=levels["file_m"].map(lambda x: f"{x:.4f}" if x >= 1e-3 else f"{x:.2e}"),
            u=levels["file_u"].map(lambda x: f"{x:.2e}"),
            bits=levels["bits"].map(lambda x: f"{x:.2f}"),
        )
    )
    said = {
        (name, level): words for name, level, words in levels[["comparison", "level", "words"]].itertuples(index=False)
    }
    adjusted = [
        f"  {name}: {said[name, level]}: {why} (it was {was:+.2f} bits)"
        for name, level, why, was in notes.get("file_adjusted", [])
    ]
    most, commonest, n = engine.rows(
        "SELECT w.name_most, w.name_most - LOG(GREATEST(MAX(c.n), 2) - 1, 2), MAX(c.n) "
        "FROM weights AS w, name_counts AS c GROUP BY w.name_most"
    )[0]
    return [
        *lines,
        *text_table(table),
        *adjusted,
        f"  the same name weighs by how rare it is: {most:.2f} bits for a name two records hold, {commonest:.2f} for "
        f"the commonest, held by {number(n)}",
        "",
    ]


def unmapped(engine: DuckDB, c: Config) -> pd.DataFrame | None:
    """Return the input's columns that no field reads (domain.COLUMNS), on its first rows.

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
    looks: dict[str, str] = c["report"]["looks"]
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
    "name": ("person_name", "name_folded"),
    "given": ("given_name", "given_name_folded"),
    "company": ("company_name", "company_folded"),
    "address": ("addresses[1]", "streets"),
    "addr_code": ("address_codes[1]", "address_codes"),
    "postal": ("postal_codes[1]", "postal_codes"),
    "phone": ("phones[1]", "phones"),
    "number": ("customer_numbers[1]", "customer_numbers"),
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
LISTED = ("address", "addr_code", "postal", "phone", "number")  # those of KEYED that the keys read from a record's list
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
    """Return the sections that help make better keys, after a build on DuckDB, in its session (pairs.sql's functions,
    generators and level_bits): FILLED TOGETHER, SHAPES, KEYS, MISSED, DIFFERENCES and CONFUSED. A match
    is a pair scored at [lookup] likely_from or more with a name compared, or a rule's pair."""
    points = float(c["lookup"]["likely_from"])
    engine.con.execute(
        "CREATE OR REPLACE TEMP TABLE key_matches AS SELECT id_l, id_r, rule IS NOT NULL AS ruled, "
        "string_split(COALESCE(found_by, ''), ', ') AS generators FROM scored_pairs "
        "WHERE rule IS NOT NULL OR (points >= ? AND (agreement[1] >= 0 OR agreement[2] >= 0))",
        [points],
    )
    sample = int(c["report"]["sample_records"])
    return [
        report_filled(engine),
        report_shapes(engine, sample),
        report_key_table(engine, c),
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
    and its blocks of [pairs] oversized records or more (gated); then the generators that can go together losing no
    match. O(C + K) for C candidates and K index rows."""
    con = engine.con
    table = con.execute(f"""
      WITH listed AS (SELECT g, COUNT(*) AS candidates
                      FROM (SELECT UNNEST(string_split(found_by, ', ')) AS g FROM candidates) GROUP BY g),
      found AS (SELECT g, COUNT(*) AS matches, COUNT(CASE WHEN NOT ruled AND len(generators) = 1 THEN 1 END) AS only_it
                FROM (SELECT UNNEST(generators) AS g, generators, ruled FROM key_matches) GROUP BY g),
      blocks AS (SELECT g, SUM(n) AS index_rows, MAX(n) AS largest,
                        COUNT(CASE WHEN n >= {int(c["pairs"]["oversized"])} THEN 1 END) AS gated
                 FROM (SELECT kind AS g, COUNT(*) AS n FROM blocking_keys GROUP BY kind, key) GROUP BY g)
      SELECT name AS generator, COALESCE(candidates, 0) AS candidates, COALESCE(matches, 0) AS matches,
             COALESCE(only_it, 0) AS only_it, COALESCE(index_rows, 0) AS index_rows, COALESCE(largest, 0) AS largest,
             COALESCE(gated, 0) AS gated
      FROM (SELECT UNNEST(key_kinds()) AS name, generate_subscripts(key_kinds(), 1) - 1 AS g) AS n LEFT JOIN listed ON
      listed.g = n.name LEFT JOIN found ON found.g = n.name LEFT JOIN blocks ON blocks.g = n.g ORDER BY only_it DESC,
      candidates DESC, name""").df()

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
        "SELECT COUNT(CASE WHEN list_has_all(?, string_split(found_by, ', ')) THEN 1 END), COUNT(*) FROM candidates",
        [drop],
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


def report_missed(engine: DuckDB, sample: int, points: float) -> list[str]:
    """Return MISSED: the matches a probe finds that the keys and rules didn't list. The probe pairs `sample` records
    by hash with every record sharing a field of WIDE, and scores the pairs as pairs.sql does. A missed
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
      weighed AS (
        SELECT l, r, wide, agreement_of(x, y) AS agreement, points_of(agreement_of(x, y), n.n, w) AS points
        FROM p JOIN compared AS x ON x.id = p.l JOIN compared AS y ON y.id = p.r
        LEFT JOIN name_counts AS n ON n.person_name = x.person_name CROSS JOIN weights AS w)
      SELECT m.*, s.id_l IS NOT NULL AS listed
      FROM weighed AS m LEFT JOIN scored_pairs AS s ON s.id_l = m.l AND s.id_r = m.r
      WHERE m.points >= @points AND (m.agreement[OFFSET(0)] >= 0 OR m.agreement[OFFSET(1)] >= 0)""",
        {"sample": sample, "points": points},
    )
    con = engine.con
    con.execute("""CREATE OR REPLACE TEMP TABLE missed_pairs AS WITH m AS (SELECT * FROM probe WHERE NOT listed),
      keyed AS (SELECT DISTINCT m.l, m.r FROM m JOIN blocking_keys AS a ON a.id = m.l
                JOIN blocking_keys AS b ON b.id = m.r AND b.kind = a.kind AND b.key = a.key)
      SELECT m.*, k.l IS NOT NULL AS keyed FROM m LEFT JOIN keyed AS k USING (l, r)""")
    ((found, keyed, lost),) = con.execute(
        "SELECT (SELECT COUNT(*) FROM probe), COUNT(CASE WHEN keyed THEN 1 END), "
        "COUNT(CASE WHEN NOT keyed THEN 1 END) FROM missed_pairs"
    ).fetchall()
    by_key = con.execute(
        "SELECT wide AS probe_key, COUNT(*) AS pairs FROM missed_pairs WHERE NOT keyed "
        "GROUP BY wide ORDER BY pairs DESC, wide"
    ).df()
    best = method.with_query("report", "report", "patterns").replace(
        "batch_pairs", "(SELECT * FROM missed_pairs WHERE NOT keyed)"
    )
    values = {"floor": points, "keep_from": float(method.config()["pairs"]["keep_from"]), "patterns_shown": SHOWN}
    engine.run(f"CREATE OR REPLACE TEMP TABLE missed_patterns AS {best}", values)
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
            "FROM decisions AS d JOIN scored_pairs AS s USING (id_l, id_r) WHERE d.latest GROUP BY band ORDER BY band"
        ).fetchall()
    ]
    keep_from = method.config()["pairs"]["keep_from"]  # the floor config.toml sets, never a number of the report's
    none = [
        f"  none yet: python -m nayose match --out RUN --threshold {keep_from:g} --sample N lists N pairs "
        "across the bands for people to decide; python -m nayose decide FILE --out RUN reads them back"
    ]
    return [
        "REVIEWED  (people's latest decisions on the scored pairs, by their points)",
        *(text_table(pd.DataFrame(rows)) if rows else none),
        "",
    ]
