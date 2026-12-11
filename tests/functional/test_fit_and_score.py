"""Stages 2 and 3 on the generated customers (fit.sql, score.sql): the model learned, the keys chosen, and each pair's
levels and points."""

import copy
import json
from pathlib import Path
from typing import Any, NamedTuple

import pandas as pd
import pytest

import nayose
from nayose import method, plan_keys
from nayose.engines import DuckDB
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


def test_the_pairs_of_another_number_are_counted_as_they_compare(population: Generated, tmp_path: Path) -> None:
    """fit.sql counts them from each number's records, by inclusion and exclusion; gamma_phone tests a pair at a time.

    The phone lists are as the real file holds them: a chain, where each record's other number is the next one's
    first, and three records of the same two numbers, one in the other order: a pair that shares both is one pair.
    """
    lists = [[f"0311{i:06d}", f"0311{i + 1:06d}"] for i in range(60)]
    lists += [["0322000001", "0322000002"], ["0322000001", "0322000002"], ["0322000002", "0322000001"]]
    path = tmp_path / "in.parquet"
    no_lists = [None] * (len(population.df) - len(lists))
    population.df.assign(PHONE_NUM_PHONE=[*lists, *no_lists]).to_parquet(path, index=False)
    engine = DuckDB()
    nayose.records(engine, [path])

    nayose.fit(engine)

    counted = engine.value(
        "SELECT pairs FROM u_counted WHERE scope = 'file' AND comparison = 'phone' AND label = 'another number'"
    )
    compared = engine.value(
        "SELECT COUNT(*) FROM compared AS x JOIN compared AS y ON x.id < y.id WHERE gamma_phone(x, y) = 2"
    )
    assert counted == compared
    assert counted > 0


@pytest.mark.parametrize(
    ("one", "other", "level"),
    [
        (("1", None), ("1", "2"), 3),  # the same first number
        (("1", "2"), ("3", "2"), 2),  # another number in common
        (("1", "2"), ("2", None), 2),
        (("12", None), ("13", "1"), 1),  # one digit off
        (("1234", "5"), ("5678", None), 0),
        ((None, "1"), ("1", None), -1),  # a first number is missing
    ],
)
def test_two_records_phones_compare_at_the_level_of_their_closest_numbers(
    one: tuple[str | None, str | None], other: tuple[str | None, str | None], level: int
) -> None:
    engine = DuckDB()
    nayose.stage(engine, "functions")

    said = engine.value(
        "SELECT gamma_phone(STRUCT(@a AS phone, @b AS other_phone), STRUCT(@c AS phone, @d AS other_phone))",
        dict(zip("abcd", (*one, *other), strict=True)),
    )

    assert said == level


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
    share (score.sql's generators and level_atoms) loses pairs, which listing by every key finds."""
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

    used = engine.rows("SELECT g FROM generators WHERE used ORDER BY g")

    assert used == engine.rows("SELECT g FROM planned_keys ORDER BY g")
    assert len(used) < engine.value("SELECT COUNT(*) FROM generators"), "the build left no key out: nothing is tested"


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
