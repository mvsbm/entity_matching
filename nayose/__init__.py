"""nayose finds the customer records that are one person or one company: BigQuery SQL, run by a little Python.

Where to start. The method is the SQL, and each file opens with what it does, reads and writes. Read them in this order:

    mapping.sql          the input's columns, read as the fields below
    sql/functions.sql    the functions the others call: a value cleaned, two records compared
    sql/records.sql      stage 1: every record cleaned, with the copies of its fields that keys and comparisons read
    sql/fit.sql          stage 2: how much each agreement is worth, learned without labels (the arithmetic: em.py)
    sql/score.sql        stage 3: the pairs worth comparing, and each one's points (the keys chosen: plan.py)
    sql/decide.sql       people's decisions, and the entities they make (entities.py)
    sql/report.sql       the run's numbers, as counts alone
    sql/match.sql        the pairs, best first, for people to decide
    config.toml          every number and list the SQL reads as @name

A run is a set of tables: a BigQuery dataset, or a DuckDB file.
    On BigQuery, procedures.py makes these files three procedures (build, decide, match): data/console/deploy.sql.
    On a PC and in the tests, DuckDB runs the same files, translated by engines.py, as __main__.py's commands. If you
    only use BigQuery, skip engines.py's translation, __main__.py and lookup.py (one record looked up).
This file holds the jobs (build, update, decide, match), their stages, and how a SQL file is run (run_file).

The words the code uses, with the usual name in brackets:
    record, entity       one customer's row; the person or company that records belong to (cluster)
    batch                the records one job adds: a build's is number 0
    placeholder          a value too many records hold to say anything, such as a dummy phone; it is read as missing
    key, block           a value two records must share to be compared; the records that share it (blocking key, block)
    generator            one way to make keys, such as phone and postal area (blocking rule)
    rule                 a key so exact that its pairs are kept whatever their points (deterministic rule)
    comparison, level    one field compared; how well it agreed, as gamma: the highest is equal, 0 is not, -1 missing
    m, u, λ              how often a level comes up in true matches, in other pairs; how likely a random pair matches
    bits, points         what a level adds, log2(m / u); a pair's sum, with the prior's (match weight)
    oversized, gate      a block of many records; the test of a sample that says whether to list its pairs
    atoms                what two records surely share if they share a key, or reach a level: how plan.py tells that one
                         generator's pairs are all another's
    twins, head          oversized blocks of the same records; the one of them that lists their pairs
    mask                 the generators that listed a pair, a bit each
"""

import contextlib
import functools
import hashlib
import json
import math
import os
import re
import time
import tomllib
import typing
from collections.abc import Callable, Sequence
from pathlib import Path

import pandas as pd
import sqlglot
from sqlglot import exp

