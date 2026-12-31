"""The GUI of a run on a PC (nayose/gui.py, session.py): its API over HTTP, as the page asks it, on 500 generated
customers. The page itself is checked where it is built: its types by tsc, and what it shows by web/m3.ts."""

import json
import os
import queue
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zlib
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import urlencode, urlsplit

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import uvicorn
from pydantic import TypeAdapter

from nayose import gui, policies as shown_policies, session
from nayose.engines import DuckDB
from nayose.run_folder import RunFolder, locked
from scripts import generate

Json = dict[str, Any]
ROOT = Path(__file__).resolve().parents[2]
TOKEN = "the-token-of-the-link"


class Page(NamedTuple):
    """What the page in the browser does: it asks the API, and waits for a job to end."""

    session: session.Session
    server: uvicorn.Server
    port: int

    def call(self, route: str, body: Json | None = None, headers: Json | None = None, **asked: Any) -> tuple[int, Any]:
        """Return the status of a request and its answer: a POST where it has a body."""
        url = f"http://127.0.0.1:{self.port}/api/{route}?{urlencode(asked, doseq=True)}"
        data = None if body is None else json.dumps(body).encode()
        given = {"X-Token": TOKEN, "Content-Type": "application/json"} | (headers or {})
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data, given)) as answer:
                return answer.status, json.loads(answer.read())
        except urllib.error.HTTPError as refused:
            return refused.code, json.loads(refused.read())

    def get(self, route: str, **asked: Any) -> Any:
        """Return the answer of a GET, which must be no refusal."""
        status, answer = self.call(route, **asked)
        assert status == 200, answer
        return answer

    def post(self, route: str, **body: Any) -> Any:
        """Return the answer of a POST, which must be no refusal."""
        status, answer = self.call(route, body)
        assert status == 200, answer
        return answer

    def ended(self) -> Json:
        """Return where everything stands once no job works."""
        for _ in range(600):
            state: Json = self.get("state")
            if state["job"] is None or not state["job"]["works"]:
                return state
            time.sleep(0.1)
        raise AssertionError("the job never ended")

    def listed(self, threshold: float = 4) -> list[Json]:
        """List the pairs from a threshold up, and return the first five of them, as a person sees each."""
        self.post("match", threshold=threshold)
        self.ended()
        total = int(self.get("pairs")["total"])
        return [self.get("pair", place=place) for place in range(1, min(total, 5) + 1)]

    def answer(self, pair: Json, decision: str | None, why: str = "") -> None:
        """Answer a pair."""
        left, right = pair["records"]
        self.post("answer", id_l=left["id"], id_r=right["id"], decision=decision, why=why)

    def close(self) -> None:
        """Stop the server."""
        self.server.should_exit = True


def served(out: Path, compute: list[str] | None = None) -> Page:
    """Return the page of a run folder, served until it is closed."""
    opened, listening = session.Session(out, compute or []), socket.create_server(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(gui.served(opened, TOKEN), log_level="warning"))
    threading.Thread(target=server.run, args=([listening],), daemon=True).start()
    return Page(opened, server, listening.getsockname()[1])


def ids(pair: Json) -> list[str]:
    """Return the IDs of a pair's two records."""
    return [record["id"] for record in pair["records"]]


@pytest.fixture(scope="module")
def built(population_file: Path, tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Json]:
    """Return a run folder that the page built, and where everything stood after it."""
    out = tmp_path_factory.mktemp("gui")
    page = served(out, ["threads=2"])
    page.post("build", path=str(population_file))
    state = page.ended()
    page.close()
    return out, state


@pytest.fixture
def page(built: tuple[Path, Json], tmp_path: Path) -> Iterator[Page]:
    """Return the page of a copy of the run."""
    shutil.copytree(built[0], tmp_path / "run")
    page = served(tmp_path / "run")
    yield page
    page.close()


# ---------- the jobs ----------


def test_a_build_shows_its_stages_and_what_it_made(built: tuple[Path, Json], page: Page, population_file: Path) -> None:
    job, records = built[1]["job"], pq.read_metadata(population_file).num_rows

    figures = page.get("figures")

    assert [x["title"] for x in job["stages"] if x["seconds"] is not None] == list(gui.STAGES.values())
    assert job["said"].startswith("The run is built")
    assert job["last"] > 0
    assert figures["records"] == figures["entities"] == records


def test_a_refused_job_gives_its_error_and_fix(page: Page) -> None:
    page.post("update", path="no/such/file.parquet")

    problem = page.ended()["job"]["problem"]

    assert "no Parquet file there" in problem["error"]
    assert problem["fix"]


