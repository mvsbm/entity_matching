"""data/console's SQL, for people to run by hand in the BigQuery console (docs/console.md), and the repository as a
Dataform project, which sends the same SQL (definitions/nayose.js, docs/dataform.md)."""

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow.parquet as pq
import pytest
import sqlglot
from sqlglot import exp

import nayose
from design.generate import generate, load_reference, load_spec
from nayose import method
from nayose.engines import DuckDB
from nayose.procedures import CONSOLE_DATASET
from scripts import console_files

ROOT = Path(__file__).resolve().parents[2]
CONSOLE = ROOT / "data" / "console"
INPUT = method.config()["input"]
KEEP_FROM = float(method.config()["score"]["keep_from"])


def text_of(name: str) -> str:
    """Return a file of data/console."""
    return (CONSOLE / name).read_text(encoding="utf-8")


CHECKS = {  # each check of a finished run by its name, its tables named as DuckDB names them
    re.findall(r"^-- (check_\w+): ", sql, re.M)[0]: sql.replace(f"`{CONSOLE_DATASET}`.", "")
    for sql in method.statements(text_of("checks.sql"))
}


# ---------- the files ----------


def test_deploy_sql_and_full_run_sql_are_what_the_code_writes_now(tmp_path: Path) -> None:
    console_files.main([str(tmp_path), "--sql-only"])

    for name in ("deploy.sql", "full_run.sql"):
        assert (tmp_path / name).read_bytes() == (CONSOLE / name).read_bytes(), (
            f"data/console/{name} is stale: python scripts/console_files.py --sql-only"
        )


def test_the_files_name_one_dataset_and_no_real_project() -> None:
    """The repository is public. People put their own project's name in (docs/console.md)."""
    for name in ("deploy.sql", "smoke_run.sql", "full_run.sql", "checks.sql"):
        assert set(re.findall(r"`([\w-]+\.cif_dm\w*)", text_of(name))) == {"YOUR_PROJECT.cif_dm_masked_data"}, name

    assert CONSOLE_DATASET == "YOUR_PROJECT.cif_dm_masked_data"


def test_the_deploy_reads_the_table_the_smoke_run_makes() -> None:
    (made,) = [
        tree for tree in sqlglot.parse(text_of("smoke_run.sql"), read="bigquery") if isinstance(tree, exp.Create)
    ]

    assert made.this.sql(dialect="bigquery") == f"`{CONSOLE_DATASET}.input_records`"
    assert f"`{CONSOLE_DATASET}.input_records`" in text_of("deploy.sql")
    assert not re.search(rf"`{CONSOLE_DATASET}`\.input\b", text_of("deploy.sql"))


def test_the_smoke_run_makes_every_column_the_mapping_reads_and_checks_each_one_it_reads_first() -> None:
    check, made, *_ = [tree for tree in sqlglot.parse(text_of("smoke_run.sql"), read="bigquery") if tree]

    checked = {literal.this for literal in check.find_all(exp.Literal) if literal.is_string}
    read = {column.name for column in made.find_all(exp.Column)} - {"*", *INPUT["lists"]}
    assert set(INPUT["columns"]) <= {alias.alias for alias in made.find_all(exp.Alias)}
    assert read <= checked


def test_the_smoke_run_matches_from_the_lowest_points_a_run_keeps() -> None:
    assert re.findall(r"\.match\((.*?)\)", text_of("smoke_run.sql")) == [str(KEEP_FROM)]


def test_the_full_run_takes_every_record_and_shows_no_table_of_millions() -> None:
    full = text_of("full_run.sql")

    assert "LIMIT" not in full
    assert f"match({KEEP_FROM})" in full
    assert f"SELECT * FROM `{CONSOLE_DATASET}`.matched" not in full


@pytest.mark.parametrize("name", ["synthetic_first.parquet", "synthetic_batch.parquet"])
def test_the_generated_records_have_the_columns_the_mapping_reads(name: str) -> None:
    schema = pq.read_schema(CONSOLE / name)

    kinds = {field.name: str(field.type.value_type if field.name in INPUT["lists"] else field.type) for field in schema}
    assert schema.names == INPUT["columns"]
    assert set(kinds.values()) <= {"string", "large_string"}


# ---------- the Dataform project ----------


