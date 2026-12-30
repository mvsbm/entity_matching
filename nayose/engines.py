"""Where the SQL runs. The SQL is BigQuery's (sql/), and the two engines differ only here:

    BigQuery   runs it as written, in a session of the job's own. A run's tables are in its dataset, and so are the
               functions it calls by name (cl_*_cut, er_hash, key_hash, at_levels, total, row_hash, nfkc, and the Python
               UDFs fit_model and plan_keys), which the deploy makes there (procedures.py).
    DuckDB     translates it first (sqlglot, BigQuery → DuckDB), refusing a form whose translation changes what it
               gives (AVOID, avoided()). It calls twins of the same functions: for cl_*_cut, DuckDB's own where both
               strings are one byte a character (native), else rapidfuzz; Arrow's utf8_normalize for nfkc; and macros
               for the others (DuckDB's own list functions and hash: a subquery per row, as BigQuery's, would make
               DuckDB join every row to its list).

Both answer the same verbs (Engine): run (a statement, nothing back), rows, value, frame (small results only:
a step's tables stay in the engine); read_parquet (input files as a table).
"""

import contextlib
import functools
import importlib
import math
import re
import shutil
import tempfile
import types
import typing
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import sqlglot
from duckdb.func import ARROW, SPECIAL
from rapidfuzz import process
from rapidfuzz.distance import DamerauLevenshtein, Hamming, JaroWinkler, Levenshtein
from sqlglot import exp

from nayose import fit_model, method, plan_keys
from nayose.method import Values

Files = Sequence[str | Path]  # Parquet files: paths on DuckDB, gs:// addresses on BigQuery
Row = tuple[typing.Any, ...]  # a query's


class Engine(typing.Protocol):
    """What the jobs run SQL on, BigQuery's dialect: DuckDB or BigQuery, which answer alike."""

    name: str  # "duckdb" or "bigquery"
    MISSING: tuple[type[Exception], ...]  # what a query of a table the run lacks raises

    def run(self, sql: str, values: Values | None = None) -> None: ...  # a statement, given its @values
    def rows(self, sql: str, values: Values | None = None) -> list[Row]: ...
    def value(self, sql: str, values: Values | None = None) -> typing.Any: ...  # the first row's first value
    def frame(self, sql: str, values: Values | None = None) -> pd.DataFrame: ...  # a small result only
    def columns(self, table: str) -> list[tuple[str, str]]: ...  # a table's columns, as (name, type)

    # files as a table, with each of `columns` they lack, and each of `lists` as a list of text
    def read_parquet(
        self, table: str, files: Files, columns: Sequence[str] = (), lists: Sequence[str] = ()
    ) -> None: ...

    def scratch(self) -> contextlib.AbstractContextManager[None]: ...  # temporary tables that end with it
    def close(self) -> None: ...


COMPARISONS_JS = Path(__file__).parent / "comparisons.js"  # the comparison functions as BigQuery runs them

# each character-level comparison the SQL calls, as cl_<name>_cut(a, b, threshold)
FUNCTIONS: dict[str, tuple[bool, Callable[..., float]]] = {
    "jaro_winkler": (True, JaroWinkler.similarity),  # True: a similarity, passing at the threshold or above
    "levenshtein": (False, Levenshtein.distance),  # False: a distance, passing at the threshold or below
    "damerau_levenshtein": (False, DamerauLevenshtein.distance),
    "hamming": (False, Hamming.distance),
}

# A comparison BigQuery has itself, counting characters (Unicode code points) as the twin does: deployed as a SQL
# function over it, never JavaScript. The method's SQL never names it, as DuckDB's own would count bytes.
BUILT_IN = {"levenshtein": "EDIT_DISTANCE"}

AVOID = {  # a form whose DuckDB translation gives another result than BigQuery's: what to write instead
    r"\bCOUNTIF\s*\(": "COUNTIF: DuckDB's COUNT_IF gives NULL where every test is NULL, BigQuery 0; "
    "write COUNT(CASE WHEN … THEN 1 END)",
    r"\bGROUP\s+BY\s+ALL\b": "GROUP BY ALL: it comes back as a column named ALL; name the columns",
    r"\bEDIT_DISTANCE\s*\(": "EDIT_DISTANCE: DuckDB's LEVENSHTEIN counts bytes; write cl_levenshtein_cut",
    r"\bNORMALIZE\s*\(": "NORMALIZE: DuckDB has no NFKC; write nfkc(x)",
    r"\bCONCAT_WS\s*\(": "CONCAT_WS: its NULLs translate otherwise; write ARRAY_TO_STRING([…], separator)",
    r"\bUNPIVOT\b": "UNPIVOT: translated, it loses rows; write one SELECT per column, joined by UNION ALL",
}


