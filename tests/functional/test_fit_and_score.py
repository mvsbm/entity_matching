"""Stages 2 and 3 on the generated customers (model.sql, pairs.sql): the model learned, the keys chosen, and each pair's
levels and points."""

import copy
import json
from pathlib import Path
from typing import Any, NamedTuple

import pandas as pd
import pyarrow.parquet as pq
import pytest

from nayose import method, plan_keys
from nayose.engines import DuckDB
from nayose.run import Run
from scripts import generate
from scripts.generate import Generated
from tests.helpers import check_recorded, short_hash


def built(*files: Path) -> DuckDB:
    """Return a run built on the first file, then updated with each of the others."""
    engine = DuckDB()
    Run(engine).build([files[0]])
    for batch in files[1:]:
        Run(engine).update([batch])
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
    configure(monkeypatch, "model", **sizes)
    engine = DuckDB()
    Run(engine).read([population_file])

    Run(engine).learn()

    notes = json.loads(engine.value("SELECT notes FROM fit"))
    levels = engine.rows("SELECT comparison, words, m, u, file_m, file_u FROM model ORDER BY comparison, level")
    learned = dict(
        levels=levels,
        fit=engine.rows("SELECT probability, fit_records FROM fit")[0],
        notes={k: notes[k] for k in ("filled", "skipped", "adjusted", "em_pairs", "file_adjusted")},
    )
    check_recorded(name, short_hash(json.dumps(rounded(learned), sort_keys=True)))


def test_a_field_no_record_fills_weighs_nothing(population: Generated, tmp_path: Path) -> None:
    """Its comparison has nothing to count and nothing to learn from."""
    path = tmp_path / "in.parquet"
    population.df.assign(BIRTH_DT=None, CIF_ID=None).to_parquet(path, index=False)

    engine = built(path)

    heaviest = engine.rows(
        "SELECT comparison, MAX(ABS(bits)) FROM model WHERE comparison IN ('birth date', 'customer number') "
        "GROUP BY comparison"
    )
    assert dict(heaviest) == {"birth date": 0.0, "customer number": 0.0}
    assert engine.value("SELECT COUNT(*) FROM entities") == len(population.df)


