"""report.txt (nayose/reporting.py): whose method built the run, and the sections that help make better keys, which are
read from the records in memory and show counts alone."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import nayose
from nayose import method, reporting
from nayose.engines import DuckDB
from scripts.generate import Generated

A_MATCH = 6.0  # the points these tests call a match from: config.toml's [lookup] likely_from
EVERY = 10_000  # more records than the population has: each section reads them all


@pytest.fixture
def engine(population_file: Path) -> DuckDB:
    """Return a run just built on the population, its session's temporary tables still there."""
    engine = DuckDB()
    nayose.build(engine, [population_file])
    return engine


def test_the_report_names_the_method_that_built_the_run_and_the_engine() -> None:
    """On BigQuery the method is the deploy's, which hashed the deployment's own mapping."""
    bigquery: Any = SimpleNamespace(name="bigquery", value={"SELECT fingerprint FROM method": "f" * 64}.get)

    head = reporting.report_header(bigquery, {"build": 1.0}, None)

    assert head[1].endswith(" · method ffffffffffff")
    assert " · bigquery · " in head[2]
    assert "duckdb" not in head[2]


def test_the_sections_on_keys_show_counts_and_no_record_s_value(engine: DuckDB, population: Generated) -> None:
    sections = reporting.report_keys(engine, method.config())

    text = "\n".join(line for section in sections for line in section)
    matches = engine.value("SELECT COUNT(*) FROM scored WHERE rule IS NOT NULL OR (points >= 6 AND named)")
    values = {str(value) for value in population.df.stack().unique() if len(str(value)) > 3}
    assert [section[0].split("  (")[0] for section in sections] == [
        "FILLED TOGETHER",
        "SHAPES",
        "KEYS",
        "TRIAL KEYS",
        "MISSED",
        "DIFFERENCES",
        "CONFUSED",
    ]
    assert f"  matches ({min(matches, reporting.READ):,} pairs)" in text
    assert "can go together, losing no match: " in text
    assert [value for value in values if value in text] == []


@pytest.fixture
def without_its_matches(engine: DuckDB) -> DuckDB:
    """Return the run without any of its matches, and without the keys of five of their records."""
    engine.run(
        "DELETE FROM every_key WHERE id IN (SELECT id_l FROM scored WHERE points >= 6 AND named ORDER BY id_l LIMIT 5)"
    )
    engine.run("DELETE FROM scored WHERE points >= 6 AND named")
    return engine


def test_a_match_the_run_did_not_list_is_counted_as_missed(without_its_matches: DuckDB) -> None:
    text = "\n".join(reporting.report_missed(without_its_matches, EVERY, A_MATCH))

    ((found, missed, keyed),) = without_its_matches.rows(
        "SELECT (SELECT COUNT(*) FROM probe), COUNT(*), COUNT(CASE WHEN keyed THEN 1 END) FROM missed_pairs"
    )
    assert found == missed
    assert 0 < keyed < missed
    assert f"the run listed 0; a key holds {keyed:,}" in text


def test_each_trial_key_is_measured_by_the_matches_it_would_add(without_its_matches: DuckDB) -> None:
    text = "\n".join(reporting.report_trials(without_its_matches, method.config(), EVERY, A_MATCH))

    added = "SELECT COUNT(DISTINCT (l, r)) FROM trial_pairs WHERE points >= 6 AND named AND NOT kept"
    assert [trial for trial in reporting.TRIALS if f"\n  {trial} " not in text] == []
    assert without_its_matches.value(added) > 0


@pytest.mark.parametrize(
    ("values", "as_compared", "kind"),
    [
        (("サトウ", "サトオ"), ("サトウ", "サトオ"), ("1 replaced, end", ("ウ", "オ"))),
        (("ガク", "カク"), ("カク", "カク"), ("same once folded", None)),
    ],
)
def test_how_two_values_differ_is_named(
    values: tuple[str, str], as_compared: tuple[str, str], kind: tuple[str, tuple[str, str] | None]
) -> None:
    assert reporting.difference(*values, *as_compared) == kind


def test_a_value_s_shape_is_its_runs_of_each_kind_of_character() -> None:
    ((kinds,),) = DuckDB().con.execute(f"SELECT {reporting.kinds_sql('v')} FROM (SELECT '03-1234 ｱ' AS v)").fetchall()

    assert reporting.runs(kinds) == "D2-D4_ｋ"
