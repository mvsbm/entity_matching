"""The method as files: the SQL, the input's mapping and config.toml, read for whoever runs them.

    config, values_of          config.toml, and the values a stage's SQL reads from it as @name
    stage_statements           a stage's statements, in order
    when, table_made, ...      what one statement says of itself: its condition, the table it writes
    check_mapping              a mapping refused unless all it does is turn the input's columns into fields

The jobs (__init__.py) run the statements on an engine (engines.py), and the deploy (procedures.py) makes them
BigQuery procedures: both import this module, which imports none of them.
"""

import functools
import json
import math
import os
import re
import tomllib
from pathlib import Path
from typing import Any

import sqlglot
from sqlglot import exp

HERE = Path(__file__).parent
SQL = HERE / "sql"
COMPARISONS = ("name", "company", "address", "phone", "cif", "birth")  # the model's, in its order
MAPPED = "mapped"  # the table a mapping makes, for records.sql
Config = dict[str, Any]  # config.toml, or one section of it
Values = dict[str, Any]  # what a statement reads as @name, by name

# ---------- the statements Python writes itself ----------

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
# of: __init__.py's fit, given a model (scripts/benchmark.py's)
GIVEN_FIT = (
    "CREATE OR REPLACE TABLE fit AS SELECT CAST(NULL AS FLOAT64) AS probability, CAST(NULL AS INT64) AS "
    "fit_records, CAST(NULL AS INT64) AS records, CAST(NULL AS FLOAT64) AS prior_bits, "
    "CAST(NULL AS STRING) AS notes, @fitted AS fitted"
)


class InputError(ValueError):
    """A refusal the person running the job can act on: what is wrong (the message), and how to fix it (`fix`)."""

    def __init__(self, message: str, fix: str = "") -> None:
        super().__init__(message)
        self.fix = fix


# ---------- config.toml, and the values the SQL reads from it ----------

HIRAGANA = "".join(chr(c) for c in range(0x3041, 0x3097))
KATAKANA = "".join(chr(c + 0x60) for c in range(0x3041, 0x3097))  # the katakana each hiragana is read as
KATAKANA_BLOCK = "".join(map(chr, range(0x30A0, 0x3100)))
ONE_BYTE = "".join(map(chr, range(1, 0x61)))  # one byte for each character of the katakana block: 0x01–0x60
SMALL_KANA = str.maketrans("ァィゥェォッャュョヮ", "アイウエオツヤユヨワ")  # banks write none: legal forms match both


def config() -> Config:
    """Return config.toml, or the file its environment variable names (a variant, at design time)."""
    return tomllib.loads(Path(os.environ.get("NAYOSE_CONFIG") or HERE / "config.toml").read_text(encoding="utf-8"))


def dataset(given: str | None = None) -> str:
    """Return a BigQuery dataset as PROJECT.DATASET: `given` if it names both, else config.toml's [bigquery] fills in.

    A project given alone takes config.toml's dataset, and nothing given takes config.toml's project and dataset.
    """
    if given and "." in given:
        return given
    c = config()["bigquery"]
    return f"{given or c['project']}.{c['dataset']}"


def values_of(stage: str, refit: bool = True, lookup: bool = False, given: bool = True) -> Values:
    """Return the values the stage reads as @name, from config.toml.

    A run here passes them as query parameters; a BigQuery procedure declares them (procedures.py). `refit` is
    True for a build, False for a build given a model, which keeps it. With `lookup`, the batch is a record asked about.
    `given` is False for the decide stage of a build or an update, which is given no decisions. match's @threshold and
    lookup.sql's values come from their jobs.
    """
    c = config()
    if stage == "mapping":
        return dict(nulls=null_regex(c["input"]["nulls"]))
    if stage == "records":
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
    if stage == "fit":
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
    if stage == "score":
        s = c["score"]
        return dict(
            keep_from=-math.inf if lookup else float(s["keep_from"]),
            search_floor=float(s["search_floor"]),
            oversized=int(s["oversized"]),
            largest_listed=int(s["largest_listed"]),
            lookup=lookup,
            outside=0,
        )
    if stage == "report":
        keep_from = float(c["score"]["keep_from"])
        floor, likely = float(c["lookup"]["at_least"]), float(c["lookup"]["likely_from"])
        return dict(
            looks=json.dumps(c["report"]["looks"], ensure_ascii=False),
            edges=sorted({-20.0, -10.0, keep_from, 0.0, floor, *(likely + x for x in (0, 2, 4, 8, 12))}),
            floor=floor,
            keep_from=keep_from,
            oversized=int(c["score"]["oversized"]),
            sample_records=int(c["report"]["sample_records"]),
            patterns_shown=int(c["report"]["patterns_shown"]),
        )
    if stage == "decide":
        return dict(given=given)
    return {}


