"""The lookup job: which entities a record would join, found as an update of that record alone would find them.

    lookup(run, record="1234")            a stored record, looked up as if it were new (itself left out)
    lookup(run, values={COLUMN: text})    a record typed in, by the input's column names

A lookup writes nothing to the run, and reads only what it touches, in three steps:

    1. asked_keys     the record's own keys, made from it alone
    2. read_index     the records that the run's index (blocking_keys) holds under those keys
    3. score_asked    the record scored against those records alone

Steps 1 and 3 run the build's own SQL (records.sql, pairs.sql, then lookup.sql) on temporary copies named like the run's
tables: on both engines, a statement reads a temporary table before the run's table of that name. The copies end with
the step (scratch), and TemporaryTables keeps every statement off the run's tables. O(b + C·K·L²): b the pairs that the
record's keys list, C its candidates, K the comparisons and L a value's length."""

import contextlib
import re
import typing
from collections.abc import Iterator, Sequence

import numpy as np
import pandas as pd

from nayose import method
from nayose.engines import Engine
from nayose.method import LEAD, WRITE, InputError, Values, values_of
from nayose.run import Run

QUERY = "￿asked"  # the ID of a record typed in: no record has it, and it sorts after every ID
SHOWN = {  # what a lookup shows of a record: each field, as records holds it
    **{x: x for x in ("person_name", "company_name", "birth_date")},
    **dict(address="addresses", postal_code="postal_codes", phone="phones", customer_number="customer_numbers"),
}
# A statement that only reads, or makes a temporary function, or makes a temporary table in a form WRITE doesn't read:
# pairs.sql's CREATE TEMP TABLE IF NOT EXISTS block_size, which score has made already
READ_OR_TEMP = re.compile(
    rf"^{LEAD}(SELECT|WITH|CREATE\s+(?:OR\s+REPLACE\s+)?TEMP(?:ORARY)?\s+(?:FUNCTION|TABLE))\b", re.I | re.S
)

Key = tuple[int, int]  # a kind of key, and the key's hash
Blocks = dict[Key, tuple[int, set[str]]]  # a key's block: its size, and the IDs read of it
Answer = dict[str, typing.Any]  # docs/data.md, "A lookup's answer"
Found = tuple[pd.Series, pd.DataFrame, pd.DataFrame]  # the record as compared, and lookup.sql's found and checked


class Asked(typing.NamedTuple):
    """The record asked about: a stored one's ID (`record`), or the values typed in (`values`)."""

    record: str | None
    values: dict[str, str] | None

    @property
    def id(self) -> str:
        """Return the ID the record has in the temporary tables."""
        return QUERY if self.record is None else self.record


def lookup(
    run: Run,
    record: str | None = None,
    values: dict[str, str] | None = None,
    at_least: float | None = None,
    most: int | None = None,
) -> Answer:
    """Return the entities the record would be compared with, best first (docs/data.md, "A lookup's answer").

    The answer lists each entity at `at_least` points or more ([lookup] at_least), or joined by a strict rule: at most
    `most` of them, else the closest record. It also gives the record as compared, and what each kind of key found.
    """
    c = method.config()
    if (record is None) == (values is None):
        raise InputError("give one of: a stored record's ID, or a record's values", fix="for example --record 1234")
    if values is not None and (unknown := sorted(set(values) - set(c["input"]["columns"]))):
        raise InputError(
            f"{', '.join(unknown)}: no field reads that column",
            fix=f"the columns a field reads: {', '.join(c['input']['columns'])}",
        )
    asked, engine = Asked(record, values), run.engine
    run.allow("lookup")  # the index and the model are the build's method's
    if record is not None and not engine.value("SELECT COUNT(*) FROM records WHERE id = @id", {"id": record}):
        raise InputError(
            f"{record}: no record of the run has that ID", fix="give a record ID the run holds, or the record's values"
        )
    ids, blocks = read_index(engine, asked, asked_keys(engine, asked), int(c["pairs"]["oversized"]))
    at_least = float(c["lookup"]["at_least"] if at_least is None else at_least)
    most = int(c["lookup"]["most"] if most is None else most)
    return answer(asked, score_asked(engine, asked, ids, blocks), at_least, most)