HERE = Path(__file__).parent
SQL = HERE / "sql"
SMALL_KANA = str.maketrans("ァィゥェォッャュョヮ", "アイウエオツヤユヨワ")  # banks write none: legal forms match both
HIRAGANA = "".join(chr(c) for c in range(0x3041, 0x3097))
KATAKANA = "".join(chr(c + 0x60) for c in range(0x3041, 0x3097))  # the katakana each hiragana is read as
KATAKANA_BLOCK = "".join(map(chr, range(0x30A0, 0x3100)))
ONE_BYTE = "".join(map(chr, range(1, 0x61)))  # one byte for each character of the katakana block: 0x01–0x60
NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")  # a column name config.toml may give
MAPPED = ("mapped",)  # the table a mapping makes, for records.sql
TIMES: dict[str, float] = {}  # each statement's seconds, by '<file>: <table it makes>': an entry a statement of the
# stage files, whatever the jobs; a build starts it again (report_slowest)
# the CLI's progress line, if any (__main__.Progress): told a statement's label, then its seconds
ON_STATEMENT: Callable[..., None] | None = None
# The temporary tables of a build's stage files that nothing reads past the statement of that file naming them last:
# run_file drops each there, as DuckDB holds it in memory, or spills it to disk, until the job ends. The tables of 1M
# rows or more at 1.27M records (made_keys: 34.5M). A lookup's are kept: it reads made_keys (lookup.py).
SPENT = {
    "records.sql": ("standardized", "sided"),
    "fit.sql": ("u_values", "fit_sample"),
    "score.sql": ("made_rule_keys", "made_keys", "gate_pairs"),
}
METHOD = "CREATE OR REPLACE TABLE method AS SELECT @fingerprint AS fingerprint"  # a build's last statement
CHANGED = (
    "the method, its values or the mapping changed since the run was built: "
    "this code would read its tables, and score its batches, otherwise"
)
UNCHANGED = (
    f"SELECT IF((SELECT fingerprint FROM method) IS DISTINCT FROM @fingerprint, "  # a NULL one differs too
    f"ERROR('{CHANGED}; build the run again'), 0)"
)
# the fit table holding a model fitted elsewhere (@fitted, what a fit returned), which fit.sql keeps and measures the u
# of: a build given a model (fit), and on BigQuery a build where the dataset holds given_model (nayose.procedures)
GIVEN_FIT = (
    "CREATE OR REPLACE TABLE fit AS SELECT CAST(NULL AS FLOAT64) AS probability, CAST(NULL AS INT64) AS "
    "fit_records, CAST(NULL AS INT64) AS records, CAST(NULL AS FLOAT64) AS prior_bits, "
    "CAST(NULL AS STRING) AS notes, @fitted AS fitted"
)
BLANK = "".join(ch for ch in map(chr, range(0x3001)) if ch.isspace())  # a blank value's characters: Python's whitespace
COMPARISONS = ("name", "company", "address", "phone", "cif", "birth")  # the model's, in its order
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

# Reading a statement from its text: run_file, a lookup and the deploy's procedures do.
PARAMETER = re.compile(r"@(\w+)")  # a value a statement reads, by name: run_file passes it, the deploy declares it
NOT_CODE = re.compile(  # a comment (-- or /* */), or any of BigQuery's strings and quoted names: not code
    r"""--[^\n]*|/\*.*?\*/|'''.*?'''|\"\"\".*?\"\"\"|'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*"|`[^`]*`""", re.S
)
WHEN = re.compile(r"^\s*--\s*when:(.*)$", re.M | re.I)  # a `-- when: <condition>` line: see when()
LEAD = r"(?P<lead>(?:\s*--[^\n]*\n|\s*/\*.*?\*/)*\s*)"  # a statement's leading comments
# A statement that writes a table: its leading comments, its verb, and the table it writes. The verbs are tried in
# order and the first that fits wins, so a verb comes before any shorter one it starts with: CREATE TABLE IF NOT
# EXISTS x before CREATE TABLE, which would read the table as IF.
WRITE = re.compile(
    rf"^{LEAD}(?P<verb>"
    r"""
      CREATE\s+OR\s+REPLACE\s+TEMP(?:ORARY)?\s+TABLE
    | CREATE\s+OR\s+REPLACE\s+TABLE
    | CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS
    | CREATE\s+(?:OR\s+REPLACE\s+)?(?:MATERIALIZED\s+)?VIEW
    | CREATE\s+TABLE
    | INSERT(?:\s+INTO)?
    | DELETE(?:\s+FROM)?
    | UPDATE
    | MERGE(?:\s+INTO)?
    | TRUNCATE\s+TABLE
    )\s+`?(?P<table>\w+)`?""",
    re.I | re.S | re.X,
)
TEMP_FUNCTION = re.compile(  # a statement that makes a temporary function: its leading comments and the function's name
    rf"^{LEAD}CREATE\s+(?:OR\s+REPLACE\s+)?TEMP(?:ORARY)?\s+FUNCTION\s+(?P<name>\w+)", re.I | re.S
)


