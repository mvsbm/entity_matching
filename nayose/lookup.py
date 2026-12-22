"""The lookup job: which entities a record would join, found as an update of that record alone would find them.

    lookup(engine, record="1234")            a stored record, looked up as if it were new (itself left out)
    lookup(engine, values={COLUMN: text})    a record typed in, by the input's column names

A lookup writes nothing to the run, and reads only what it touches, in three steps:

    1. asked_keys     the record's own keys, made from it alone
    2. read_index     the records the run's key index holds under those keys
    3. score_asked    the record scored against those records alone

Steps 1 and 3 run the build's own SQL (records.sql, score.sql, then lookup.sql) on temporary copies named like the
run's tables: on both engines, a statement reads a temporary table before the run's table of that name. The copies end
with the step (scratch), and TemporaryTables keeps every statement off the run's tables.
O(G) for the record's G keys + O(b + C·K·L²): b the pairs its keys list, C its candidates, K the comparisons, L a
value's length.
"""

import contextlib
import re
import typing
from collections.abc import Iterator, Sequence

import numpy as np
import pandas as pd

import nayose
from nayose import method
from nayose.engines import Engine
from nayose.method import COMPARISONS, LEAD, WRITE, InputError, Values, values_of

QUERY = "￿asked"  # the ID of a record typed in: no record has it, and it sorts after every ID
SHOWN = ("full_name", "person_name", "company_name", "address", "postal_code", "phone", "birth_date", "customer_id")
LISTS = {"address": "addresses", "postal_code": "postal_codes", "phone": "phones", "customer_id": "customer_ids"}
# A statement that only reads, or makes a temporary function, or makes a temporary table in a form WRITE doesn't read:
# score.sql's CREATE TEMP TABLE IF NOT EXISTS block_size, which copy_run has made already
READ_OR_TEMP = re.compile(
    rf"^{LEAD}(SELECT|WITH|CREATE\s+(?:OR\s+REPLACE\s+)?TEMP(?:ORARY)?\s+(?:FUNCTION|TABLE))\b", re.I | re.S
)

Key = tuple[int, int | str]  # a generator's position and its key's hash, or a rule's position and its key's text
Blocks = dict[Key, tuple[int, set[str]]]  # a key's block: its size, and the IDs read of it
Answer = dict[str, typing.Any]  # docs/data.md, "A lookup's answer"
# what step 3 finds: the record as compared, and lookup.sql's candidates, entities and checked
Found = tuple[pd.Series, pd.DataFrame, pd.DataFrame, pd.DataFrame]


class Asked(typing.NamedTuple):
    """The record asked about: a stored one's ID (`record`), or the values typed in (`values`)."""

    record: str | None
    values: dict[str, str] | None

    @property
    def id(self) -> str:
        """Return the ID the record has in the temporary tables."""
        return QUERY if self.record is None else self.record


def lookup(
    engine: Engine,
    record: str | None = None,
    values: dict[str, str] | None = None,
    at_least: float | None = None,
    most: int | None = None,
) -> Answer:
    """Return the entities the record would be compared with, best first (docs/data.md, "A lookup's answer").

    The answer lists each entity at `at_least` points or more ([lookup] at_least, the review floor), or joined by a
    rule, with its best record, its points, each comparison's level, the rule that would join it and the generators
    whose keys listed it: at most `most` of them, else the closest record. It also gives the record as compared, and
    what each generator looked up.
    """
    c = method.config()
    at_least = float(c["lookup"]["at_least"] if at_least is None else at_least)
    most = int(c["lookup"]["most"] if most is None else most)
    if (record is None) == (values is None):
        raise InputError("give one of: a stored record's ID, or a record's values", fix="for example --record 1234")
    if values is not None and (unknown := sorted(set(values) - set(c["input"]["columns"]))):
        raise InputError(
            f"{', '.join(unknown)}: no field reads that column",
            fix=f"the columns a field reads: {', '.join(c['input']['columns'])}",
        )
    asked = Asked(record, values)
    nayose.unchanged(engine, nayose.build_again("look up"))  # the key index and the scores are the build's method's
    if record is not None and not engine.value("SELECT COUNT(*) FROM records WHERE id = @id", {"id": record}):
        raise InputError(
            f"{record}: no record of the run has that ID", fix="give a record ID the run holds, or the record's values"
        )
    ids, blocks = read_index(engine, asked, asked_keys(engine, asked), int(c["score"]["oversized"]))
    return answer(asked, *score_asked(engine, asked, ids, blocks, at_least), at_least, most)


# ---------- the three steps ----------


