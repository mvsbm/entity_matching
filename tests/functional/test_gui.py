"""The GUI of a run on a PC (nayose/gui.py): its calls over HTTP, as the page makes them, on 500 generated customers,
and the page's own words and script, run in V8 without a browser."""

import json
import re
import shutil
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from py_mini_racer import MiniRacer

import nayose.__main__ as commands
from nayose import gui, method
from nayose.engines import DuckDB

Json = dict[str, Any]


class Page(NamedTuple):
    """What the page in the browser does: it makes calls, and waits for a job to end."""

    server: gui.Gui

    def call(self, name: str, asked: Json, **headers: str) -> tuple[int, Json]:
        """Return a call's status and its answer."""
        url = f"http://127.0.0.1:{self.server.server_port}/api/{name}"
        given = {"X-Token": self.server.token} | {k.replace("_", "-"): v for k, v in headers.items()}
        try:
            with urllib.request.urlopen(urllib.request.Request(url, json.dumps(asked).encode(), given)) as answer:
                return answer.status, json.loads(answer.read())
        except urllib.error.HTTPError as refused:
            return refused.code, json.loads(refused.read())

    def ask(self, name: str, **asked: Any) -> Json:
        """Return a call's answer, which must be no refusal."""
        status, answer = self.call(name, asked)
        assert status == 200, answer
        return answer

    def ended(self) -> Json:
        """Return the page's state once no job runs."""
        for _ in range(600):
            state = self.ask("state")
            if state["job"] is None or state["job"]["result"] is not None:
                return state
            time.sleep(0.1)
        raise AssertionError("the job never ended")

    def listed(self, threshold: float = 3) -> list[Json]:
        """List the pairs from a threshold up, and return the first of them."""
        self.ask("list", threshold=threshold)
        self.ended()
        pairs: list[Json] = self.ask("pairs")["pairs"]
        return pairs

    def answer(self, pair: Json, decision: str | None, why: str | None = None) -> None:
        """Answer a pair."""
        self.ask("answer", id_l=pair["id_l"], id_r=pair["id_r"], decision=decision, why=why)


def served(out: Path, compute: list[str] | None = None) -> Page:
    """Return the page of a run folder, served until its server is closed."""
    server = gui.Gui(out, compute or [])
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return Page(server)


@pytest.fixture(scope="module")
def built(population_file: Path, tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Json]:
    """Return a run folder that the page built, and the page's state after it."""
    out = tmp_path_factory.mktemp("gui")
    page = served(out, ["threads=2"])
    page.ask("build", job="build", path=str(population_file))
    state = page.ended()
    page.server.shutdown()
    return out, state


@pytest.fixture
def page(built: tuple[Path, Json], tmp_path: Path) -> Iterator[Page]:
    """Return the page of a copy of the run."""
    shutil.copytree(built[0], tmp_path / "run")
    page = served(tmp_path / "run")
    yield page
    page.server.shutdown()
    page.server.server_close()


# ---------- the jobs ----------


def test_a_build_shows_its_stages_and_what_it_made(built: tuple[Path, Json], population_file: Path) -> None:
    _, state = built

    assert [x["stage"] for x in state["job"]["stages"]] == ["records", "fit", "score", "decide"]
    assert state["run"]["records"] == state["run"]["entities"] == pq.read_metadata(population_file).num_rows
    assert state["last"]["build"] > 0


def test_a_refused_job_gives_its_error_and_fix(page: Page) -> None:
    page.ask("build", job="update", path="no/such/file.parquet")

    result = page.ended()["job"]["result"]

    assert "no Parquet file there" in result["error"]
    assert result["fix"]


def test_a_job_that_stops_without_a_word_shows_its_last_lines() -> None:
    job = gui.Job([["no-such-job"]], lambda *_: None)

    job.thread.join()

    assert job.result
    assert "no-such-job" in job.result["error"]
    assert job.result["lines"]


def test_a_second_job_is_refused_while_one_runs(page: Page, population_file: Path) -> None:
    page.ask("build", job="build", path=str(population_file), again=True)

    status, refused = page.call("list", dict(threshold=3))

    assert status == 400
    assert "a job is running" in refused["error"]
    assert page.ended()["job"]["name"] == "build"


