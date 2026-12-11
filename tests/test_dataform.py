"""The repository as a Dataform project (definitions/nayose.js, docs/dataform.md): Dataform sends data/console's SQL as
it is, in the order it must run, and each check of a finished run (data/console/checks.sql) finds what it is named for."""

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest

import nayose
from design.generate import generate, load_reference, load_spec
from nayose import method
from nayose.engines import DuckDB
from nayose.procedures import CONSOLE_DATASET

ROOT = Path(__file__).resolve().parents[1]
CONSOLE = ROOT / "data" / "console"
CHECKS = {
    re.search(r"^-- (check_\w+): ", sql, re.M)[1]: sql.replace(f"`{CONSOLE_DATASET}`.", "")  # as DuckDB names tables
    for sql in method.statements((CONSOLE / "checks.sql").read_text(encoding="utf-8"))
}


def compiled(*options: str) -> dict:
    """Dataform's own compile of the repository: its graph, each action's SQL as BigQuery would be sent it."""
    cli = shutil.which("dataform")
    if cli is None:
        version = re.search(
            r"^dataformCoreVersion: (\S+)", (ROOT / "workflow_settings.yaml").read_text(encoding="utf-8"), re.M
        )[1]
        missing = f"no dataform command: npm install -g @dataform/cli@{version}"
        if (
            os.environ.get("CI") and sys.platform == "linux"
        ):  # tests.yml installs it there: never passed over in silence
            pytest.fail(missing)
        pytest.skip(missing)
    out = subprocess.run(
        [cli, "compile", str(ROOT), "--json", *options], capture_output=True, text=True, encoding="utf-8", check=False
    )
    assert out.returncode == 0, out.stdout[-2000:] + out.stderr[-2000:]
    return json.loads(out.stdout[out.stdout.index("{") :])


@pytest.mark.parametrize(
    ("run", "dataset", "options"),
    [
        ("full", CONSOLE_DATASET, []),  # as the repository is: the public file names no real project
        (
            "smoke",
            "some-project.some_data",
            ["--vars=run=smoke", "--default-database=some-project", "--default-schema=some_data"],
        ),
        ("full", "some-project.cif_dm_masked_data_dev", ["--default-database=some-project", "--schema-suffix=dev"]),
    ],
)
def test_dataform_sends_every_statement_of_data_console_once_as_it_is_and_in_order(run, dataset, options):
    graph = compiled(*options)
    assert not graph.get("graphErrors")
    sent = {a["target"]["name"]: a for a in graph["operations"] + graph["assertions"]}
    sql = {name: a["query"] if "query" in a else "".join(a["queries"]) for name, a in sent.items()}
    assert {f"{a['target']['database']}.{a['target']['schema']}" for a in sent.values()} == {
        dataset
    }  # the checks' views too
    files = {
        "deploy": ["deploy"],
        f"{run}_run": ["check_columns", "input_records", "build", "matched"],
        "checks": list(CHECKS),
    }
    assert sorted(sent) == sorted(name for names in files.values() for name in names)
    for file, names in files.items():
        rest = (CONSOLE / f"{file}.sql").read_text(encoding="utf-8").replace(CONSOLE_DATASET, dataset)
        for name in names:
            assert rest.count(sql[name].strip()) == 1, f"{name} isn't {file}.sql's, byte for byte"
            rest = rest.replace(sql[name].strip(), "")
        assert not method.NOT_CODE.sub("", rest).strip("; \n"), f"{file}.sql: a statement no action sends"
    after = {name: {d["name"] for d in a.get("dependencyTargets", [])} for name, a in sent.items()}
    assert after == {
        "deploy": set(),
        "check_columns": set(),
        "input_records": {"check_columns"},
        "matched": {"build"},
        "build": {"deploy", "input_records"},
        **{name: {"matched"} for name in CHECKS},
    }


@pytest.fixture(scope="module")
def finished(tmp_path_factory) -> DuckDB:
    """A finished run: built, listed, some pairs decided each way, and input_records, the table the console run makes.
    Its 2,500 records are enough for the model to learn every field; the other tests' 500 aren't."""
    tmp = tmp_path_factory.mktemp("dataform")
    spec = replace(load_spec(ROOT / "config" / "generator.toml")[0], entities=2000)
    records = generate(spec, *load_reference(ROOT / "data" / "reference")).df
    records.to_parquet(tmp / "in.parquet", index=False)
    engine, low = DuckDB(), float(method.config()["score"]["keep_from"])
    nayose.build(engine, [tmp / "in.parquet"])
    nayose.match(engine, low)
    said = engine.frame("SELECT id_l, id_r FROM matched ORDER BY points DESC, id_l, id_r LIMIT 20")
    said.assign(decision=["match", "no_match"] * 10).to_parquet(tmp / "said.parquet", index=False)
    nayose.decide(engine, [tmp / "said.parquet"])
    nayose.match(engine, low)
    engine.put("input_records", pd.DataFrame({"CONT_ID": records["CONT_ID"].astype(str)}))
    return engine