def avoided(sql: str) -> list[str]:
    """Return what in `sql` (BigQuery's dialect) DuckDB would answer otherwise once translated.

    That is the forms of AVOID, a WITH OFFSET joined by USING, and a decimal literal, which BigQuery reads as FLOAT64
    and DuckDB as DECIMAL (write CAST(1.5 AS FLOAT64)).
    """
    out = [why for regex, why in AVOID.items() if re.search(regex, sql, flags=re.I)]
    trees = [tree for tree in sqlglot.parse(sql, read="bigquery") if tree]
    for lit in (lit for tree in trees for lit in tree.find_all(exp.Literal)):
        decimal = lit.is_number and re.search(r"[.eE]", lit.this)
        cast = isinstance(lit.parent, exp.Cast) and lit.parent.to.this == exp.DataType.Type.DOUBLE
        if decimal and not cast:
            out.append(
                f"the decimal literal {lit.this}: DuckDB reads it as DECIMAL, BigQuery as FLOAT64; "
                f"write CAST({lit.this} AS FLOAT64)"
            )
    joined = sorted({name for tree in trees for name in offsets_joined(tree)})
    return out + [
        f"USING ({x}): DuckDB would join a WITH OFFSET counted from 1; write ON other.{x} = {x}" for x in joined
    ]


def offsets_joined(tree: exp.Expr) -> set[str]:
    """Return each WITH OFFSET that a query of the statement joins by USING."""
    joined = {(id(join.parent), x.name) for join in tree.find_all(exp.Join) for x in join.args.get("using") or []}
    offsets = [
        (u, u.args["offset"]) for u in tree.find_all(exp.Unnest) if isinstance(u.args.get("offset"), exp.Identifier)
    ]
    return {offset.name for unnest, offset in offsets if (id(unnest.parent_select), offset.name) in joined}


@functools.lru_cache(maxsize=4096)  # each statement translated once: the stage files hold a few hundred
def duckdb_sql(sql: str) -> str:
    """Return `sql` (BigQuery's dialect) as DuckDB runs it; raise ValueError for what DuckDB would answer otherwise."""
    if bad := avoided(sql):
        raise ValueError("; ".join(bad) + f": {sql.strip()[:160]}")
    trees = [tree.transform(as_bigquery) for tree in sqlglot.parse(sql, read="bigquery") if tree]
    return ";\n".join(t.sql(dialect="duckdb", unsupported_level=sqlglot.ErrorLevel.RAISE) for t in trees if t)


def as_bigquery(node: exp.Expr) -> exp.Expr | None:
    """Return the node so that DuckDB answers it as BigQuery does, where sqlglot's translation would answer otherwise:

    - CLUSTER BY: BigQuery's storage order, what a filter on its columns prunes by; DuckDB keeps none, so it goes;
    - a function's ANY TYPE parameter (a record's row, say): untyped, as a DuckDB macro's (sqlglot types it VARIANT);
    - array[OFFSET(i)] where i isn't a number: DuckDB's array[i + 1] (sqlglot moves a number's base only);
    - UNNEST ... WITH OFFSET: counted from 0, as BigQuery counts (sqlglot writes DuckDB's WITH ORDINALITY, from 1);
    - DIV(a, b): DuckDB's a // b, each side and the whole in brackets (sqlglot writes DIV(x - y, 2) as x - y // 2);
    - EXISTS (SELECT 1 FROM UNNEST(a) AS p, ... WHERE test), a test of the items of lists: DuckDB's list functions
      (exists_in_lists). The answer is the same, but DuckDB would join every row to its items for a subquery;
    - REGEXP_EXTRACT: the group's match where the regex has one, and NULL where it doesn't match
      (regexp_as_bigquery)."""
    if isinstance(node, exp.ClusterProperty):
        return None
    kind = node.args.get("kind") if isinstance(node, exp.ColumnDef) else None
    if kind is not None and kind.this == exp.DataType.Type.VARIANT:
        node.set("kind", None)
        return node
    if isinstance(node, exp.Bracket) and node.args.get("offset") == 0 and not node.expressions[0].is_int:
        node.set("expressions", [exp.Add(this=exp.Paren(this=node.expressions[0]), expression=exp.Literal.number(1))])
        node.set("offset", 1)  # counted from 1 now, as DuckDB counts
        return node
    if isinstance(node, exp.Exists):
        return exists_in_lists(node)
    if isinstance(node, exp.Select):
        offsets_from_zero(node)
        return node
    if isinstance(node, exp.IntDiv):
        translate_arguments(node)
        node.set("this", exp.Paren(this=node.this))
        node.set("expression", exp.Paren(this=node.expression))
        return exp.Paren(this=node)
    if isinstance(node, (exp.RegexpExtract, exp.RegexpExtractAll)):
        return regexp_as_bigquery(node)
    return node


