"""The jobs (python -m nayose, nayose/__main__.py) as a machine runs them, each in a process of its own: a run built,
updated, matched, decided and looked up in its folder, each job's JSON and exit code (0; 2, a mistake people fix; 75,
another job is writing); a rebuild keeping people's decisions; report.txt; and people's decisions read and refused."""
import io
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import duckdb
import pandas as pd
import pytest
import sqlglot

import nayose
from nayose import em
from nayose.engines import DuckDB


def job(*words) -> tuple[int, dict]:  # python -m nayose WORDS: its exit code and what it printed
    done = subprocess.run([sys.executable, "-m", "nayose", *map(str, words)], capture_output=True, text=True, encoding="utf-8", timeout=600)
    return done.returncode, json.loads(done.stdout.strip().splitlines()[-1])


def test_a_run_is_built_updated_matched_decided_and_looked_up_in_its_folder(tmp_path, population):
    g = population
    half = len(g.df) // 2
    g.df.iloc[:half].to_parquet(tmp_path / "first.parquet", index=False)
    g.df.iloc[half:].to_parquet(tmp_path / "batch.parquet", index=False)
    run = tmp_path / "run"
    code, said = job("build", tmp_path / "first.parquet", "--out", run)
    built = (run / "report.txt").read_text(encoding="utf-8")
    assert code == 0 and said["records"] == half and (run / "run.duckdb").is_file() and "· build ·" in built
    assert "\nMISSED  (" in built and built.endswith("none yet: python -m nayose match --out RUN --threshold "
                                                    f"{nayose.config()['score']['keep_from']:g} --sample N lists N "
                                                    "pairs "
                                                    "across the bands for people to decide; python -m nayose "
                                                    "decide FILE --out RUN reads them back\n\n")  # REVIEWED: keep_from
    con = duckdb.connect(str(run / "run.duckdb"), read_only=True)
    fitted = con.execute("SELECT fitted FROM fit").fetchone()[0]
    con.close()
    model = sqlglot.parse_one((run / "bigquery_model.sql").read_text(encoding="utf-8"), read="bigquery")
    assert model.find(sqlglot.exp.Literal).this == fitted  # the build's model, for a BigQuery build (docs/console.md)
    assert job("build", tmp_path / "first.parquet", "--out", run)[0] == 2  # a folder that holds a run: refused without --overwrite
    code, said = job("update", tmp_path / "batch.parquet", "--out", run)
    told = (run / "report.txt").read_text(encoding="utf-8")
    assert code == 0 and said["added"] == len(g.df) - half and "· update of " in told
    assert "fit" not in said["steps"] and "build again" in told  # the build's model, and the run has grown past it
    timings = json.loads((run / "timings.json").read_text(encoding="utf-8"))  # each job's seconds: its next progress line's
    assert "fit.sql: learned" in timings["build"] and "report" in timings["update"] and "fit.sql: learned" not in timings["update"]
    assert job("update", tmp_path / "batch.parquet", "--out", run)[1]["added"] == 0  # given twice: nothing new, nothing written
    code, said = job("match", "--out", run, "--threshold", 6)
    table = pd.read_parquet(said["into"])
    assert code == 0 and said["pairs"] == len(table) > 0 and table["decision"].isna().all()
    assert job("match", "--out", run, "--threshold", -8)[0] == 2  # below keep_from: the run keeps no pair there
    code, said = job("match", "--out", run, "--threshold", 0, "--sample", 12)  # as many from each band of points
    sample = pd.read_parquet(said["into"])
    assert code == 0 and said["pairs"] == len(sample) <= 12 and sample["points"].ge(6).any() and sample["points"].lt(4).any()
    table.head(3).assign(decision="match")[["id_l", "id_r", "decision"]].to_parquet(tmp_path / "decided.parquet", index=False)
    code, said = job("decide", tmp_path / "decided.parquet", "--out", run)
    assert code == 0 and said["decisions"] == 3 and said["entities"] < len(g.df)
    reviewed = (run / "report.txt").read_text(encoding="utf-8")
    assert reviewed.startswith(told.partition("REVIEWED  (")[0]) and "match_share" in reviewed.partition("REVIEWED  (")[2]
    code, said = job("match", "--out", run, "--threshold", 6)  # again: no pair decided, nor any pair now one entity
    again, decided = pd.read_parquet(said["into"]), set(zip(table["id_l"].head(3), table["id_r"].head(3)))
    gold = DuckDB(run / "run.duckdb")
    entity = dict(gold.rows("SELECT id, entity FROM gold"))
    gold.close()
    assert code == 0 and 0 < len(again) < len(table) and not decided & set(zip(again["id_l"], again["id_r"]))
    assert all(entity[left] != entity[right] for left, right in zip(again["id_l"], again["id_r"]))
    older = DuckDB(run / "run.duckdb")  # as a run built before decisions named their round holds them: as batch
    older.con.execute("ALTER TABLE decisions RENAME COLUMN round TO batch")
    older.close()
    (run / "timings.json").unlink()
    (run / "timings.json").mkdir()  # timings it can neither read nor write (on Windows, a file another program holds)
    code, said = job("build", tmp_path / "first.parquet", "--out", run, "--overwrite")
    assert code == 0 and DuckDB(run / "run.duckdb").value("SELECT COUNT(round) FROM decisions") == 3  # people's decisions stay
    code, said = job("lookup", "--out", run, "--record", g.df["CONT_ID"].iloc[0])
    assert code == 0 and said["record"]["id"] == g.df["CONT_ID"].iloc[0] and "entities" in said
    assert job("lookup", "--out", run, "NOPE=1")[0] == 2 and job("lookup", "--out", tmp_path / "none", "--record", "1")[0] == 2
    other = DuckDB(run / "run.duckdb")  # a run another method built: every job after a build refuses it
    other.run("UPDATE method SET fingerprint = 'another'")
    other.close()
    for words in (["decide", tmp_path / "decided.parquet"], ["match", "--threshold", 6]):
        code, said = job(*words, "--out", run)
        assert code == 2 and "changed since the run was built" in said["error"] and "--overwrite" in said["fix"], words
    g.df.head(30).to_parquet(tmp_path / "few.parquet", index=False)
    code, said = job("build", tmp_path / "few.parquet", "--out", tmp_path / "few")
    assert code == 2 and "than chance gives" in said["error"] and not (tmp_path / "few" / "run.duckdb").exists()  # a fit refused: no run made


