"""The jobs of the command line (__main__.py): what each says and leaves in the run's folder,
and its exit code: 0 done, 2 a mistake people fix, 75 another job is writing the run.

One build runs in a process of its own, as a machine runs it (`built`). Every other job runs in the test's process, on
a copy of that run (`run`), so no test depends on another."""

import io
import json
import re
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

import duckdb
import pandas as pd
import pyarrow.parquet as pq
import pytest

import nayose
import nayose.__main__ as commands
from nayose import method
from nayose.engines import DuckDB
from scripts.generate import Generated
from tests.helpers import customer, write

Outcome = tuple[int, dict[str, Any]]  # a job's exit code, and the JSON it prints
Job = Callable[..., Outcome]


class Built(NamedTuple):
    """A run a process built on the population's first half: its folder, the files of both halves, and its outcome."""

    folder: Path
    first: Path
    rest: Path
    code: int
    said: dict[str, Any]


@pytest.fixture(scope="module")
def built(population: Generated, tmp_path_factory: pytest.TempPathFactory) -> Built:
    """Return a run built as a machine builds one."""
    tmp, half = tmp_path_factory.mktemp("built"), len(population.df) // 2
    first, rest, folder = tmp / "first.parquet", tmp / "rest.parquet", tmp / "run"
    population.df.iloc[:half].to_parquet(first, index=False)
    population.df.iloc[half:].to_parquet(rest, index=False)
    done = subprocess.run(
        [sys.executable, "-m", "nayose", "build", str(first), "--out", str(folder)],
        capture_output=True,
        encoding="utf-8",
        timeout=600,
        check=False,
    )
    return Built(folder, first, rest, done.returncode, json.loads(done.stdout))


@pytest.fixture
def run(built: Built, tmp_path: Path) -> Path:
    """Return a copy of the built run to change. Its path holds an apostrophe, which ends a string in SQL."""
    return Path(shutil.copytree(built.folder, tmp_path / "o'brien's run"))


@pytest.fixture
def job(capsys: pytest.CaptureFixture[str]) -> Job:
    """Return a function that runs a job by its command line's words."""

    def outcome(*words: object) -> Outcome:
        code = commands.main([str(word) for word in words])
        return code, json.loads(capsys.readouterr().out)

    return outcome


def query(run: Path, sql: str) -> list[tuple[Any, ...]]:
    """Return a query's rows from a run's tables."""
    engine = DuckDB(run / commands.RUN)
    try:
        return engine.rows(sql)
    finally:
        engine.close()


def change(run: Path, sql: str) -> None:
    """Run a statement on a run's tables."""
    engine = DuckDB(run / commands.RUN)
    engine.run(sql)
    engine.close()


def page(run: Path) -> str:
    """Return a run's report.txt."""
    return (run / "report.txt").read_text(encoding="utf-8")


def table(path: str | Path) -> pd.DataFrame:
    """Return the Parquet table at a path."""
    frame: pd.DataFrame = pq.read_table(path).to_pandas()
    return frame


# ---------- build ----------


def test_a_run_names_the_files_it_was_built_from_and_updated_with(built: Built, run: Path, job: Job) -> None:
    first, rest = str(built.first.resolve()), str(built.rest.resolve())
    before = commands.sources(run)

    job("update", built.rest, "--out", run)

    assert before == [first]
    assert commands.sources(run) == [first, rest]


def test_an_update_leaves_a_run_that_names_no_file_as_it_is(built: Built, run: Path, job: Job) -> None:
    """The update's file alone would look like all of the run's files."""
    (run / commands.SOURCES).unlink()

    job("update", built.rest, "--out", run)

    assert commands.sources(run) == []


def test_a_build_makes_a_run_of_its_file_s_records(built: Built) -> None:
    assert built.code == 0
    assert built.said["severity"] == "INFO"
    assert built.said["records"] == len(table(built.first))
    assert query(built.folder, "SELECT COUNT(*) FROM records") == [(built.said["records"],)]


def test_a_build_s_report_says_how_people_can_review_it(built: Built) -> None:
    keep_from = method.config()["score"]["keep_from"]

    text = page(built.folder)

    assert "· build ·" in text
    assert "\nMISSED  (" in text
    assert text.endswith(
        f"none yet: python -m nayose match --out RUN --threshold {keep_from:g} --sample N lists N pairs "
        "across the bands for people to decide; python -m nayose decide FILE --out RUN reads them back\n\n"
    )