class Engine(typing.Protocol):
    """What the jobs run SQL on, BigQuery's dialect: engines.DuckDB or engines.BigQuery, which answer alike."""

    name: str  # "duckdb" or "bigquery"
    MISSING: tuple[type[Exception], ...]  # what a query of a table the run lacks raises

    def run(self, sql: str, values: dict | None = None) -> None: ...  # a statement, given its @values
    def rows(self, sql: str, values: dict | None = None) -> list[tuple]: ...
    def value(self, sql: str, values: dict | None = None) -> typing.Any: ...  # the first row's first value
    def frame(self, sql: str, values: dict | None = None) -> pd.DataFrame: ...  # a small result only
    def columns(self, table: str) -> list[tuple[str, str]]: ...  # a table's columns, as (name, type)
    def put(self, table: str, frame: pd.DataFrame) -> None: ...  # a small frame made a table
    def read_parquet(
        self,
        table: str,
        files: list,
        columns: Sequence[str] = (),  # files as a table
        lists: Sequence[str] = (),
    ) -> None: ...
    def scratch(self) -> contextlib.AbstractContextManager: ...  # temporary tables that end with it
    def close(self) -> None: ...


class InputError(ValueError):
    """A refusal the person running the job can act on: what is wrong (the message), and how to fix it (`fix`)."""

    def __init__(self, message: str, fix: str = "") -> None:
        super().__init__(message)
        self.fix = fix


def config() -> dict:
    """Return config.toml, or the file NAYOSE_CONFIG names (a variant, at design time)."""
    return tomllib.loads(Path(os.environ.get("NAYOSE_CONFIG") or HERE / "config.toml").read_text(encoding="utf-8"))


def mapping() -> Path:
    """Return the path of mapping.sql, or of the file NAYOSE_MAPPING names (another input's columns)."""
    return Path(os.environ.get("NAYOSE_MAPPING") or HERE / "mapping.sql")


@functools.cache
def method_tables() -> frozenset[str]:
    """Return, in lower case, every table the method's SQL names (a WITH's names aside) and every table Python makes."""
    names = {"input", "method"}
    for f in SQL.glob("*.sql"):
        for sql in statements(f.read_text(encoding="utf-8")):
            tree = sqlglot.parse_one(sql, read="bigquery")
            ctes = {c.alias_or_name for c in tree.find_all(exp.CTE)}
            names |= {t.name for t in tree.find_all(exp.Table) if t.name not in ctes}
    return frozenset(n.lower() for n in names) - set(MAPPED)


def mapping_statements(path: Path) -> list[str]:
    """Return a mapping's statements, or raise InputError unless every one keeps to a mapping's form.

    A mapping turns the input's columns into fields and keeps nothing. So each statement, as BigQuery parses it, must
    be one query, or make one temporary table with a name the method doesn't use (in any case), and its comments
    should start with --. A # comment is refused. A /* */ one is not, unless a line in it ends in ';' (the last
    reason). The reasons:
    - a table of its own would be dropped by the next build, which makes again every table it writes;
    - a temporary table named like one of the method's would hide it, as a statement reads a temporary table first;
    - a function of its own would replace one of the method's on BigQuery, but not on DuckDB;
    - nayose finds a statement's end past -- comments alone (statements): in a /* */ comment, a line ending in ';'
      ends the statement.
    """
    try:
        out = statements(path.read_text(encoding="utf-8"))
    except ValueError as e:
        raise InputError(
            f"{path.name}: {e}", fix="end each statement with a line ending in ';', and start a comment with --"
        ) from e
    for sql in out:
        check_mapping_statement(path.name, sql)
    return out