def exists_in_lists(node: exp.Exists) -> exp.Expr:
    """Return an EXISTS that tests the items of lists alone as DuckDB's list functions, and any other as it is.

    EXISTS (SELECT 1 FROM UNNEST(a) AS p WHERE p IN UNNEST(b)) is list_has_any(a, b), or FALSE for a NULL list. Any
    other test becomes a lambda for each list, one inside another, and is TRUE if some items make it TRUE.
    """
    select = node.this
    source = select.args.get("from_") if isinstance(select, exp.Select) else None
    lists = [source.this, *(join.this for join in select.args.get("joins") or [])] if source else []
    if not lists or not all(isinstance(x, exp.Unnest) for x in lists):
        return node
    items = [(x.args["alias"].columns or [x.args["alias"].this])[0].name for x in lists]
    test = select.args["where"].this
    inside = test.args.get("unnest") if isinstance(test, exp.In) else None
    if len(lists) == 1 and inside is not None and test.this.name == items[0]:
        shared = exp.func("list_has_any", lists[0].expressions[0], inside.expressions[0], dialect="duckdb")
        return exp.Coalesce(this=shared, expressions=[exp.false()])
    tested = exp.Coalesce(this=test.transform(as_bigquery), expressions=[exp.false()])
    for x, item in reversed(list(zip(lists, items, strict=True))):
        each = exp.Lambda(this=tested, expressions=[exp.to_identifier(item)])
        any_of = exp.Anonymous(
            this="list_bool_or",
            expressions=[
                exp.Anonymous(this="list_transform", expressions=[x.expressions[0].transform(as_bigquery), each])
            ],
        )
        tested = exp.Coalesce(this=any_of, expressions=[exp.false()])
    return tested


def translate_arguments(node: exp.Expr) -> None:
    """Translate each argument of `node` (as_bigquery), before node is replaced: transform goes into no node it
    replaced, so a DIV within a DIV, an array[OFFSET(i)] or a REGEXP_EXTRACT within one would stay as sqlglot writes
    it."""
    for key, value in list(node.args.items()):
        if isinstance(value, exp.Expr):
            node.set(key, value.transform(as_bigquery))


def regexp_as_bigquery(node: exp.RegexpExtract | exp.RegexpExtractAll) -> exp.Expr:
    """Return REGEXP_EXTRACT(_ALL) as BigQuery answers it: its group's match, and NULL where nothing matches.

    Where the regex has one group, the match is that group's: sqlglot counts groups with Python's re, which can't
    read RE2's \\x{3000} or \\p{Nd} (groups()). REGEXP_EXTRACT gives NULL where it doesn't match; DuckDB's gives ''.
    """
    translate_arguments(node)
    regex = node.expression
    if (regex.is_string or isinstance(regex, exp.RawString)) and groups(regex.name) == 1:
        node.set("group", exp.Literal.number(1))
    if isinstance(node, exp.RegexpExtract):
        return exp.If(this=exp.RegexpLike(this=node.this.copy(), expression=regex.copy()), true=node)
    return node


def offsets_from_zero(select: exp.Select) -> None:
    """Count each WITH OFFSET of `select` from 0, as BigQuery does (DuckDB's WITH ORDINALITY counts from 1)."""
    offsets = [
        u
        for u in select.find_all(exp.Unnest)
        if isinstance(u.args.get("offset"), exp.Identifier) and u.parent_select is select
    ]
    for unnest in offsets:
        name = unnest.args["offset"].name
        uses = [c for c in select.find_all(exp.Column) if c.name == name and not c.table and c.parent_select is select]
        for col in uses:
            shifted = exp.Paren(this=exp.Sub(this=col.copy(), expression=exp.Literal.number(1)))
            col.replace(exp.alias_(shifted, name) if col.parent is select else shifted)  # a selected one keeps its name