def compiled(*options: str) -> dict[str, Any]:
    """Return what Dataform's own compile makes of the repository: each action's SQL as BigQuery would be sent it.

    Without Dataform here the test is skipped. On CI's Linux it fails, as tests.yml installs it there.
    """
    cli = shutil.which("dataform")
    if cli is None:
        settings = (ROOT / "workflow_settings.yaml").read_text(encoding="utf-8")
        (version,) = re.findall(r"^dataformCoreVersion: (\S+)", settings, re.M)
        missing = f"no dataform command: npm install -g @dataform/cli@{version}"
        if os.environ.get("CI") and sys.platform == "linux":
            pytest.fail(missing)
        pytest.skip(missing)
    out = subprocess.run(
        [cli, "compile", str(ROOT), "--json", *options], capture_output=True, encoding="utf-8", check=False
    )
    assert out.returncode == 0, out.stdout[-2000:] + out.stderr[-2000:]
    graph: dict[str, Any] = json.loads(out.stdout[out.stdout.index("{") :])
    return graph


@pytest.mark.parametrize(
    ("run", "dataset", "options"),
    [
        pytest.param("full", CONSOLE_DATASET, [], id="the repository as it is"),
        pytest.param(
            "smoke",
            "some-project.some_data",
            ["--vars=run=smoke", "--default-database=some-project", "--default-schema=some_data"],
            id="the smoke run, in a dataset of another name",
        ),
        pytest.param(
            "full",
            "some-project.cif_dm_masked_data_dev",
            ["--default-database=some-project", "--schema-suffix=dev"],
            id="a developer's workspace",
        ),
    ],
)
def test_dataform_sends_each_statement_of_data_console_once_as_it_is_and_in_order(
    run: str, dataset: str, options: list[str]
) -> None:
    graph = compiled(*options)

    sent = {action["target"]["name"]: action for action in graph["operations"] + graph["assertions"]}
    after = {name: {target["name"] for target in action.get("dependencyTargets", [])} for name, action in sent.items()}
    assert not graph.get("graphErrors")
    assert {f"{a['target']['database']}.{a['target']['schema']}" for a in sent.values()} == {dataset}
    assert after == {
        "deploy": set(),
        "check_columns": set(),
        "input_records": {"check_columns"},
        "build": {"deploy", "input_records"},
        "matched": {"build"},
        **{check: {"matched"} for check in CHECKS},
    }
    for file, actions in {
        "deploy.sql": ["deploy"],
        f"{run}_run.sql": ["check_columns", "input_records", "build", "matched"],
        "checks.sql": list(CHECKS),
    }.items():
        left = text_of(file).replace(CONSOLE_DATASET, dataset)
        for name in actions:
            sql = (sent[name].get("query") or "".join(sent[name].get("queries", []))).strip()
            assert left.count(sql) == 1, f"{name} isn't {file}'s, byte for byte"
            left = left.replace(sql, "")
        assert method.NOT_CODE.sub("", left).strip("; \n") == "", f"{file}: a statement no action sends"


# ---------- the checks of a finished run ----------


@pytest.fixture(scope="module")
def finished(tmp_path_factory: pytest.TempPathFactory) -> DuckDB:
    """Return a finished run: built, matched, some pairs decided each way, and input_records as the smoke run makes it.

    Its 2,500 records are enough for the model to learn every field; the other tests' 500 aren't.
    """
    tmp = tmp_path_factory.mktemp("finished")
    spec = replace(load_spec(ROOT / "config" / "generator.toml")[0], entities=2000)
    records = generate(spec, *load_reference(ROOT / "data" / "reference")).df
    records.to_parquet(tmp / "records.parquet", index=False)
    engine = DuckDB()
    nayose.build(engine, [tmp / "records.parquet"])
    nayose.match(engine, KEEP_FROM)
    decided = engine.frame("SELECT id_l, id_r FROM matched ORDER BY points DESC, id_l, id_r LIMIT 20")
    decided.assign(decision=["match", "no_match"] * 10).to_parquet(tmp / "decided.parquet", index=False)
    nayose.decide(engine, [tmp / "decided.parquet"])
    nayose.match(engine, KEEP_FROM)
    engine.put("input_records", pd.DataFrame({"CONT_ID": records["CONT_ID"].astype(str)}))
    return engine


