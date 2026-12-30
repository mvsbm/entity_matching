"""data/console's SQL, for people to run by hand in the BigQuery console (docs/console.md), and the repository as a
Dataform project, which sends the same SQL (definitions/, docs/dataform.md)."""

import copy
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import sqlglot
from sqlglot import exp

from deploy import deploy
from nayose import method
from nayose.engines import DuckDB, duckdb_sql
from nayose.run import Run
from scripts import generate

ROOT = Path(__file__).resolve().parents[2]
CONSOLE = ROOT / "data" / "console"
CONSOLE_DATASET = method.dataset()  # what its files name: config.toml's [bigquery] project and dataset
INPUT = method.config()["input"]
KEEP_FROM = float(method.config()["pairs"]["keep_from"])


def text_of(name: str) -> str:
    """Return a file of data/console."""
    return (CONSOLE / name).read_text(encoding="utf-8")


def full_run() -> str:
    """Return run.sql for every record, as it is run by hand: without the line that says it is the smoke run's."""
    (smoke_line,) = re.findall(r"^.*-- the smoke run: delete this line for every record\n", text_of("run.sql"), re.M)
    return text_of("run.sql").replace(smoke_line, "")


CHECKS = {  # each check of a finished run by its name, its tables named as DuckDB names them
    re.findall(r"^-- (check_\w+): ", sql, re.M)[0]: sql.replace(f"`{CONSOLE_DATASET}`.", "")
    for sql in method.statements(text_of("checks.sql"))
}


# ---------- the files ----------


def test_each_file_that_config_toml_decides_is_what_it_writes_now() -> None:
    written = deploy.written()

    stale = [path for path, text in written.items() if (ROOT / path).read_text(encoding="utf-8") != text]
    assert stale == [], f"{', '.join(stale)}: stale. python deploy/deploy.py --write"


def sources_changed(change: str) -> list[dict[str, Any]]:
    """Return config.toml's source tables with one change made: a way to describe them wrongly."""
    sources: list[dict[str, Any]] = copy.deepcopy(method.config()["bigquery"]["sources"])
    one_row, addresses, phones = sources[0], sources[1], sources[2]
    if change == "a column of no [input] column":
        one_row["columns"].append("NOT_READ")
    elif change == "a column made twice":
        sources.append({**one_row, "table": "another"})
    elif change == "via without on":
        del phones["on"]
    elif change == "a key no table takes":
        addresses["suffix"] = "ADDRESS"
    elif change == "dates of a column it lacks":
        one_row["dates"] = ["NOT_A_COLUMN"]
    return sources


@pytest.mark.parametrize(
    ("change", "named"),
    [
        ("a column of no [input] column", "NOT_READ: not a column of [input]"),
        ("a column made twice", "FULL_NAME_KANA: made twice"),
        ("via without on", "ext_tbl_phone: via comes with on, and dates names columns of columns"),
        ("a key no table takes", "ext_tbl_address: suffix missing or not taken (SOURCE_KEYS in deploy/deploy.py)"),
        ("dates of a column it lacks", "ext_tbl_contactstd: via comes with on, and dates names columns of columns"),
    ],
)
def test_a_source_table_described_wrongly_is_refused_by_what_is_wrong(change: str, named: str) -> None:
    """run.sql would otherwise drop the table, or read a column twice: a mistake that only BigQuery would name."""
    sources = sources_changed(change)

    faults = deploy.source_faults(sources, INPUT["id"], INPUT["columns"])

    assert named in faults


def test_the_deploy_reads_the_table_the_run_makes() -> None:
    (made,) = [tree for tree in sqlglot.parse(text_of("run.sql"), read="bigquery") if isinstance(tree, exp.Create)]

    assert made.this.sql(dialect="bigquery") == f"`{CONSOLE_DATASET}.input_records`"
    assert f"`{CONSOLE_DATASET}`.input_records" in text_of("deploy.sql")
    assert not re.search(rf"`{CONSOLE_DATASET}`\.input\b", text_of("deploy.sql"))


def test_the_run_makes_every_column_the_mapping_reads_and_checks_each_one_it_reads_first() -> None:
    check, made, *_ = [tree for tree in sqlglot.parse(text_of("run.sql"), read="bigquery") if tree]

    checked = {literal.this for literal in check.find_all(exp.Literal) if literal.is_string}
    read = {column.name for column in made.find_all(exp.Column)} - {"*", *INPUT["lists"]}
    assert set(INPUT["columns"]) <= {alias.alias for alias in made.find_all(exp.Alias)}
    assert read <= checked