# ---------- the check of a file ----------


def test_the_check_of_a_file_reads_its_fields_as_a_build_would(page: Page, population_file: Path) -> None:
    checked = page.ask("check", path=f'"{population_file}"')  # as Explorer copies a path

    assert checked["records"] == checked["rows"] == checked["fields"]["id"]["filled"]
    assert checked["fields"]["person_name"]["example"]
    assert 0 < checked["fields"]["birth_date"]["filled"] < checked["rows"]
    assert "FULL_NAME_KANJI" in checked["unread"]


def test_the_check_of_a_wrong_file_finds_no_field_in_it(page: Page, tmp_path: Path) -> None:
    pq.write_table(pa.table({"CONT_ID": ["1", "1"], "KIND": ["a", "b"]}), tmp_path / "wrong.parquet")

    checked = page.ask("check", path=str(tmp_path / "wrong.parquet"))

    assert {f: x["filled"] for f, x in checked["fields"].items() if x["filled"]} == {"id": 2}
    assert checked["repeated"] == 1


def test_a_file_that_is_no_parquet_is_refused(page: Page, tmp_path: Path) -> None:
    (tmp_path / "text.parquet").write_text("no Parquet", encoding="utf-8")

    status, refused = page.call("check", dict(path=str(tmp_path / "text.parquet")))

    assert status == 400
    assert "can't be read" in refused["error"]


# ---------- the pairs and the answers ----------


def test_the_pairs_are_listed_best_first_beside_the_files_people_fill_in(page: Page) -> None:
    by_hand = page.server.out / "matched" / "points-3.parquet"
    by_hand.parent.mkdir(exist_ok=True)
    by_hand.write_bytes(b"filled in by hand")

    pairs = page.listed()

    assert [p["place"] for p in pairs] == list(range(1, len(pairs) + 1))
    assert [p["points"] for p in pairs] == sorted((p["points"] for p in pairs), reverse=True)
    assert by_hand.read_bytes() == b"filled in by hand"


def test_the_pairs_of_one_record_are_found(page: Page) -> None:
    record = page.listed()[4]["id_r"]

    found = page.ask("pairs", record=record)

    assert found["total"] == len(found["pairs"]) > 0
    assert all(record in (p["id_l"], p["id_r"]) for p in found["pairs"])


def test_an_answer_outlives_the_page_and_can_be_changed_and_removed(page: Page) -> None:
    first, second, *_ = page.listed()
    page.answer(first, "match")
    page.answer(first, "no_match", why="two brothers")
    page.answer(second, "match")
    page.answer(second, None)

    again = served(page.server.out)

    (kept,) = again.ask("state")["answers"]
    assert (kept["id_l"], kept["id_r"]) == (first["id_l"], first["id_r"])
    assert (kept["decision"], kept["why"]) == ("no_match", "two brothers")


def test_applied_answers_join_their_records_and_leave_the_list(page: Page) -> None:
    before = page.listed()
    page.answer(before[0], "match")
    page.answer(before[1], "no_match")

    page.ask("apply")

    state = page.ended()
    left = {(p["id_l"], p["id_r"]) for p in page.ask("pairs")["pairs"]}
    entity = page.ask("entity", record=before[0]["id_r"])
    assert state["job"]["result"]["decisions"] == 2
    assert state["answers"] == []
    assert not (page.server.out / gui.ANSWERS).exists()
    assert not left & {(p["id_l"], p["id_r"]) for p in before[:2]}
    assert {before[0]["id_l"], before[0]["id_r"]} <= {r["id"] for r in entity["records"]}


def test_a_pair_called_no_match_that_others_still_join_is_named(page: Page) -> None:
    a, b, c = sorted(p["id_l"] for p in page.listed()[:3])
    for left, right, decision in [(a, b, "match"), (b, c, "match"), (a, c, "no_match")]:
        page.answer(dict(id_l=left, id_r=right), decision)

    page.ask("apply")

    (conflict,) = page.ended()["run"]["conflicts"]
    assert (conflict["id_l"], conflict["id_r"], conflict["entity"]) == (a, c, a)