def test_a_job_that_stops_without_a_word_shows_its_last_lines() -> None:
    job = session.Job([["no-such-job"]], lambda *_: None)

    job.thread.join()

    assert job.result
    assert "no-such-job" in job.result["error"]
    assert job.result["lines"]


def test_a_second_job_is_refused_while_one_runs(page: Page, population_file: Path) -> None:
    page.post("build", path=str(population_file))

    status, refused = page.call("match", dict(threshold=4))

    assert status == 400
    assert "a job is running" in refused["error"]
    assert page.ended()["job"]["name"] == "build"


def test_a_job_whose_outcome_cannot_be_kept_is_over_and_says_so() -> None:
    """The page waits for a job to end, and takes no other until then."""

    def fails(command: str, said: Json) -> None:
        raise PermissionError("another program holds the file")

    job = session.Job([["--help"]], fails)

    job.thread.join()

    assert job.result
    assert job.result["error"] == "PermissionError: another program holds the file"


def test_a_job_that_is_stopped_starts_no_further_command() -> None:
    started: queue.Queue[session.Job] = queue.Queue()
    done: list[str] = []

    def stops(command: str, said: Json) -> None:
        done.append(command)
        started.get().stop()

    job = session.Job([["--help"], ["--version"]], stops)
    started.put(job)

    job.thread.join()

    assert done == ["--help"]
    assert job.result == dict(error="the job was stopped", fix="The run is as it was.")


@pytest.mark.skipif(sys.platform == "win32", reason="only a console can send Ctrl+C there")
def test_ctrl_c_stops_the_gui_and_the_job_that_works(built: tuple[Path, Json], tmp_path: Path) -> None:
    shutil.copytree(built[0], tmp_path / "run")
    before = (tmp_path / "run" / "run.duckdb").stat().st_mtime_ns
    command = [sys.executable, "-u", "-m", "nayose.gui", "--out", str(tmp_path / "run")]
    said = tmp_path / "said.txt"
    with said.open("w") as terminal:
        opened = subprocess.Popen(command, stdout=terminal, stderr=terminal, env=os.environ | dict(BROWSER="true"))
    while not (found := re.search(r"http\S+", said.read_text(encoding="utf-8"))):
        time.sleep(0.05)
    link = urlsplit(found[0])
    asked = dict(path=str(built[1]["sources"][0]))
    given = {"X-Token": link.query.removeprefix("token="), "Content-Type": "application/json"}
    call = urllib.request.Request(f"http://{link.netloc}/api/build", json.dumps(asked).encode(), given)
    with urllib.request.urlopen(call) as answer:
        works = json.loads(answer.read())["job"]["works"]

    opened.send_signal(signal.SIGINT)

    assert works
    assert opened.wait(20) == 0
    assert said.read_text(encoding="utf-8").splitlines()[1:] == ["Ctrl+C stops the GUI, and a job that is running."]
    assert (tmp_path / "run" / "run.duckdb").stat().st_mtime_ns == before


# ---------- the check of a file ----------


def test_the_check_of_a_file_reads_its_fields_as_a_build_would(page: Page, population_file: Path) -> None:
    checked = page.get("check", path=f'"{population_file}"')  # as Explorer copies a path

    fields = {field["name"]: field for field in checked["fields"]}
    assert checked["name"] == population_file.name
    assert checked["records"] == pq.read_metadata(population_file).num_rows
    assert checked["good"] == ["Every row has an ID", "No ID comes twice"]
    assert fields["Name"]["note"]
    assert 0 < fields["Birth date"]["count"] < fields["Record ID"]["count"] == 1
    assert "FULL_NAME_KANJI" in checked["unread"]
    assert checked["usable"]


def test_the_check_of_a_wrong_file_finds_no_field_in_it(page: Page, tmp_path: Path) -> None:
    pq.write_table(pa.table({"CONT_ID": ["1", "1"], "KIND": ["a", "b"]}), tmp_path / "wrong.parquet")

    checked = page.get("check", path=str(tmp_path / "wrong.parquet"))

    assert [field["name"] for field in checked["fields"] if field["count"]] == ["Record ID"]
    assert "1 row repeats an ID" in checked["warnings"]
    assert not checked["usable"]


def test_the_check_of_a_file_counts_a_record_once_whatever_its_lists_hold(page: Page, tmp_path: Path) -> None:
    lists = {
        "CONT_ID": ["1", "2"],
        "PHONE_NUM": [["0311111111", "0322222222"], None],
        "CIF_ID": [[None, "11111111"], []],
    }
    pq.write_table(pa.table(lists), tmp_path / "lists.parquet")

    checked = page.get("check", path=str(tmp_path / "lists.parquet"))

    assert "No ID comes twice" in checked["good"]
    assert {f["name"]: f["count"] for f in checked["fields"] if 0 < f["count"] < 1} == {
        "Phone": 0.5,
        "Customer number": 0.5,
    }


