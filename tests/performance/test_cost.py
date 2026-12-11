"""What a build and an update cost BigQuery, counted by scripts/estimate_cost.py on the generated customers: the bytes
their statements read, which on-demand bills, and the comparisons they call, the costliest work a row.

Both are counts, the same on every machine. How long a build takes isn't: scripts/benchmark.py measures that by hand."""

from collections.abc import Callable
from pathlib import Path

import pytest

import nayose
from scripts import estimate_cost
from scripts.estimate_cost import MB, Measured
from scripts.generate import Generated
from tests.helpers import check_recorded


def test_a_build_and_an_update_cost_what_is_recorded(
    population: Generated, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A change that moves a count says in its pull request what it costs and why, as one that moves a result does.
    `python scripts/estimate_cost.py FILE` shows the statements it comes from."""
    monkeypatch.setattr(estimate_cost, "LEAST", 0)  # each table's own bytes: on 500 records all are under the minimum
    engine = Measured()
    engine.name = "bigquery"  # the statements BigQuery runs
    half = len(population.df) // 2
    jobs: dict[str, tuple[Callable[..., None], slice]] = {
        "build": (nayose.build, slice(half)),
        "update": (nayose.update, slice(half, None)),
    }

    costs = {}
    for name, (job, records) in jobs.items():
        path = tmp_path / f"{name}.parquet"
        population.df.iloc[records].to_parquet(path, index=False)
        engine.costs = []
        job(engine, [path])
        whole = estimate_cost.total(engine.costs)
        costs[name] = {"bytes": int(whole.billed), "comparisons": int(whole.calls)}

    check_recorded("costs", costs)


@pytest.fixture
def three_million_rows() -> Measured:
    """Return an engine that holds the table t: the texts a (2 characters) and b (4), and the number n."""
    engine = Measured()
    engine.run(
        "CREATE TABLE t AS SELECT CAST(MOD(x, 10) AS STRING) || 'a' AS a, 'cdef' AS b, x AS n "
        "FROM UNNEST(GENERATE_ARRAY(1, 3000000)) AS x"
    )
    engine.costs.clear()
    return engine


def test_a_query_is_billed_the_columns_it_reads_whole(three_million_rows: Measured) -> None:
    """A WHERE and a LIMIT cut nothing. A text is its bytes and 2 more."""
    three_million_rows.rows("SELECT COUNT(*) FROM t WHERE a = '5b' LIMIT 1")

    assert [cost.billed for cost in three_million_rows.costs] == [3 * MB * (2 + 2)]


def test_an_update_is_billed_every_column_of_its_table(three_million_rows: Measured) -> None:
    three_million_rows.run("UPDATE t SET n = 0 WHERE a = '5b'")

    assert [cost.billed for cost in three_million_rows.costs] == [3 * MB * ((2 + 2) + (2 + 4) + 8)]


def test_a_small_table_is_billed_10_mb() -> None:
    engine = Measured()
    engine.run("CREATE TABLE t AS SELECT 1 AS n")
    engine.costs.clear()

    engine.rows("SELECT n FROM t WHERE n > 0")

    assert [cost.billed for cost in engine.costs] == [10 * MB]
