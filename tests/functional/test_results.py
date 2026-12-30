"""Every job's tables on the generated customers, held to the recorded results: each table's digest, its rows in order.

A change that moves one is a change of results. Say so in its pull request, and record them anew (check_recorded).
deploy/bigquery_check.py runs the same jobs on BigQuery, and compares the same tables."""

import json
from pathlib import Path

import pandas as pd

from nayose import method
from nayose.engines import DuckDB
from nayose.lookup import lookup
from nayose.run import Run
from scripts.estimate_cost import run_procedure
from scripts.generate import Generated
from tests.helpers import TABLES, check_recorded, digest, short_hash

OPEN_PAIRS = "SELECT * FROM open_pairs ORDER BY points DESC, id_l, id_r"  # the order the job's file has


def tables_after(engine: DuckDB, job: str) -> dict[str, str]:
    """Return the digest of each of the run's tables, by "job.table"."""
    return {f"{job}.{table}": digest(engine.frame(sql)) for table, sql in TABLES.items()}


def answer(engine: DuckDB, record: str | None = None, **values: str) -> str:
    """Return the hash of a lookup's answer, for a stored record or for values typed in."""
    said = lookup(Run(engine), record=record) if record else lookup(Run(engine), values=values)
    return short_hash(json.dumps(said, ensure_ascii=False, sort_keys=True))


def file_of(folder: Path, name: str, records: pd.DataFrame) -> Path:
    """Write records as a Parquet file of the folder, and return its path."""
    path = folder / f"{name}.parquet"
    records.to_parquet(path, index=False)
    return path


def crowds(customers: pd.DataFrame) -> pd.DataFrame:
    """Return two crowds of 70 records, each of which is one big block of a key: 70 people of one given name and
    postcode, whose block the gate skips, and 70 of one name, whose block it lists."""
    named = customers[customers["FULL_NAME_KANA"].notna()]
    people = named.iloc[:70].assign(
        CONT_ID=[f"9{i:09d}" for i in range(70)], GIVEN_NAME_KANA="タロウ", POST_CD="1000005"
    )
    namesakes = named.iloc[70:140].assign(
        CONT_ID=[f"8{i:09d}" for i in range(70)],
        FULL_NAME_KANA="ヤマダ ハナコ",
        GIVEN_NAME_KANA="ハナコ",
        POST_CD="1500001",
        CIF_ID=["80000001", "80000002"] * 35,
    )
    return pd.concat([people, namesakes])


def halves(customers: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return a first batch and a second one, which makes a dummy value of a phone two of the first's records hold."""
    half = len(customers) // 2
    first, rest = customers.iloc[:half].copy(), customers.iloc[half:]
    first.loc[first.index[:2], "PHONE_NUM_4"] = "4321"
    many = customers.head(70).assign(CONT_ID=[f"9{i:09d}" for i in range(70)], PHONE_NUM_4="4321", CIF_ID=None)
    return first, pd.concat([rest, many])


def test_a_build_its_matches_and_its_decisions_are_as_recorded(population: Generated, tmp_path: Path) -> None:
    """People decide twice: first as the points say, then the other way for a third of the pairs."""
    engine = DuckDB()
    Run(engine).build([file_of(tmp_path, "in", pd.concat([population.df, crowds(population.df)]))])
    got = tables_after(engine, "build")

    Run(engine).match(6.0)
    got["match"] = digest(engine.frame(OPEN_PAIRS))

    by_points = engine.frame(
        "SELECT id_l, id_r, CASE WHEN rule IS NOT NULL OR points >= 12 THEN 'match' ELSE 'no_match' END AS decision "
        "FROM open_pairs ORDER BY points DESC, id_l, id_r"
    )
    other = by_points["decision"].map({"match": "no_match", "no_match": "match"})
    changed = by_points.assign(decision=by_points["decision"].where(by_points.index % 3 > 0, other))
    for i, decisions in enumerate([by_points, changed]):
        Run(engine).decide([file_of(tmp_path, "decided", decisions)])
        got[f"decide{i}.entities"] = digest(engine.frame(TABLES["entities"]))

    Run(engine).match(4.0)  # lower: every pair from 6 up is decided, and a match lists no decided pair
    got["match_again"] = digest(engine.frame(OPEN_PAIRS))
    got["lookup.listed_crowd"] = answer(engine, FULL_NAME_KANA="ヤマダ ハナコ", POST_CD="1500001")
    got["lookup.one_of_the_crowd"] = answer(engine, record="8000000000")

    check_recorded("build_match_decide", got)


def test_an_update_and_its_lookups_are_as_recorded(population: Generated, tmp_path: Path) -> None:
    """Then two small updates: three records again by other IDs, and one that fills only its name."""
    customers = population.df
    first, batch = halves(customers)
    engine = DuckDB()
    Run(engine).build([file_of(tmp_path, "first", first)])
    Run(engine).update([file_of(tmp_path, "batch", batch)])
    got = tables_after(engine, "update")

    for record in customers["CONT_ID"].sample(5, random_state=3):
        got[f"lookup.{record}"] = answer(engine, record=record)
    name, postcode = (first[column].dropna().iloc[0] for column in ("FULL_NAME_KANA", "POST_CD"))
    got["lookup.name_and_phone"] = answer(engine, FULL_NAME_KANA=name, PHONE_NUM_4="1234")
    got["lookup.postcode"] = answer(engine, POST_CD=postcode)

    again = customers.head(3).assign(CONT_ID=[f"7{i:09d}" for i in range(3)])
    others = [column for column in customers.columns if column not in ("CONT_ID", "FULL_NAME_KANA")]
    nameless = customers.head(1).assign(CONT_ID="6000000000", FULL_NAME_KANA="ヌヌヌ ヌヌ", **dict.fromkeys(others))
    for records in (again, nameless):
        Run(engine).update([file_of(tmp_path, "small", records)])
    got |= tables_after(engine, "small_updates")

    check_recorded("update_lookup", got)


def test_the_deployed_procedures_leave_the_tables_that_the_stages_leave(population: Generated, tmp_path: Path) -> None:
    """BigQuery runs fewer statements than the stage files hold (procedures.py). DuckDB runs both here."""
    first, batch = halves(population.df)
    files = [file_of(tmp_path, "first", first), file_of(tmp_path, "batch", batch)]
    by_stage, as_deployed, inputs = DuckDB(), DuckDB(), method.config()["input"]
    Run(by_stage).build([files[0]])
    Run(by_stage).update([files[1]])
    Run(by_stage).match(6.0)

    for file, new_run in zip(files, (True, False), strict=True):
        as_deployed.read_parquet("input", [file], inputs["columns"], inputs["lists"])
        run_procedure(as_deployed, "build", new_run)
    run_procedure(as_deployed, "match", threshold=6.0)

    assert tables_after(as_deployed, "update") == tables_after(by_stage, "update")
    assert digest(as_deployed.frame(OPEN_PAIRS)) == digest(by_stage.frame(OPEN_PAIRS))
    assert as_deployed.value("SELECT counts FROM report")["added"] == len(batch)


def test_a_build_given_a_model_is_as_recorded(population: Generated, tmp_path: Path) -> None:
    """As scripts/benchmark.py builds its test split: by the model learned from the other one."""
    first, batch = halves(population.df)
    learned = DuckDB()
    Run(learned).build([file_of(tmp_path, "first", first)])
    engine = DuckDB()

    Run(engine).build([file_of(tmp_path, "batch", batch)], model=learned.value("SELECT fitted FROM fit"))

    check_recorded("given_model", tables_after(engine, "build"))