def failing(engine: DuckDB) -> set[str]:
    return {name for name, sql in CHECKS.items() if engine.rows(sql)}


def test_a_good_run_passes_every_check(finished):
    assert failing(finished) == set() and len(CHECKS) == 9
    assert (
        finished.value("SELECT COUNT(DISTINCT decision) FROM decisions") == 2
    )  # the checks of decisions had some to read


SOME_PAIR = "(SELECT MIN(id_l || id_r) FROM scored)"
BROKEN = {  # for each check, the ways a run goes wrong that it must find: one at least, or the test below fails
    "check_run_holds_pairs": ["DELETE FROM scored WHERE TRUE", "DELETE FROM records WHERE TRUE"],
    "check_no_record_is_lost": ["DELETE FROM records WHERE id = (SELECT MIN(id) FROM records)"],
    "check_every_field_is_filled": [
        f"UPDATE records SET {f} = NULL WHERE TRUE"
        for f in ("person_name", "company_name", "address", "phone", "customer_id", "birth_date")
    ],
    "check_equal_values_add_points": [
        "UPDATE model SET bits = -bits WHERE comparison = 'phone'",
        "UPDATE model SET bits = NULL WHERE comparison = 'birth'",
        "UPDATE model SET bits = 0 WHERE comparison = 'name'",
    ],
    "check_every_score_is_sound": [
        f"UPDATE scored SET {was} WHERE id_l || id_r = {SOME_PAIR}"
        for was in (
            "points = -8, rule = NULL",
            "points = NULL, rule = NULL",
            "match_probability = NULL",
            "match_probability = 2",
            "match_probability = CAST('NaN' AS FLOAT64)",
        )
    ],
    "check_every_pair_is_two_records_once": [
        f"INSERT INTO scored SELECT * FROM scored WHERE id_l || id_r = {SOME_PAIR}",
        f"UPDATE scored SET id_r = id_l WHERE id_l || id_r = {SOME_PAIR}",
        f"UPDATE scored SET id_l = id_r, id_r = id_l WHERE id_l || id_r = {SOME_PAIR}",
        f"UPDATE scored SET id_r = 'no record' WHERE id_l || id_r = {SOME_PAIR}",
        f"UPDATE scored SET id_l = NULL WHERE id_l || id_r = {SOME_PAIR}",
    ],
    "check_every_record_has_one_entity": [
        "DELETE FROM gold WHERE id = (SELECT MIN(id) FROM gold)",
        "INSERT INTO gold SELECT * FROM gold WHERE id = (SELECT MIN(id) FROM gold)",
        "UPDATE gold SET id = 'no record' WHERE id = (SELECT MIN(id) FROM gold)",
        "UPDATE gold SET entity = 'no record' WHERE id = (SELECT MIN(id) FROM gold)",
        "UPDATE gold SET entity = NULL WHERE id = (SELECT MIN(id) FROM gold)",
    ],
    "check_decided_matches_are_one_entity": ["UPDATE gold SET entity = id WHERE TRUE"],
    "check_every_pair_is_listed": ["DELETE FROM matched WHERE id_l || id_r = (SELECT MIN(id_l || id_r) FROM matched)"],
}


@pytest.mark.parametrize(("check", "wrong"), [(check, wrong) for check, ways in BROKEN.items() for wrong in ways])
def test_each_check_finds_what_it_is_named_for(finished, check, wrong):
    before = finished.value("SELECT SUM(points) FROM scored")
    finished.con.execute("BEGIN TRANSACTION")
    try:
        finished.run(wrong)
        assert check in failing(finished)
    finally:
        finished.con.execute("ROLLBACK")
    assert finished.value("SELECT SUM(points) FROM scored") == before  # undone, for the next way


def test_every_check_is_broken_on_purpose_and_reads_the_lowest_points_config_toml_gives():
    assert set(BROKEN) == set(CHECKS)  # a check added comes with the fault it finds
    assert {float(n) for sql in CHECKS.values() for n in re.findall(r"points >= (\S+)", sql)} == {
        method.config()["score"]["keep_from"]
    }