def test_a_build_refuses_a_folder_that_holds_a_run(job: Job, built: Built, run: Path) -> None:
    before = (run / commands.RUN).read_bytes()

    code, said = job("build", built.first, "--out", run)

    assert code == 2
    assert said["fix"].endswith("--overwrite")
    assert (run / commands.RUN).read_bytes() == before


@pytest.mark.parametrize("column", ["round", "batch"])  # an older run names the round batch
def test_a_build_over_a_run_keeps_people_s_decisions(job: Job, built: Built, run: Path, column: str) -> None:
    decided = "SELECT 'a' AS id_l, 'b' AS id_r, 'match' AS decision, 'seen' AS why, 1 AS round, TRUE AS latest"
    change(run, f"CREATE OR REPLACE TABLE decisions AS SELECT * EXCEPT (round), round AS {column} FROM ({decided})")

    code, _ = job("build", built.first, "--out", run, "--overwrite")

    assert code == 0
    assert query(run, "SELECT id_l, id_r, decision, why, round, latest FROM decisions") == [
        ("a", "b", "match", "seen", 1, True)
    ]


def test_a_build_that_cannot_learn_a_model_makes_no_run(job: Job, population: Generated, tmp_path: Path) -> None:
    few = tmp_path / "few.parquet"
    population.df.head(30).to_parquet(few, index=False)

    code, said = job("build", few, "--out", tmp_path / "run")

    assert code == 2
    assert "than chance gives" in said["error"]
    assert not (tmp_path / "run" / commands.RUN).exists()


# ---------- update ----------


def test_an_update_adds_its_batch_with_the_build_s_model(job: Job, built: Built, run: Path) -> None:
    code, said = job("update", built.rest, "--out", run)

    assert code == 0
    assert said["added"] == len(table(built.rest))
    assert said["steps"].keys() == {"records", "score", "decide"}, "no fit"
    assert "· update of " in page(run)
    assert "build again" in page(run), "the run has grown past the records its model was learned from"


def test_a_batch_given_twice_leaves_the_run_as_it_is(job: Job, built: Built, run: Path) -> None:
    before = (run / commands.RUN).read_bytes()

    code, said = job("update", built.first, "--out", run)

    assert code == 0
    assert said["added"] == 0
    assert (run / commands.RUN).read_bytes() == before


def test_a_batch_whose_every_row_is_set_aside_is_refused(job: Job, run: Path, tmp_path: Path) -> None:
    batch = write(tmp_path / "batch.parquet", [customer(1, FULL_NAME_KANA="ヤマダタロウ") | {"CONT_ID": " "}])

    code, said = job("update", batch, "--out", run)

    assert code == 2
    assert "no new record to add (1 no ID)" in said["error"]


# ---------- match ----------


def test_a_match_lists_the_pairs_at_its_threshold_for_people_to_decide(job: Job, run: Path) -> None:
    code, said = job("match", "--out", run, "--threshold", 6)

    pairs = table(said["into"])
    assert code == 0
    assert said["pairs"] == len(pairs) > 0
    assert pairs["points"].min() >= 6
    assert pairs["decision"].isna().all()


def test_a_match_under_the_points_a_run_keeps_is_refused(job: Job, run: Path) -> None:
    code, said = job("match", "--out", run, "--threshold", method.config()["score"]["keep_from"] - 1)

    assert code == 2
    assert "keep_from" in said["error"] + said["fix"]


def test_a_sample_takes_pairs_from_low_and_high_points(job: Job, run: Path) -> None:
    code, said = job("match", "--out", run, "--threshold", 0, "--sample", 12)

    points = table(said["into"])["points"]
    assert code == 0
    assert said["pairs"] == len(points) <= 12
    assert points.min() < 4
    assert points.max() >= 6


# ---------- decide ----------


@pytest.fixture
def decided(job: Job, run: Path, tmp_path: Path) -> pd.DataFrame:
    """Return three pairs of the run's match table at 6 points. The file decided.parquet calls each a match."""
    _, said = job("match", "--out", run, "--threshold", 6)
    pairs = table(said["into"]).head(3).assign(decision="match")[["id_l", "id_r", "decision"]]
    pairs.to_parquet(tmp_path / "decided.parquet", index=False)
    return pairs


def test_a_decide_joins_the_pairs_people_call_matches(
    job: Job, run: Path, decided: pd.DataFrame, tmp_path: Path
) -> None:
    code, said = job("decide", tmp_path / "decided.parquet", "--out", run)

    entity = dict(query(run, "SELECT id, entity FROM gold"))
    assert code == 0
    assert said["decisions"] == said["matches"] == 3
    assert said["entities"] == len(set(entity.values())) < len(entity)
    assert [entity[left] for left in decided["id_l"]] == [entity[right] for right in decided["id_r"]]