def check_mapping_statement(file: str, sql: str) -> None:
    """Raise InputError unless one statement of the mapping `file` keeps to a mapping's form (mapping_statements)."""
    tail = " ".join(sql.split())[-100:]
    if "#" in NOT_CODE.sub("", sql):
        raise InputError(
            f"{file}: a comment starts with --, as in the method's files: {tail}", fix="write each # comment as --"
        )
    try:
        parsed = sqlglot.parse(sql, read="bigquery")
    except sqlglot.errors.SqlglotError as e:  # ParseError; TokenError where a line ending in ';' cut a /* */ comment
        raise InputError(
            f"{file}: a statement doesn't parse as BigQuery's: {tail}",
            fix=f"{str(e).splitlines()[0]}; start each comment with --, as a line ending in ';' ends a "
            "statement even in a /* */ comment",
        ) from e
    trees = [t for t in parsed if t is not None and not isinstance(t, exp.Semicolon)]  # a comment after ';' too
    tree = trees[0] if len(trees) == 1 else None
    name = temp_table_name(tree)
    if isinstance(tree, exp.Create) and tree.kind == "FUNCTION":
        raise InputError(
            f"{file}: a mapping makes no function of its own: {tail}",
            fix="write it in place, or call one of functions.sql's",
        )
    if name is not None and name.lower() in method_tables():
        raise InputError(
            f"{file}: the temporary table {name} has the name of one of the method's tables, which it would hide",
            fix="give it a name of its own",
        )
    if tree is None or (name is None and not isinstance(tree, exp.Query)):
        raise InputError(
            f"{file}: a mapping reads, and makes temporary tables alone, one statement to a line ending in ';': {tail}",
            fix="make it CREATE OR REPLACE TEMP TABLE <a name of its own> AS SELECT …",
        )
    for b in tree.find_all(exp.Bracket):  # BigQuery's arr[1] is OFFSET(1), the second item, as DuckDB runs it too
        if b.args.get("offset") is None and b.expressions and not b.expressions[0].is_string:
            raise InputError(
                f"{file}: a list item is taken as {b.sql('bigquery')}, which BigQuery reads as "
                "OFFSET: counted from 0, so [1] is the second item",
                fix="write [SAFE_OFFSET(0)] for the first item (SAFE_: missing where the list is empty)",
            )


def temp_table_name(tree: exp.Expr | None) -> str | None:
    """Return the name of the temporary table a parsed statement makes, or None where it makes none."""
    if not (isinstance(tree, exp.Create) and tree.kind == "TABLE" and tree.find(exp.TemporaryProperty)):
        return None
    made = tree.this.this if isinstance(tree.this, exp.Schema) else tree.this  # a column list wraps the name
    return made.name


def legal_regex(section: dict) -> str:
    """Return the regex of a legal form, from config.toml's [records] `section`, matched on NFKC text.

    It matches a legal form anywhere, also with its small kana written large, or a bank's abbreviation where one
    may stand: first, as in カ)〇〇, or last, as in 〇〇(カ. Longer forms come first, so 医療法人社団 isn't
    cut to 医療法人.
    """
    spellings = {f for x in section["legal_forms"] for f in (x, x.translate(SMALL_KANA))}
    forms = sorted(spellings, key=lambda f: (-len(f), f))  # one order, so every run builds the same regex
    parts = [re.escape(f) for f in forms]
    if section["legal_front"]:
        parts.append(f"^(?:{'|'.join(map(re.escape, sorted(section['legal_front'], key=len, reverse=True)))})\\)")
    if section["legal_end"]:
        parts.append(f"\\((?:{'|'.join(map(re.escape, sorted(section['legal_end'], key=len, reverse=True)))})$")
    return "|".join(parts)


def null_regex(nulls: list[str]) -> str:
    """Return the RE2 regex of a value read_value reads as missing.

    That is one of `nulls`, with spaces or U+3000 around it or not, or a value of spaces alone (Python's whitespace,
    as str.strip removes it).
    """
    return (
        r"^[ \x{3000}]*(?:" + "|".join(map(re.escape, nulls)) + r")[ \x{3000}]*$"
        r"|^[\t-\r\x{1c}-\x{20}\x{85}\x{a0}\x{1680}\x{2000}-\x{200a}\x{2028}\x{2029}\x{202f}\x{205f}\x{3000}]*$"
    )


