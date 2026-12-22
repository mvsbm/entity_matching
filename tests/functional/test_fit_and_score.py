"""Stages 2 and 3 on the generated customers (fit.sql, score.sql): the model learned, the keys chosen, and each pair's
levels and points."""

import copy
import json
from pathlib import Path
from typing import Any, NamedTuple

import pandas as pd
import pyarrow.parquet as pq
import pytest

import nayose
from nayose import method, plan_keys
from nayose.engines import DuckDB
from scripts import generate
from scripts.generate import Generated
from tests.helpers import check_recorded, short_hash


def built(*files: Path) -> DuckDB:
    """Return a run built on the first file, then updated with each of the others."""
    engine = DuckDB()
    nayose.build(engine, [files[0]])
    for batch in files[1:]:
        nayose.update(engine, [batch])
    return engine


def configure(monkeypatch: pytest.MonkeyPatch, section: str, **values: float) -> None:
    """Change some values of a section of config.toml, for this test."""
    config = copy.deepcopy(method.config())
    config[section].update(values)
    monkeypatch.setattr(method, "config", lambda: config)


# ---------- the model ----------


def rounded(value: Any) -> Any:
    """Return a value with each float in it to 12 significant digits: libm may move the last bit."""
    if isinstance(value, float):
        return float(f"{value:.12g}")
    if isinstance(value, (list, tuple)):
        return [rounded(x) for x in value]
    if isinstance(value, dict):
        return {k: rounded(x) for k, x in value.items()}
    return value


@pytest.mark.parametrize(
    ("name", "sizes"),
    [
        ("model_whole", {}),
        ("model_sampled", {"fit_records": 300, "fit_u_max_pairs": 2000, "u_max_pairs": 5000}),
    ],
)
def test_the_model_learned_is_the_recorded_one(
    population_file: Path, monkeypatch: pytest.MonkeyPatch, name: str, sizes: dict[str, int]
) -> None:
    """Once from every record and pair, and once from samples of them, which the hash draws."""
    configure(monkeypatch, "fit", **sizes)
    engine = DuckDB()
    nayose.records(engine, [population_file])

    nayose.fit(engine)

    notes = json.loads(engine.value("SELECT notes FROM fit"))
    levels = engine.rows("SELECT comparison, label, m, u, file_m, file_u FROM model ORDER BY comparison, gamma")
    learned = dict(
        levels=levels,
        fit=engine.rows("SELECT probability, fit_records FROM fit")[0],
        notes={k: notes[k] for k in ("filled", "skipped", "adjusted", "em_pairs", "file_adjusted")},
    )
    check_recorded(name, short_hash(json.dumps(rounded(learned), sort_keys=True)))


def test_a_field_no_record_fills_weighs_nothing(population: Generated, tmp_path: Path) -> None:
    """Its comparison has nothing to count and nothing to learn from."""
    path = tmp_path / "in.parquet"
    population.df.assign(BIRTH_DATE=None, CIF_ID=None).to_parquet(path, index=False)

    engine = built(path)

    heaviest = engine.rows(
        "SELECT comparison, MAX(ABS(bits)) FROM model WHERE comparison IN ('birth', 'cif') GROUP BY comparison"
    )
    assert dict(heaviest) == {"birth": 0.0, "cif": 0.0}
    assert engine.value("SELECT COUNT(*) FROM gold") == len(population.df)