# ---------- the three steps ----------


def asked_keys(engine: Engine, asked: Asked) -> set[Key]:
    """Return the keys of the record asked about, made from it alone (step 1)."""
    with scratch(engine) as own:
        score(own, asked, [] if asked.record is None else [asked.record], until="made_keys")
        rows = own.rows("SELECT kind, key FROM made_keys WHERE id = @id", {"id": asked.id})
        return {(kind, key) for kind, key in rows}


def read_index(engine: Engine, asked: Asked, keys: set[Key], oversized: int) -> tuple[set[str], Blocks]:
    """Return the records the run's index holds under the record's keys, and each key's block (step 2).

    Of a big block (`oversized` records or more), only its first records by hash are read: the gate's sample
    (pairs.sql), and one more, as the record asked about may rank anywhere."""
    blocks: Blocks = {}
    rows = engine.rows(
        "SELECT kind, key, id, COUNT(*) OVER (PARTITION BY kind, key) AS n FROM blocking_keys "
        "WHERE key IN UNNEST(@keys) QUALIFY COUNT(*) OVER (PARTITION BY kind, key) < @oversized "
        "OR ROW_NUMBER() OVER (PARTITION BY kind, key ORDER BY er_hash(id)) <= @oversized + 1",
        {"keys": sorted({key for _, key in keys}) or [0], "oversized": oversized},
    )
    for kind, key, record_id, n in rows:
        if (kind, key) in keys:
            blocks.setdefault((kind, key), (n, set()))[1].add(record_id)
    stored = set() if asked.record is None else {asked.record}
    return stored | {record_id for _, read in blocks.values() for record_id in read}, blocks


def score_asked(engine: Engine, asked: Asked, ids: set[str], blocks: Blocks) -> Found:
    """Return what the record finds among the records `ids` (step 3).

    A block read in part is scored at its whole size. A big block that the gate lists makes every pair of it a
    candidate, so that block is then read whole, and the record scored again, until no block read in part is listed."""
    run_size = engine.value("SELECT COUNT(*) FROM records")
    extra = 1 if asked.record is None else 0  # a typed record isn't in the index: its blocks hold one record more
    while True:
        with scratch(engine) as own:
            in_part = [(kind, key, n + extra) for (kind, key), (n, read) in blocks.items() if n > len(read)]
            score(own, asked, sorted(ids), outside=run_size - len(ids), sized=in_part)
            listed = set(own.rows("SELECT kind, key FROM gated WHERE verdict = 'listed'"))
            to_read = listed & {(kind, key) for kind, key, _ in in_part}
            if not to_read:
                return found(own, asked)
        # outside the scratch, whose index is the lookup's own
        for kind, key, record_id in engine.rows(
            "SELECT kind, key, id FROM blocking_keys WHERE key IN UNNEST(@keys)",
            {"keys": sorted({k for _, k in to_read})},
        ):
            if (kind, key) in to_read:
                blocks[kind, key][1].add(record_id)
                ids.add(record_id)


def found(own: Engine, asked: Asked) -> Found:
    """Run lookup.sql on the scored temporary tables, and return what it finds."""
    c = method.config()
    own.run(method.statement_making("review", "level_words"))
    Run(own).stage(
        "lookup",
        likely_from=float(c["lookup"]["likely_from"]),
        oversized=int(c["pairs"]["oversized"]),
        stored=asked.record is not None,
    )
    shown = ", ".join(x if x == held else f"shown_list({held}) AS {x}" for x, held in SHOWN.items())
    return (
        own.frame(f"SELECT {shown} FROM records WHERE id = @id", {"id": asked.id}).iloc[0],
        own.frame(
            "SELECT * FROM found WHERE nth = 1 ORDER BY any_rule IS NULL, ROUND(points, 2) DESC, points DESC, id"
        ),
        own.frame("SELECT * FROM checked ORDER BY kind"),
    )


# ---------- the temporary tables ----------


@contextlib.contextmanager
def scratch(engine: Engine) -> Iterator[Engine]:
    """Give the engine as TemporaryTables, for the statements of one step. Its tables end with the step."""
    with engine.scratch():
        yield typing.cast(Engine, TemporaryTables(engine))


