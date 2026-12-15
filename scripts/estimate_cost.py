"""What a build costs BigQuery, measured on DuckDB, statement by statement: records (stage 1), fit (2), score (3) and
decide (its entities); and a match run at keep_from.

    python scripts/estimate_cost.py FILE [FILE ...]

On-demand bills bytes: of every column a statement reads, the whole table (a WHERE or LIMIT cuts nothing), at least
10 MB a table, and an UPDATE all of its table's columns too. DuckDB's plan names each scan's table and columns; their
BigQuery sizes (a string 2 bytes + its UTF-8, a list its items', a number 8, a boolean 1, NULL nothing) are summed
here. The input, read in place on DuckDB (a view over its files), is billed as the table BigQuery reads.
Capacity bills slot time: the work, here the rows every step of the plan produced, and the cl_* comparison calls
(JavaScript in BigQuery, the costliest per row), counted exactly.
A scan DuckDB proves empty from its statistics, it never plans, so isn't billed here: BigQuery would bill it.
"""

import contextlib
import json
import re
import sys
from collections import defaultdict
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, NamedTuple

import pyarrow as pa
from duckdb.func import ARROW

import nayose
from nayose import method
from nayose.engines import BUILT_IN, FUNCTIONS, DuckDB, Row, compare, sql_text
from nayose.procedures import JAVASCRIPT_FROM

MB, TIB = 1e6, 2**40
LEAST = 10 * MB  # what BigQuery bills a table a statement reads, however small
PRICE_PER_TIB = 6.25  # on-demand list price, US multi-region (cloud.google.com/bigquery/pricing): check the region's
# the SQL that sums a column's BigQuery bytes, by its DuckDB type; else 8 a value (strlen: bytes; a list: its items')
SIZE = {
    "VARCHAR": "COALESCE(SUM(strlen({c}) + 2), 0)",
    "BOOLEAN": "COUNT({c})",
    "VARCHAR[]": "COALESCE(SUM(list_sum(list_transform({c}, lambda x: strlen(x) + 2))), 0)",
}


class Cost(NamedTuple):
    """What a statement costs."""

    label: str  # its first line
    billed: float  # bytes
    rows: float  # those every step of its plan produced
    calls: float  # of the comparisons


class Measured(DuckDB):
    """A DuckDB engine that keeps what each statement it runs would cost on BigQuery (`costs`)."""

    def __init__(self) -> None:
        super().__init__()
        self.costs: list[Cost] = []
        self.calls = 0  # of the comparisons BigQuery runs in JavaScript: not EDIT_DISTANCE, nor ONE_EDIT
        for name in (x for x in FUNCTIONS if x not in BUILT_IN):
            self.con.execute(f"DROP MACRO IF EXISTS cl_{name}_cut")
            twin = self.counted(compare(name), JAVASCRIPT_FROM if name == "damerau_levenshtein" else 0)
            self.con.create_function(f"cl_{name}_cut", twin, ["VARCHAR", "VARCHAR", "DOUBLE"], "DOUBLE", type=ARROW)

    def counted(self, twin: Callable[..., pa.Array], javascript_from: float) -> Callable[..., pa.Array]:
        """Return the comparison, counting the rows it is called on with a threshold of `javascript_from` or more: those
        that BigQuery answers in JavaScript."""

        def call(a: pa.Array, b: pa.Array, threshold: pa.Array) -> pa.Array:
            if len(threshold) and threshold[0].as_py() >= javascript_from:  # one threshold a call, as the twin reads
                self.calls += len(a)
            return twin(a, b, threshold)

        return call

    def run(self, sql: str, values: method.Values | None = None) -> None:
        """Run a statement, keeping its cost."""
        with self.measuring(sql):
            super().run(sql, values)

    def rows(self, sql: str, values: method.Values | None = None) -> list[Row]:
        """Return a query's rows, keeping its cost."""
        with self.measuring(sql):
            return super().rows(sql, values)

    @contextlib.contextmanager
    def measuring(self, sql: str) -> Iterator[None]:
        """Run what follows with DuckDB keeping its plan, and add the plan's cost to `costs`."""
        self.con.execute("SET enable_profiling = 'no_output'")  # each plan kept, none printed
        before = self.calls
        try:
            yield
        finally:
            plan = json.loads(self.con.get_profiling_information())
            self.con.execute("RESET enable_profiling")
            self.costs.append(cost(self, sql, plan, self.calls - before))