def records(engine: Engine, files: list) -> None:
    """Run stage 1 on `engine`: load the input files, then run mapping.sql and records.sql (map_and_clean).

    The files become the table input (on DuckDB a view of them, read in place), with every column mapping.sql reads
    that a file lacks, as missing. O(Δ·L), plus O(N) for the placeholders.
    """
    c = config()
    if bad := [x for x in c["input"]["columns"] if not NAME.match(x)]:
        raise ValueError(f"config.toml [input] columns: {bad} are no plain column names")
    mapping_statements(mapping())  # refused before the job writes anything
    engine.read_parquet("input", files, c["input"]["columns"], c["input"]["lists"])
    map_and_clean(engine)
    if engine.name == "duckdb":
        # DuckDB's input is a view of the files: the rows the report samples (unmapped) are kept as a table, which a
        # lookup of the same engine replaces
        sample = int(c["report"]["sample_records"])
        engine.run(f"CREATE OR REPLACE TEMP TABLE input_head AS SELECT * FROM input LIMIT {sample}")
        engine.run("DROP VIEW input")
        engine.run("ALTER TABLE input_head RENAME TO input")
        for table in MAPPED:  # read by records.sql alone
            engine.run(f"DROP TABLE {table}")


def map_and_clean(engine: Engine, lookup: bool = False) -> None:
    """Run mapping.sql and records.sql on the table input: a batch, or with `lookup` the record asked about."""
    stage(engine, "functions")
    run_file(engine, mapping(), **values_of("mapping"))
    stage(engine, "records", **values_of("records", lookup=lookup))


def values_of(name: str, refit: bool = True, lookup: bool = False, given: bool = True) -> dict:
    """Return the values stage `name` reads as @name, from config.toml.

    A run here passes them as query parameters; a BigQuery procedure declares them (nayose.procedures). `refit` is
    True for a build, False for a build given a model, which keeps it. With `lookup`, the batch is a record asked about.
    `given` is False for the decide stage of a build or an update, which is given no decisions. match's @threshold and
    lookup.sql's values come from their jobs.
    """
    c = config()
    if name == "mapping":
        return dict(nulls=null_regex(c["input"]["nulls"]))
    if name == "records":
        r = c["records"]
        return dict(
            hiragana=HIRAGANA,
            katakana=KATAKANA,
            katakana_block=KATAKANA_BLOCK,
            one_byte=ONE_BYTE,
            kana_fold_from=r["kana_fold_from"],
            kana_fold_to=r["kana_fold_to"],
            legal_regex=legal_regex(r),
            prefecture_regex=f"^(?:{'|'.join(map(re.escape, r['prefectures']))})",
            placeholder_min=int(r["placeholder_min"]),
            spread=int(r["spread"]),
            crowd=int(r["crowd"]),
            lookup=lookup,
            nulls=null_regex(c["input"]["nulls"]),
        )
    if name == "fit":
        f = c["fit"]
        return dict(
            fit_records=int(f["fit_records"]),
            seed=str(f["seed"]),
            fit_u_max_pairs=float(f["fit_u_max_pairs"]),
            u_max_pairs=float(f["u_max_pairs"]),
            settings=json.dumps(f),
            refit=refit,
            oversized=int(c["score"]["oversized"]),
        )
    if name == "score":
        s = c["score"]
        return dict(
            keep_from=-math.inf if lookup else float(s["keep_from"]),
            search_floor=float(s["search_floor"]),
            oversized=int(s["oversized"]),
            largest_listed=int(s["largest_listed"]),
            lookup=lookup,
            outside=0,
        )
    if name == "report":
        floor, likely = float(c["lookup"]["at_least"]), float(c["lookup"]["likely_from"])
        return dict(
            looks=json.dumps(c["report"]["looks"], ensure_ascii=False),
            edges=sorted(
                {
                    -20.0,
                    -10.0,
                    float(c["score"]["keep_from"]),
                    0.0,
                    floor,
                    likely,
                    likely + 2,
                    likely + 4,
                    likely + 8,
                    likely + 12,
                }
            ),
            floor=floor,
            keep_from=float(c["score"]["keep_from"]),
            oversized=int(c["score"]["oversized"]),
            sample_records=int(c["report"]["sample_records"]),
            patterns_shown=int(c["report"]["patterns_shown"]),
        )
    if name == "decide":
        return dict(given=given)
    return {}


