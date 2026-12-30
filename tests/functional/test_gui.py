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

from nayose import gui, method
from nayose.engines import DuckDB
from nayose.run_folder import RunFolder, locked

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

    def listed(self, threshold: float = 4) -> list[Json]:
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

    assert [x["stage"] for x in state["job"]["stages"]] == ["records", "model", "pairs", "entities"]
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

    status, refused = page.call("list", dict(threshold=4))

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

    assert {f: x["filled"] for f, x in checked["fields"].items() if x["filled"]} == {"id": 1}
    assert checked["repeated"] == 1


def test_the_check_of_a_file_counts_a_record_once_whatever_its_lists_hold(page: Page, tmp_path: Path) -> None:
    lists = {
        "CONT_ID": ["1", "2"],
        "PHONE_NUM": [["0311111111", "0322222222"], None],
        "CIF_ID": [[None, "11111111"], []],
    }
    pq.write_table(pa.table(lists), tmp_path / "lists.parquet")

    checked = page.ask("check", path=str(tmp_path / "lists.parquet"))

    assert (checked["rows"], checked["repeated"]) == (2, 0)
    assert checked["fields"]["phone"]["filled"] == checked["fields"]["customer_number"]["filled"] == 1


def test_a_file_that_is_no_parquet_is_refused(page: Page, tmp_path: Path) -> None:
    (tmp_path / "text.parquet").write_text("no Parquet", encoding="utf-8")

    status, refused = page.call("check", dict(path=str(tmp_path / "text.parquet")))

    assert status == 400
    assert "can't be read" in refused["error"]


# ---------- the pairs and the answers ----------


def test_the_pairs_are_listed_best_first_beside_the_files_people_fill_in(page: Page) -> None:
    by_hand = page.server.out / "matched" / "points-4.parquet"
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


def test_a_run_of_another_version_can_only_be_built_again(page: Page, population_file: Path) -> None:
    """Its tables may have other names, so the page reads none of them. People's decisions outlive the new build."""
    page.answer(page.listed()[0], "match")
    page.ask("apply")
    page.ended()
    engine = DuckDB(page.server.folder.run)
    for sql in (
        "UPDATE method SET fingerprint = 'another' WHERE TRUE",
        "ALTER TABLE scored_pairs RENAME TO scored",
        "ALTER TABLE entities RENAME TO gold",
    ):
        engine.con.execute(sql)
    engine.close()

    shown = page.ask("state")["run"]
    refused = [page.call(name, dict(record="1", at_least=4)) for name in ("entity", "entities", "lookup", "save")]
    page.ask("build", job="build", path=str(population_file), again=True)
    built = page.ended()["run"]

    assert shown == dict(records=built["records"], changed=method.CHANGED)
    assert [(status, "build the run again" in answer["fix"]) for status, answer in refused] == [(400, True)] * 4
    assert built["changed"] == ""
    assert built["entities"] == built["records"] - 1, "the decision is kept"


@pytest.mark.parametrize(("threshold", "said"), [("-9", "the run keeps the pairs from"), ("x", "no number of points")])
def test_a_threshold_a_run_cannot_give_is_refused(page: Page, threshold: str, said: str) -> None:
    status, refused = page.call("list", dict(threshold=threshold))

    assert status == 400
    assert said in refused["error"]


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


def shown(rows: list[Json]) -> dict[str, list[tuple[str, list[str]]]]:
    """Return what a record's rows of policies show: by title, each value with what stands under it."""
    return {row["title"]: [(x["text"], x["under"]) for x in row["values"]] for row in rows if row["values"]}


def test_a_policy_shows_once_with_its_periods_the_newest_first(page: Page, policies: Path) -> None:
    page.ask("source", path=f'"{policies}"')

    rows = shown(page.ask("policies", records=["1"])["records"]["1"])

    assert rows["Policy"] == [("", ["2025-04-01 –"]), ("AB1", ["2024-04-01 –", "2023-04-01 – 2024-04-01"])]


def test_a_product_shows_its_name_and_its_codes_in_words(page: Page, policies: Path) -> None:
    page.ask("source", path=str(policies))

    rows = shown(page.ask("policies", records=["1"])["records"]["1"])

    assert rows["Product"] == [("100001 自動車", ["active"]), ("100002", ["cancelled"])]
    assert rows["New or renewal"] == [("new", []), ("C", [])]  # a code without words, as it is