def test_a_chain_of_matches_is_one_entity_named_by_its_smallest_id(job: Job, run: Path, tmp_path: Path) -> None:
    """Each record of the chain is a match of the next, and the smallest ID stands at the far end. Each pass of
    decide.sql's linking moves an entity at least one link, so the chain takes several passes."""
    ids = [i for (i,) in query(run, "SELECT id FROM gold ORDER BY id DESC LIMIT 9")]
    chain = pd.DataFrame({"id_l": ids[:-1], "id_r": ids[1:], "decision": "match"})
    chain.to_parquet(tmp_path / "chain.parquet", index=False)

    job("decide", tmp_path / "chain.parquet", "--out", run)

    entity = dict(query(run, "SELECT id, entity FROM gold"))
    assert {entity[i] for i in ids} == {min(ids)}


@pytest.mark.usefixtures("decided")
def test_a_decide_makes_the_report_s_last_section_again_and_no_other(job: Job, run: Path, tmp_path: Path) -> None:
    before = page(run)

    job("decide", tmp_path / "decided.parquet", "--out", run)

    others, _, reviewed = page(run).partition("REVIEWED  (")
    assert others == before.partition("REVIEWED  (")[0]
    assert "match_share" in reviewed


def test_a_match_after_a_decide_lists_no_pair_decided_or_of_one_entity(
    job: Job, run: Path, decided: pd.DataFrame, tmp_path: Path
) -> None:
    job("decide", tmp_path / "decided.parquet", "--out", run)

    _, said = job("match", "--out", run, "--threshold", 6)

    again = set(table(said["into"])[["id_l", "id_r"]].itertuples(index=False, name=None))
    entity = dict(query(run, "SELECT id, entity FROM gold"))
    assert again, "every pair was decided: nothing is tested"
    assert not again & set(decided[["id_l", "id_r"]].itertuples(index=False, name=None))
    assert [pair for pair in again if entity[pair[0]] == entity[pair[1]]] == []


# ---------- lookup ----------


def test_a_lookup_by_id_reads_the_stored_record(job: Job, built: Built, run: Path) -> None:
    record = table(built.first)["CONT_ID"].iloc[0]

    code, said = job("lookup", "--out", run, "--record", record)

    assert code == 0
    assert said["record"]["id"] == record
    assert "entities" in said


def test_a_lookup_of_a_file_answers_for_each_of_its_records(job: Job, built: Built, run: Path, tmp_path: Path) -> None:
    """A record the run holds finds itself. One that fills nothing finds no entity."""
    stored = table(built.first).dropna(subset=["FULL_NAME_KANA", "PHONE_NUM_4"]).iloc[0]
    asked = [customer(1) | stored.dropna().to_dict(), customer(2)]
    people = write(tmp_path / "people.parquet", asked)

    code, said = job("lookup", "--out", run, "--file", people)

    found = [x["record"] for x in said["records"] if x["asked"] == stored["CONT_ID"]]
    assert code == 0
    assert stored["CONT_ID"] in found
    assert [x["record"] for x in said["records"] if x["asked"] == "00002"] == [None]


@pytest.mark.parametrize(
    ("words", "error"),
    [
        (["NOPE=1"], "NOPE: no field reads that column"),
        (["FULL_NAME_KANA"], "write COLUMN=VALUE"),
        (["--record", "none"], "no record of the run has that ID"),
        (["--record", "1", "FULL_NAME_KANA=ヤマダ"], "give one of"),
        ([], "give one of"),
    ],
)
def test_a_lookup_s_mistake_is_said(job: Job, run: Path, words: list[str], error: str) -> None:
    code, said = job("lookup", "--out", run, *words)

    assert code == 2
    assert error in said["error"]


# ---------- what every job refuses ----------


@pytest.mark.parametrize("words", [["update", "FILE"], ["match", "--threshold", "6"], ["lookup", "--record", "1"]])
def test_a_job_on_a_folder_without_a_run_is_refused(job: Job, built: Built, tmp_path: Path, words: list[str]) -> None:
    code, said = job(*(str(built.rest) if word == "FILE" else word for word in words), "--out", tmp_path / "none")

    assert code == 2
    assert "no run at" in said["error"]