class TemporaryTables:
    """An engine that writes temporary tables alone: it runs each statement as temporary() gives it."""

    name = "lookup"  # not "duckdb": a build there drops the tables it is done with (SPENT), and a lookup reads them

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.made: set[str] = set()  # the temporary tables so far

    def __getattr__(self, name: str) -> object:  # the engine's own: rows, value, frame
        return getattr(self.engine, name)

    def run(self, sql: str, values: Values | None = None) -> None:
        """Run a statement, or skip it where it would make a table the step holds already."""
        if (statement := temporary(sql, self.made)) is not None:
            self.engine.run(statement, values)


def temporary(sql: str, made: set[str]) -> str | None:
    """Return `sql` so that it never writes the run's tables, or None to skip it. `made` names the temporary tables.

    - A table or view it makes becomes a temporary table, unclustered, and joins `made`. A view can't stay one:
      BigQuery's views read the run's tables, never a session's.
    - A table it makes only if missing is skipped where `made` already holds it.
    - A table it changes must be one of `made`; any other is refused.
    - Any other statement must only read, or make a temporary table or function; any other is refused.
    """
    head = WRITE.match(sql)
    if not head:
        if READ_OR_TEMP.match(sql):
            return sql
        raise ValueError(f"a lookup can't tell what this statement writes, so it isn't run: {sql.strip()[:80]}")
    verb, table = method.verb_of(head), head["table"]
    if verb == "CREATE TABLE IF NOT EXISTS" and table in made:
        return None
    if verb.startswith("CREATE"):
        made.add(table)
        # a temporary table can't be clustered
        rest = re.sub(r"^\s*CLUSTER\s+BY\s+\w+(?:\s*,\s*\w+)*", "", sql[head.end() :], flags=re.I)
        return f"{head['lead']}CREATE OR REPLACE TEMP TABLE {table}{rest}"
    if table not in made:
        raise ValueError(f"a lookup would write the run's {table} ({verb}): it holds no temporary table of that name")
    return sql


def score(
    own: Engine,
    asked: Asked,
    ids: list[str],
    until: str | None = None,
    outside: int = 0,
    sized: Sequence[tuple[int, int, int]] = (),
) -> None:
    """Score the record asked about against the records `ids`, in temporary tables, with pairs.sql.

    pairs.sql runs up to the table `until` makes. `outside` is how many of the run's records the temporary records table
    doesn't hold; `sized` gives each block it holds in part with its whole size, as (kind, key, n).
    """
    if sized:  # three arrays, as a parameter is an array of values on both engines
        own.run(
            "CREATE OR REPLACE TEMP TABLE block_size AS SELECT kind, @keys[OFFSET(i)] AS key, @sizes[OFFSET(i)] AS n "
            "FROM UNNEST(@kinds) AS kind WITH OFFSET AS i",
            {name: [row[i] for row in sized] for i, name in enumerate(("kinds", "keys", "sizes"))},
        )
    else:
        own.run("CREATE OR REPLACE TEMP TABLE block_size (kind INT64, key INT64, n INT64)")
    for table in ("records", "entities"):  # each read by ID: on BigQuery, from its clustering's blocks
        own.run(f"CREATE OR REPLACE TEMP TABLE {table} AS SELECT * FROM {table} WHERE id IN UNNEST(@ids)", {"ids": ids})
    own.run("CREATE OR REPLACE TEMP TABLE dummy_values AS SELECT * FROM dummy_values")
    add_asked(own, asked)
    own.run(method.statement_making("model", "compared"))  # the columns pairs.sql compares
    Run(own).stage("definitions")
    Run(own).stage("pairs", until=until, **(values_of("pairs", lookup=True) | {"outside": outside}))