def test_an_answer_that_names_no_record_is_refused_and_the_others_stay(page: Page) -> None:
    page.answer(page.listed()[0], "match")
    page.answer(dict(id_l="nobody", id_r="nothing"), "match")

    page.ask("apply")

    refused = page.ended()
    assert "name no record of the run" in refused["job"]["result"]["error"]
    assert len(refused["answers"]) == 2


def test_a_list_older_than_the_run_is_called_stale(page: Page, population_file: Path) -> None:
    page.listed()
    fresh = page.ask("state")["listed"]["stale"]

    page.ask("build", job="build", path=str(population_file), again=True)

    assert not fresh
    assert page.ended()["listed"]["stale"]


@pytest.mark.parametrize(("threshold", "said"), [("-9", "the run keeps the pairs from"), ("x", "no number of points")])
def test_a_threshold_a_run_cannot_give_is_refused(page: Page, threshold: str, said: str) -> None:
    status, refused = page.call("list", dict(threshold=threshold))

    assert status == 400
    assert said in refused["error"]


# ---------- every value of a record ----------


def test_every_value_of_a_record_is_read_as_the_run_reads_the_first(tmp_path: Path) -> None:
    """One number written two ways is one value, and a dummy value of the run is none."""
    records = {
        "CONT_ID": ["1", "2", "3"],
        "PHONE_NUM": [["03-1234-5678", "0312345678", "0355550000", "0399999999"], ["0355550000"], ["0300000003"]],
        "CIF_ID": [["11111111"], None, None],
        "STD_ADDRESS": [None, ["東京都港区芝1-1", None, "大阪府大阪市北区梅田2-2"], None],
    }
    pq.write_table(pa.table(records), tmp_path / "in.parquet")

    held = gui.every_value([tmp_path / "in.parquet"], ["1", "2"], {("phone", "0399999999")})

    assert held.keys() == {"1", "2"}
    assert held["1"]["phone"] == ["0312345678", "0355550000"]
    assert held["1"]["customer_id"] == ["11111111"]
    assert held["2"]["address"] == ["東京都港区芝1-1", "大阪府大阪市北区梅田2-2"]


def test_the_values_come_from_the_run_s_file_and_a_run_without_one_takes_it(page: Page, population_file: Path) -> None:
    record = page.listed()[0]["id_l"]
    (page.server.out / "sources.json").unlink()
    without = page.ask("values", ids=[record])["values"]

    page.ask("source", path=str(population_file))

    assert without == {}
    assert page.ask("values", ids=[record])["values"][record]["phone"]
    assert page.ask("state")["sources"] == dict(files=[str(population_file.resolve())], missing=[])


def test_a_file_of_other_records_is_refused_as_the_run_s(page: Page, tmp_path: Path) -> None:
    pq.write_table(
        pa.table({"CONT_ID": ["none of them"], "STD_ADDRESS": ["東京都港区芝1-1"]}), tmp_path / "other.parquet"
    )

    status, refused = page.call("source", dict(path=str(tmp_path / "other.parquet")))

    assert status == 400
    assert "holds none of the run's records" in refused["error"]


def test_a_file_that_moved_is_missing(page: Page) -> None:
    (page.server.out / "sources.json").write_text('["/moved/away.parquet"]', encoding="utf-8")

    assert page.ask("state")["sources"]["missing"] == ["/moved/away.parquet"]
    assert page.ask("values", ids=["1"])["values"] == {}


# ---------- look up, and save ----------


def test_a_record_is_looked_up_by_its_id_or_its_values(page: Page) -> None:
    pair = page.listed()[0]

    by_id = page.ask("lookup", record=pair["id_l"], at_least=4)
    by_values = page.ask("lookup", values={"FULL_NAME_KANA": "ヤマダタロウ", "POST_CD": ""}, at_least=4)

    assert pair["id_r"] in {e["record"] for e in by_id["entities"]}
    assert by_values["record"]["person_name"] == "ヤマダタロウ"