def test_a_file_that_is_no_parquet_is_refused(page: Page, tmp_path: Path) -> None:
    (tmp_path / "text.parquet").write_text("no Parquet", encoding="utf-8")

    status, refused = page.call("check", path=str(tmp_path / "text.parquet"))

    assert status == 400
    assert "can't be read" in refused["error"]


# ---------- the pairs and the answers ----------


def test_the_pairs_are_listed_best_first_beside_the_files_people_fill_in(page: Page) -> None:
    by_hand = page.session.out / "matched" / "points-4.parquet"
    by_hand.parent.mkdir(exist_ok=True)
    by_hand.write_bytes(b"filled in by hand")
    page.listed()

    pairs = page.get("pairs")["rows"]

    assert [p["place"] for p in pairs] == list(range(1, len(pairs) + 1))
    assert [p["points"] for p in pairs] == sorted((p["points"] for p in pairs), reverse=True)
    assert by_hand.read_bytes() == b"filled in by hand"


def test_a_page_of_the_list_starts_where_it_is_asked_to(page: Page) -> None:
    page.listed()

    whole, rest = page.get("pairs"), page.get("pairs", start=3)

    assert rest["total"] == whole["total"]
    assert rest["rows"] == whole["rows"][3:]


def test_the_pairs_of_one_record_are_found(page: Page) -> None:
    pair = page.listed()[4]

    found = page.get("pairs", record=ids(pair)[1])

    assert found["total"] == len(found["rows"]) > 0
    assert pair["place"] in [p["place"] for p in found["rows"]]


def test_a_pair_names_the_places_beside_it_in_the_list_and_among_one_record_s_pairs(page: Page) -> None:
    """The page goes to them after an answer, so a wrong one would skip pairs, or show some twice."""
    page.listed()
    total = page.get("pairs")["total"]
    listed = page.session.pairs()["pairs"]
    ((twice, _),) = Counter(record for p in listed for record in (p["id_l"], p["id_r"])).most_common(1)
    held = [p["place"] for p in page.get("pairs", record=twice)["rows"]]

    first, last = page.get("pair", place=1), page.get("pair", place=total)
    alone = [page.get("pair", place=place, record=twice) for place in held]

    assert (first["before"], first["after"], first["total"]) == (None, 2, total)
    assert (last["before"], last["after"]) == (total - 1, None)
    assert len(held) > 1
    assert [p["after"] for p in alone] == [*held[1:], None]
    assert [p["before"] for p in alone] == [None, *held[:-1]]


def test_a_place_past_the_end_of_the_list_is_refused(page: Page) -> None:
    page.listed()

    status, refused = page.call("pair", place=10_000)

    assert (status, refused["error"]) == (400, "there is no pair 10000")


def test_an_answer_outlives_the_page_and_can_be_changed_and_removed(page: Page) -> None:
    first, second, *_ = page.listed()
    page.answer(first, "match")
    page.answer(first, "no_match", why="two brothers")
    page.answer(second, "match")
    page.answer(second, None)

    again = served(page.session.out)

    (kept,) = again.get("answers")
    again.close()
    assert [kept["id_l"], kept["id_r"]] == ids(first)
    assert (kept["decision"], kept["why"]) == ("no_match", "two brothers")


def test_an_answer_shows_on_its_pair_and_in_the_list(page: Page) -> None:
    first = page.listed()[0]

    page.answer(first, "no_match", why="two brothers")

    shown = page.get("pair", place=1)
    assert (shown["decision"], shown["why"]) == ("no_match", "two brothers")
    assert [p["decision"] for p in page.get("pairs")["rows"][:2]] == ["no_match", None]


def test_answers_given_at_once_are_all_kept(page: Page) -> None:
    pairs = page.listed()

    with ThreadPoolExecutor(len(pairs)) as people:
        list(people.map(lambda pair: page.answer(pair, "match"), pairs))

    kept = pq.read_table(page.session.out / session.ANSWERS).to_pylist()
    assert sorted((x["id_l"], x["id_r"]) for x in kept) == sorted((*ids(pair),) for pair in pairs)