def asked_keys(engine: Engine, asked: Asked) -> dict[str, set[Key]]:
    """Return the keys of the record asked about, made from it alone: its every_key and rule_keys rows (step 1)."""
    with scratch(engine) as own:
        score(own, asked, [] if asked.record is None else [asked.record], until="made_keys")
        return {
            "every_key": set(own.rows("SELECT g, key FROM made_keys WHERE id = @id", {"id": asked.id})),
            "rule_keys": set(own.rows("SELECT i, key FROM made_rule_keys WHERE id = @id", {"id": asked.id})),
        }


def read_index(engine: Engine, asked: Asked, keys: dict[str, set[Key]], oversized: int) -> tuple[set[str], Blocks]:
    """Return the records the run's key index holds under the record's keys (step 2).

    That is every record of each rule key and of each block, but of an oversized block (`oversized` records or more)
    only its first records by hash: the gate's sample (score.sql), and one more, so the record asked about may rank
    anywhere. Returns the IDs, and each block.
    """
    ids = set() if asked.record is None else {asked.record}
    if keys["rule_keys"]:
        rows = engine.rows(
            "SELECT i, key, id FROM rule_keys WHERE key IN UNNEST(@keys)",
            {"keys": sorted({key for _, key in keys["rule_keys"]})},
        )
        ids |= {record_id for rule_rank, key, record_id in rows if (rule_rank, key) in keys["rule_keys"]}
    blocks: Blocks = {}
    if keys["every_key"]:
        rows = engine.rows(
            "SELECT g, key, id, COUNT(*) OVER (PARTITION BY g, key) AS n FROM every_key "
            "WHERE key IN UNNEST(@keys) QUALIFY COUNT(*) OVER (PARTITION BY g, key) < @oversized "
            "OR ROW_NUMBER() OVER (PARTITION BY g, key ORDER BY er_hash(id)) <= @oversized + 1",
            {"keys": sorted({key for _, key in keys["every_key"]}), "oversized": oversized},
        )
        for g, key, record_id, n in rows:
            if (g, key) in keys["every_key"]:
                blocks.setdefault((g, key), (n, set()))[1].add(record_id)
    return ids | {record_id for _, read in blocks.values() for record_id in read}, blocks


def score_asked(engine: Engine, asked: Asked, ids: set[str], blocks: Blocks, at_least: float) -> Found:
    """Return what the record finds among the records `ids` (step 3).

    A block read in part is scored at its whole size. An oversized block that the gate lists makes every pair of it a
    candidate, so that block is then read whole, from the run's index, and the record scored again: each pass reads
    more, and the loop ends once no block read in part is listed.
    """
    run_size = engine.value("SELECT COUNT(*) FROM records")
    extra = 1 if asked.record is None else 0  # a typed record isn't in the index: its blocks hold one record more
    while True:
        with scratch(engine) as own:
            in_part = [(g, key, n + extra) for (g, key), (n, read) in blocks.items() if n > len(read)]
            score(own, asked, sorted(ids), outside=run_size - len(ids), sized=in_part)
            gate_listed = set(own.rows("SELECT g, key FROM gated WHERE verdict = 'listed'"))
            to_read = gate_listed & {(g, key) for g, key, _ in in_part}
            if not to_read:
                return found(own, asked, at_least)
        # outside the scratch, whose every_key is the lookup's own
        for g, key, record_id in engine.rows(
            "SELECT g, key, id FROM every_key WHERE key IN UNNEST(@keys)", {"keys": sorted({key for _, key in to_read})}
        ):
            if (g, key) in to_read:
                blocks[g, key][1].add(record_id)
                ids.add(record_id)


def found(own: Engine, asked: Asked, at_least: float) -> Found:
    """Run lookup.sql on the scored temporary tables, and return what it finds."""
    c = method.config()
    nayose.stage(
        own,
        "lookup",
        at_least=at_least,
        likely_from=float(c["lookup"]["likely_from"]),
        oversized=int(c["score"]["oversized"]),
        stored=asked.record is not None,
    )
    shown = ", ".join(f"shown_list({LISTS[f]}) AS {f}" if f in LISTS else f for f in SHOWN)
    return (
        own.frame(f"SELECT {shown} FROM records WHERE id = @id", {"id": asked.id}).iloc[0],
        own.frame("SELECT * FROM candidates ORDER BY points DESC, id"),
        own.frame("SELECT * FROM entities ORDER BY rule IS NULL, ROUND(points, 2) DESC, points DESC, id"),
        own.frame("SELECT * FROM checked ORDER BY position"),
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
    sized: Sequence[tuple[int, int | str, int]] = (),
) -> None:
    """Score the record asked about against the records `ids`, in temporary tables, with score.sql.

    score.sql runs up to the table `until` makes. `outside` is how many of the run's records the temporary records
    table doesn't hold; `sized` gives each block it holds in part with its whole size, as (g, key, n).
    """
    copy_run(own, ids, sized)
    add_asked(own, asked)
    own.run(method.statement_making("fit", "compared"))  # the columns score compares: fit.sql's view
    nayose.stage(own, "functions")
    nayose.stage(own, "score", until=until, **(values_of("score", lookup=True) | {"outside": outside}))