@pytest.fixture(scope="module")
def lists_file(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Return the file of about 500 customers that mostly hold several phones and addresses."""
    path = tmp_path_factory.mktemp("lists") / "in.parquet"
    several = {"phone": 2.0, "address": 1.5, "cif": 0.5}
    generate.population(entities=400, households={}, more=several).df.to_parquet(path, index=False)
    return path


def test_the_pairs_that_share_a_value_are_counted_as_they_compare(lists_file: Path) -> None:
    """model.sql counts them from each value's records, so a pair that shares several values must not count twice. The
    comparisons test a pair at a time."""
    engine = DuckDB()
    Run(engine).read([lists_file])

    Run(engine).learn()

    counted: dict[str, int] = dict(
        engine.rows(
            "SELECT comparison, pairs FROM u_counted WHERE scope = 'file' "
            "AND (comparison, level) IN (('phone', 2), ('customer number', 2), ('address', 3))"
        )
    )
    compared = engine.rows(
        "SELECT COUNT(CASE WHEN phone_level(x, y) = 2 THEN 1 END), "
        "COUNT(CASE WHEN customer_number_level(x, y) = 2 THEN 1 END), "
        "COUNT(CASE WHEN address_level(x, y) = 3 THEN 1 END) FROM compared AS x JOIN compared AS y ON x.id < y.id"
    )
    twice = engine.value(
        "SELECT COUNT(*) FROM (SELECT x.id FROM compared AS x JOIN compared AS y ON x.id < y.id, "
        "UNNEST(x.phones) AS p WHERE p IN UNNEST(y.phones) GROUP BY x.id, y.id HAVING COUNT(*) > 1)"
    )
    assert (counted["phone"], counted["customer number"], counted["address"]) == compared[0]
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
    Run(engine).stage("definitions")

    said = engine.con.execute("SELECT phone_level({'phones': ?::VARCHAR[]}, {'phones': ?::VARCHAR[]})", [one, other])

    assert said.fetchall() == [(level,)]


def test_the_order_of_a_record_s_lists_changes_no_score(lists_file: Path, tmp_path: Path) -> None:
    given = pq.read_table(lists_file).to_pandas()
    lists = [c for c in method.config()["input"]["lists"] if c in given]
    turned = given.assign(**{c: [None if x is None else list(x)[::-1] for x in given[c]] for c in lists})
    turned.to_parquet(tmp_path / "turned.parquet", index=False)

    scores = [
        built(path).rows("SELECT id_l, id_r, ROUND(points, 6), rule FROM scored_pairs ORDER BY id_l, id_r")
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

    found = engine.rows("SELECT agreement FROM scored_pairs WHERE id_l = 'one' AND id_r = 'two'")
    assert found == [([6, -1, 3, 2, -1, -1],)]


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
    Run(engine).stage("definitions")

    bits = [0.0] * 60
    bits[20 + 2], bits[30 + 2] = address, phone  # what an address and a phone at level 1 weigh
    (made,) = [sql for sql in method.stage_statements("pairs") if "FUNCTION home_bits" in sql]
    engine.run(made)

    said = engine.con.execute("SELECT home_bits(?::BIGINT[], ?::DOUBLE[])", [[name, company, 1, 1, -1, -1], bits])

    assert said.fetchall() == [(twice,)]


@pytest.mark.parametrize(
    ("agreement", "given_names", "marked"),
    [
        ([3, -1, 0, 2, -1, -1], ("タロウ", "ハナコ"), True),  # a phone in common, and another given name
        ([6, -1, 3, 0, -1, 0], ("タロウ", "タロウ"), True),  # one name and one address, and another birth date
        ([3, -1, 3, 2, -1, -1], ("タロウ", "タロオ"), False),  # a typo in the given name
        ([6, -1, 3, 2, -1, 2], ("タロウ", None), False),  # a given name that one side lacks says nothing
        ([3, -1, 1, 1, -1, -1], ("タロウ", "ハナコ"), False),  # no home in common
    ],
)
def test_a_pair_that_may_be_two_people_of_one_home_is_marked(
    agreement: list[int], given_names: tuple[str, str | None], marked: bool
) -> None:
    engine = DuckDB()
    Run(engine).stage("definitions")
    (made,) = [sql for sql in method.stage_statements("review") if "FUNCTION in_one_home" in sql]
    engine.run(made)
    x, y = ({"given_name_folded": name, "name_reading": f"ヤマダ{name or 'タロウ'}"} for name in given_names)

    said = engine.con.execute("SELECT in_one_home(?::BIGINT[], ?, ?)", [agreement, x, y])

    assert said.fetchall() == [(marked,)]


# ---------- the points of a name ----------


def test_a_rarer_name_weighs_more(population_file: Path) -> None:
    engine = built(population_file)

    twice, thrice, often = (
        engine.value("SELECT rarity_bits([6], @n, w) FROM weights AS w", {"n": n}) for n in (2, 3, 50)
    )

    assert twice > thrice > often
    assert engine.value("SELECT COUNT(*) FROM scored_pairs WHERE agreement[OFFSET(0)] = 6") > 0, (
        "no pair of one name to weigh"
    )


def test_the_names_weights_average_to_the_level_s(population_file: Path) -> None:
    """A name that n of the named records hold has u = (n − 1) / (named − 1). Weighed by its n records, the names' u
    average to the level's, which model.sql counts on the file: rarity shifts weight between names and adds none."""
    engine = built(population_file)
    level = engine.value("SELECT bits FROM model WHERE comparison = 'name' AND level = 6")
    named = engine.value("SELECT SUM(n) FROM name_counts")

    weights = engine.rows(
        "SELECT n, w.bits[OFFSET(7)] + rarity_bits([6], n, w) FROM name_counts CROSS JOIN weights AS w WHERE n > 1",
    )

    assert sum(n * 2 ** (level - bits) for n, bits in weights) / named == pytest.approx(1, abs=1e-9)


# ---------- the keys ----------


def test_the_keys_chosen_miss_no_pair_that_every_key_would_list(
    population_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """plan_keys.py leaves a key out only where a cheaper one surely lists its pairs. A wrong claim of what two records
    share (definitions.sql's levels) loses pairs, which listing by every key finds."""
    configure(monkeypatch, "pairs", keep_from=4.0, search_floor=4.0)  # a floor that leaves some keys out, on this file
    at_the_floor = (
        "SELECT id_l, id_r, points FROM scored_pairs WHERE points >= 4 OR rule IS NOT NULL ORDER BY id_l, id_r"
    )
    chosen = built(population_file)
    monkeypatch.setattr(
        plan_keys, "plan", lambda given: json.dumps(dict(kept=[x["kind"] for x in json.loads(given)["kinds"]]))
    )

    every = built(population_file)

    assert json.loads(chosen.value("SELECT plan FROM key_plan"))["left_out"], "no key was left out: nothing is tested"
    assert chosen.rows(at_the_floor) == every.rows(at_the_floor)


def test_a_rule_finds_its_pair_in_a_crowd_that_shares_only_a_part_of_its_key(
    population: Generated, tmp_path: Path
) -> None:
    """72 records hold one customer number. That is too many for the rule on the number and a close name, which leaves
    such a key out, and too few for a dummy value. Two of them have one name, and the narrower rule finds them."""
    records = population.df.assign(CIF_ID=[f"{10_000_000 + i // 9}" for i in range(len(population.df))])
    records.loc[records.index[:72], "CIF_ID"] = "99999999"
    names = [column for column in records.columns if "NAME" in column]
    records.loc[records.index[[3, 60]], names] = None
    records.loc[records.index[[3, 60]], "FULL_NAME_KANA"] = "コバヤカワ ヒデアキ"
    records.to_parquet(tmp_path / "in.parquet", index=False)

    engine = built(tmp_path / "in.parquet")

    one, other = sorted(records["CONT_ID"].iloc[[3, 60]])
    pair = "SELECT rule FROM scored_pairs WHERE id_l = @one AND id_r = @other"
    assert engine.value("SELECT COUNT(*) FROM dummy_values") == 0, "the number is missing: nothing is tested"
    assert engine.rows(pair, {"one": one, "other": other}) == [("customer_number + name",)]


# ---------- an update ----------


class Updated(NamedTuple):
    """A run updated with a batch, the file of both its batches' records, and the two records made again."""

    engine: DuckDB
    every_record: Path
    made_again: list[str]


@pytest.fixture(scope="module")
def updated(population: Generated, tmp_path_factory: pytest.TempPathFactory) -> Updated:
    """Return a run whose update made two of its records again: they share the phone 4321, and the batch brings 70 more
    records of it, which makes it a dummy value."""
    folder, half = tmp_path_factory.mktemp("updated"), len(population.df) // 2
    first, rest = population.df.iloc[:half].copy(), population.df.iloc[half:]
    first.loc[first.index[:2], "PHONE_NUM_4"] = "4321"
    many = population.df.head(70).assign(CONT_ID=[f"9{i:09d}" for i in range(70)], PHONE_NUM_4="4321", CIF_ID=None)
    files = {"first": first, "batch": pd.concat([rest, many]), "every": pd.concat([first, rest, many])}
    for name, records in files.items():
        records.to_parquet(folder / f"{name}.parquet", index=False)
    engine = built(folder / "first.parquet", folder / "batch.parquet")
    return Updated(engine, folder / "every.parquet", list(first["CONT_ID"].head(2)))


def test_an_update_makes_a_record_again_where_a_value_of_it_became_a_dummy_value(updated: Updated) -> None:
    phones = updated.engine.rows("SELECT phones FROM records WHERE id IN UNNEST(@ids)", {"ids": updated.made_again})

    assert phones == [([],), ([],)]


def test_an_update_makes_only_the_keys_its_build_chose(updated: Updated) -> None:
    engine = updated.engine

    made = engine.rows("SELECT DISTINCT kind FROM blocking_keys JOIN records USING (id) WHERE batch = 1 AND kind < 100")

    planned = engine.rows("SELECT kind FROM chosen_keys")
    assert set(made) <= set(planned)
    assert len(planned) < engine.value("SELECT ARRAY_LENGTH(key_kinds())"), "no key was left out: nothing is tested"


def test_the_index_holds_the_keys_that_a_lookup_of_one_field_needs(updated: Updated) -> None:
    """A build that lists no pairs by the name alone would otherwise answer nothing to a lookup of a name."""
    index = updated.engine.rows(
        "SELECT key_kinds()[OFFSET(c.kind)], c.lists, "
        "(SELECT COUNT(*) FROM blocking_keys AS k WHERE k.kind = c.kind) > 0 "
        "FROM chosen_keys AS c"
    )

    held = {name for name, _, has_keys in index if has_keys}
    assert {"name", "company", "birth_date", "phone"} <= held
    assert not all(lists for _, lists, _ in index), "every key of the index lists pairs: nothing is tested"


def test_an_update_leaves_the_key_index_of_a_build_of_every_record(
    updated: Updated, monkeypatch: pytest.MonkeyPatch
) -> None:
    chosen = [kind for (kind,) in updated.engine.rows("SELECT kind FROM chosen_keys")]
    monkeypatch.setattr(plan_keys, "plan", lambda given: json.dumps(dict(kept=chosen)))

    whole = built(updated.every_record)

    index = "SELECT * FROM blocking_keys ORDER BY ALL"
    assert updated.engine.con.execute(index).fetchall() == whole.con.execute(index).fetchall()


def test_each_pair_s_levels_are_those_its_records_give_now(updated: Updated) -> None:
    """A pair of a record made again is scored again, and the pair as it was doesn't stay beside it."""
    pairs = updated.engine.rows(
        "SELECT s.id_l, s.id_r, s.agreement, agreement_of(x, y) "
        "FROM scored_pairs AS s JOIN compared AS x ON x.id = s.id_l JOIN compared AS y ON y.id = s.id_r"
    )

    phones = {agreement[3] for *ids, agreement, _ in pairs if set(ids) & set(updated.made_again)}
    assert phones == {-1}, "a dummy value is read as missing"
    assert len({(left, right) for left, right, *_ in pairs}) == len(pairs)
    assert [stored for *_, stored, _ in pairs] == [now for *_, now in pairs]