def test_a_claim_without_a_number_still_shows_its_date(page: Page, policies: Path) -> None:
    page.ask("source", path=str(policies))

    rows = shown(page.ask("policies", records=["2"])["records"]["2"])

    assert rows["Claim"] == [("", ["2024-07-02"])]
    assert "Product" not in rows


def test_a_record_without_policies_shows_none_and_an_unknown_one_is_left_out(page: Page, policies: Path) -> None:
    page.ask("source", path=str(policies))

    records = page.ask("policies", records=["3", "nobody"])["records"]

    assert {record: shown(rows) for record, rows in records.items()} == {"3": {}}


def test_a_policy_with_many_periods_counts_those_it_leaves_out(page: Page, tmp_path: Path) -> None:
    starts = [f"20{year}-04-01 00:00:00" for year in range(10, 18)]
    held = dict(CONT_ID=["1"], POLICY_NO=[["AB1"] * 8], INCEPTION_DATE=[starts])
    pq.write_table(pa.table(held), tmp_path / "periods.parquet")
    page.ask("source", path=str(tmp_path / "periods.parquet"))

    ((_, under),) = shown(page.ask("policies", records=["1"])["records"]["1"])["Policy"]

    assert (under[0], len(under), under[-1]) == ("2017-04-01 –", 6, "and 3 more")


def test_a_record_with_thousands_of_claims_is_shown_at_once(page: Page, tmp_path: Path) -> None:
    claims = dict(CONT_ID=["1"], CLAIM_NO=[["C1"] * 3000], LOSS_DT=[["2024-07-02 00:00:00"] * 3000])
    pq.write_table(pa.table(claims), tmp_path / "claims.parquet")
    page.ask("source", path=str(tmp_path / "claims.parquet"))
    began = time.monotonic()

    rows = shown(page.ask("policies", records=["1"])["records"]["1"])

    assert rows["Claim"] == [("C1", ["2024-07-02"])]
    assert time.monotonic() - began < 5  # it took 20 seconds while each value read config.toml anew


def test_a_file_that_is_no_parquet_gives_no_policies(page: Page, tmp_path: Path) -> None:
    (tmp_path / "text.parquet").write_text("no Parquet", encoding="utf-8")
    before = RunFolder(page.server.out).sources()

    status, refused = page.call("source", dict(path=str(tmp_path / "text.parquet")))

    assert status == 400
    assert "can't be read" in refused["error"]
    assert RunFolder(page.server.out).sources() == before


def test_a_code_that_both_records_hold_is_not_marked(page: Page, tmp_path: Path) -> None:
    """Two customers often have one product code by chance, so blue would say too much."""
    pq.write_table(pa.table(dict(CONT_ID=["1", "2"], PRODUCT_1_CD=[["4"], ["4"]])), tmp_path / "codes.parquet")
    page.ask("source", path=str(tmp_path / "codes.parquet"))

    rows = page.ask("policies", records=["1", "2"])["records"]["1"]

    assert [x["shared"] for row in rows for x in row["values"]] == [False]


def test_a_policy_that_both_records_hold_comes_first_however_many_they_hold(page: Page, tmp_path: Path) -> None:
    """A shared policy number among the ones that are only counted would hide what a person looks for."""
    many = dict(CONT_ID=["1", "2"], POLICY_NO=[[f"AB{n}" for n in range(8)], ["AB7"]])
    pq.write_table(pa.table(many), tmp_path / "many.parquet")
    page.ask("source", path=str(tmp_path / "many.parquet"))

    first = page.ask("policies", records=["1", "2"])["records"]["1"][0]

    assert first["values"][0] == dict(text="AB7", under=[], shared=True)
    assert (len(first["values"]), first["more"], first["values"][1]["shared"]) == (5, 3, False)


def test_a_record_is_read_from_the_first_file_that_holds_it(page: Page, policies: Path, tmp_path: Path) -> None:
    """An update leaves out a record that the run holds already, so its later copy isn't the run's."""
    later = tmp_path / "later.parquet"
    pq.write_table(pa.table({"CONT_ID": ["2", "4"], "POLICY_NO": [["new"], ["new"]]}), later)
    page.server.folder.keep_sources([policies, later], [])

    records = page.ask("policies", records=["2", "4"])["records"]

    assert [text for text, _ in shown(records["2"])["Policy"]] == ["AB1", "AB2"]
    assert shown(records["4"]) == {"Policy": [("new", [])]}