def groups(regex: str) -> int:
    """Return how many capturing groups an RE2 regex has, counted by Python's re once RE2's own escapes are read."""
    python = re.sub(r"\\x\{([0-9a-fA-F]+)\}", lambda m: f"\\U{int(m[1], 16):08x}", regex)
    return re.compile(re.sub(r"\\[pP](?:\{[^}]*\}|[A-Za-z])", r"\\w", python)).groups


def compare(name: str) -> Callable[[pa.Array, pa.Array, pa.Array], pa.Array]:
    """Return cl_<name>_cut(a, b, threshold) for DuckDB, as rapidfuzz scores it: by character, NULL if a side is.

    The score is exact wherever it passes the threshold, and a failing score elsewhere, found without finishing the
    work. A similarity's cut is a hair below its threshold, as rapidfuzz's scores are float32.
    """
    similarity, scorer = FUNCTIONS[name]

    def f(a: pa.Array, b: pa.Array, threshold: pa.Array) -> pa.Array:
        null = pc.or_(a.is_null(), b.is_null())
        x, y = pc.fill_null(a, "").to_pylist(), pc.fill_null(b, "").to_pylist()
        t = threshold[0].as_py() if len(threshold) else 0  # a chunk of no rows has none
        early = min(max(t - 1e-6, 0.0), 1.0) if similarity else max(int(t), 0)
        scores = process.cpdist(x, y, scorer=scorer, score_cutoff=early)
        return pa.array(np.asarray(scores, dtype=float), mask=null.to_numpy(zero_copy_only=False))

    return f


NATIVE = {
    "jaro_winkler": "jaro_winkler_similarity(a, b)",
    "levenshtein": "levenshtein(a, b)",
    "damerau_levenshtein": "damerau_levenshtein(a, b)",
    "hamming": "hamming(a, b)",
}


def native(name: str) -> str:
    """Return cl_<name>_cut on DuckDB as SQL over a, b and t: DuckDB's own comparison where it answers as the twin.

    DuckDB's own comparisons count bytes, and a Python function is called a chunk at a time under one lock. So where
    both strings are filled and one byte a character (ASCII, or records.sql's one-byte copies), DuckDB's own answers,
    giving what the twin gives: a similarity as float32, and a failing score as rapidfuzz's, 0 for a similarity and
    the threshold + 1 for a distance. The twin answers everywhere else. DuckDB's hamming takes strings of one length
    only, where rapidfuzz pads the shorter.
    """
    score = NATIVE[name]
    if FUNCTIONS[name][0]:
        out = f"CASE WHEN {score} >= least(greatest(t - 1e-6, 0), 1) THEN CAST({score} AS FLOAT) ELSE 0 END"
    else:
        cap = "greatest(floor(t), 0)"
        out = f"CASE WHEN {score} <= {cap} THEN {score} ELSE {cap} + 1 END"
    same = " AND length(a) = length(b)" if name == "hamming" else ""
    one_byte = f"a <> '' AND b <> '' AND strlen(a) = length(a) AND strlen(b) = length(b){same}"
    return (
        f"CASE WHEN a IS NULL OR b IS NULL THEN NULL WHEN {one_byte} THEN CAST({out} AS DOUBLE) "
        f"ELSE twin_{name}_cut(a, b, t) END"
    )


def nfkc(a: pa.Array) -> pa.Array:
    """Return each string in Unicode NFKC, as BigQuery's NORMALIZE(x, NFKC) gives it.

    Arrow's (utf8proc) is in C++ and the same on every Python. Python's unicodedata 16.0 gives every code point the
    same but one assigned since (U+A7F1).
    """
    return pc.utf8_normalize(a.cast(pa.string()), form="NFKC")


def sql_text(s: str) -> str:
    """Return `s` as DuckDB's SQL writes a string: a constant, so DuckDB compiles a regex once, not a row at a time."""
    return "'" + s.replace("'", "''") + "'"