def legal_regex(section: Config) -> str:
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


# ---------- a stage's statements ----------


def mapping() -> Path:
    """Return the path of mapping.sql, or of the file its environment variable names (another input's columns)."""
    return Path(os.environ.get("NAYOSE_MAPPING") or HERE / "mapping.sql")


def statements(text: str) -> list[str]:
    """Split a SQL file's text into its statements, in order.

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


def stage_statements(stage: str, mapping_file: Path | None = None) -> list[str]:
    """Return a stage's statements, in order: sql/<stage>.sql's, or for "mapping" those of `mapping_file`, else
    mapping().

    In records.sql, given_row's column stands for the input's ID column: config.toml's [input] id is written in its
    place, as the mapping reads a record's ID from that column.
    """
    path = (mapping_file or mapping()) if stage == "mapping" else SQL / f"{stage}.sql"
    text = path.read_text(encoding="utf-8")
    if stage == "records":
        text = re.sub(r"\bgiven_row\.CONT_ID\b", lambda _: f"given_row.`{config()['input']['id']}`", text)
    return statements(text)


def statement_making(stage: str, table: str) -> str:
    """Return the stage's statement that makes `table`."""
    return next(sql for sql in stage_statements(stage) if table_made(sql) == table)


# ---------- what a statement says of itself ----------

PARAMETER = re.compile(r"@(\w+)")  # a value a statement reads, by name: a run passes it, the deploy declares it
NOT_CODE = re.compile(  # a comment (-- or /* */), or any of BigQuery's strings and quoted names: not code
    r"""--[^\n]*|/\*.*?\*/|'''.*?'''|\"\"\".*?\"\"\"|'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*"|`[^`]*`""", re.S
)
WHEN = re.compile(r"^\s*--\s*(when|while):(.*)$", re.M | re.I)  # a `-- when:` or `-- while:` line: see when()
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


def code_of(sql: str) -> str:
    """Return SQL without its comments and the lines they leave blank. A `-- when:` line stays: it is code (when)."""
    bare = NOT_CODE.sub(lambda m: "" if m[0].startswith(("--", "/*")) and not WHEN.match(m[0]) else m[0], sql)
    return "\n".join(line.rstrip() for line in bare.splitlines() if line.strip())


def table_made(sql: str) -> str | None:
    """Return the table a statement writes (WRITE), or None where it writes none."""
    head = WRITE.match(sql)
    return head["table"] if head else None


def verb_of(head: re.Match[str]) -> str:
    """Return the verb of a statement WRITE matched, in capitals with single spaces: CREATE OR REPLACE TEMP TABLE."""
    return " ".join(head["verb"].upper().split())


def lead_of(sql: str) -> str:
    """Return a statement's leading comments and spaces (LEAD, which fits any text)."""
    found = re.match(LEAD, sql, re.S)
    return found["lead"] if found else ""


def marks_in(text: str) -> list[tuple[str, str]]:
    """Return the word (when or while) and the condition of each line of `text` that WHEN fits, outside its /* */
    comments."""
    return WHEN.findall(NOT_CODE.sub(lambda m: " " if m[0].startswith("/*") else m[0], text))


def when(sql: str) -> str | None:
    """Return a statement's condition, from a `-- when: <condition>` or `-- while: <condition>` line among its
    leading comments, or None.

    A statement with a `-- when:` condition runs once if the condition holds, and one with `-- while:` runs again
    for as long as it holds (repeats). Only a -- line carries a condition: one within a /* */ comment is that
    comment's text. A comment after the condition is left out. Raises ValueError where a statement holds two
    conditions, where a function holds one (the deploy makes functions apart from the procedures), where one stands
    past the statement's leading comments, or where a `-- while:` line holds none, as the statement would never stop.
    """
    conditions = marks_in(lead_of(sql))
    start = sql.strip()[:80]  # the statement's start, for a refusal
    if len(conditions) > 1:
        raise ValueError(f"a statement holds one condition at most: {start}")
    if conditions and TEMP_FUNCTION.match(sql):
        raise ValueError(f"a function holds no condition, as the deploy makes functions apart from procedures: {start}")
    if len(marks_in(sql)) > len(conditions):
        raise ValueError(f"a statement's condition stands in its leading comments: {start}")
    condition = (conditions[0][1].split("--")[0].strip() or None) if conditions else None
    if condition is None and conditions and conditions[0][0].lower() == "while":
        raise ValueError(f"a -- while: line holds a condition, else the statement would never stop: {start}")
    return condition