def test_the_entities_are_saved_to_a_file(page: Page) -> None:
    page.answer(page.listed()[0], "match")
    page.ask("apply")
    entities = page.ended()["run"]["entities"]

    saved = page.ask("save")

    table = pq.read_table(saved["path"])
    assert table.column_names == ["id", "entity"]
    assert len(set(table["entity"].to_pylist())) == entities == table.num_rows - 1


# ---------- who may use it ----------


@pytest.mark.parametrize("headers", [{"X_Token": "guessed"}, {"Host": "example.com"}])
def test_a_request_without_the_token_or_from_elsewhere_is_refused(page: Page, headers: dict[str, str]) -> None:
    assert page.call("state", {}, **headers)[0] == 403


def test_a_second_gui_on_one_run_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with (tmp_path / ".gui.lock").open("w") as held:
        assert commands.locked(held)

        code = gui.main(["--out", str(tmp_path)])

    assert code == 75
    assert "another GUI is open" in capsys.readouterr().err


# ---------- the page itself ----------

WORDS, SCRIPT = re.findall(r"<script[^>]*>\n(.*?)</script>", gui.PAGE.read_text(encoding="utf-8"), re.S)


def evaluated(code: str) -> Any:
    """Return what a line of JavaScript gives after the page's words."""
    return json.loads(str(MiniRacer().eval(f"{WORDS}\nJSON.stringify({code})")))


def test_the_page_s_script_is_sound_and_writes_values_as_text_alone() -> None:
    """A record's value written as HTML could run as code, with the token in reach."""
    MiniRacer().eval(f"new Function({json.dumps(SCRIPT)})")

    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write", SCRIPT)


def test_the_page_has_words_for_every_level_of_the_model(page: Page) -> None:
    engine = DuckDB(page.server.out / commands.RUN, read_only=True)
    labels = engine.rows("SELECT comparison, label FROM model")
    engine.close()

    words = evaluated("WORDS")

    assert {(k, label) for k, levels in words.items() for label in levels} == set(labels)


@pytest.mark.parametrize(
    ("a", "b", "parts"),
    [
        ("ヤマダ", "ヤマタ", [["ヤマ", "ダ", ""], ["ヤマ", "タ", ""]]),
        ("1-7-17", "1-7-17 406", [["1-7-17", "", ""], ["1-7-17", " 406", ""]]),
        ("アアア", "アア", [["アア", "ア", ""], ["アア", "", ""]]),  # no character is shared twice
        ("A1", "B2", [["", "A1", ""], ["", "B2", ""]]),
    ],
)
def test_the_part_where_two_values_differ_is_marked(a: str, b: str, parts: list[list[str]]) -> None:
    assert evaluated(f"marked({json.dumps(a)}, {json.dumps(b)})") == parts


def test_a_value_that_both_records_hold_and_the_score_did_not_read_is_named() -> None:
    pair = dict(phone_l="1", phone_r="2", phone="else")
    left, right = dict(phone=["1", "3"]), dict(phone=["2", "3"])

    several = evaluated(f"several('phone', 'phone', {json.dumps(pair)}, {json.dumps(left)}, {json.dumps(right)})")
    scored = evaluated(
        f"several('phone', 'phone', {json.dumps(pair | dict(phone='another number'))}, {json.dumps(left)}, null)"
    )

    assert several == dict(others=[["3"], ["3"]], all=[["1", "3"], ["2", "3"]], both=["3"], unscored=True)
    assert (scored["both"], scored["unscored"]) == ([], False)


def test_a_pair_s_rows_and_the_rest_add_up_to_its_points(page: Page) -> None:
    """The rest is the prior, except where one name is on both records: that weighs by how rare the name is."""
    pairs = page.listed(method.config()["score"]["keep_from"])
    engine = DuckDB(page.server.out / commands.RUN, read_only=True)
    prior = engine.value("SELECT prior_bits FROM fit")
    engine.close()

    sums = evaluated(f"{json.dumps(pairs)}.map(sums)")

    assert [round(s["fields"] + s["rest"], 6) for s in sums] == [round(p["points"], 6) for p in pairs]
    others = [s["rest"] for s, p in zip(sums, pairs, strict=True) if p["name"] != "exact"]
    assert others == pytest.approx([prior] * len(others), abs=0.05)  # the bits shown are rounded to two places