@pytest.fixture(scope="module")
def lists_file(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Return the file of about 500 customers that mostly hold several phones and addresses."""
    path = tmp_path_factory.mktemp("lists") / "in.parquet"
    several = {"phone": 2.0, "address": 1.5, "cif": 0.5}
    generate.population(entities=400, households={}, more=several).df.to_parquet(path, index=False)
    return path


def test_the_pairs_that_share_a_value_are_counted_as_they_compare(lists_file: Path) -> None:
    """fit.sql counts them from each value's records, so a pair that shares several values must not count twice. The
    comparisons test a pair at a time."""
    engine = DuckDB()
    nayose.records(engine, [lists_file])

    nayose.fit(engine)

    counted: dict[str, int] = dict(
        engine.rows(
            "SELECT comparison, pairs FROM u_counted WHERE scope = 'file' "
            "AND (comparison, label) IN (('phone', 'exact'), ('cif', 'exact'), ('address', 'same address'))"
        )
    )
    compared = engine.rows(
        "SELECT COUNT(CASE WHEN gamma_phone(x, y) = 2 THEN 1 END), COUNT(CASE WHEN gamma_cif(x, y) = 2 THEN 1 END), "
        "COUNT(CASE WHEN gamma_address(x, y) = 3 THEN 1 END) FROM compared AS x JOIN compared AS y ON x.id < y.id"
    )
    twice = engine.value(
        "SELECT COUNT(*) FROM (SELECT x.id FROM compared AS x JOIN compared AS y ON x.id < y.id, "
        "UNNEST(x.phones) AS p WHERE p IN UNNEST(y.phones) GROUP BY x.id, y.id HAVING COUNT(*) > 1)"
    )
    assert (counted["phone"], counted["cif"], counted["address"]) == compared[0]
    assert twice > 0


@pytest.mark.parametrize(
    ("one", "other", "level"),
    [
        (["1"], ["1", "2"], 2),  # the first of both
        (["1", "2", "3"], ["4", "2", "5"], 2),  # in the middle of both
        (["12", "9999"], ["777", "13"], 1),  # one digit off
        (["1234", "5"], ["5678"], 0),
        ([], ["1"], -1),
    ],
)
def test_two_records_phones_compare_at_the_level_of_their_closest_numbers(
    one: list[str], other: list[str], level: int
) -> None:
    engine = DuckDB()
    nayose.stage(engine, "functions")

    said = engine.con.execute("SELECT gamma_phone({'phones': ?::VARCHAR[]}, {'phones': ?::VARCHAR[]})", [one, other])

    assert said.fetchall() == [(level,)]


def test_the_order_of_a_record_s_lists_changes_no_score(lists_file: Path, tmp_path: Path) -> None:
    given = pq.read_table(lists_file).to_pandas()
    lists = [c for c in method.config()["input"]["lists"] if c in given]
    turned = given.assign(**{c: [None if x is None else list(x)[::-1] for x in given[c]] for c in lists})
    turned.to_parquet(tmp_path / "turned.parquet", index=False)

    scores = [
        built(path).rows("SELECT id_l, id_r, ROUND(points, 6), rule FROM scored ORDER BY id_l, id_r")
        for path in (lists_file, tmp_path / "turned.parquet")
    ]

    assert scores[0] == scores[1]


def test_a_pair_is_found_by_any_value_that_both_records_hold(lists_file: Path, tmp_path: Path) -> None:
    """Two customers of one name share the second of their phones, and the last of their addresses."""
    given = pq.read_table(lists_file).to_pandas()
    two = given.iloc[:2].copy().assign(CONT_ID=["one", "two"], FULL_NAME_KANA="コバヤカワ ヒデアキ")
    for column in method.config()["input"]["lists"]:
        if column in two:
            two[column] = pd.Series([None, None], index=two.index, dtype=object)
    two["PHONE_NUM_4"] = pd.Series([["1111", "2222"], ["3333", "2222", "4444"]], index=two.index)
    two["STD_ADDRESS"] = pd.Series(
        [["東京都港区芝1-1", "北海道札幌市中央区1-9"], ["北海道札幌市中央区1-9"]], index=two.index
    )
    pd.concat([given, two]).to_parquet(tmp_path / "in.parquet", index=False)

    engine = built(tmp_path / "in.parquet")

    found = engine.rows("SELECT gamma_phone, gamma_address FROM scored WHERE id_l = 'one' AND id_r = 'two'")
    assert found == [(2, 3)]


# ---------- the points of a shared home ----------


@pytest.mark.parametrize(
    ("name", "company", "address", "phone", "twice"),
    [
        (0, -1, 12.0, 15.0, 12.0),  # two people of one home
        (1, -1, 12.0, 9.0, 9.0),  # two relatives, whose names are similar
        (-1, 0, 12.0, 15.0, 12.0),  # two companies of one building
        (6, -1, 12.0, 15.0, 0.0),  # one name: the phone and the address each say something
        (0, -1, -4.0, 15.0, 0.0),  # another address is no shared home
        (0, -1, 0.0, 15.0, 0.0),  # nor is a missing one
    ],
)
def test_a_phone_and_an_address_count_once_where_the_names_differ(
    name: int, company: int, address: float, phone: float, twice: float
) -> None:
    engine = DuckDB()
    nayose.stage(engine, "functions")

    said = engine.con.execute("SELECT home_bits(?, ?, ?::DOUBLE, ?::DOUBLE)", [name, company, address, phone])

    assert said.fetchall() == [(twice,)]


# ---------- the points of a name ----------


def test_a_rarer_name_weighs_more(population_file: Path) -> None:
    engine = built(population_file)

    twice, thrice, often = (
        engine.value("SELECT name_bits(6, @n, w) FROM level_bits AS w", {"n": n}) for n in (2, 3, 50)
    )

    assert twice > thrice > often
    assert engine.value("SELECT COUNT(*) FROM scored WHERE gamma_name = 6") > 0, "no pair of one name to weigh"


def test_the_names_weights_average_to_the_level_s(population_file: Path) -> None:
    """A name that n of the named records hold has u = (n − 1) / (named − 1). Weighed by its n records, the names' u
    average to the level's, which fit.sql counts on the file: rarity shifts weight between names and adds none."""
    engine = built(population_file)
    level = engine.value("SELECT bits FROM model WHERE comparison = 'name' AND gamma = 6")
    named = engine.value("SELECT SUM(n) FROM name_counts")

    weights = engine.rows(
        "SELECT n, name_bits(6, n, w) FROM name_counts CROSS JOIN level_bits AS w WHERE n > 1",
    )

    assert sum(n * 2 ** (level - bits) for n, bits in weights) / named == pytest.approx(1, abs=1e-9)


# ---------- the keys ----------


def test_the_keys_chosen_miss_no_pair_that_every_key_would_list(
    population_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """plan_keys.py leaves a key out only where a cheaper one surely lists its pairs. A wrong claim of what two records
    share (score.sql's key_generators and level_atoms) loses pairs, which listing by every key finds."""
    configure(monkeypatch, "score", keep_from=4.0, search_floor=4.0)  # a floor that leaves some keys out, on this file
    at_the_floor = "SELECT id_l, id_r, points FROM scored WHERE points >= 4 OR rule IS NOT NULL ORDER BY id_l, id_r"
    chosen = built(population_file)
    monkeypatch.setattr(plan_keys, "plan", lambda given: json.dumps(dict(kept=json.loads(given)["generators"])))

    every = built(population_file)

    assert json.loads(chosen.value("SELECT plan FROM key_plan"))["left_out"], "no key was left out: nothing is tested"
    assert chosen.rows(at_the_floor) == every.rows(at_the_floor)


# ---------- an update ----------


class Updated(NamedTuple):
    """A run updated with a batch, the file of both its batches' records, and the two records made again."""

    engine: DuckDB
    every_record: Path
    made_again: list[str]


@pytest.fixture(scope="module")
def updated(population: Generated, tmp_path_factory: pytest.TempPathFactory) -> Updated:
    """Return a run whose update made two of its records again: they share the phone 4321, and the batch brings 70 more
    records of it, which makes it a placeholder."""
    folder, half = tmp_path_factory.mktemp("updated"), len(population.df) // 2
    first, rest = population.df.iloc[:half].copy(), population.df.iloc[half:]
    first.loc[first.index[:2], "PHONE_NUM_4"] = "4321"
    many = population.df.head(70).assign(CONT_ID=[f"9{i:09d}" for i in range(70)], PHONE_NUM_4="4321", CIF_ID=None)
    files = {"first": first, "batch": pd.concat([rest, many]), "every": pd.concat([first, rest, many])}
    for name, records in files.items():
        records.to_parquet(folder / f"{name}.parquet", index=False)
    engine = built(folder / "first.parquet", folder / "batch.parquet")
    return Updated(engine, folder / "every.parquet", list(first["CONT_ID"].head(2)))


def test_an_update_makes_a_record_again_where_a_value_of_it_became_a_placeholder(updated: Updated) -> None:
    phones = updated.engine.rows("SELECT phone FROM records WHERE id IN UNNEST(@ids)", {"ids": updated.made_again})

    assert phones == [(None,), (None,)]


def test_an_update_makes_only_the_keys_its_build_chose(updated: Updated) -> None:
    engine = updated.engine

    made = engine.rows("SELECT DISTINCT g FROM every_key JOIN records USING (id) WHERE batch = 1")

    planned = engine.rows("SELECT g FROM planned_keys")
    assert set(made) <= set(planned)
    assert len(planned) < engine.value("SELECT ARRAY_LENGTH(key_generators())"), (
        "no key was left out: nothing is tested"
    )


def test_the_index_holds_the_keys_that_a_lookup_of_one_field_needs(updated: Updated) -> None:
    """A build that lists no pairs by the name alone would otherwise answer nothing to a lookup of a name."""
    index = updated.engine.rows(
        "SELECT gen.name, p.lists, (SELECT COUNT(*) FROM every_key AS k WHERE k.g = p.g) > 0 "
        "FROM planned_keys AS p JOIN UNNEST(key_generators()) AS gen ON gen.g = p.g"
    )

    held = {name for name, _, has_keys in index if has_keys}
    assert {"name", "company", "birth", "phone"} <= held
    assert not all(lists for _, lists, _ in index), "every key of the index lists pairs: nothing is tested"


def test_an_update_leaves_the_key_index_of_a_build_of_every_record(
    updated: Updated, monkeypatch: pytest.MonkeyPatch
) -> None:
    chosen = {g for (g,) in updated.engine.rows("SELECT g FROM planned_keys")}

    def the_same_keys(given: str) -> str:
        return json.dumps(dict(kept=[key for key in json.loads(given)["generators"] if key["g"] in chosen]))

    monkeypatch.setattr(plan_keys, "plan", the_same_keys)

    whole = built(updated.every_record)

    for table in ("every_key", "rule_keys"):
        index = f"SELECT * FROM {table} ORDER BY ALL"
        assert updated.engine.con.execute(index).fetchall() == whole.con.execute(index).fetchall(), table


def test_each_pair_s_levels_are_those_its_records_give_now(updated: Updated) -> None:
    """A pair of a record made again is scored again, and the pair as it was doesn't stay beside it."""
    comparisons = ["name", "company", "address", "phone", "cif", "birth"]

    pairs = updated.engine.frame(
        "SELECT s.*, name_level(x, y, name_score(x, y)) AS name, gamma_company(x, y) AS company, "
        "gamma_address(x, y) AS address, gamma_phone(x, y) AS phone, gamma_cif(x, y) AS cif, "
        "gamma_birth(x, y) AS birth "
        "FROM scored AS s JOIN compared AS x ON x.id = s.id_l JOIN compared AS y ON y.id = s.id_r"
    )

    of_those_made_again = pairs[pairs["id_l"].isin(updated.made_again) | pairs["id_r"].isin(updated.made_again)]
    assert set(of_those_made_again["gamma_phone"]) == {-1}, "a placeholder is read as missing"
    assert not pairs.duplicated(["id_l", "id_r"]).any()
    for name in comparisons:
        assert pairs[f"gamma_{name}"].tolist() == pairs[name].tolist(), name