def add_asked(own: Engine, asked: Asked) -> None:
    """Make the record asked about a batch of its own in the temporary tables.

    A stored record gets the next batch number. A typed one is made a record by records.sql, as a file's would be;
    InputError is raised when every value it gives reads as missing.
    """
    if asked.record is not None:
        own.run("CREATE OR REPLACE TEMP TABLE this_batch AS SELECT MAX(batch) + 1 AS batch FROM records")
        own.run("UPDATE records SET batch = (SELECT batch FROM this_batch) WHERE id = @id", {"id": asked.record})
        own.run(
            "CREATE OR REPLACE TEMP TABLE batch_records AS SELECT * FROM records WHERE id = @id", {"id": asked.record}
        )
        return
    inputs, values = method.config()["input"], asked.values or {}
    given = {x: values.get(x) for x in inputs["columns"]} | {inputs["id"]: QUERY}
    lists = {x.casefold() for x in inputs["lists"]}
    read = {x: f"@v{i}" if given[x] is not None else "" for i, x in enumerate(given)}  # each value's parameter, if any
    cells = [  # a value of a list column is a list of that one item
        (f"ARRAY<STRING>[{v}]" if x.casefold() in lists else f"CAST({v or 'NULL'} AS STRING)") + f" AS `{x}`"
        for x, v in read.items()
    ]
    own.run(
        f"CREATE OR REPLACE TEMP TABLE input AS SELECT {', '.join(cells)}",
        {v.removeprefix("@"): str(given[x]) for x, v in read.items() if v},
    )
    for name in ("definitions", "mapping", "records"):
        Run(own).stage(name, **values_of(name, lookup=True))
    if not own.value("SELECT COUNT(*) FROM facts"):
        shown = [f"{k}={v}" for k, v in values.items() if v not in (None, "")]
        raise InputError(
            f"{', '.join(shown)}: read as missing, as a file's would be" if shown else "no value given",
            fix="give a value a record holds: a name, a phone, a postal code",
        )


# ---------- the answer ----------


def answer(asked: Asked, tables: Found, at_least: float, most: int) -> Answer:
    """Return what a lookup gives back, from score_asked's tables. lookup.sql's found gives each entity's best
    record."""
    as_compared, near, checked = tables
    shown = near[(near["points"] >= at_least) | near["any_rule"].notna()]
    entities = [entity_found(x) for _, x in shown.iterrows()]
    return dict(
        record={"id": asked.record, **shown_fields(as_compared)},
        entities=entities[:most],
        entities_total=len(entities),
        at_least=at_least,
        candidates=int(near["records"].sum()),
        likely=sum(e["likely"] for e in entities),
        closest=entity_found(near.iloc[0]) if len(near) and not entities else None,
        checked=[kind_checked(x) for _, x in checked.iterrows()],
    )


def shown_fields(x: pd.Series) -> dict[str, str | None]:
    """Return the fields a lookup shows of a record (SHOWN), from its row: text, or None where one is missing."""
    return {field: None if pd.isna(x[field]) else str(x[field]) for field in SHOWN}


def entity_found(x: pd.Series) -> Answer:
    """Return one entity of a lookup's answer, from the row of its best record in lookup.sql's found."""
    rule = None if pd.isna(x["any_rule"]) else x["any_rule"]
    return dict(
        entity=x["entity"],
        record=x["id"],
        points=round(float(x["points"]), 2),
        likely=bool(x["likely"] or rule),
        rule=rule,
        found_by=[] if pd.isna(x["found_by"]) else x["found_by"].split(", "),
        evidence=x["evidence"],
        records=int(x["records"]),
        shown=shown_fields(x),
    )


def kind_checked(x: pd.Series) -> Answer:
    """Return one kind of key (or strict rule) of a lookup's answer, from its row of lookup.sql's checked: the records
    its keys found in small blocks (in_blocks), and why not more."""
    out = dict(kind=x["name"], in_blocks=int(x["in_blocks"]))
    if x["lacks"]:
        out["why"] = "the record has no value for it"
    if not pd.isna(x["untrusted"]):
        out["why"] = f"its value is on {int(x['untrusted']):,} records: the rule doesn't trust it"
    # an array is a list or an ndarray, by the engine. No big block is NULL on DuckDB, and an empty array on BigQuery
    if isinstance(x["oversized"], (list, np.ndarray)) and len(x["oversized"]):
        out["oversized"] = [dict(b, best=b["best"] and round(float(b["best"]), 2)) for b in x["oversized"]]
    return out