@pytest.fixture
def undone(finished: DuckDB) -> Iterator[DuckDB]:
    """Return the finished run to change: what a test does to it is undone after the test."""
    finished.con.execute("BEGIN TRANSACTION")
    yield finished
    finished.con.execute("ROLLBACK")


def failing(engine: DuckDB) -> set[str]:
    """Return the checks that find a fault: a check passes when it returns no row."""
    return {name for name, sql in CHECKS.items() if engine.rows(sql)}


def test_a_good_run_passes_every_check(finished: DuckDB) -> None:
    assert failing(finished) == set()
    assert finished.value("SELECT COUNT(DISTINCT decision) FROM decisions") == 2, "no decision for a check to read"


SOME_PAIR = "id_l || id_r = (SELECT MIN(id_l || id_r) FROM scored)"
SOME_RECORD = "id = (SELECT MIN(id) FROM gold)"
FAULTS = {  # for each check, the ways a run goes wrong that it must find
    "check_run_holds_pairs": ["DELETE FROM scored WHERE TRUE", "DELETE FROM records WHERE TRUE"],
    "check_no_record_is_lost": ["DELETE FROM records WHERE id = (SELECT MIN(id) FROM records)"],
    "check_every_field_is_filled": [
        f"UPDATE records SET {field} = NULL WHERE TRUE"
        for field in ("person_name", "company_name", "address", "phone", "customer_id", "birth_date")
    ],
    "check_equal_values_add_points": [
        "UPDATE model SET bits = -bits WHERE comparison = 'phone'",
        "UPDATE model SET bits = NULL WHERE comparison = 'birth'",
        "UPDATE model SET bits = 0 WHERE comparison = 'name'",
    ],
    "check_every_score_is_sound": [
        f"UPDATE scored SET points = -8, rule = NULL WHERE {SOME_PAIR}",
        f"UPDATE scored SET points = NULL, rule = NULL WHERE {SOME_PAIR}",
        f"UPDATE scored SET match_probability = NULL WHERE {SOME_PAIR}",
        f"UPDATE scored SET match_probability = 2 WHERE {SOME_PAIR}",
        f"UPDATE scored SET match_probability = CAST('NaN' AS FLOAT64) WHERE {SOME_PAIR}",
    ],
    "check_every_pair_is_two_records_once": [
        f"INSERT INTO scored SELECT * FROM scored WHERE {SOME_PAIR}",
        f"UPDATE scored SET id_r = id_l WHERE {SOME_PAIR}",
        f"UPDATE scored SET id_l = id_r, id_r = id_l WHERE {SOME_PAIR}",
        f"UPDATE scored SET id_r = 'no record' WHERE {SOME_PAIR}",
        f"UPDATE scored SET id_l = NULL WHERE {SOME_PAIR}",
    ],
    "check_every_record_has_one_entity": [
        f"DELETE FROM gold WHERE {SOME_RECORD}",
        f"INSERT INTO gold SELECT * FROM gold WHERE {SOME_RECORD}",
        f"UPDATE gold SET id = 'no record' WHERE {SOME_RECORD}",
        f"UPDATE gold SET entity = 'no record' WHERE {SOME_RECORD}",
        f"UPDATE gold SET entity = NULL WHERE {SOME_RECORD}",
    ],
    "check_decided_matches_are_one_entity": ["UPDATE gold SET entity = id WHERE TRUE"],
    "check_every_pair_is_listed": ["DELETE FROM matched WHERE id_l || id_r = (SELECT MIN(id_l || id_r) FROM matched)"],
}


def test_every_check_has_a_fault_to_find() -> None:
    assert FAULTS.keys() == CHECKS.keys()


@pytest.mark.parametrize(("check", "fault"), [(check, fault) for check, faults in FAULTS.items() for fault in faults])
def test_a_check_finds_the_fault_it_is_named_for(undone: DuckDB, check: str, fault: str) -> None:
    undone.run(fault)

    assert check in failing(undone)


def test_the_checks_read_the_lowest_points_a_run_keeps_from_its_config() -> None:
    assert {float(n) for sql in CHECKS.values() for n in re.findall(r"points >= (\S+)", sql)} == {KEEP_FROM}