@pytest.mark.parametrize(
    "words", [["update", "FILE"], ["decide", "FILE"], ["match", "--threshold", "6"], ["lookup", "--record", "1"]]
)
def test_a_run_another_method_built_is_refused(job: Job, built: Built, run: Path, words: list[str]) -> None:
    change(run, "UPDATE method SET fingerprint = 'another' WHERE TRUE")

    code, said = job(*(str(built.rest) if word == "FILE" else word for word in words), "--out", run)

    assert code == 2
    assert "changed since the run was built" in said["error"]
    assert "build" in said["fix"]


def test_an_update_from_python_refuses_a_run_another_method_built(
    population_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = DuckDB()
    nayose.build(engine, [population_file])
    monkeypatch.setattr(nayose, "fingerprint", lambda *_, **__: "another")

    with pytest.raises(method.InputError, match="changed since the run was built"):
        nayose.update(engine, [population_file])


def test_a_second_writer_is_told_to_try_again_later(job: Job, built: Built, run: Path) -> None:
    with (run / ".lock").open("w") as held:
        assert commands.locked(held)

        code, said = job("update", built.rest, "--out", run)

    assert code == 75
    assert said["severity"] == "WARNING"
    assert "another job" in said["error"]


def test_a_killed_writer_s_work_is_never_read(run: Path) -> None:
    """A writer killed after DuckDB checkpointed its copy leaves the copy's log, which DuckDB would replay."""
    new = run / f"{commands.RUN}.new"
    shutil.copyfile(run / commands.RUN, new)
    killed = (
        "import duckdb, os, sys; c = duckdb.connect(sys.argv[1]); c.execute('CREATE TABLE made AS SELECT 1 AS y'); "
        "c.execute('CHECKPOINT'); c.execute('INSERT INTO made SELECT 2'); os._exit(9)"
    )
    subprocess.run([sys.executable, "-c", killed, str(new)], check=False)
    assert Path(f"{new}.wal").is_file()

    with commands.writing(run) as engine:
        left = engine.con.execute("SELECT 1 FROM duckdb_tables() WHERE table_name = 'made'").fetchall()

    assert left == []


def test_a_writer_waits_until_the_run_is_closed(run: Path) -> None:
    """Windows refuses to replace a file that a program has open. Elsewhere the job has nothing to wait for."""
    reader = (run / commands.RUN).open("rb")
    closing = threading.Timer(0.5, reader.close)
    closing.start()

    with commands.writing(run) as engine:
        engine.con.execute("CREATE TABLE made AS SELECT 1 AS y")

    closing.join()
    assert query(run, "SELECT y FROM made") == [(1,)]


def test_a_finished_job_that_cannot_replace_the_run_keeps_its_work(run: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refused(_: Path, target: Path) -> Path:
        raise PermissionError(13, "Access is denied", str(target))

    monkeypatch.setattr(commands, "RENAME_WAIT", 0.0)
    monkeypatch.setattr(Path, "replace", refused)

    with pytest.raises(method.InputError, match="the job is done") as said, commands.writing(run) as engine:
        engine.con.execute("CREATE TABLE made AS SELECT 1 AS y")

    kept = run / f"{commands.RUN}.new"
    assert kept.name in said.value.fix
    assert duckdb.connect(str(kept), read_only=True).execute("SELECT y FROM made").fetchall() == [(1,)]
    assert query(run, "SELECT COUNT(*) FROM duckdb_tables() WHERE table_name = 'made'") == [(0,)]


# ---------- the progress line ----------


def test_the_time_left_is_the_weight_left_at_the_job_s_own_pace() -> None:
    """A statement's weight is its seconds the last time. Here a took 2 s, not 1: the machine is half as fast."""
    weights = {"a": 1.0, "b": 3.0}
    half, unsaid = 50.0, -1  # what DuckDB says of the running statement: half of it is done; nothing

    assert commands.estimate(weights, set(), "a", 0.5, 0.5, unsaid) == (0.0, None, False), "no pace yet"
    assert commands.estimate(weights, {"a"}, "b", 1.0, 3.0, unsaid) == pytest.approx((0.375, 5.0, False))
    assert commands.estimate(weights, {"a"}, "b", 3.0, 5.0, half) == pytest.approx((0.625, 3.0, False))
    assert commands.estimate(weights, {"a"}, "b", 10.0, 12.0, unsaid) == pytest.approx((0.9625, 0.0, True)), "past it"
    assert commands.estimate(weights, {"a", "b"}, None, 0.0, 8.0, unsaid) == (1.0, 0.0, False)


@pytest.mark.parametrize(("seconds", "shown"), [(9, "0:09"), (59.9, "0:59"), (754, "12:34"), (3725, "1:02:05")])
def test_a_time_is_shown_as_a_clock_s(seconds: float, shown: str) -> None:
    assert commands.clock(seconds) == shown


def test_the_line_is_drawn_in_a_terminal_and_cleared_when_the_job_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Terminal(io.StringIO):
        def isatty(self) -> bool:
            return True

    terminal = Terminal()
    monkeypatch.setattr(sys, "stderr", terminal)
    engine = DuckDB()

    with commands.Progress(tmp_path, "build", engine):
        for label in ("score.sql: listed", "report"):  # DuckDB is asked how far the first one is
            assert nayose.ON_STATEMENT is not None
            nayose.ON_STATEMENT(label)
            time.sleep(0.7)  # the line is drawn twice a second
            nayose.ON_STATEMENT(label, 0.7)

    drawn = terminal.getvalue()
    assert "so far |" in drawn
    assert "now: " in drawn
    assert drawn.endswith("\r")
    assert nayose.ON_STATEMENT is None


def test_each_statement_s_seconds_are_kept_for_the_next_line(tmp_path: Path) -> None:
    """A label that runs twice is two statements."""
    engine = DuckDB()

    with commands.Progress(tmp_path, "build", engine):
        for sql in ("CREATE OR REPLACE TABLE t AS SELECT 1 AS x", "INSERT INTO t SELECT 2"):
            nayose.run_statement(engine, sql, {}, "score.sql")

    kept = json.loads((tmp_path / "timings.json").read_text(encoding="utf-8"))
    assert kept.keys() == {"build"}
    assert kept["build"].keys() == {"score.sql: t", "score.sql: t #2"}


def test_a_job_is_done_though_its_seconds_can_be_neither_read_nor_kept(job: Job, built: Built, run: Path) -> None:
    """On Windows, another program may hold the file. Here a folder has its name."""
    (run / "timings.json").unlink()
    (run / "timings.json").mkdir()

    code, _ = job("update", built.rest, "--out", run)

    assert code == 0


# ---------- people's decisions, as a file gives them ----------


@pytest.fixture
def four_records() -> DuckDB:
    """Return a run of the records a, b, c and d, with no decision yet."""
    engine = DuckDB()
    engine.run("CREATE TABLE records AS SELECT * FROM UNNEST(['a', 'b', 'c', 'd']) AS id")
    nayose.decide(engine, [])
    return engine


def given(engine: DuckDB, path: Path, *rows: tuple[object, ...], columns: tuple[str, ...]) -> None:
    """Give a run a file of people's decisions."""
    pd.DataFrame(list(rows), columns=list(columns)).to_parquet(path, index=False)
    nayose.decide(engine, [path])


DECIDED = ("id_l", "id_r", "decision")


def test_a_decision_is_read_in_either_order_and_width_and_a_blank_one_is_none(
    four_records: DuckDB, tmp_path: Path
) -> None:
    rows = [("b", "a", "　Match "), ("c", "d", None), ("c", "d", "　")]

    given(four_records, tmp_path / "given.parquet", *rows, columns=DECIDED)

    assert four_records.rows("SELECT id_l, id_r, decision FROM decisions") == [("a", "b", "match")]
    assert four_records.rows("SELECT id, entity, resolved_by FROM gold ORDER BY id") == [
        ("a", "a", "review"),
        ("b", "a", "review"),
        ("c", "c", None),
        ("d", "d", None),
    ]


def test_a_decision_given_again_is_stored_once(four_records: DuckDB, tmp_path: Path) -> None:
    for _ in range(2):
        given(four_records, tmp_path / "given.parquet", ("a", "b", "match"), columns=DECIDED)

    assert four_records.value("SELECT COUNT(*) FROM decisions") == 1


def test_the_latest_decision_of_a_pair_stands(four_records: DuckDB, tmp_path: Path) -> None:
    for decision in ("match", "no_match"):
        given(four_records, tmp_path / "given.parquet", ("a", "b", decision), columns=DECIDED)

    assert four_records.rows("SELECT decision, latest FROM decisions ORDER BY round") == [
        ("match", False),
        ("no_match", True),
    ]
    assert four_records.value("SELECT COUNT(DISTINCT entity) FROM gold") == 4


@pytest.mark.parametrize(
    ("rows", "columns", "refused"),
    [
        ([("a", "b", "same")], DECIDED, "match or no_match, not same"),
        ([("a", "b", "match"), ("b", "a", "no_match")], DECIDED, "decided both ways"),
        ([("a", "151", "match")], DECIDED, "name no record"),
        ([("a", None, "match")], DECIDED, "lack an ID"),
        ([("a", "b", None)], DECIDED, "no row has a decision"),
        ([("a", "b")], ("id_l", "id_r"), "lack the columns"),
    ],
)
def test_a_file_with_a_mistake_is_refused_whole(
    four_records: DuckDB, tmp_path: Path, rows: list[tuple[object, ...]], columns: tuple[str, ...], refused: str
) -> None:
    with pytest.raises(Exception, match=refused):
        given(four_records, tmp_path / "given.parquet", *rows, columns=columns)

    assert four_records.rows("SELECT * FROM decisions") == []


# ---------- the docs ----------

DOCS = Path(__file__).resolve().parents[2] / "docs"
# a DuckDB type as BigQuery's: fit's notes is JSON on DuckDB, text on BigQuery
BIGQUERY_TYPE = {
    "VARCHAR": "STRING",
    "JSON": "STRING",
    "BIGINT": "INT64",
    "INTEGER": "INT64",
    "DOUBLE": "FLOAT64",
    "BOOLEAN": "BOOL",
}


def defined() -> dict[str, dict[str, str]]:
    """Return docs/data.md's table definitions: each table's columns, with the type their row gives them."""
    text = (DOCS / "data.md").read_text(encoding="utf-8")
    section = text.split("\n## The run's tables\n", 1)[1].split("\n## ", 1)[0]
    return {
        part.split("`", 1)[0]: {
            column: kind
            for cells, kind in re.findall(r"^\| ([^|]+) \| ([A-Z0-9]+) \|", part, re.M)
            for column in re.findall(r"`(\w+)`", cells)
        }
        for part in section.split("\n### `")[1:]
    }


def keys() -> dict[str, list[str]]:
    """Return the key docs/data.md's list of the run's tables gives each table: its columns, or none."""
    text = (DOCS / "data.md").read_text(encoding="utf-8")
    return {
        table: re.findall(r"`(\w+)`", key)
        for table, key in re.findall(r"^\| \[`(\w+)`\][^|]*\|[^|]+\|([^|]*)\|", text, re.M)
    }


def drawn() -> dict[str, dict[str, str]]:
    """Return the columns the design template's entity–relationship diagram gives each table, with their types."""
    text = (DOCS / "architecture.template.md").read_text(encoding="utf-8")
    diagram = text.split("\nerDiagram\n", 1)[1].split("```", 1)[0]
    return {
        table: {column: kind for kind, column in re.findall(r"^\s+(\w+) (\w+)", body, re.M)}
        for table, body in re.findall(r"^\s+(\w+) \{\n(.*?)\n\s+\}", diagram, re.M | re.S)
    }


def test_the_docs_give_each_table_of_a_run_its_columns(job: Job, built: Built, run: Path) -> None:
    """docs/data.md defines every table a run holds and the match table, column by column, set_aside's but the input's
    own, and no two rows of a table share its key; and the entity–relationship diagram names no column that isn't
    there."""
    _, said = job("match", "--out", run, "--threshold", method.config()["score"]["keep_from"])
    into = "'{}'".format(str(said["into"]).replace("'", "''"))
    engine = DuckDB(run / commands.RUN)
    try:
        names = engine.con.execute("SELECT table_name FROM information_schema.tables").fetchall()
        held = {table: engine.columns(table) for (table,) in names}
        held["matched"] = [row[:2] for row in engine.con.execute(f"DESCRIBE SELECT * FROM {into}").fetchall()]
        repeated = {
            table: engine.con.execute(
                f"SELECT COUNT(*) - COUNT(DISTINCT ({', '.join(key)})) FROM {into if table == 'matched' else table}"
            ).fetchall()[0][0]
            for table, key in keys().items()
            if key
        }
    finally:
        engine.close()
    given = {*pq.read_schema(built.first).names, *method.config()["input"]["columns"]}  # a column it lacks, read too
    run_s = {
        table: {column: BIGQUERY_TYPE[kind] for column, kind in columns if table != "set_aside" or column not in given}
        for table, columns in held.items()
    }

    assert defined() == run_s
    assert keys().keys() == run_s.keys()
    assert repeated == dict.fromkeys(repeated, 0)
    for table, columns in drawn().items():
        assert columns.items() <= run_s[table].items(), table