def fit(engine: Engine, model: str | None = None) -> None:
    """Run stage 2 on `engine`, after records: fit.sql, with config.toml's [fit].

    With `model`, a model fitted elsewhere (what a fit returned), the table fit is made to hold it, and fit.sql keeps
    it and measures only its u on the records. O(n + S·K) on the sample of n records, S sampled pairs and K
    comparisons, and O(N + S·K) on the file.
    """
    if model is not None:
        engine.run(GIVEN_FIT, {"fitted": model})
    stage(engine, "functions")
    stage(engine, "fit", **values_of("fit", refit=model is None))


def score(engine: Engine) -> None:
    """Run stage 3 on `engine`, after fit: score.sql, with config.toml's [score].

    O(Δ·b + C·K·L²), plus O(Δ·L) for the keys and a scan of the key index.
    """
    stage(engine, "functions")
    stage(engine, "score", **values_of("score"))


# ---------- the jobs ----------


def unchanged(engine: Engine, fix: str) -> None:
    """Raise InputError (CHANGED, then `fix`) unless the run was built by this method: its fingerprint."""
    try:
        stored = engine.value("SELECT fingerprint FROM method")
    except engine.MISSING:  # no method table: a run this build didn't make
        stored = None
    if stored != fingerprint():
        raise InputError(CHANGED, fix=fix)


def build_again(job: str, out: object = None) -> str:
    """Return the fix where the method changed since the build (CHANGED): build again, or run `job` with its code.

    Where the run's folder `out` is given, the fix gives the build's command too.
    """
    command = "" if out is None else f" (python -m nayose build FILE --out {out} --overwrite)"
    return f"build the run again with them{command}, or {job} with the code the build ran"


def run_stage(name: str, do: Callable[..., None], *args: object) -> None:
    """Run a stage of build as it is: build's default `timed`. The CLI passes one that times each stage."""
    do(*args)


def build(engine: Engine, files: list, model: str | None = None, timed: Callable[..., None] = run_stage) -> None:
    """Make a run from its first batch on `engine`, an empty run: its records, its model, its scores and its entities.

    With `model`, a model fitted elsewhere (what fit returned), the model is kept and only its u measured on these
    records. The entities are those people's decisions make: none yet, or those the run kept from before. Each stage
    is run by `timed(name, stage, *arguments)`. O(N·L + n + S·K + ΣP + C·K·L²): P a block's pairs, C the
    candidates, L a value's length.
    """
    TIMES.clear()
    timed("records", records, engine, files)
    timed("fit", fit, engine, model)
    timed("score", score, engine)
    timed("decide", decide, engine, [])
    engine.run(METHOD, {"fingerprint": fingerprint()})


def update(engine: Engine, files: list) -> None:
    """Add a batch to the run on `engine`.

    The batch's records are made (one already in the run is set aside), the pairs touching the batch, or a record made
    again, are scored with the model the build left, and the entities are made again. O(Δ·(L + b) + C_Δ·K·L²), plus
    O(N) scans of the run's records and keys.
    """
    unchanged(engine, build_again("update", "RUN"))
    records(engine, files)
    score(engine)
    decide(engine, [])


def decide(engine: Engine, files: list) -> None:
    """Run the decide job on `engine`, after score: store people's decisions, then make the entities (decide.sql).

    `files` are Parquet: a match table filled in, or any file with id_l, id_r and decision (and why, kept where given).
    They become the table given. With no files (a build's last step), the entities come from the decisions the run
    holds. O(D + N).
    """
    if files:
        engine.read_parquet("given", files, ["why"])
        if lack := sorted({"id_l", "id_r", "decision"} - {n.casefold() for n, _ in engine.columns("given")}):
            raise InputError(
                f"the decisions lack the columns {lack}",
                fix="give back a match table with decision filled in, or a file with id_l, id_r and decision",
            )
    stage(engine, "functions")
    stage(engine, "decide", **values_of("decide", given=bool(files)))