def cost(engine: DuckDB, sql: str, plan: dict[str, Any], calls: int) -> Cost:
    """Return what a statement costs: the bytes BigQuery would bill, the rows its plan produced, its calls."""
    code = (line.strip() for line in sql.splitlines())
    label = next((line for line in code if line and not line.startswith("--")), "")
    updated = label.split()[1] if label.upper().startswith("UPDATE ") else None  # it bills all its table's columns
    billed = 0.0
    for table, named in scanned(plan).items():
        columns = "SELECT column_name, data_type FROM information_schema.columns WHERE table_name = ?"
        sizes = [
            SIZE.get(kind, "8 * COUNT({c})").format(c=f'"{column}"')
            for column, kind in engine.con.execute(columns, [table]).fetchall()
            if column in named or table == updated
        ]
        ((size,),) = engine.con.execute(f'SELECT {" + ".join(sizes) or "0 * COUNT(*)"} FROM "{table}"').fetchall()
        billed += max(LEAST, float(size or 0))
    return Cost(label[:70], billed, plan.get("query", {}).get("total_intermediate_rows", 0), calls)


def scanned(plan: dict[str, Any]) -> dict[str, set[str]]:
    """Return each table a plan scans, with the words its scans name: their columns, and those their filters read."""
    scans: dict[str, set[str]] = defaultdict(set)
    steps = list(plan.get("operator", []))
    while steps:
        step = steps.pop()
        steps += step.get("children", [])
        info = step.get("extra_info") or {}
        if "Table" in info:
            table = info["Table"].split(".")[-1].strip('"')
        elif info.get("Function") == "READ_PARQUET":
            table = "input"  # a view over its files here, a table on BigQuery (a build reads no other Parquet)
        else:
            continue
        if step.get("type") == "TABLE_SCAN":
            named = json.dumps([info.get("Projections"), info.get("Filters")], ensure_ascii=False)
            scans[table] |= set(re.findall(r"\w+", named))
    return scans


def build(path: Path) -> dict[str, list[Cost]]:
    """Return what each statement of a build costs, then of a match at keep_from (every pair kept, the most a match
    reads), by stage."""
    engine = Measured()
    engine.name = "bigquery"  # the statements BigQuery runs: DuckDB's own (input_head, spent tables dropped) aside
    keep_from = float(method.config()["score"]["keep_from"])
    stages: dict[str, Callable[[], None]] = {
        "records": lambda: nayose.records(engine, [path]),
        "fit": lambda: nayose.fit(engine),
        "score": lambda: nayose.score(engine),
        "decide": lambda: nayose.decide(engine, []),
        "match": lambda: nayose.match(engine, keep_from),
    }
    costs = {}
    for stage, run in stages.items():
        engine.costs = []
        run()
        costs[stage] = engine.costs
    engine.close()
    return costs


def total(costs: list[Cost]) -> Cost:
    """Return the sum of some statements' costs."""
    return Cost("", sum(x.billed for x in costs), sum(x.rows for x in costs), sum(x.calls for x in costs))


def main(files: list[str]) -> None:
    """Print each file's costs by stage, with the costliest statements."""
    for f in map(Path, files):
        costs, n = build(f), DuckDB().value(f"SELECT COUNT(*) FROM read_parquet({sql_text(str(f))})")
        print(f"\n{f.name}: {n:,} records")
        for stage, statements in costs.items():
            whole = total(statements)

            def share(x: Cost, whole: Cost = whole) -> float:  # of the stage's bytes, rows and calls, added
                return sum(part / of for part, of in zip(x[1:], whole[1:], strict=True) if of)

            print(
                f"  {stage}: {whole.billed / MB:,.0f} MB billed (${whole.billed / TIB * PRICE_PER_TIB:,.3f}), "
                f"{whole.rows:,} rows, {whole.calls:,} comparison calls, {len(statements)} statements; "
                "the costliest, by their shares of the three:"
            )
            for x in sorted(statements, key=share, reverse=True)[:5]:
                print(f"    {x.billed / MB:9,.0f} MB {x.rows:>13,} rows {x.calls:>11,} calls  {x.label}")


if __name__ == "__main__":
    main(sys.argv[1:])