def quoted(name: str) -> str:
    """Return a table's or a column's name as DuckDB's SQL quotes it, whatever its characters."""
    return '"' + name.replace('"', '""') + '"'


class DuckDB:
    """Run the SQL on DuckDB, in process, after translating it (duckdb_sql), with twins of BigQuery's functions.

    A run's tables are in the database file at `path`, or in memory with a spill folder of its own when `path` is
    None. `compute` holds DuckDB's settings (threads, memory_limit, temp_directory). memory_limit is MEMORY_LIMIT
    unless given: past it DuckDB spills to disk, and the rest of the machine's memory is left to Python (the
    comparisons, EM) and to everything else the machine runs. With `read_only`, only temporary objects can be made.
    """

    name = "duckdb"
    MISSING: tuple[type[Exception], ...] = (duckdb.CatalogException,)  # what a query of a table the run lacks raises
    MEMORY_LIMIT = "25%"  # of the machine's memory (DuckDB's own default is 80%)

    def __init__(
        self, path: Path | None = None, compute: dict[str, str] | None = None, read_only: bool = False
    ) -> None:
        self.con = duckdb.connect(str(path) if path else ":memory:", read_only=read_only)
        self.spill = None
        given = {k: v for k, v in (compute or {}).items() if v not in ("", None)}
        settings = {"memory_limit": self.MEMORY_LIMIT} | given
        if not path and "temp_directory" not in settings:  # spilled records in a folder only this job can read
            self.spill = tempfile.mkdtemp(prefix="nayose-spill-")
            settings["temp_directory"] = self.spill
        self.con.execute("SET enable_progress_bar = false")
        for key, value in settings.items():
            self.con.execute(f"SET {key} = {sql_text(str(value))}")
        # the portable hash: MD5's first 15 hex digits as an integer, as BigQuery's er_hash (functions())
        self.con.execute(
            "CREATE OR REPLACE TEMP MACRO er_hash(x) AS "
            "('0x' || substr(md5(coalesce(CAST(x AS VARCHAR), '')), 1, 15))::BIGINT"
        )
        # a key's hash: each engine's own, the same in every version, as a run keeps its keys (pairs.sql's
        # blocking_keys)
        self.con.execute("CREATE OR REPLACE TEMP MACRO key_hash(x) AS er_hash(x)")
        # the items of a table of ten per comparison, at a pair's levels; and a list's sum (procedures.functions())
        at = "lambda level, place: items[10 * place + level - 8]"
        self.con.execute(f"CREATE OR REPLACE TEMP MACRO at_levels(agreement, items) AS list_transform(agreement, {at})")
        self.con.execute("CREATE OR REPLACE TEMP MACRO total(a) AS list_sum(a)")
        # a row's hash, each engine's own: compared within a run only
        # hash(r) is one for a NULL list, [] and [NULL], as a BigQuery table holds no NULL array and the mapping
        # reads all three as missing; hash(to_json(r)) tells them apart, three times slower on 194 columns
        self.con.execute("CREATE OR REPLACE TEMP MACRO row_hash(r) AS hash(r)")
        for name in FUNCTIONS:  # DuckDB's own function where it answers as the twin does (native), else the twin
            self.con.create_function(
                f"twin_{name}_cut", compare(name), ["VARCHAR", "VARCHAR", "DOUBLE"], "DOUBLE", type=ARROW
            )
            self.con.execute(f"CREATE OR REPLACE TEMP MACRO cl_{name}_cut(a, b, t) AS {native(name)}")
        self.con.create_function("nfkc", nfkc, ["VARCHAR"], "VARCHAR", type=ARROW)
        # EM and decide's components: the same Python as BigQuery's Python UDFs
        self.con.create_function(
            "fit_model", fit_model.fit, ["VARCHAR", "VARCHAR", "VARCHAR"], "VARCHAR", null_handling=SPECIAL
        )
        self.con.create_function("plan_keys", plan_keys.plan, ["VARCHAR"], "VARCHAR")

    def run(self, sql: str, values: Values | None = None) -> None:
        """Run a statement, translated (duckdb_sql), with `values` as its @parameters."""
        self.con.execute(duckdb_sql(sql), values or None)

    def rows(self, sql: str, values: Values | None = None) -> list[Row]:
        """Return a query's rows, as tuples."""
        return self.con.execute(duckdb_sql(sql), values or None).fetchall()

    def value(self, sql: str, values: Values | None = None) -> typing.Any:
        """Return a query's first row's first value."""
        return self.rows(sql, values)[0][0]

    def frame(self, sql: str, values: Values | None = None) -> pd.DataFrame:
        """Return a query's rows as a frame: a small result only."""
        return self.con.execute(duckdb_sql(sql), values or None).df()

    def columns(self, table: str) -> list[tuple[str, str]]:
        """Return a table's columns, as (name, type)."""
        return [(r[0], r[1]) for r in self.con.execute(f'DESCRIBE "{table}"').fetchall()]

    def read_parquet(self, table: str, files: Files, columns: Sequence[str] = (), lists: Sequence[str] = ()) -> None:
        """Make Parquet files the temporary view `table`, their columns joined by name.

        Each column of each file gets a name of its own (names), and each of `columns` the files lack is added, as
        missing. A column of `lists` is a list of text: added as one if the files lack it, and a value given plain (not
        in a list) is read as a list of that one item. Any other of `columns` is text, whatever the files store it as (a
        number, a date). The files are read in place, never copied: a statement reads
        only the columns it names, a row group at a time, so a wide file costs no memory for the columns no step
        reads. Text that isn't UTF-8 is refused where it is read (the mapping reads every column).
        """
        files_read = " UNION ALL BY NAME ".join(
            f"SELECT * FROM read_parquet({sql_text(str(f))}) "
            f"AS t({', '.join(map(quoted, names(pq.read_schema(f).names)))})"
            for f in files
        )
        for kind in ("TABLE", "VIEW"):  # whichever an earlier load left (DuckDB drops a name of its own kind only)
            with contextlib.suppress(duckdb.CatalogException):
                self.con.execute(f"DROP {kind} IF EXISTS {quoted(table)}")
        self.con.execute(f"CREATE TEMP VIEW {quoted(table)} AS {files_read}")
        have = {n.casefold(): (n, kind) for n, kind in self.columns(table)}
        listed = {c.casefold() for c in lists}
        plain = [
            quoted(have[c.casefold()][0])
            for c in columns
            if c.casefold() in listed and c.casefold() in have and not have[c.casefold()][1].endswith("[]")
        ]
        typed = [
            quoted(name)
            for name, kind in (have[c.casefold()] for c in columns if c.casefold() in have.keys() - listed)
            if kind != "VARCHAR"
        ]
        added = [
            f"CAST(NULL AS {'VARCHAR[]' if c.casefold() in listed else 'VARCHAR'}) AS {quoted(c)}"
            for c in columns
            if c.casefold() not in have
        ]
        if plain or typed or added:
            made = ", ".join(
                [
                    *(f"IF({n} IS NULL, NULL, [CAST({n} AS VARCHAR)]) AS {n}" for n in plain),
                    *(f"CAST({n} AS VARCHAR) AS {n}" for n in typed),
                ]
            )
            self.con.execute(
                f"CREATE OR REPLACE TEMP VIEW {quoted(table)} AS SELECT *"
                f"{f' REPLACE ({made})' if made else ''}{''.join(f', {a}' for a in added)} "
                f"FROM ({files_read})"
            )

    @contextlib.contextmanager
    def scratch(self) -> Iterator[None]:
        """Run what follows in a transaction that is rolled back, so whatever its statements write is undone after."""
        self.run("BEGIN TRANSACTION")
        try:
            yield
        finally:
            self.run("ROLLBACK")

    def close(self) -> None:
        """Close the database, and remove the spill folder this engine made."""
        self.con.close()
        if self.spill:
            shutil.rmtree(self.spill, ignore_errors=True)