def check_threshold(threshold: float) -> None:
    """Raise InputError for a threshold that is no finite number, or below [score] keep_from: the run keeps no pair
    below it."""
    if not math.isfinite(threshold):
        raise InputError(f"threshold {threshold:g} is no number of points", fix="give a finite number, for example 8")
    keep_from = float(config()["score"]["keep_from"])
    if threshold < keep_from:
        raise InputError(
            f"threshold {threshold:g}: the run keeps the pairs from {keep_from:g} points up only",
            fix=f"give a threshold of {keep_from:g} or more, "
            "or lower [score] keep_from in config.toml and build the run again",
        )


def match(engine: Engine, threshold: float) -> None:
    """Run the match job on `engine`, after decide: match.sql at `threshold` points (check_threshold). O(C + P·F)."""
    check_threshold(threshold)
    stage(engine, "functions")
    stage(engine, "match", threshold=float(threshold))


# ---------- running SQL ----------


def statements(text: str) -> list[str]:
    """Split a stage file into its statements, in order.

    Each statement ends with a line ending in ';', outside a -- comment. Comments stay with the statement they
    precede. Raises ValueError for text left without its closing ';'.
    """
    out, lines = [], []
    for line in text.splitlines():
        lines.append(line)
        if line.split("--")[0].rstrip().endswith(";"):
            out.append("\n".join(lines).rstrip().rstrip(";"))
            lines = []
    if rest := [line for line in lines if line.strip() and not line.strip().startswith("--")]:
        raise ValueError(f"a statement without its closing ';': {' '.join(rest).strip()[:120]}")
    return out


def code_of(sql: str) -> str:
    """Return SQL without its comments and the lines they leave blank. A `-- when:` line stays: it is code (when)."""
    bare = NOT_CODE.sub(lambda m: "" if m[0].startswith(("--", "/*")) and not WHEN.match(m[0]) else m[0], sql)
    return "\n".join(line.rstrip() for line in bare.splitlines() if line.strip())


def stage_text(path: Path) -> str:
    """Return the SQL of the file at `path`. In records.sql, given_row.CONT_ID names the input's ID column:
    config.toml's [input] id is written in its place, as the mapping reads a record's ID from that column."""
    text = path.read_text(encoding="utf-8")
    if path.name != "records.sql":
        return text
    return re.sub(r"\bgiven_row\.CONT_ID\b", lambda _: f"given_row.`{config()['input']['id']}`", text)


def statement_making(stage_name: str, table: str) -> str:
    """Return the statement of nayose/sql/<stage_name>.sql that makes `table`."""
    return next(s for s in statements(stage_text(SQL / f"{stage_name}.sql")) if table_made(s) == table)


def stage(engine: Engine, name: str, until: str | None = None, **values: object) -> None:
    """Run the stage nayose/sql/<name>.sql on `engine`, its statements in order (run_file)."""
    run_file(engine, SQL / f"{name}.sql", until=until, **values)


def run_file(engine: Engine, path: Path, until: str | None = None, **values: object) -> None:
    """Run the SQL file at `path` on `engine`, its statements in order.

    Each statement is given the values it names as @name, and only those: BigQuery refuses a parameter a statement
    doesn't read. A statement whose leading comments say `-- when: <condition>` runs only where the condition holds;
    in a deployed procedure, the condition becomes an IF (nayose.procedures). With `until`, the file stops after the
    statement that makes that table, whether or not it ran. On a DuckDB build, each of the file's SPENT tables is
    dropped after the statement that names it last.
    """
    sqls = statements(stage_text(path))
    spent = SPENT[path.name] if path.name in SPENT and engine.name == "duckdb" else ()
    last = {t: max(i for i, s in enumerate(sqls) if re.search(rf"\b{t}\b", NOT_CODE.sub("", s))) for t in spent}
    for i, sql in enumerate(sqls):
        run_statement(engine, sql, values, path.name)
        for table in (t for t in spent if last[t] == i):
            engine.run(f"DROP TABLE IF EXISTS {table}")
        if until is not None and table_made(sql) == until:
            return