def test_the_progress_line_s_time_left_is_the_weight_left_at_the_job_s_own_pace():
    from nayose.__main__ import clock, estimate
    weights = {"a": 1.0, "b": 3.0}  # each statement's seconds the last time: this time a took 2, the machine half as fast
    assert estimate(weights, set(), "a", 0.5, 0.5, -1) == (0.0, None, False)  # nothing done yet: no pace
    assert estimate(weights, {"a"}, "b", 1.0, 3.0, -1) == pytest.approx((0.375, 5.0, False))  # b: 6 s at that pace
    assert estimate(weights, {"a"}, "b", 3.0, 5.0, 50.0) == pytest.approx((0.625, 3.0, False))  # DuckDB: half, as long again
    assert estimate(weights, {"a"}, "b", 10.0, 12.0, -1) == pytest.approx((0.9625, 0.0, True))  # b 4 s past its 6: said
    assert estimate(weights, {"a", "b"}, None, 0.0, 8.0, -1) == (1.0, 0.0, False) and clock(3725) == "1:02:05"


def test_the_progress_line_is_drawn_in_a_terminal_and_cleared_when_the_job_ends(tmp_path, monkeypatch):
    from nayose.__main__ import Progress  # a test's stderr is no terminal (CI's on Windows neither): this one says it is
    class Terminal(io.StringIO):
        def isatty(self) -> bool:
            return True
    monkeypatch.setattr(sys, "stderr", Terminal())
    engine = DuckDB()
    with Progress(tmp_path, "build", engine):
        nayose.run_statement(engine, "CREATE TABLE t AS SELECT 1 AS x", {}, None, "score.sql")
        for label in ("score.sql: listed", "report"):  # DuckDB asked how far the first is, from the drawing thread
            nayose.ON_STATEMENT(label)
            time.sleep(0.7)
            nayose.ON_STATEMENT(label, 0.7)
    drawn = sys.stderr.getvalue()
    assert "so far |" in drawn and "now: " in drawn and drawn.endswith("\r") and nayose.ON_STATEMENT is None
    assert json.loads((tmp_path / "timings.json").read_text(encoding="utf-8"))["build"].keys() == {
        "score.sql: t", "score.sql: listed", "report"}