def test_an_answer_that_cannot_be_written_is_refused_and_shows_nowhere(
    page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The decide job reads the file, so an answer that only the page held would be lost when it is applied."""
    first, second, *_ = page.listed()
    page.answer(first, "match")

    def full(*_: object) -> None:
        raise OSError("no space left on the disk")

    monkeypatch.setattr(session, "put_in_place", full)
    left, right = ids(second)
    status, refused = page.call("answer", dict(id_l=left, id_r=right, decision="match"))

    assert (status, refused["error"]) == (500, "OSError: no space left on the disk")
    assert [[x["id_l"], x["id_r"]] for x in page.get("answers")] == [ids(first)]


def test_applied_answers_join_their_records_and_leave_the_list(page: Page) -> None:
    first, second, *_ = page.listed()
    page.answer(first, "match")
    page.answer(second, "no_match")

    page.post("decide")

    state = page.ended()
    left = [ids(page.get("pair", place=p["place"])) for p in page.get("pairs")["rows"]]
    entity = page.get("entity", record=ids(first)[1])
    assert state["job"]["said"].startswith("2 answers applied")
    assert state["answers"] == 0
    assert not (page.session.out / session.ANSWERS).exists()
    assert ids(first) not in left
    assert ids(second) not in left
    assert set(ids(first)) <= {r["id"] for r in entity["records"]}


def test_a_pair_called_no_match_that_others_still_join_is_named(page: Page) -> None:
    a, b, c = sorted(ids(p)[0] for p in page.listed()[:3])
    for left, right, decision in [(a, b, "match"), (b, c, "match"), (a, c, "no_match")]:
        page.answer(dict(records=[dict(id=left), dict(id=right)]), decision)

    page.post("decide")

    state = page.ended()
    (conflict,) = page.get("figures")["conflicts"]
    assert state["conflicts"] == 1
    assert (conflict["record"], conflict["about"]) == (a, f"{a} and {c}")


def test_an_answer_that_names_no_record_is_refused_and_the_others_stay(page: Page) -> None:
    page.answer(page.listed()[0], "match")
    page.answer(dict(records=[dict(id="nobody"), dict(id="nothing")]), "match")

    page.post("decide")

    refused = page.ended()
    assert "name no record of the run" in refused["job"]["problem"]["error"]
    assert refused["answers"] == 2


def test_a_list_older_than_the_run_is_called_stale(page: Page, population_file: Path) -> None:
    page.listed()
    fresh = page.get("state")["pairs"]

    page.post("build", path=str(population_file))

    assert fresh == "ready"
    assert page.ended()["pairs"] == "stale"


def test_a_run_of_another_version_can_only_be_built_again(page: Page, population_file: Path) -> None:
    """Its tables may have other names, so the page reads none of them. People's decisions outlive the new build."""
    page.answer(page.listed()[0], "match")
    page.post("decide")
    page.ended()
    engine = DuckDB(page.session.folder.run)
    for sql in (
        "UPDATE method SET fingerprint = 'another' WHERE TRUE",
        "ALTER TABLE scored_pairs RENAME TO scored",
        "ALTER TABLE entities RENAME TO gold",
    ):
        engine.con.execute(sql)
    engine.close()

    shown = page.get("state")["run"]
    refused = [page.call("entity", record="1"), page.call("entities"), page.call("figures")]
    refused += [page.call("matches", dict(record="1")), page.call("save", {})]
    page.post("build", path=str(population_file))
    state, figures = page.ended(), page.get("figures")

    assert shown == "outdated"
    assert [(status, "build the run again" in answer["fix"]) for status, answer in refused] == [(400, True)] * 5
    assert state["run"] == "ready"
    assert figures["entities"] == figures["records"] - 1, "the decision is kept"


@pytest.mark.parametrize(
    ("threshold", "said"),
    [(-9, "the run keeps the pairs from"), ("x", "threshold: Input should be a valid number"), (1e999, "threshold: ")],
)
def test_a_threshold_a_run_cannot_give_is_refused(page: Page, threshold: Any, said: str) -> None:
    status, refused = page.call("match", dict(threshold=threshold))

    assert status == 400
    assert said in refused["error"]


# ---------- the evidence ----------


def test_a_pair_shows_the_evidence_of_each_comparison_in_the_run_s_own_words(page: Page) -> None:
    """A level that definitions.sql names anew needs no change of the page."""
    page.listed()
    pairs = page.session.pairs()["pairs"]

    said = [gui.evidence(pair["evidence"]) for pair in pairs]

    assert [" · ".join(f"{k}: {words}" for k, (words, _) in one.items()) for one in said] == [
        re.sub(r" [+−][\d.]+(?= · |$)", "", pair["evidence"]) for pair in pairs
    ]
    assert {k for one in said for k in one} <= {comparison for _, comparison in gui.FIELDS.values()}


def test_a_pair_s_fields_and_the_rest_add_up_to_its_points(page: Page) -> None:
    """The rest is the prior, except where one name is on both records, which weighs by how rare the name is, and where
    two people may share a home."""
    page.listed()
    pairs = page.session.pairs()["pairs"]
    engine = DuckDB(page.session.folder.run, read_only=True)
    prior = engine.value("SELECT prior_bits FROM fit")
    engine.close()

    shown = [gui.pair_of(pair, {}, len(pairs)) for pair in pairs]

    assert [round(sum(f.points or 0 for f in p.fields) + p.rest, 6) for p in shown] == [
        round(p.points, 6) for p in shown
    ]
    folded = [p.rest for p, pair in zip(shown, pairs, strict=True) if "name: the same but for" in pair["evidence"]]
    assert folded
    assert folded == pytest.approx([prior] * len(folded), abs=0.3)  # the points shown are rounded to a tenth, six times


@pytest.mark.parametrize(
    ("a", "b", "marked"),
    [
        ("ヤマダ", "ヤマタ", ("ヤマ[ダ]", "ヤマ[タ]")),
        ("1-7-17", "1-7-17 406", ("1-7-17", "1-7-17[ 406]")),
        ("アアア", "アア", ("アア[ア]", "アア")),  # no character is shared twice
        ("A1", "B2", ("", "")),  # simply different
        ("ヤマダ", "ヤマダ", ("", "")),
    ],
)
def test_the_part_where_two_values_differ_is_marked(a: str, b: str, marked: tuple[str, str]) -> None:
    cut = gui.pieces(a, b)

    assert tuple("".join(f"[{p.text}]" if p.differs else p.text for p in side) for side in cut) == marked


@pytest.mark.parametrize(
    ("lists", "shown"),
    [
        ([["1", "3"], ["2", "3"]], [[("3", True), ("1", False)], [("3", True), ("2", False)]]),
        ([["東京都", "大阪府"], []], [[("東京都", False), ("大阪府", False)], []]),
    ],
)
def test_a_value_that_both_records_hold_is_shown_first(lists: list[list[str]], shown: list[Any]) -> None:
    field = gui.side_by_side("Phone", lists)

    assert [[(value.text, value.shared) for value in one.values] for one in field.held] == shown


# ---------- the policies ----------


@pytest.fixture
def policies(tmp_path: Path) -> Path:
    """Return a file of three records: one from a policy, one from a claim on the same policy, and one of neither."""
    held = {
        "CONT_ID": ["1", "2", "3"],
        "POLICY_NO": [["AB1", "AB1", "AB1", None], ["AB1", "AB2"], None],
        "INCEPTION_DATE": [
            [f"{y}-04-01 00:00:00" for y in (2023, 2024, 2024, 2025)],
            ["2024-04-01 00:00:00", None],
            None,
        ],
        "EXPIRATION_DATE": [["2024-04-01 00:00:00", None, None, None], [None, None], None],
        "PROD_TP_CD": [["100001", "100002"], None, None],
        "STRUCTURE_NM_2LNG": [["自動車", "-"], None, None],
        "CONTRACT_ST_TP_CD": [["AC", "XX"], None, None],
        "NEW_RENEW": [["N", "C"], None, None],
        "LOSS_DT": [None, ["2024-07-02 00:00:00"], None],
    }
    pq.write_table(pa.table(held), tmp_path / "policies.parquet")
    return tmp_path / "policies.parquet"


def shown(fields: list[Json], record: int = 0) -> dict[str, list[tuple[str, list[str]]]]:
    """Return what a record of those asked for shows: by title, each value with what stands under it."""
    held = {field["title"]: field["held"][record]["values"] for field in fields}
    return {title: [(x["text"], x["under"]) for x in values] for title, values in held.items() if values}


def test_a_policy_shows_once_with_its_periods_the_newest_first(page: Page, policies: Path) -> None:
    page.post("source", path=f'"{policies}"')

    rows = shown(page.get("policies", records="1"))

    assert rows["Policy"] == [("", ["2025-04-01 –"]), ("AB1", ["2024-04-01 –", "2023-04-01 – 2024-04-01"])]


def test_a_product_shows_its_name_and_its_codes_in_words(page: Page, policies: Path) -> None:
    page.post("source", path=str(policies))

    rows = shown(page.get("policies", records="1"))

    assert rows["Product"] == [("100001 自動車", ["active"]), ("100002", ["cancelled"])]
    assert rows["New or renewal"] == [("new", []), ("C", [])]  # a code without words, as it is


def test_a_claim_without_a_number_still_shows_its_date(page: Page, policies: Path) -> None:
    page.post("source", path=str(policies))

    rows = shown(page.get("policies", records="2"))

    assert rows["Claim"] == [("", ["2024-07-02"])]
    assert "Product" not in rows


@pytest.mark.parametrize("records", [["3"], ["nobody"], ["3", "nobody"]])
def test_a_record_without_policies_and_an_unknown_one_show_none(page: Page, policies: Path, records: list[str]) -> None:
    page.post("source", path=str(policies))

    assert page.get("policies", records=records) == []


def test_a_record_without_policies_leaves_its_place_empty_beside_one_with_some(page: Page, policies: Path) -> None:
    page.post("source", path=str(policies))

    fields = page.get("policies", records=["nobody", "2", "3"])

    assert [shown(fields, record) != {} for record in range(3)] == [False, True, False]


def test_a_policy_with_many_periods_counts_those_it_leaves_out(page: Page, tmp_path: Path) -> None:
    starts = [f"20{year}-04-01 00:00:00" for year in range(10, 18)]
    held = dict(CONT_ID=["1"], POLICY_NO=[["AB1"] * 8], INCEPTION_DATE=[starts])
    pq.write_table(pa.table(held), tmp_path / "periods.parquet")
    page.post("source", path=str(tmp_path / "periods.parquet"))

    ((_, under),) = shown(page.get("policies", records="1"))["Policy"]

    assert (under[0], len(under), under[-1]) == ("2017-04-01 –", 6, "and 3 more")


def test_a_record_with_thousands_of_claims_is_shown_at_once(page: Page, tmp_path: Path) -> None:
    claims = dict(CONT_ID=["1"], CLAIM_NO=[["C1"] * 3000], LOSS_DT=[["2024-07-02 00:00:00"] * 3000])
    pq.write_table(pa.table(claims), tmp_path / "claims.parquet")
    page.post("source", path=str(tmp_path / "claims.parquet"))
    began = time.monotonic()

    rows = shown(page.get("policies", records="1"))

    assert rows["Claim"] == [("C1", ["2024-07-02"])]
    assert time.monotonic() - began < 5  # it took 20 seconds while each value read config.toml anew


def test_a_file_that_is_no_parquet_gives_no_policies(page: Page, tmp_path: Path) -> None:
    (tmp_path / "text.parquet").write_text("no Parquet", encoding="utf-8")
    before = RunFolder(page.session.out).sources()

    status, refused = page.call("source", dict(path=str(tmp_path / "text.parquet")))

    assert status == 400
    assert "can't be read" in refused["error"]
    assert RunFolder(page.session.out).sources() == before


def test_a_code_that_both_records_hold_is_not_marked(page: Page, tmp_path: Path) -> None:
    """Two customers often have one product code by chance, so blue would say too much."""
    pq.write_table(pa.table(dict(CONT_ID=["1", "2"], PRODUCT_1_CD=[["4"], ["4"]])), tmp_path / "codes.parquet")
    page.post("source", path=str(tmp_path / "codes.parquet"))

    fields = page.get("policies", records=["1", "2"])

    assert [x["shared"] for field in fields for held in field["held"] for x in held["values"]] == [False, False]


def test_a_policy_that_both_records_hold_comes_first_however_many_they_hold(page: Page, tmp_path: Path) -> None:
    """A shared policy number among the ones that are only counted would hide what a person looks for."""
    many = dict(CONT_ID=["1", "2"], POLICY_NO=[[f"AB{n}" for n in range(8)], ["AB7"]])
    pq.write_table(pa.table(many), tmp_path / "many.parquet")
    page.post("source", path=str(tmp_path / "many.parquet"))

    first = page.get("policies", records=["1", "2"])[0]["held"][0]

    assert first["values"][0] == dict(text="AB7", under=[], shared=True, pieces=[])
    assert (len(first["values"]), first["more"], first["values"][1]["shared"]) == (5, 3, False)


def test_a_record_is_read_from_the_first_file_that_holds_it(page: Page, policies: Path, tmp_path: Path) -> None:
    """An update leaves out a record that the run holds already, so its later copy isn't the run's."""
    later = tmp_path / "later.parquet"
    pq.write_table(pa.table({"CONT_ID": ["2", "4"], "POLICY_NO": [["new"], ["new"]]}), later)
    page.session.folder.keep_sources([policies, later], [])

    fields = page.get("policies", records=["2", "4"])

    assert [text for text, _ in shown(fields)["Policy"]] == ["AB1", "AB2"]
    assert shown(fields, 1) == {"Policy": [("new", [])]}


def test_a_build_says_which_file_its_records_came_from(built: tuple[Path, Json], population_file: Path) -> None:
    assert RunFolder(built[0]).sources() == [str(population_file.resolve())]


def test_an_update_adds_its_file_only_where_the_run_s_others_are_known(page: Page, tmp_path: Path) -> None:
    """A run of an earlier version doesn't say its files: the batch's alone would leave its other records without."""
    for batch in ("first", "second"):
        pq.write_table(
            pa.table({"CONT_ID": [batch], "FULL_NAME_KANA": ["ヤマダ タロウ"]}), tmp_path / f"{batch}.parquet"
        )
    page.post("update", path=str(tmp_path / "first.parquet"))
    page.ended()
    known = RunFolder(page.session.out).sources()
    page.session.folder.origin.unlink()

    page.post("update", path=str(tmp_path / "second.parquet"))

    page.ended()
    assert known[1:] == [str((tmp_path / "first.parquet").resolve())]
    assert "doesn't say which file" in page.call("policies", records="second")[1]["error"]


@pytest.mark.parametrize("lost", [True, False])
def test_a_file_that_is_gone_or_holds_no_policies_is_refused(page: Page, tmp_path: Path, lost: bool) -> None:
    file = tmp_path / "people.parquet"
    pq.write_table(pa.table({"CONT_ID": ["1"]}), file)
    page.session.folder.keep_sources([file], [])
    if lost:
        file.unlink()

    status, refused = page.call("policies", records="1")

    assert status == 400
    assert ("isn't there any more" if lost else "holds no policies") in refused["error"]


# ---------- look up, and save ----------


def test_a_record_is_looked_up_by_its_id_or_its_values(page: Page) -> None:
    left, right = page.listed()[0]["records"]

    by_id = page.post("matches", record=left["id"])
    by_values = page.post("matches", typed={"FULL_NAME_KANA": right["name"], "POST_CD": ""}, at_least=-20)

    assert right["id"] in {e["record"] for e in by_id}
    assert left["id"] not in {e["record"] for e in by_id}, "its own entity is no other that it could join"
    assert right["id"] in {e["record"] for e in by_values}


def test_the_largest_entities_come_first(page: Page) -> None:
    a, b, c = (ids(p) for p in page.listed()[:3])
    for left, right in [a, b, c, (a[0], b[0])]:
        page.answer(dict(records=[dict(id=left), dict(id=right)]), "match")
    page.post("decide")
    page.ended()

    found = page.get("entities")

    sizes = [entity["records"] for entity in found["rows"]]
    assert found["total"] == len(sizes)
    assert sizes == sorted(sizes, reverse=True)
    assert sizes[0] == len({*a, *b})


def test_the_entities_are_saved_to_a_file(page: Page) -> None:
    page.answer(page.listed()[0], "match")
    page.post("decide")
    page.ended()

    saved = page.post("save")

    table = pq.read_table(page.session.out / session.SAVED)
    assert f"{table.num_rows} records" in saved["said"]
    assert table.column_names == ["id", "entity"]
    assert len(set(table["entity"].to_pylist())) == page.get("figures")["entities"] == table.num_rows - 1


# ---------- who may use it ----------


@pytest.mark.parametrize("headers", [{"X-Token": "guessed"}, {"X-Token": ""}, {"Host": "example.com"}])
def test_a_request_without_the_token_or_from_elsewhere_is_refused(page: Page, headers: dict[str, str]) -> None:
    assert page.call("state", headers=headers)[0] == 403


def test_the_link_opens_the_page_and_nothing_stores_it(page: Page) -> None:
    with urllib.request.urlopen(f"http://127.0.0.1:{page.port}/?token={TOKEN}") as answer:
        shown, stored = answer.read().decode(), answer.headers["Cache-Control"]

    assert shown == gui.PAGE.read_text(encoding="utf-8")
    assert stored == "no-store"


def test_a_second_gui_on_one_run_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with (tmp_path / ".gui.lock").open("w") as held:
        assert locked(held)

        code = gui.main(["--out", str(tmp_path)])

    assert code == 75
    assert "another GUI is open" in capsys.readouterr().err


# ---------- the page itself ----------


def test_the_page_writes_values_as_text_alone() -> None:
    """A record's value written as HTML could run as code, with the token in reach."""
    written = [path.name for path in (ROOT / "web" / "src").iterdir() if "HTML = " in path.read_text(encoding="utf-8")]

    assert written == []
    assert not any("InnerHTML" in path.read_text(encoding="utf-8") for path in (ROOT / "web" / "src").iterdir())


SAMPLE = ROOT / "web" / "sample.json"
PARTS: Json = {  # what the sample holds of each route's answers
    "state": gui.State,
    "figures": gui.Figures,
    "report": gui.Report,
    "check": gui.Checked,
    "pairs": list[gui.PairRow],
    "pair": list[gui.Pair],
    "entities": list[gui.EntityRow],
    "entity": dict[str, gui.Entity],
    "matches": dict[str, list[gui.Match]],
    "policies": dict[str, list[gui.Field]],
    "typed": dict[str, str],
    "found": list[gui.Match],
}


def test_the_sample_holds_answers_that_the_api_could_give(tmp_path: Path) -> None:
    """web/m3.ts opens the page with these answers and no server, so a field that they lack would go unseen there."""
    if os.environ.get("NAYOSE_RECORD"):
        SAMPLE.write_text(recorded_sample(tmp_path), encoding="utf-8")

    sample = json.loads(SAMPLE.read_text(encoding="utf-8"))

    assert sample.keys() == PARTS.keys()
    for name, kind in PARTS.items():
        part: TypeAdapter[Any] = TypeAdapter(kind)
        assert part.dump_python(part.validate_python(sample[name]), mode="json") == sample[name], name


def recorded_sample(folder: Path) -> str:
    """Return what the API answers about 260 generated customers, some of them joined already."""
    records = pa.Table.from_pandas(generate.population(entities=260).df, preserve_index=False)
    pq.write_table(with_policies(records), folder / "customers.parquet")
    page = served(folder / "run")
    page.post("build", path=str(folder / "customers.parquet"))
    page.ended()
    page.listed()
    for place in range(1, 13):
        page.answer(page.get("pair", place=place), "match")
    page.post("decide")
    page.ended()
    pairs = page.get("pairs")["rows"]
    shown = [page.get("pair", place=p["place"]) for p in pairs]
    entities = page.get("entities")["rows"]
    opened = dict.fromkeys([*(e["record"] for e in entities), *(record for p in shown for record in ids(p))])
    entity = {record: page.get("entity", record=record) for record in opened}
    groups = dict.fromkeys(",".join(ids(x)) for x in [*shown, *entity.values()])
    known = {field["title"]: field["held"][0]["values"] for field in shown[1]["fields"]}
    columns = {"Name": "FULL_NAME_KANA", "Phone": "PHONE_NUM", "Birth date": "BIRTH_DT"}
    typed = {column: known[title][0]["text"] for title, column in columns.items() if known.get(title)}
    kept = dict(
        state=page.get("state") | dict(folder="", sources=[], job=None),
        figures=page.get("figures"),
        report=dict(text=re.sub(r"\npython .*", "", page.get("report")["text"])),  # not which machine recorded it
        check=page.get("check", path=str(folder / "customers.parquet")),
        pairs=pairs,
        pair=shown,
        entities=entities,
        entity=entity,
        matches={record: page.post("matches", record=record) for record in opened},
        policies={group: page.get("policies", records=group.split(",")) for group in groups},
        typed=typed,
        found=page.post("matches", typed=typed),
    )
    page.close()
    return json.dumps(kept, ensure_ascii=False, separators=(",", ":")) + "\n"


def with_policies(records: pa.Table) -> pa.Table:
    """Return records with made-up policies and claims. Those of one birth date share a policy."""
    held: dict[str, list[Any]] = {column: [] for column in shown_policies.columns_read()}
    for n, birth in enumerate(records["BIRTH_DT"].to_pylist()):
        year, number = 2022 + n % 3, f"{zlib.crc32(str(birth or n).encode()) % 10**7:07}"
        periods = [f"{year + later}-04-01 00:00:00" for later in range(3)]
        row = dict(POLICY_NO=[f"A{number}"] * 2, INCEPTION_DATE=periods[:2], EXPIRATION_DATE=periods[1:])
        if n % 3:
            row |= dict(CLAIM_NO=[f"C{n:07}"], LOSS_DT=[f"{year}-09-{1 + n % 28:02} 00:00:00"], PRODUCT_1_CD=["4"])
        else:
            row |= dict(
                PROD_TP_CD=["110203"], STRUCTURE_NM_2LNG=["家庭用総合自動車"], CONTRACT_ST_TP_CD=["AC"], NEW_RENEW=["R"]
            )
        for column, values in held.items():
            values.append(row.get(column))
    for column, values in held.items():
        records = records.append_column(column, pa.array(values, pa.list_(pa.string())))
    return records