def test_a_build_says_which_file_its_records_came_from(built: tuple[Path, Json], population_file: Path) -> None:
    assert RunFolder(built[0]).sources() == [str(population_file.resolve())]


def test_an_update_adds_its_file_only_where_the_run_s_others_are_known(page: Page, tmp_path: Path) -> None:
    """A run of an earlier version doesn't say its files: the batch's alone would leave its other records without."""
    for batch in ("first", "second"):
        pq.write_table(
            pa.table({"CONT_ID": [batch], "FULL_NAME_KANA": ["ヤマダ タロウ"]}), tmp_path / f"{batch}.parquet"
        )
    page.ask("build", job="update", path=str(tmp_path / "first.parquet"))
    page.ended()
    known = RunFolder(page.server.out).sources()
    page.server.folder.origin.unlink()

    page.ask("build", job="update", path=str(tmp_path / "second.parquet"))

    page.ended()
    assert known[1:] == [str((tmp_path / "first.parquet").resolve())]
    assert page.ask("policies", records=["second"])["records"] is None


@pytest.mark.parametrize("lost", [True, False])
def test_a_file_that_is_gone_or_holds_no_policies_is_refused(page: Page, tmp_path: Path, lost: bool) -> None:
    file = tmp_path / "people.parquet"
    pq.write_table(pa.table({"CONT_ID": ["1"]}), file)
    page.server.folder.keep_sources([file], [])
    if lost:
        file.unlink()

    status, refused = page.call("policies", dict(records=["1"]))

    assert status == 400
    assert ("isn't there any more" if lost else "holds no policies") in refused["error"]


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
        assert locked(held)

        code = gui.main(["--out", str(tmp_path)])

    assert code == 75
    assert "another GUI is open" in capsys.readouterr().err


# ---------- the page itself ----------

WORDS, SCRIPT = re.findall(r"<script[^>]*>\n(.*?)</script>", gui.HTML.read_text(encoding="utf-8"), re.S)


def evaluated(code: str) -> Any:
    """Return what a line of JavaScript gives after the page's words."""
    return json.loads(str(MiniRacer().eval(f"{WORDS}\nJSON.stringify({code})")))


def test_the_page_s_script_is_sound_and_writes_values_as_text_alone() -> None:
    """A record's value written as HTML could run as code, with the token in reach."""
    MiniRacer().eval(f"new Function({json.dumps(SCRIPT)})")

    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write", SCRIPT)


def test_the_page_reads_the_evidence_of_each_comparison(page: Page) -> None:
    """It shows the run's own words, so a level that definitions.sql names anew needs no change of the page."""
    pairs = page.listed()

    read = evaluated(f"{json.dumps(pairs)}.map(evidence)")

    assert [" · ".join(f"{k}: {x['words']}" for k, x in said.items()) for said in read] == [
        re.sub(r" [+−][\d.]+(?= · |$)", "", pair["evidence"]) for pair in pairs
    ]
    assert {k for said in read for k in said} <= {k for *_, k in evaluated("ROWS.filter((row) => row[2])")}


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


def test_a_value_that_both_records_hold_is_shown_first() -> None:
    pair = dict(phone_l="1 | 3", phone_r="2 | 3", address_l="東京都 | 大阪府", address_r=None)

    phone, address = (evaluated(f"several('{field}', {json.dumps(pair)})") for field in ("phone", "address"))

    assert phone == dict(all=[["1", "3"], ["2", "3"]], both=["3"], top=["3", "3"], others=[["1"], ["2"]])
    assert address == dict(all=[["東京都", "大阪府"], []], both=[], top=["東京都", None], others=[["大阪府"], []])


def test_a_pair_s_rows_and_the_rest_add_up_to_its_points(page: Page) -> None:
    """The rest is the prior, except where one name is on both records, which weighs by how rare the name is, and where
    two people may share a home."""
    pairs = page.listed(method.config()["pairs"]["keep_from"])
    engine = DuckDB(page.server.folder.run, read_only=True)
    prior = engine.value("SELECT prior_bits FROM fit")
    engine.close()

    sums = evaluated(f"{json.dumps(pairs)}.map(sums)")

    assert [round(s["fields"] + s["rest"], 6) for s in sums] == [round(p["points"], 6) for p in pairs]
    folded = [s["rest"] for s, p in zip(sums, pairs, strict=True) if "name: the same but for" in p["evidence"]]
    assert folded
    assert folded == pytest.approx([prior] * len(folded), abs=0.3)  # the points shown are rounded to a tenth, six times