def run_statement(engine: Engine, sql: str, values: dict, file: str) -> None:
    """Run one statement of `file` with the values it names, unless its `-- when:` condition is false (run_file)."""
    parameters = set(PARAMETER.findall(NOT_CODE.sub("", sql)))
    guard = when(sql)
    guard_values = set(PARAMETER.findall(guard)) if guard else set()
    if missing := (parameters | guard_values) - set(values):
        raise ValueError(f"{file} names @{', @'.join(sorted(missing))}, which no value gives")
    if guard and not engine.value(f"SELECT {guard}", {k: values[k] for k in guard_values}):
        return
    label = f"{file}: {table_made(sql) or '(no table)'}"
    if ON_STATEMENT:
        ON_STATEMENT(label)
    started = time.perf_counter()
    engine.run(sql, {k: values[k] for k in parameters})
    seconds = time.perf_counter() - started
    TIMES[label] = TIMES.get(label, 0.0) + seconds
    if ON_STATEMENT:
        ON_STATEMENT(label, seconds)


def table_made(sql: str) -> str | None:
    """Return the table a statement writes (WRITE), or None where it writes none."""
    head = WRITE.match(sql)
    return head["table"] if head else None


def lead_of(sql: str) -> str:
    """Return a statement's leading comments and spaces (LEAD, which fits any text)."""
    found = re.match(LEAD, sql, re.S)
    return found["lead"] if found else ""


def verb_of(head: re.Match) -> str:
    """Return the verb of a statement WRITE matched, in capitals with single spaces: CREATE OR REPLACE TEMP TABLE."""
    return " ".join(head["verb"].upper().split())


def when(sql: str) -> str | None:
    """Return a statement's condition, from a `-- when: <condition>` line among its leading comments, or None.

    Only a -- line carries a condition: one within a /* */ comment is that comment's text. A comment after the
    condition is left out. Raises ValueError where a statement holds two conditions, where a function holds one (the
    deploy makes functions apart from the procedures), or where one stands past the statement's leading comments.
    """

    def lines(text: str) -> list[str]:  # the conditions of text's -- lines, outside its /* */ comments
        return WHEN.findall(NOT_CODE.sub(lambda m: " " if m[0].startswith("/*") else m[0], text))

    conditions = lines(lead_of(sql))
    start = sql.strip()[:80]  # the statement's start, for a refusal
    if len(conditions) > 1:
        raise ValueError(f"a statement holds one condition at most: {start}")
    if conditions and TEMP_FUNCTION.match(sql):
        raise ValueError(f"a function holds no condition, as the deploy makes functions apart from procedures: {start}")
    if len(lines(sql)) > len(conditions):
        raise ValueError(f"a statement's condition stands in its leading comments: {start}")
    if not conditions:
        return None
    return conditions[0].split("--")[0].strip() or None


def fingerprint(mapping_file: Path | None = None) -> str:
    """Return the hash of what every job after a build needs unchanged since it.

    It covers the code of every stage file and of the input's mapping (code_of: a comment may change), config.toml's
    values, every function the deploy makes outside the SQL files (procedures.functions: the comparisons, the hash,
    nfkc and the Python UDFs, each its module whole, comments too), and every value the stages read as the Python makes
    it from config.toml (values_of: the regexes, the kana maps). DuckDB's twins of the comparisons are held to them by
    tests/test_functions.py. A build stores the hash in the table method; every other job (update, decide, match,
    lookup) refuses a run whose hash differs. `mapping_file` is the deployment's mapping, where the deploy has one.
    """
    digest = hashlib.sha256()
    for f in [*sorted(SQL.glob("*.sql")), mapping_file or mapping()]:
        digest.update(f"{f.name}\0{code_of(f.read_text(encoding='utf-8'))}\0".encode())
    from nayose.procedures import JOBS, functions  # it imports this module, so not at its top

    digest.update("\0".join(functions("dataset.d")).encode() + b"\0")  # as the deploy makes them, any dataset alike
    made = {"config": config()} | {stage: values_of(stage) for stages in JOBS.values() for stage, _ in stages}
    digest.update(json.dumps(made, sort_keys=True, ensure_ascii=False, default=str).encode())  # the Python's part
    return digest.hexdigest()