def test_the_run_keeps_each_address_whole_where_a_column_of_it_is_empty(tmp_path: Path) -> None:
    """Item n of each list is one row of its table. A list that left out its empty items would join two addresses."""
    engine, source_tables = DuckDB(), {"ext_tbl_contact": ["CONT_ID"], "ext_tbl_contactmethod": ["CONTACT_METHOD_ID"]}
    for s in method.config()["bigquery"]["sources"]:
        source_tables[s["table"]] = [*s["columns"], *(s[key] for key in ("order", "on") if key in s)]
    for table, columns in source_tables.items():
        engine.con.execute(
            f"CREATE TABLE {table} ({' VARCHAR, '.join({'CONT_ID': 0} | dict.fromkeys(columns))} VARCHAR)"
        )
    engine.con.execute("INSERT INTO ext_tbl_contact VALUES ('1')")
    engine.con.execute(
        "INSERT INTO ext_tbl_address (CONT_ID, ADDRESS_ID, STD_ADDRESS, ORIGINAL_ADDRESS, POST_CD, POST_CD_KANA) "
        "VALUES ('1', 'a', NULL, '大阪府堺市北町4-5-6', NULL, '5900001'), "
        "('1', 'b', '東京都港区芝1-2-3', NULL, '1050014', NULL)"
    )
    (made,) = [sql for sql in method.statements(text_of("run.sql")) if "WITH ids AS" in sql]

    engine.con.execute(duckdb_sql(made.replace(f"{CONSOLE_DATASET}.", "")))

    engine.con.execute(f"COPY input_records TO '{tmp_path / 'in.parquet'}' (FORMAT parquet)")
    Run(engine).read([tmp_path / "in.parquet"])
    (held,) = engine.rows("SELECT addresses, postal_codes FROM records")
    assert held == (["大阪府堺市北町4-5-6", "東京都港区芝1-2-3"], ["5900001", "1050014"])


def test_the_run_matches_from_the_lowest_points_a_run_keeps() -> None:
    assert re.findall(r"\.match\((.*?)\)", text_of("run.sql")) == [str(KEEP_FROM)]


def test_the_full_run_takes_every_record() -> None:
    _, made, *_ = [tree for tree in sqlglot.parse(full_run(), read="bigquery") if tree]

    assert made.find(exp.Limit) is None


def test_the_run_shows_no_pair_by_a_query_that_bills_all_of_open_pairs() -> None:
    """A LIMIT doesn't cut the bytes that a query bills, and open_pairs' Preview tab bills nothing."""
    trees = [tree for tree in sqlglot.parse(text_of("run.sql"), read="bigquery") if tree]

    read = {table.name for tree in trees if isinstance(tree, exp.Select) for table in tree.find_all(exp.Table)}
    assert "open_pairs" not in read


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
            f"some-project.{CONSOLE_DATASET.split('.')[1]}_dev",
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
        "open_pairs": {"build"},
        **{check: {"open_pairs"} for check in CHECKS},
    }
    for file, text, actions in (
        ("deploy.sql", text_of("deploy.sql"), ["deploy"]),
        (
            "run.sql",
            full_run() if run == "full" else text_of("run.sql"),
            ["check_columns", "input_records", "build", "open_pairs"],
        ),
        ("checks.sql", text_of("checks.sql"), list(CHECKS)),
    ):
        left = text.replace(CONSOLE_DATASET, dataset)
        for name in actions:
            sql = (sent[name].get("query") or "".join(sent[name].get("queries", []))).strip()
            assert left.count(sql) == 1, f"{name} isn't {file}'s, byte for byte"
            left = left.replace(sql, "")
        assert method.NOT_CODE.sub("", left).strip("; \n") == "", f"{file}: a statement no action sends"


# ---------- the checks of a finished run ----------