def repeats(sql: str) -> bool:
    """Return whether a statement's condition is a `-- while:` one, so that it runs for as long as the condition
    holds (when)."""
    return any(word.lower() == "while" for word, _ in marks_in(lead_of(sql)))


# ---------- a mapping's form ----------


def check_mapping(path: Path) -> None:
    """Raise InputError unless every statement of the mapping at `path` keeps to a mapping's form (mapping_fault).

    A mapping turns the input's columns into fields and keeps nothing. So each statement, as BigQuery parses it, must
    be one query, or make one temporary table with a name the method doesn't use (in any case), and its comments
    should start with --. A # comment is refused. A /* */ one is not, unless a line in it ends in ';' (the last
    reason). The reasons:
    - a table of its own would be dropped by the next build, which makes again every table it writes;
    - a temporary table named like one of the method's would hide it, as a statement reads a temporary table first;
    - a function of its own would replace one of the method's on BigQuery, but not on DuckDB;
    - a statement's end is found past -- comments alone (statements): in a /* */ comment, a line ending in ';'
      ends the statement.
    """
    try:
        sqls = statements(path.read_text(encoding="utf-8"))
    except ValueError as e:
        fix = "end each statement with a line ending in ';', and start a comment with --"
        raise InputError(f"{path.name}: {e}", fix) from e
    for sql in sqls:
        tail = " ".join(sql.split())[-100:]
        if "#" in NOT_CODE.sub("", sql):
            wrong = f"{path.name}: a comment starts with --, as in the method's files: {tail}"
            raise InputError(wrong, fix="write each # comment as --")
        try:
            trees = sqlglot.parse(sql, read="bigquery")
        except sqlglot.errors.SqlglotError as e:  # ParseError; TokenError where a line ending in ';' cut a comment
            comments = "start each comment with --, as a line ending in ';' ends a statement even in a /* */ comment"
            wrong = f"{path.name}: a statement doesn't parse as BigQuery's: {tail}"
            raise InputError(wrong, fix=f"{str(e).splitlines()[0]}; {comments}") from e
        if fault := mapping_fault([tree for tree in trees if tree and not isinstance(tree, exp.Semicolon)]):
            raise InputError(f"{path.name}: {fault[0]}: {tail}", fix=fault[1])


def mapping_fault(trees: list[exp.Expr]) -> tuple[str, str] | None:
    """Return what keeps a statement, as parsed, from a mapping's form (check_mapping) and its fix, or None."""
    tree = trees[0] if len(trees) == 1 else exp.Null()  # none, or two on a line: no mapping's statement
    if tree.args.get("kind") == "FUNCTION":
        return "a mapping makes no function of its own", "write it in place, or call one of functions.sql's"
    made = tree.find(exp.Table) if tree.find(exp.TemporaryProperty) else None
    if made is None and not isinstance(tree, exp.Query):
        wrong = "a mapping reads, and makes temporary tables alone, one statement to a line ending in ';'"
        return wrong, "make it CREATE OR REPLACE TEMP TABLE <a name of its own> AS SELECT …"
    if made is not None and made.name.lower() in method_tables():
        wrong = f"the temporary table {made.name} has the name of one of the method's tables, which it would hide"
        return wrong, "give it a name of its own"
    # BigQuery's arr[1] is OFFSET(1), the second item, as DuckDB runs it too
    unmarked = [item for item in tree.find_all(exp.Bracket) if item.args.get("offset") is None]
    by_number = [item for item in unmarked if item.expressions and not item.expressions[0].is_string]
    if by_number:
        wrong = f"a list item is taken as {by_number[0].sql('bigquery')}, which BigQuery counts from 0"
        return wrong, "write [SAFE_OFFSET(0)] for the first item (SAFE_: missing where the list is empty)"
    return None


@functools.cache
def method_tables() -> frozenset[str]:
    """Return, in lower case, every table the method's SQL names (a WITH's names aside) and every table Python makes."""
    names = {"input", "method"}
    for path in SQL.glob("*.sql"):
        for sql in statements(path.read_text(encoding="utf-8")):
            tree = sqlglot.parse_one(sql, read="bigquery")
            ctes = {c.alias_or_name for c in tree.find_all(exp.CTE)}
            names |= {t.name for t in tree.find_all(exp.Table) if t.name not in ctes}
    return frozenset(name.lower() for name in names) - {MAPPED}