def dicts(con: duckdb.DuckDBPyConnection, sql: str, values: Values | None = None) -> list[dict[str, typing.Any]]:
    """Return a query's rows, each by its columns' names, read at once: a connection holds one result at a time."""
    found = con.execute(sql, values or {})
    names = [column[0] for column in found.description or []]
    return [dict(zip(names, row, strict=True)) for row in found.fetchall()]


MADE = [  # the functions the deploy makes: procedures.functions()'s, then sql/'s CREATE TEMP FUNCTIONs
    *(f"cl_{n}_cut" for n in FUNCTIONS),
    *("er_hash", "key_hash", "at_levels", "total", "row_hash", "nfkc", "fit_model", "plan_keys"),
    *(
        function["name"]
        for path in method.SQL.glob("*.sql")
        for sql in method.statements(path.read_text(encoding="utf-8"))
        if (function := method.TEMP_FUNCTION.match(sql))
    ),
]
# a call of one of them by its name alone, or a comment or a string, where a name is no call
CALL_OR_NOT_CODE = re.compile(
    rf"{method.NOT_CODE.pattern}|(?<![\w.`])(?P<call>{'|'.join(sorted(MADE, key=len, reverse=True))})\s*\(", re.I | re.S
)


def qualified(sql: str, dataset: str) -> str:
    """Return `sql` with each call of the method's functions (MADE) named with `dataset`, where the deploy made them."""
    return CALL_OR_NOT_CODE.sub(lambda m: f"`{dataset}`.{m['call']}(" if m["call"] else m[0], sql)


