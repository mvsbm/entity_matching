"""The lookup (nayose/lookup.py) writes nothing to the run. Its answers are in test_results.py, its command line in
test_jobs.py."""

import contextlib
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import nayose
from nayose.engines import DuckDB
from nayose.lookup import lookup, temporary
from nayose.method import Values
from scripts.generate import Generated
from tests.helpers import digest


@pytest.fixture(scope="module")
def engine(population_file: Path) -> DuckDB:
    """Return a run built on the population."""
    engine = DuckDB()
    nayose.build(engine, [population_file])
    return engine


@pytest.fixture(scope="module")
def asked(population: Generated) -> list[dict[str, Any]]:
    """Return what to look up: a stored record, and values typed in."""
    named = population.df[population.df["FULL_NAME_KANA"].notna()]
    return [
        dict(record=named["CONT_ID"].iloc[3]),
        dict(values={"FULL_NAME_KANA": named["FULL_NAME_KANA"].iloc[5], "PHONE_NUM_4": "1234"}),
    ]


def run_tables(engine: DuckDB) -> dict[str, str]:
    """Return the digest of each of the run's tables."""
    names = engine.con.execute("SELECT table_name FROM duckdb_tables() WHERE NOT temporary").fetchall()
    return {name: digest(engine.con.execute(f'SELECT * FROM "{name}" ORDER BY ALL').df()) for (name,) in names}


@pytest.fixture
def as_on_bigquery(engine: DuckDB, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Make a lookup's steps end as BigQuery's do: nothing is undone, and only the temporary tables go. Return the
    list that each statement sent joins."""
    sent: list[str] = []
    run = engine.run

    @contextlib.contextmanager
    def scratch() -> Iterator[None]:
        yield
        for (name,) in engine.con.execute("SELECT table_name FROM duckdb_tables() WHERE temporary").fetchall():
            engine.con.execute(f'DROP TABLE temp."{name}"')

    def keep(sql: str, values: Values | None = None) -> None:
        sent.append(sql)
        run(sql, values)

    monkeypatch.setattr(engine, "scratch", scratch)
    monkeypatch.setattr(engine, "run", keep)
    return sent


def test_a_lookup_leaves_the_run_s_tables_as_they_were_with_no_transaction_to_undo_it(
    engine: DuckDB, asked: list[dict[str, Any]], request: pytest.FixtureRequest
) -> None:
    undone, before = [lookup(engine, **ask) for ask in asked], run_tables(engine)
    request.getfixturevalue("as_on_bigquery")

    answers = [lookup(engine, **ask) for ask in asked]

    assert answers == undone
    assert run_tables(engine) == before


def test_a_lookup_makes_temporary_tables_alone(
    engine: DuckDB, asked: list[dict[str, Any]], as_on_bigquery: list[str]
) -> None:
    """No view either: on BigQuery a view reads the run's tables, never a session's."""
    for ask in asked:
        lookup(engine, **ask)

    makes = re.compile(r"(?:\s*--[^\n]*\n)*\s*CREATE (OR REPLACE )?(VIEW|TABLE)")
    assert as_on_bigquery
    assert [sql for sql in as_on_bigquery if makes.match(sql)] == []


def test_a_value_typed_for_a_list_column_is_a_list_of_it(engine: DuckDB, asked: list[dict[str, Any]]) -> None:
    name = asked[1]["values"]["FULL_NAME_KANA"]

    in_a_list, plain = (
        lookup(engine, values={"FULL_NAME_KANA": name, column: "1234"}) for column in ("PHONE_NUM_PHONE", "PHONE_NUM_4")
    )

    assert in_a_list == plain


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO scored SELECT * FROM batch_scored",
        "INSERT records SELECT 1",
        "DELETE records WHERE TRUE",
        "TRUNCATE TABLE records",
        "MERGE INTO records USING x ON TRUE WHEN MATCHED THEN DELETE",
        "ALTER TABLE records ADD COLUMN x INT64",
        "DROP TABLE records",
    ],
)
def test_a_statement_that_would_write_the_run_is_refused(sql: str) -> None:
    with pytest.raises(ValueError, match=r"would write the run's|can't tell what"):
        temporary(sql, set())


@pytest.mark.parametrize(
    "sql",
    [
        "CREATE TABLE x AS SELECT 1",
        "CREATE OR REPLACE TABLE `x` CLUSTER BY k AS SELECT 1 AS k",
        "/* c */ CREATE  OR REPLACE VIEW x AS SELECT 1",
    ],
)
def test_a_table_or_view_becomes_a_temporary_table(sql: str) -> None:
    made: set[str] = set()

    statement = temporary(sql, made)

    assert statement is not None
    assert statement.removeprefix("/* c */ ").startswith("CREATE OR REPLACE TEMP TABLE x AS SELECT 1")
    assert made == {"x"}


def test_a_table_made_only_if_missing_is_made_once() -> None:
    sql = "CREATE TABLE IF NOT EXISTS x AS SELECT 1"

    assert temporary(sql, {"x"}) is None
    assert temporary(sql, set()) == "CREATE OR REPLACE TEMP TABLE x AS SELECT 1"