def copy_run(own: Engine, ids: list[str], sized: Sequence[tuple[int, int | str, int]]) -> None:
    """Copy the run's tables a lookup reads: records and gold hold `ids` alone, each read by ID (on BigQuery, from its
    clustering's blocks); placeholders is copied whole; block_size holds `sized`."""
    if sized:  # three arrays, as a parameter is an array of values on both engines
        own.run(
            "CREATE OR REPLACE TEMP TABLE block_size AS SELECT g, @key[OFFSET(i)] AS key, @n[OFFSET(i)] AS n "
            "FROM UNNEST(@g) AS g WITH OFFSET AS i",
            {"g": [g for g, _, _ in sized], "key": [key for _, key, _ in sized], "n": [n for _, _, n in sized]},
        )
    else:
        own.run("CREATE OR REPLACE TEMP TABLE block_size (g INT64, key INT64, n INT64)")
    for table in ("records", "gold"):
        own.run(f"CREATE OR REPLACE TEMP TABLE {table} AS SELECT * FROM {table} WHERE id IN UNNEST(@ids)", {"ids": ids})
    own.run("CREATE OR REPLACE TEMP TABLE placeholders AS SELECT * FROM placeholders")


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
    nayose.stage(own, "functions")
    nayose.stage(own, "mapping", **values_of("mapping"))
    nayose.stage(own, "records", **values_of("records", lookup=True))
    filled = f"SELECT COUNT(*) FROM records WHERE id = @id AND COALESCE({', '.join(SHOWN)}) IS NOT NULL"
    if not own.value(filled, {"id": QUERY}):
        shown = [f"{k}={v}" for k, v in values.items() if v not in (None, "")]
        raise InputError(
            f"{', '.join(shown)}: read as missing, as a file's would be" if shown else "no value given",
            fix="give a value a record holds: a name, a phone, a postal code",
        )


# ---------- the answer ----------


def answer(
    asked: Asked,
    as_compared: pd.Series,
    candidates: pd.DataFrame,
    entities: pd.DataFrame,
    checked: pd.DataFrame,
    at_least: float,
    most: int,
) -> Answer:
    """Return what a lookup gives back, from score_asked's tables."""
    answers = [entity_found(x) for _, x in entities.iterrows()]
    near = candidates.iloc[0] if len(candidates) and not answers else None
    closest = (
        None
        if near is None
        else dict(
            record=near["id"], entity=near["entity"], points=round(float(near["points"]), 2), shown=shown_fields(near)
        )
    )
    return dict(
        record={"id": asked.record, **shown_fields(as_compared)},
        entities=answers[:most],
        entities_total=len(answers),
        at_least=at_least,
        candidates=len(candidates),
        likely=sum(e["likely"] for e in answers),
        closest=closest,
        checked=[generator_checked(x) for _, x in checked.iterrows()],
    )


def as_text(v: object) -> str | None:
    """Return a cell as text, or None where it is missing."""
    return None if pd.isna(v) else str(v)


def shown_fields(x: pd.Series) -> dict[str, str | None]:
    """Return the fields a lookup shows of a record (SHOWN), from its row."""
    return {f: as_text(x[f]) for f in SHOWN}


def entity_found(x: pd.Series) -> Answer:
    """Return one entity of a lookup's answer, from its row of lookup.sql's entities."""
    generators = sorted(x["generators"].split("+")) if as_text(x["generators"]) else []
    return dict(
        entity=x["entity"],
        record=x["id"],
        points=round(float(x["points"]), 2),
        likely=bool(x["likely"]),
        rule=as_text(x["rule"]),
        generators=generators,
        compared={k: x[f"level_{k}"] for k in COMPARISONS},
        records=int(x["records"]),
        shown=shown_fields(x),
    )


def generator_checked(x: pd.Series) -> Answer:
    """Return one generator (or rule) of a lookup's answer, from its row of lookup.sql's checked: the records its
    keys found in its blocks of normal size (in_blocks), and why not more."""
    out = dict(generator=x["generator"], in_blocks=int(x["in_blocks"]))
    if x["lacks"]:
        out["why"] = "the record has no value for it"
    if not pd.isna(x["untrusted"]):
        out["why"] = f"its value is on {int(x['untrusted']):,} records: the rule doesn't trust it"
    # a frame made from Arrow holds a list as an array, one made from rows as a list; NULL (no oversized block) neither
    if isinstance(x["oversized"], (list, np.ndarray)) and len(x["oversized"]):
        out["oversized"] = [
            dict(
                records=int(b["records"]),
                sampled=int(b["sampled"]),
                best=None if b["best"] is None else round(float(b["best"]), 2),
                verdict=b["verdict"],
            )
            for b in x["oversized"]
        ]
    return out