@pytest.fixture(scope="module")
def finished(tmp_path_factory: pytest.TempPathFactory) -> DuckDB:
    """Return a finished run: built, matched, some pairs decided each way, and input_records as run.sql makes it.

    Its 2,500 records are enough for the model to learn every field; the other tests' 500 aren't.
    """
    tmp = tmp_path_factory.mktemp("finished")
    records = generate.population(entities=2000).df
    records.to_parquet(tmp / "records.parquet", index=False)
    engine = DuckDB()
    Run(engine).build([tmp / "records.parquet"])
    Run(engine).match(KEEP_FROM)
    decided = engine.frame("SELECT id_l, id_r FROM open_pairs ORDER BY points DESC, id_l, id_r LIMIT 20")
    decided.assign(decision=["match", "no_match"] * 10).to_parquet(tmp / "decided.parquet", index=False)
    Run(engine).decide([tmp / "decided.parquet"])
    Run(engine).match(KEEP_FROM)
    engine.con.register("input_records", pd.DataFrame({"CONT_ID": records["CONT_ID"].astype(str)}))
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


SOME_PAIR = "id_l || id_r = (SELECT MIN(id_l || id_r) FROM scored_pairs)"
SOME_RECORD = "id = (SELECT MIN(id) FROM entities)"
FAULTS = {  # for each check, the ways a run goes wrong that it must find
    "check_run_holds_pairs": ["DELETE FROM scored_pairs WHERE TRUE", "DELETE FROM records WHERE TRUE"],
    "check_no_record_is_lost": ["DELETE FROM records WHERE id = (SELECT MIN(id) FROM records)"],
    "check_every_field_is_filled": [
        *(f"UPDATE records SET {field} = NULL WHERE TRUE" for field in ("person_name", "company_name", "birth_date")),
        *(f"UPDATE records SET {field} = [] WHERE TRUE" for field in ("addresses", "phones", "customer_numbers")),
    ],
    "check_equal_values_add_points": [
        "UPDATE model SET bits = -bits WHERE comparison = 'phone'",
        "UPDATE model SET bits = NULL WHERE comparison = 'birth date'",
        "UPDATE model SET bits = 0 WHERE comparison = 'name'",
    ],
    "check_every_score_is_sound": [
        f"UPDATE scored_pairs SET points = -8, rule = NULL WHERE {SOME_PAIR}",
        f"UPDATE scored_pairs SET points = NULL, rule = NULL WHERE {SOME_PAIR}",
        f"UPDATE scored_pairs SET points = CAST('NaN' AS FLOAT64) WHERE {SOME_PAIR}",
        f"UPDATE scored_pairs SET points = CAST('inf' AS FLOAT64) WHERE {SOME_PAIR}",
    ],
    "check_every_pair_is_two_records_once": [
        f"INSERT INTO scored_pairs SELECT * FROM scored_pairs WHERE {SOME_PAIR}",
        f"UPDATE scored_pairs SET id_r = id_l WHERE {SOME_PAIR}",
        f"UPDATE scored_pairs SET id_l = id_r, id_r = id_l WHERE {SOME_PAIR}",
        f"UPDATE scored_pairs SET id_r = 'no record' WHERE {SOME_PAIR}",
        f"UPDATE scored_pairs SET id_l = NULL WHERE {SOME_PAIR}",
    ],
    "check_every_record_has_one_entity": [
        f"DELETE FROM entities WHERE {SOME_RECORD}",
        f"INSERT INTO entities SELECT * FROM entities WHERE {SOME_RECORD}",
        f"UPDATE entities SET id = 'no record' WHERE {SOME_RECORD}",
        f"UPDATE entities SET entity = 'no record' WHERE {SOME_RECORD}",
        f"UPDATE entities SET entity = NULL WHERE {SOME_RECORD}",
    ],
    "check_decided_matches_are_one_entity": ["UPDATE entities SET entity = id WHERE TRUE"],
    "check_every_pair_is_listed": [
        "DELETE FROM open_pairs WHERE id_l || id_r = (SELECT MIN(id_l || id_r) FROM open_pairs)"
    ],
}


def test_every_check_has_a_fault_to_find() -> None:
    assert FAULTS.keys() == CHECKS.keys()


@pytest.mark.parametrize(("check", "fault"), [(check, fault) for check, faults in FAULTS.items() for fault in faults])
def test_a_check_finds_the_fault_it_is_named_for(undone: DuckDB, check: str, fault: str) -> None:
    undone.run(fault)

    assert check in failing(undone)


def test_the_checks_read_the_lowest_points_a_run_keeps_from_its_config() -> None:
    assert {float(n) for sql in CHECKS.values() for n in re.findall(r"points >= (\S+)", sql)} == {KEEP_FROM}