def test_a_second_writer_is_told_to_try_again_later(tmp_path, population):
    population.df.to_parquet(tmp_path / "in.parquet", index=False)
    run = tmp_path / "run"
    assert job("build", tmp_path / "in.parquet", "--out", run)[0] == 0
    from nayose.__main__ import locked
    with open(run / ".lock", "w") as held:
        assert locked(held)
        code, said = job("update", tmp_path / "in.parquet", "--out", run)
    assert code == 75 and said["severity"] == "WARNING" and "another job" in said["error"]
    from nayose.__main__ import RUN, writing
    new = run / f"{RUN}.new"  # a writer killed after DuckDB checkpointed its copy: the copy's log outlives it
    shutil.copyfile(run / RUN, new)
    subprocess.run([sys.executable, "-c", f"import duckdb, os; c = duckdb.connect({str(new)!r}); c.execute('CREATE "
                    "TABLE made AS SELECT 1 AS y'); c.execute('CHECKPOINT'); c.execute('INSERT INTO made SELECT 2'); "
                    "os._exit(9)"], check=False)
    assert Path(f"{new}.wal").is_file()
    with writing(run) as engine:  # the next writer's copy is the run alone, none of the killed writer's log
        assert not engine.con.execute("SELECT 1 FROM duckdb_tables() WHERE table_name = 'made'").fetchall()


def test_people_s_decisions_are_read_in_either_order_and_any_width_of_space_once_each_and_refused_where_they_name_nothing(tmp_path):
    engine = DuckDB()
    engine.run("CREATE TABLE records AS SELECT * FROM UNNEST(['a', 'b', 'c', 'd']) AS id")
    nayose.decide(engine, [])

    def given(rows: list[tuple], columns: tuple = ("id_l", "id_r", "decision")) -> int:  # the decisions stored after
        pd.DataFrame(rows, columns=list(columns)).to_parquet(tmp_path / "given.parquet", index=False)
        nayose.decide(engine, [tmp_path / "given.parquet"])
        return engine.value("SELECT COUNT(*) FROM decisions")

    assert given([("b", "a", "　Match "), ("c", "d", None), ("c", "d", "　")]) == 1  # a blank decision skips its row
    assert engine.rows("SELECT id, entity, resolved_by FROM gold ORDER BY id") == [("a", "a", "review"), ("b", "a", "review"), ("c", "c", None), ("d", "d", None)]
    assert given([("a", "b", "match")]) == 1  # given again: nothing new
    assert given([("a", "b", "no_match")]) == 2 and engine.value("SELECT COUNT(DISTINCT entity) FROM gold") == 4  # the latest stands
    for rows, columns, refused in [([("a", "b", "same")], None, "match or no_match, not same"),
                                   ([("a", "b", "match"), ("b", "a", "no_match")], None, "decided both ways"),
                                   ([("a", "151", "match")], None, "name no record"),
                                   ([("a", None, "match")], None, "lack an ID"),
                                   ([("a", "b", None)], None, "no row has a decision"),
                                   ([("a", "b")], ("id_l", "id_r"), "lack the columns")]:
        with pytest.raises(Exception, match=refused):
            given(rows, columns or ("id_l", "id_r", "decision"))
    assert engine.value("SELECT COUNT(*) FROM decisions") == 2  # a refused table stores nothing


def test_an_update_is_refused_once_the_method_its_values_or_the_mapping_changed_since_the_build(tmp_path, population, monkeypatch):
    population.df.to_parquet(tmp_path / "in.parquet", index=False)
    engine = DuckDB()
    nayose.build(engine, [tmp_path / "in.parquet"])
    monkeypatch.setattr(nayose, "fingerprint", lambda *a, **k: "another")
    with pytest.raises(nayose.InputError, match="changed since the run was built"):
        nayose.update(engine, [tmp_path / "in.parquet"])


