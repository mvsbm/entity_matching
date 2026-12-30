"""report.txt (reporting.py): whose method built the run, and the sections that a build on DuckDB reads from the
records in memory, which show counts alone."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from nayose import method, reporting
from nayose.engines import DuckDB
from nayose.run import Run
from scripts.generate import Generated

NAMED = "(agreement[OFFSET(0)] >= 0 OR agreement[OFFSET(1)] >= 0)"  # the pairs whose names were compared


@pytest.fixture
def engine(population_file: Path) -> DuckDB:
    """Return a run just built on the population, its session's temporary tables still there."""
    engine = DuckDB()
    Run(engine).build([population_file])
    return engine


def test_the_report_names_the_method_that_built_the_run_and_the_engine() -> None:
    """On BigQuery the method is the deploy's, which hashed the deployment's own mapping."""
    bigquery: Any = SimpleNamespace(name="bigquery", value={"SELECT fingerprint FROM method": "f" * 64}.get)

    head = reporting.report_header(bigquery, {"build": 1.0}, None)

    assert head[1].endswith(" · method ffffffffffff")
    assert " · bigquery · " in head[2]
    assert "duckdb" not in head[2]


def test_the_sections_read_from_the_records_hold_no_record_s_value(engine: DuckDB, population: Generated) -> None:
    sections = [reporting.report_shapes(engine, method.config()), reporting.report_missed(engine, method.config())]

    text = "\n".join(line for section in sections for line in section)
    values = {str(value) for value in population.df.stack().unique() if len(str(value)) > 3}
    assert [section[0].split("  (")[0] for section in sections] == ["SHAPES", "MISSED"]
    assert [value for value in values if value in text] == []


@pytest.fixture
def without_its_matches(engine: DuckDB) -> DuckDB:
    """Return the run without any of its matches, and without the keys of five of their records."""
    five = f"SELECT id_l FROM scored_pairs WHERE points >= 6 AND {NAMED} ORDER BY id_l LIMIT 5"
    engine.run(f"DELETE FROM blocking_keys WHERE id IN ({five})")
    engine.run(f"DELETE FROM scored_pairs WHERE points >= 6 AND {NAMED}")
    return engine


def test_a_match_the_run_did_not_list_is_counted_as_missed(without_its_matches: DuckDB) -> None:
    text = "\n".join(reporting.report_missed(without_its_matches, method.config()))

    ((found, missed, keyed),) = without_its_matches.rows(
        "SELECT (SELECT COUNT(*) FROM probe), COUNT(*), COUNT(CASE WHEN keyed THEN 1 END) FROM missed_pairs"
    )
    assert found == missed
    assert 0 < keyed < missed
    assert f"the run listed 0; a key holds {keyed:,}" in text


def test_a_value_s_shape_is_its_runs_of_each_kind_of_character() -> None:
    ((kinds,),) = DuckDB().con.execute(f"SELECT {reporting.kinds_sql('v')} FROM (SELECT '03-1234 ｱ' AS v)").fetchall()

    assert reporting.runs(kinds) == "D2-D4_ｋ"