def bigquery_type(v: object) -> str:
    """Return a value's BigQuery type, for the values values_of() gives."""
    if isinstance(v, bool):
        return "BOOL"
    if isinstance(v, list):
        return f"ARRAY<{bigquery_type(v[0]) if v else 'STRING'}>"
    return "INT64" if isinstance(v, int) else "FLOAT64" if isinstance(v, float) else "STRING"


def bigquery_literal(v: object) -> str:
    """Return a value written as BigQuery SQL; a string's characters are escaped one by one where they must be."""
    if isinstance(v, list):
        return f"{bigquery_type(v)}[{', '.join(map(bigquery_literal, v))}]"
    if isinstance(v, int):  # a bool too
        return str(v).upper()
    if isinstance(v, float):
        return f"CAST({v!r} AS FLOAT64)" if math.isfinite(v) else f"CAST('{v!r}' AS FLOAT64)"
    escapes = {"\\": "\\\\", "'": "\\'"}
    return "'" + "".join(escapes.get(ch) or (ch if ch.isprintable() else f"\\U{ord(ch):08x}") for ch in str(v)) + "'"


class BigQuery:
    """Run the SQL on BigQuery as written, in one session of the job's own, whose temporary tables die with it.

    A run's tables are in `dataset` (project.dataset), so a statement names them alone; so are the functions it calls,
    which the deploy made (functions(), procedures()). `client` is a google.cloud.bigquery.Client, made when not
    given; `bigquery` is the module its job configurations come from, imported when not given. With `job`, each query
    and load is labelled with it, so INFORMATION_SCHEMA.JOBS gives each job's cost.
    """

    name = "bigquery"
    MISSING: tuple[type[Exception], ...]

    def __init__(
        self, dataset: str, client: typing.Any = None, bigquery: types.ModuleType | None = None, job: str | None = None
    ) -> None:
        self.bigquery = bigquery or importlib.import_module("google.cloud.bigquery")
        self.client = client or self.bigquery.Client(project=dataset.split(".")[0])
        self.dataset, self.labels = dataset, {"nayose_job": job} if job else {}
        self.session: str | None = None  # the first query makes it (_job)
        try:  # what a query of a table the dataset lacks raises; the client library brings it
            self.MISSING = (importlib.import_module("google.api_core.exceptions").NotFound,)
        except ImportError:  # a test's fake client, without the library: no such error to catch
            self.MISSING = ()

    def _job(self, sql: str, values: Values | None = None) -> typing.Any:
        """Run `sql` with its calls qualified, in the job's session (the first query makes it); return its result."""
        text = qualified(sql, self.dataset)
        # job_retry=None: the client library otherwise sends a job that failed on a passing error again whole, and a
        # CALL begun again from its first statement finds the batch's records already in and loses them
        job = self.client.query(text, job_config=self._config(values), job_retry=None)
        result = job.result()
        if self.session is None:
            self.session = job.session_info.session_id
        return result

    def _config(self, values: Values | None) -> typing.Any:
        """Return a query's configuration: in the job's session, the dataset the default, `values` its parameters."""
        bq = self.bigquery
        session = [bq.ConnectionProperty("session_id", self.session)] if self.session else []
        config = bq.QueryJobConfig(
            create_session=self.session is None,
            default_dataset=self.dataset,
            connection_properties=session,
            labels=self.labels,
        )

        def parameter(name: str, v: object) -> object:
            if isinstance(v, list):
                return bq.ArrayQueryParameter(name, bigquery_type(v[0]) if v else "STRING", v)
            return bq.ScalarQueryParameter(name, bigquery_type(v), v)

        config.query_parameters = [parameter(name, v) for name, v in (values or {}).items()]
        return config

    def run(self, sql: str, values: Values | None = None) -> None:
        """Run a statement in the job's session, with `values` as its @parameters; a temporary function isn't sent."""
        if method.TEMP_FUNCTION.match(sql):  # the deploy made it in the dataset (procedures): no need to make it again
            return
        self._job(sql, values)

    def rows(self, sql: str, values: Values | None = None) -> list[Row]:
        """Return a query's rows, as tuples."""
        return [tuple(r.values()) for r in self._job(sql, values)]

    def value(self, sql: str, values: Values | None = None) -> typing.Any:
        """Return a query's first row's first value."""
        return self.rows(sql, values)[0][0]

    def frame(self, sql: str, values: Values | None = None) -> pd.DataFrame:
        """Return a query's rows as a frame: a small result only."""
        return self._job(sql, values).to_dataframe()

    def columns(self, table: str) -> list[tuple[str, str]]:
        """Return a table's columns, as (name, type); a repeated column's type ends in []."""
        schema = self.client.get_table(f"{self.dataset}.{table}").schema
        return [(f.name, f.field_type + ("[]" if f.mode == "REPEATED" else "")) for f in schema]

    def read_parquet(self, table: str, files: Files, columns: Sequence[str] = (), lists: Sequence[str] = ()) -> None:
        """Load Parquet files in Cloud Storage (gs://…) as the dataset's table, adding each of `columns` they lack.

        A Parquet list is read as an array (list inference), a column of `lists` the files lack is added as an array
        of text, and a value given plain (not in a list) is read as a list of that one item, as on DuckDB.
        """
        config = self.bigquery.LoadJobConfig(
            source_format="PARQUET", write_disposition="WRITE_TRUNCATE", labels=self.labels
        )
        options = self.bigquery.ParquetOptions()
        options.enable_list_inference = True  # set before it is given: config.parquet_options returns a copy
        config.parquet_options = options
        self.client.load_table_from_uri(list(files), f"{self.dataset}.{table}", job_config=config).result()
        if columns:  # in one statement: BigQuery takes about five changes to a table in ten seconds
            listed = {c.casefold() for c in lists}
            kind = {c: "ARRAY<STRING>" if c.casefold() in listed else "STRING" for c in columns}
            added = ", ".join(f"ADD COLUMN IF NOT EXISTS `{c}` {k}" for c, k in kind.items())
            self.run(f"ALTER TABLE `{table}` {added}")
        if lists:
            have = {n.casefold(): k for n, k in self.columns(table)}
            plain = [c for c in lists if not have.get(c.casefold(), "[]").endswith("[]")]
            if plain:  # BigQuery can't ALTER a column's type from STRING to an array: the table is made again
                wrapped = ", ".join(f"IF(`{c}` IS NULL, [], [CAST(`{c}` AS STRING)]) AS `{c}`" for c in plain)
                self.run(f"CREATE OR REPLACE TABLE `{table}` AS SELECT * REPLACE ({wrapped}) FROM `{table}`")

    @contextlib.contextmanager
    def scratch(self) -> Iterator[None]:
        """Run what follows in a session of its own, whose temporary tables end with it (a lookup writes no other)."""
        self.close()
        try:
            yield
        finally:
            self.close()

    def close(self) -> None:
        """End the session, and its temporary tables with it."""
        if self.session:
            self.client.query("CALL BQ.ABORT_SESSION()", job_config=self._config(None), job_retry=None).result()
            self.session = None


CONTROL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u200b-\u200d\u2060\ufeff]")  # controls and invisible spaces


def names(header: list[str]) -> list[str]:
    """Return the header with each column a name of its own, as both engines read names whatever their case.

    A blank name is numbered (column_4); one that repeats another but for its case gets a suffix past every name the
    header gives (TEL, tel → TEL, tel_2).
    """
    given = [CONTROL.sub("", h).strip() or f"column_{i + 1}" for i, h in enumerate(header)]
    out, seen, low = [], set(), {g.casefold() for g in given}
    for base in given:
        name, k = base, 1
        while name.casefold() in seen or (k > 1 and name.casefold() in low):
            k += 1
            name = f"{base}_{k}"
        out.append(name)
        seen.add(name.casefold())
    return out