def test_a_build_s_report_shows_what_helps_make_keys_and_the_matches_they_miss_as_counts_alone(tmp_path, population):
    from nayose import reporting
    population.df.to_parquet(tmp_path / "in.parquet", index=False)
    engine, c = DuckDB(), nayose.config()
    nayose.build(engine, [tmp_path / "in.parquet"])
    sections = reporting.report_keys(engine, c)
    text = "\n".join(line for section in sections for line in section)
    heads = [section[0].split("  (")[0] for section in sections]
    assert heads == ["FILLED TOGETHER", "SHAPES", "KEYS", "TRIAL KEYS", "MISSED", "DIFFERENCES", "CONFUSED"]
    matches = engine.value("SELECT COUNT(*) FROM scored WHERE rule IS NOT NULL OR (points >= 6 AND named)")
    assert f"  matches ({min(matches, reporting.READ):,} pairs)" in text and "can go together, losing no match: " in text
    values = {str(v) for v in population.df.stack().unique() if len(str(v)) > 3}
    assert not [v for v in values if v in text]  # no record's value shown
    engine.run("DELETE FROM every_key WHERE id IN (SELECT id_l FROM scored WHERE points >= 6 AND named ORDER BY id_l LIMIT 5)")
    engine.run("DELETE FROM scored WHERE points >= 6 AND named")  # the run's matches gone, some records' keys too: all missed
    text = "\n".join(reporting.report_missed(engine, 10_000, 6.0))
    found, lost, keyed = engine.rows("SELECT (SELECT COUNT(*) FROM probe), COUNT(*), COUNT(CASE WHEN keyed THEN 1 END) "
                                     "FROM missed_pairs")[0]
    assert found == lost > keyed > 0 and f"the run listed 0; a key holds {keyed:,}" in text
    text = "\n".join(reporting.report_trials(engine, c, 10_000, 6.0))  # a generator config.toml leaves out is tried
    trials = list(reporting.TRIALS)
    new = engine.value("SELECT COUNT(DISTINCT (l, r)) FROM trial_pairs WHERE points >= 6 AND named AND NOT kept")
    assert trials and all(f"\n  {name} " in text for name in trials) and new > 0
    assert reporting.difference("サトウ", "サトオ", "サトウ", "サトオ") == ("1 replaced, end", ("ウ", "オ"))
    assert reporting.difference("ガク", "カク", "カク", "カク")[0] == "same once folded" and reporting.shape("03-1234 ｱ") == "D2-D4_ｋ"


def test_a_build_runs_on_a_file_where_a_compared_field_is_never_filled(tmp_path, population):
    df = population.df.copy()
    df[["BIRTH_DATE", "CIF_ID"]] = None  # no record has them: their comparisons have nothing to count, so are sampled
    df.to_parquet(tmp_path / "in.parquet", index=False)
    engine = DuckDB()
    nayose.build(engine, [tmp_path / "in.parquet"])
    assert engine.value("SELECT COUNT(*) FROM gold") == len(df)
    bits = dict(engine.rows("SELECT comparison, MAX(ABS(bits)) FROM model WHERE comparison IN ('birth', 'cif') GROUP BY 1"))
    assert bits == {"birth": 0.0, "cif": 0.0}  # learned nothing about them: every level weighs nothing


