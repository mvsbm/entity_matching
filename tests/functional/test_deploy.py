"""deploy/ against a stand-in for BigQuery (tests/fake_bigquery.py): what deploy.py sends, and every way a job of run.py
ends, with its exit code, the line it says, and what it leaves of the dataset.

The outcomes are those of the table in run.py's docstring: 0 done, 1 failed, 2 a mistake to fix, 75 try again later.
"""

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from deploy import bigquery_check, deploy, run
from nayose import lookup as lookup_job, method
from nayose.engines import DuckDB
from nayose.procedures import UNFINISHED, functions, procedures, stubs
from nayose.run import build_again
from tests.fake_bigquery import LIBRARY, FakeBigQuery, failing, interrupted

Outcome = tuple[int, dict[str, Any]]  # a job's exit code, and the JSON line it says last
RunJob = Callable[..., Outcome]

FILE = "gs://bucket/in/records.parquet"
BEFORE = {"records": 1, "scored_pairs": 1, "decisions": 1}  # a run's tables, each at its version 1
MAKES = {"records": 2, "scored_pairs": None, "report_steps": 2}  # a procedure's: one made again, one dropped, one new
AFTER = {"records": 2, "decisions": 1, "report_steps": 2}
END_OF_SESSION = "CALL BQ.ABORT_SESSION()"  # what drops a job's temporary tables