@pytest.fixture(scope="module")
def made_again(tmp_path_factory, population) -> tuple:
    """A run built on half the population, two of its records sharing the phone 4321, then updated with the rest and
    70 records more of that phone, which makes it a placeholder: the two are made again. Returns the run, the folder
    of its files (all.parquet: every record) and the two records' IDs."""
    df, tmp = population.df, tmp_path_factory.mktemp("made_again")
    first, rest = df.iloc[: len(df) // 2].copy(), df.iloc[len(df) // 2:].copy()
    first.loc[first.index[:2], "PHONE_NUM_4"] = "4321"
    many = df.head(70).assign(CONT_ID=[f"9{i:09d}" for i in range(70)], PHONE_NUM_4="4321", CIF_ID=None)
    first.to_parquet(tmp / "first.parquet", index=False)
    pd.concat([rest, many]).to_parquet(tmp / "batch.parquet", index=False)
    pd.concat([first, rest, many]).to_parquet(tmp / "all.parquet", index=False)
    updated = DuckDB()
    nayose.build(updated, [tmp / "first.parquet"])
    nayose.update(updated, [tmp / "batch.parquet"])
    return updated, tmp, list(first["CONT_ID"].head(2))


def test_an_update_leaves_the_key_index_a_build_of_the_same_records_makes(made_again, monkeypatch):
    updated, tmp, two = made_again
    planned = {g for (g,) in updated.rows("SELECT g FROM planned_keys")}  # the half's build kept these: the index's
    monkeypatch.setattr(em, "plan", lambda given: json.dumps(dict(
        kept=[k for k in json.loads(given)["generators"] if k["g"] in planned])))  # so the whole's build keeps them too
    built = DuckDB()
    nayose.build(built, [tmp / "all.parquet"])
    remade = updated.value("SELECT COUNT(*) FROM records WHERE id IN UNNEST(@ids) AND phone IS NULL", {"ids": two})
    index = lambda engine: {t: engine.con.execute(f"SELECT * FROM {t} ORDER BY ALL").fetchall()
                            for t in ("every_key", "rule_keys")}
    assert remade == 2 and index(updated) == index(built)
    used = {g for (g,) in updated.rows("SELECT g FROM generators WHERE used")}  # the update's: it made only those keys
    assert used == planned and len(planned) < len(nayose.config()["score"]["generators"])  # the build left some out


def test_a_small_update_reads_only_its_keys_buckets_of_the_index_and_scores_the_same(made_again, tmp_path, monkeypatch):
    _, tmp, _ = made_again
    pd.read_parquet(tmp / "batch.parquet").head(3).to_parquet(tmp_path / "batch.parquet", index=False)
    given, scored = {}, {}
    for name in ("duckdb", "bigquery"):  # bigquery: the statements BigQuery runs, here on DuckDB
        engine = DuckDB()
        nayose.build(engine, [tmp / "first.parquet"])
        run = engine.run
        monkeypatch.setattr(engine, "name", name)
        monkeypatch.setattr(engine, "run", lambda sql, values=None: (
            given.setdefault(name, {}).update({k: v for k, v in (values or {}).items() if "buckets" in k}),
            run(sql, values))[1])
        nayose.update(engine, [tmp_path / "batch.parquet"])
        scored[name] = engine.con.execute("SELECT * FROM scored ORDER BY ALL").fetchall()
        assert engine.value("SELECT MIN(bucket) >= 0 AND MAX(bucket) < 4000 FROM every_key")  # the partitions' range
    assert given["duckdb"] == {"key_buckets": [-1], "rule_buckets": [-1]}  # the index whole: DuckDB skips no partition
    assert all(0 < len(b) < 4000 and min(b) >= 0 for b in given["bigquery"].values()) and len(given["bigquery"]) == 2
    assert scored["duckdb"] == scored["bigquery"] != []


@pytest.mark.parametrize("keys, whole", [(0, True), (100, False), (40_000, True)])
def test_an_update_reads_the_index_by_bucket_only_where_that_bills_less(keys, whole):
    engine = DuckDB()
    nayose.stage(engine, "functions")
    sets = [m for sql in nayose.statements(nayose.stage_text(nayose.SQL / "score.sql")) if (m := nayose.SETS.match(sql))]
    assert [m["name"] for m in sets] == ["rule_buckets", "key_buckets"]
    for m, made in zip(sets, ("made_rule_keys", "made_keys")):
        engine.run(f"CREATE TEMP TABLE {made} AS SELECT 0 AS g, CAST(x AS STRING) AS key, CAST(x AS STRING) AS id "
                   f"FROM UNNEST(GENERATE_ARRAY(1, {keys})) AS x")
        held = {b for (b,) in engine.rows(f"SELECT DISTINCT bucket_of(key) FROM {made}")}
        assert set(engine.value(f"SELECT {m['query']}")) == ({-1} if whole else held)


def test_each_scored_pair_has_the_levels_its_records_give_now_a_record_made_again_s_too(made_again):
    updated, _, two = made_again
    pairs = updated.frame("SELECT s.*, name_level(x, y, name_score(x, y)) AS now_name, gamma_company(x, y) AS now_company, "
                          "gamma_address(x, y) AS now_address, gamma_phone(x, y) AS now_phone, gamma_cif(x, y) AS now_cif, "
                          "gamma_birth(x, y) AS now_birth "
                          "FROM scored AS s JOIN compared AS x ON x.id = s.id_l JOIN compared AS y ON y.id = s.id_r")
    theirs = pairs[pairs["id_l"].isin(two) | pairs["id_r"].isin(two)]
    assert len(theirs) and set(theirs["gamma_phone"]) == {-1}  # the placeholder phone is missing from each of their pairs
    levels = ["name", "company", "address", "phone", "cif", "birth"]
    assert not pairs.duplicated(["id_l", "id_r"]).any()  # each pair once, though scored again
    assert (pairs[[f"gamma_{c}" for c in levels]].to_numpy() == pairs[[f"now_{c}" for c in levels]].to_numpy()).all()