@pytest.fixture
def run_job(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> RunJob:
    """Return a function that runs one job of deploy/run.py on a stand-in's dataset, report.txt aside."""
    monkeypatch.setattr(run, "report_text", lambda engine, steps, job: f"the report of a {job}")

    def outcome(client: FakeBigQuery, job: str, *given: str) -> Outcome:
        code = run.main(["p.run", job, *given], client=client, bigquery=LIBRARY)
        return code, json.loads(capsys.readouterr().err.strip().splitlines()[-1])

    return outcome


def cloned(client: FakeBigQuery) -> set[str]:
    """Return the tables a client was asked to clone."""
    return set(re.findall(r"CREATE TABLE \S+ CLONE `p\.run`\.(\w+)", "\n".join(client.sent)))


# ---------- deploy.py ----------


def test_the_deploy_sends_stubs_then_functions_then_procedures() -> None:
    """The stubs go first: a deploy that stops partway leaves jobs that refuse, not jobs of two versions."""
    client = FakeBigQuery()

    code = deploy.main(["p.run"], client=client, bigquery=LIBRARY)

    every = [*stubs("p.run"), *functions("p.run"), *procedures("p.run")]
    assert code == 0
    assert [sql for sql in client.sent if sql in every] == every
    assert client.sent[: len(stubs("p.run"))] == stubs("p.run")
    assert client.sent[-1] == END_OF_SESSION


def test_a_stub_takes_its_procedure_s_arguments_and_refuses_to_run() -> None:
    made = [sql for sql in procedures("p.run") if sql.startswith("CREATE OR REPLACE PROCEDURE")]

    for stub, procedure in zip(stubs("p.run"), made, strict=True):
        assert stub.splitlines()[0] == procedure.splitlines()[0].removesuffix(" OPTIONS (strict_mode = FALSE)")
        assert f"ERROR('{UNFINISHED}" in stub


def test_the_deploy_as_a_file_holds_every_statement_and_sends_none(tmp_path: Path) -> None:
    code = deploy.main(["p.run", "--sql", str(tmp_path / "new")], client=None, bigquery=None)

    sql = (tmp_path / "new" / "deploy.sql").read_text(encoding="utf-8")
    assert code == 0
    made = ";\n\n".join([*stubs("p.run"), *functions("p.run"), *procedures("p.run")]) + ";\n"
    assert sql == made.replace("`p.run`.input", "`p.run`.input_records"), "a console loads no table input"
    assert len(sql.encode()) < 1024**2, "BigQuery's console takes a query of 1 MB at most"


def test_the_deploy_takes_a_mapping_of_the_deployment_s_own(tmp_path: Path) -> None:
    mapping = tmp_path / "mapping.sql"
    own = (method.HERE / "mapping.sql").read_text(encoding="utf-8").replace("FROM input", "FROM our_customers")
    mapping.write_text(own, encoding="utf-8")

    deploy.main(["p.run", "--mapping", str(mapping), "--sql", str(tmp_path)], client=None, bigquery=None)

    assert "FROM `p.run`.our_customers" in (tmp_path / "deploy.sql").read_text(encoding="utf-8")


@pytest.mark.parametrize("words", [["--write", "--mapping", "secret.sql"], ["--write"]], ids=["given", "from NAYOSE"])
def test_the_public_files_are_never_written_with_a_mapping_of_the_deployment_s_own(
    words: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """--write writes the repository's public files, and a deployment's mapping is its secret."""
    monkeypatch.setenv("NAYOSE_MAPPING", "secret.sql")

    with pytest.raises(SystemExit) as refused:
        deploy.main(words)

    assert refused.value.code == 2
    assert "give no --mapping, and unset NAYOSE_MAPPING" in capsys.readouterr().err


# ---------- run.py: what a job is given ----------


@pytest.mark.parametrize(
    ("job", "table", "call"),
    [
        ("build", "input", "CALL `p.run`.build(TRUE)"),
        ("update", "input", "CALL `p.run`.build(FALSE)"),  # the build's procedure, on the run as it is
        ("decide", "new_decisions", "CALL `p.run`.decide()"),
    ],
)
def test_a_job_loads_its_file_then_calls_its_procedure(run_job: RunJob, job: str, table: str, call: str) -> None:
    client = FakeBigQuery(BEFORE)

    code, _ = run_job(client, job, FILE)

    assert code == 0
    assert client.loaded == [(f"p.run.{table}", [FILE])]
    assert call in client.sent


def test_a_match_calls_its_procedure_with_the_threshold(run_job: RunJob) -> None:
    client = FakeBigQuery(BEFORE)

    code, _ = run_job(client, "match", "8")

    assert code == 0
    assert client.loaded == []
    assert "CALL `p.run`.match(8.0)" in client.sent


def test_a_list_column_a_file_gives_as_text_is_made_a_list(run_job: RunJob) -> None:
    client = FakeBigQuery(BEFORE)

    run_job(client, "build", FILE)

    assert (
        "CREATE OR REPLACE TABLE `input` AS SELECT * REPLACE (IF(`PHONE_NUM` IS NULL, [], "
        "[CAST(`PHONE_NUM` AS STRING)]) AS `PHONE_NUM`) FROM `input`"
    ) in client.sent


def test_a_decide_adds_each_column_its_file_lacks(run_job: RunJob) -> None:
    """A column added is empty, and entities.sql says what is wrong with that."""
    client = FakeBigQuery(BEFORE)

    run_job(client, "decide", FILE)

    (added,) = [sql for sql in client.sent if sql.startswith("ALTER TABLE `new_decisions`")]
    assert re.findall(r"IF NOT EXISTS `(\w+)`", added) == ["id_l", "id_r", "decision", "why"]


def test_a_build_without_a_file_drops_an_old_input_first(run_job: RunJob) -> None:
    """Its mapping reads a table of the dataset. One that reads input must find none, not an earlier job's batch."""
    client = FakeBigQuery(BEFORE | {"input": "an earlier job's"}, MAKES)

    code, _ = run_job(client, "build")

    assert code == 0
    assert client.loaded == []
    assert client.tables == AFTER
    assert client.sent.index("DROP TABLE IF EXISTS `p.run`.input") < client.sent.index("CALL `p.run`.build(TRUE)")


@pytest.mark.parametrize("words", [["decide"], ["match"], ["lookup"], ["nonsense", "x"], []])
def test_a_command_that_lacks_a_word_prints_the_help_and_sends_nothing(
    words: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    client = FakeBigQuery(BEFORE)

    code = run.main(["p.run", *words], client=client, bigquery=LIBRARY)

    assert code == 2
    assert "python deploy/run.py PROJECT[.DATASET] build" in capsys.readouterr().err
    assert client.sent == []


@pytest.mark.parametrize(
    ("threshold", "fix"),
    [
        ("nan", "give a finite number"),
        ("inf", "give a finite number"),
        ("8,5", "give points as a number"),
        ("-8", "keep_from"),  # the run keeps no pair under it
    ],
)
def test_a_wrong_threshold_is_refused_before_anything_is_sent(run_job: RunJob, threshold: str, fix: str) -> None:
    client = FakeBigQuery(BEFORE)

    code, said = run_job(client, "match", threshold)

    assert code == 2
    assert fix in said["fix"]
    assert client.sent == []


# ---------- run.py: a job that ends well ----------


def test_a_job_done_leaves_what_its_procedure_made_and_nothing_of_its_own(run_job: RunJob) -> None:
    client = FakeBigQuery(BEFORE, MAKES)

    code, said = run_job(client, "build", FILE)

    assert code == 0
    assert said.keys() == {"severity", "job", "dataset", "seconds"}
    assert said["severity"] == "INFO"
    assert client.tables == AFTER, "no mark, no clone and no loaded file is left"
    assert client.sent[-1] == END_OF_SESSION


def test_a_job_runs_after_another_one_is_done(run_job: RunJob) -> None:
    client = FakeBigQuery(BEFORE, MAKES)

    first, _ = run_job(client, "build", FILE)
    second, _ = run_job(client, "build", FILE)

    assert (first, second) == (0, 0)
    assert client.tables == AFTER


@pytest.mark.parametrize(
    ("job", "given", "written"),
    [("build", FILE, {"records", "scored_pairs", "decisions"}), ("match", "8", {"open_pairs"})],
)
def test_a_job_clones_only_the_tables_its_procedure_writes(
    run_job: RunJob, job: str, given: str, written: set[str]
) -> None:
    client = FakeBigQuery(BEFORE | {"open_pairs": 1})

    run_job(client, job, given)

    assert cloned(client) == written


def test_a_job_clones_every_table_while_a_deploy_is_under_way(run_job: RunJob) -> None:
    """A stub doesn't say what the procedure writes, and the deploy may put the procedure in its place any time."""
    client = FakeBigQuery(
        BEFORE | {"open_pairs": 1}, deployed={"build": f"\nBEGIN\nSELECT ERROR('{UNFINISHED}');\nEND"}
    )

    code, _ = run_job(client, "build", FILE)

    assert code == 0
    assert cloned(client) == {"records", "scored_pairs", "decisions", "open_pairs"}


def test_a_job_goes_on_where_the_answer_to_its_mark_was_lost(run_job: RunJob) -> None:
    client = FakeBigQuery(BEFORE, MAKES)
    client.after("CREATE TABLE `p.run`.job_running", failing("Connection reset by peer"))

    code, _ = run_job(client, "build", FILE)

    assert code == 0
    assert client.tables == AFTER


# ---------- run.py: a job that fails, and is undone ----------


def test_a_failed_job_is_undone_and_says_why(run_job: RunJob) -> None:
    client = FakeBigQuery(BEFORE, MAKES)
    client.after("CALL", failing("the procedure failed partway"))

    code, said = run_job(client, "build", FILE)

    assert code == 1
    assert said == {
        "severity": "ERROR",
        "job": "build",
        "dataset": "p.run",
        "error": "the procedure failed partway",
        "fix": "run this job again",
    }
    assert client.tables == BEFORE


def test_a_job_is_undone_by_what_the_deployed_procedure_writes(run_job: RunJob) -> None:
    """The dataset may hold an older deploy's procedure, which writes a table this code knows nothing of."""
    older = "\nBEGIN\nINSERT INTO `p.run`.rule_pairs SELECT 1;\nEND"
    client = FakeBigQuery({"rule_pairs": 1}, makes={"rule_pairs": 2}, deployed={"build": older})
    client.after("CALL", failing("the procedure failed partway"))

    code, _ = run_job(client, "update", FILE)

    assert code == 1
    assert client.tables == {"rule_pairs": 1}


@pytest.mark.parametrize("stopped_at", ["LOAD", "CALL"])
def test_a_job_interrupted_with_nothing_left_running_is_undone(run_job: RunJob, stopped_at: str) -> None:
    client = FakeBigQuery(BEFORE, MAKES)
    client.after(stopped_at, interrupted)

    code, said = run_job(client, "build", FILE)

    assert code == 1
    assert said["error"] == "KeyboardInterrupt"
    assert said["fix"] == "run this job again"
    assert client.tables == BEFORE


@pytest.mark.parametrize(
    ("job", "bigquery_says", "error", "fix"),
    [
        pytest.param(
            "update",
            f"Query error: {method.CHANGED}; build the run again at [1:1]",
            f"Query error: {method.CHANGED}; build the run again at [1:1]",
            build_again("update"),
            id="another method built the run",
        ),
        pytest.param(
            "decide",
            "400 GET https://x: Query error: new_decisions: a decision is match or no_match, not maybe, match;; "
            "correct those rows, or leave them empty at [p.run.decide:76:1]\n\nJob ID: j",
            "new_decisions: a decision is match or no_match, not maybe, match;",
            "correct those rows, or leave them empty",
            id="a wrong decision, with a ; in it",
        ),
        pytest.param(
            "decide",
            "Query error: new_decisions: a decision is match or no_match, not\nmaybe; correct those rows "
            "at [p.run.decide:76:1]",
            "new_decisions: a decision is match or no_match, not\nmaybe",
            "correct those rows",
            id="a wrong decision, over two lines",
        ),
        pytest.param(
            "build",
            "400 GET https://x: Query error: deploy: the last deploy did not finish; deploy again at [p.run.build:3:1]",
            "deploy: the last deploy did not finish",
            "deploy again",
            id="a deploy that stopped partway",
        ),
    ],
)
def test_a_job_bigquery_refuses_says_the_fix_the_sql_names(
    run_job: RunJob, job: str, bigquery_says: str, error: str, fix: str
) -> None:
    client = FakeBigQuery(BEFORE, MAKES)
    client.before("CALL", failing(bigquery_says))

    code, said = run_job(client, job, FILE)

    assert code == 2
    assert said["error"] == error
    assert said["fix"] == fix
    assert client.tables == BEFORE


def test_a_job_without_a_file_says_so_where_its_mapping_reads_one(run_job: RunJob) -> None:
    client = FakeBigQuery(BEFORE, MAKES)
    client.before(
        "CALL", failing("Query error: Not found: Table p:run.input was not found in location asia-northeast1")
    )

    code, said = run_job(client, "update")

    assert code == 2
    assert said["error"] == "no file given, and no table p:run.input"
    assert "docs/console.md" in said["fix"]
    assert client.tables == BEFORE


def test_a_job_whose_undo_fails_too_says_both_and_can_be_undone_later(run_job: RunJob) -> None:
    client = FakeBigQuery(BEFORE, MAKES)
    client.after("CALL", failing("the procedure failed partway"))
    client.before("CREATE OR REPLACE TABLE `p.run`.records CLONE", failing("no quota"))

    code, said = run_job(client, "build", FILE)

    assert code == 1
    assert said["error"] == "the procedure failed partway"
    assert said["undo_error"] == "no quota"
    assert said["fix"] == "undo it (python deploy/run.py p.run undo), then run this job again"
    assert "job_running" in client.tables

    code, _ = run_job(client, "undo")

    assert code == 0
    assert client.tables == BEFORE


# ---------- run.py: a job done whose ending fails ----------


def test_a_job_done_that_leaves_a_clone_says_to_run_nothing_again(run_job: RunJob) -> None:
    client = FakeBigQuery(BEFORE, MAKES)
    client.before("DROP TABLE `p.run`.before__records", failing("no quota"))

    code, said = run_job(client, "build", FILE)

    assert code == 1
    assert said["finished"] is True
    assert said["failed"] == "ending it (the mark and the clones)"
    assert said["error"] == "no quota"
    assert said["fix"] == "run nothing again: the next job drops the clones left"
    assert "job_running" not in client.tables


def test_a_clone_left_by_a_job_done_is_never_what_the_next_job_is_undone_to(run_job: RunJob) -> None:
    client = FakeBigQuery(BEFORE, MAKES)
    client.before("DROP TABLE `p.run`.before__records", failing("no quota"))
    run_job(client, "build", FILE)
    client.makes = {"records": 3}
    client.before("CREATE TABLE `p.run`.before__records", failing("no quota"))

    code, said = run_job(client, "build", FILE)

    assert code == 1
    assert said["fix"] == "run this job again"
    assert client.tables == AFTER


def test_a_job_done_that_leaves_its_renamed_mark_is_not_undone(run_job: RunJob) -> None:
    client = FakeBigQuery(BEFORE, MAKES)
    client.before("DROP TABLE `p.run`.before__job_running", failing("no quota"))
    run_job(client, "build", FILE)

    code, said = run_job(client, "undo")

    assert code == 0
    assert said["undone"] is False
    assert {name: version for name, version in client.tables.items() if not name.startswith("before__")} == AFTER


def test_the_next_job_drops_a_renamed_mark_and_runs(run_job: RunJob) -> None:
    client = FakeBigQuery(BEFORE, MAKES)
    client.before("DROP TABLE `p.run`.before__job_running", failing("no quota"))
    run_job(client, "build", FILE)
    client.makes = {"records": 3}

    code, _ = run_job(client, "build", FILE)

    assert code == 0
    assert client.tables == AFTER | {"records": 3}


def test_a_job_done_whose_mark_stays_says_never_to_undo(run_job: RunJob) -> None:
    """The next job would refuse and offer an undo, which would take back what this one did."""
    client = FakeBigQuery(BEFORE, MAKES)
    client.before("ALTER TABLE `p.run`.job_running RENAME", failing("no quota"))

    code, said = run_job(client, "build", FILE)

    assert code == 1
    assert said["finished"] is True
    assert "drop the mark alone (DROP TABLE `p.run`.job_running), never undo" in said["fix"]


def test_a_job_done_whose_report_fails_says_to_run_nothing_again(
    run_job: RunJob, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = FakeBigQuery(BEFORE, MAKES)
    monkeypatch.setattr(run, "report_text", lambda engine, steps, job: failing("no report")())

    code, said = run_job(client, "build", FILE)

    assert code == 1
    assert said["finished"] is True
    assert said["failed"] == "report.txt"
    assert said["error"] == "no report"
    assert "run nothing again" in said["fix"]
    assert client.tables == AFTER


# ---------- run.py: a job that something of BigQuery's must end before ----------

UNDO_LATER = "undo once it ends: python deploy/run.py p.run undo"


def test_a_job_interrupted_while_its_procedure_runs_is_not_undone_yet(run_job: RunJob) -> None:
    """Ctrl-C stops the waiting alone. BigQuery carries on with the procedure, and an undo would race it."""
    client = FakeBigQuery(BEFORE, MAKES)
    client.after("CALL", client.left_running)

    code, said = run_job(client, "build", FILE)

    assert code == 75
    assert said["cause"] == "KeyboardInterrupt"
    assert said["fix"] == UNDO_LATER
    assert client.tables["records"] == 2
    assert "job_running" in client.tables


def test_an_interrupted_job_is_undone_once_its_procedure_has_ended(run_job: RunJob) -> None:
    client = FakeBigQuery(BEFORE, MAKES)
    client.after("CALL", client.left_running)
    run_job(client, "build", FILE)
    client.running = set()

    code, said = run_job(client, "undo")

    assert (code, said) == (0, {"severity": "INFO", "job": "undo", "dataset": "p.run", "undone": True})
    assert client.tables == BEFORE


def test_the_look_at_what_still_runs_is_made_outside_every_session(run_job: RunJob) -> None:
    """Made in the marked session, it would find itself running there."""
    client = FakeBigQuery(BEFORE, MAKES)
    client.after("CALL", client.left_running)

    run_job(client, "build", FILE)

    assert client.checked_in == [""]


def test_a_job_interrupted_while_its_file_loads_is_undone_once_the_load_has_ended(run_job: RunJob) -> None:
    client = FakeBigQuery(BEFORE, MAKES)
    client.before("LOAD", client.load_left_running)

    code, said = run_job(client, "build", FILE)

    assert code == 75
    assert said["fix"] == UNDO_LATER

    client.loading = False
    code, _ = run_job(client, "undo")

    assert code == 0
    assert client.tables == BEFORE


def test_a_job_another_one_marked_first_waits_and_changes_nothing(run_job: RunJob) -> None:
    """The other's mark comes between this job's look at the tables and its own mark."""
    client = FakeBigQuery(BEFORE, MAKES)
    client.before("INFORMATION_SCHEMA.ROUTINES", client.marked_by_another)

    code, said = run_job(client, "build", FILE)

    assert code == 75
    assert said["severity"] == "WARNING"
    assert client.tables == BEFORE | {"job_running": "mark"}


# ---------- run.py: a job whose process died ----------


@pytest.fixture
def died(monkeypatch: pytest.MonkeyPatch) -> FakeBigQuery:
    """Return a dataset whose build's process died: the build is marked, and its procedure still runs."""
    client = FakeBigQuery(BEFORE, MAKES)
    with monkeypatch.context() as killed:
        killed.setattr(run, "finished", lambda *_: interrupted())
        with pytest.raises(KeyboardInterrupt):
            run.main(["p.run", "build", FILE], client=client, bigquery=LIBRARY)
    client.running = {client.mark["session"]}
    return client


def test_no_job_runs_while_another_is_marked(run_job: RunJob, died: FakeBigQuery) -> None:
    code, said = run_job(died, "match", "8")

    assert code == 75
    assert "a job is marked running in p.run" in said["error"]
    assert not [sql for sql in died.sent if sql.startswith("CALL `p.run`.match")]


def test_an_undo_waits_for_the_dead_job_s_procedure(run_job: RunJob, died: FakeBigQuery) -> None:
    code, said = run_job(died, "undo")

    assert code == 75
    assert said["fix"] == UNDO_LATER
    assert died.tables["records"] == 2


def test_an_undo_stopped_partway_runs_again(run_job: RunJob, died: FakeBigQuery) -> None:
    died.running = set()
    died.before("DROP TABLE `p.run`.report_steps", failing("no quota"))

    code, said = run_job(died, "undo")

    assert code == 1
    assert said["error"] == "no quota"
    assert said["fix"] == "undo again: python deploy/run.py p.run undo"

    code, _ = run_job(died, "undo")

    assert code == 0
    assert died.tables == BEFORE


def test_an_undo_where_no_job_is_marked_changes_nothing(run_job: RunJob) -> None:
    client = FakeBigQuery(BEFORE, MAKES)

    code, said = run_job(client, "undo")

    assert code == 0
    assert said["undone"] is False
    assert client.tables == BEFORE


# ---------- run.py: a lookup ----------


@pytest.fixture
def found(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let every lookup find one entity, whose name is a person's."""

    def lookup(engine: object, record: str | None = None, values: object = None) -> dict[str, Any]:
        return {"record": {"id": record}, "entities": [{"shown": "ヤマダ"}]}

    monkeypatch.setattr(lookup_job, "lookup", lookup)


@pytest.mark.usefixtures("found")
def test_a_lookup_writes_its_answer_to_looked_up_and_prints_none_of_it(capsys: pytest.CaptureFixture[str]) -> None:
    """Jenkins keeps what a job prints, so no person's values may be there, nor in the text of the query."""
    client = FakeBigQuery(BEFORE)

    code = run.main(["p.run", "lookup", "--record", "123"], client=client, bigquery=LIBRARY)

    printed = capsys.readouterr()
    (insert,) = [i for i, sql in enumerate(client.sent) if sql.startswith("INSERT INTO looked_up")]
    given = {name: json.loads(value) for name, _, value in client.configs[insert].query_parameters}
    assert code == 0
    assert '"into": "p.run.looked_up", "entities": 1' in printed.err
    assert "ヤマダ" not in printed.out + printed.err + client.sent[insert]
    assert given["asked"] == {"record": "123", "values": None}
    assert given["answer"]["entities"] == [{"shown": "ヤマダ"}]
    assert client.sent[insert - 1].startswith("CREATE TABLE IF NOT EXISTS looked_up (")


@pytest.mark.usefixtures("found")
def test_a_lookup_labels_each_query_with_its_job(run_job: RunJob) -> None:
    client = FakeBigQuery(BEFORE)

    run_job(client, "lookup", "--record", "123")

    assert {config.labels["nayose_job"] for config in client.configs if config} == {"lookup"}


@pytest.mark.usefixtures("found")
@pytest.mark.parametrize(("left", "code"), [("job_running", 75), ("before__job_running", 0)])
def test_a_lookup_waits_for_a_marked_job_but_not_for_one_done(run_job: RunJob, left: str, code: int) -> None:
    """A marked job's tables are half made. A job done renames its mark before it drops it."""
    client = FakeBigQuery(BEFORE | {left: "mark"})

    assert run_job(client, "lookup", "--record", "123")[0] == code


def test_a_lookup_of_a_word_without_a_column_is_refused(run_job: RunJob) -> None:
    code, said = run_job(FakeBigQuery(BEFORE), "lookup", "name")

    assert code == 2
    assert said["error"] == "give --record ID, or COLUMN=VALUE words"
    assert said["fix"] == "for example: lookup --record 1234"


def test_a_lookup_bigquery_fails_can_be_run_again(run_job: RunJob, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lookup_job, "lookup", lambda *_, **__: failing("boom")())

    code, said = run_job(FakeBigQuery(BEFORE), "lookup", "--record", "1")

    assert code == 1
    assert said["error"] == "boom"
    assert said["fix"] == "look it up again"


def test_a_lookup_s_mistake_is_said_with_its_fix(run_job: RunJob, monkeypatch: pytest.MonkeyPatch) -> None:
    def refused(*_: object, **__: object) -> None:
        raise method.InputError("NOPE: no field reads that column", fix="the columns a field reads: ...")

    monkeypatch.setattr(lookup_job, "lookup", refused)

    code, said = run_job(FakeBigQuery(BEFORE), "lookup", "NOPE=1")

    assert code == 2
    assert said["error"] == "NOPE: no field reads that column"
    assert said["fix"] == "the columns a field reads: ..."


# ---------- bigquery_check.py: its DDL for a sandbox ----------


@pytest.mark.parametrize(
    "dml",
    [
        "DELETE FROM t WHERE id IN (SELECT id FROM gone)",  # gone holds a NULL: a NOT IN would keep nothing
        "INSERT INTO t SELECT id + 10, v FROM t WHERE v IS NOT NULL  -- a comment at the statement's end",
        "INSERT INTO t (id, v) SELECT 99, 'z'",
        "UPDATE t SET v = (SELECT MAX(v) FROM t) WHERE id = 2",
    ],
)
def test_the_sandbox_s_ddl_leaves_the_rows_its_dml_would(dml: str) -> None:
    """A sandbox refuses DML, so bigquery_check.py sends each as the DDL that does the same."""
    left = []
    for sql in (dml, bigquery_check.as_ddl(dml, set())):
        engine = DuckDB()
        engine.run("CREATE TABLE t AS SELECT * FROM (VALUES (1, 'a'), (2, NULL), (3, 'c')) AS x(id, v)")
        engine.run("CREATE TABLE gone AS SELECT 1 AS id UNION ALL SELECT NULL")
        engine.run(sql)
        left.append(engine.rows("SELECT * FROM t ORDER BY id"))

    assert left[0] == left[1]


@pytest.mark.parametrize(
    ("temporary", "made"),
    [({"t"}, "CREATE OR REPLACE TEMP TABLE t AS"), (set(), "CREATE OR REPLACE TABLE t CLUSTER BY id AS")],
)
def test_the_sandbox_s_ddl_keeps_a_table_temporary_or_clustered(temporary: set[str], made: str) -> None:
    assert bigquery_check.as_ddl("DELETE FROM t WHERE id = 2", temporary, {"t": "id"}).startswith(made)


def test_the_sandbox_is_sent_no_dml_of_any_job() -> None:
    for job in (sql for sql in procedures("p.run") if sql.startswith("CREATE OR REPLACE PROCEDURE")):
        sent = [bigquery_check.as_ddl(sql, set()) for sql in method.statements(job + ";")]

        assert not bigquery_check.DML.search(bigquery_check.blanked(";\n".join(sent)))
