"""Stage 2, fit (nayose/sql/functions.sql, fit.sql, nayose/em.py): the model nayose learns from the tests' population is
the one recorded: λ, each level's m and u as fitted on the sample and measured again on the file, and the notes, on
the tests' population whole and with the sample cut from it (their digest, to 12 significant digits, in
tests/fixtures/expected.json; NAYOSE_PARITY_WRITE=1 writes it again); and the keys em.py plans for the score lose
no pair at the floor."""
import copy
import hashlib
import json
import os
from pathlib import Path

import pytest

import nayose
from nayose import em, plan as plan_module
from nayose.engines import DuckDB

EXPECTED = Path(__file__).parent / "fixtures" / "expected.json"


def rounded(x):  # a float to 12 significant digits, in lists and dicts too: a last bit libm may move doesn't count
    return float(f"{x:.12g}") if isinstance(x, float) else [rounded(v) for v in x] if isinstance(x, (list, tuple)) else {k: rounded(v) for k, v in x.items()} if isinstance(x, dict) else x


@pytest.mark.parametrize("sizes", [{}, {"fit_records": 300, "fit_u_max_pairs": 2000, "u_max_pairs": 5000}], ids=["whole", "sampled"])
def test_the_model_is_as_recorded(tmp_path, population, monkeypatch, sizes):
    g = population
    g.df.to_parquet(tmp_path / "in.parquet", index=False)
    c = copy.deepcopy(nayose.config())
    c["fit"].update(sizes)  # a sample cut from the file, and u sampled on both: the hash's draw
    monkeypatch.setattr(nayose, "config", lambda: c)
    engine = DuckDB()
    nayose.records(engine, [tmp_path / "in.parquet"])
    nayose.fit(engine)
    notes = json.loads(engine.value("SELECT notes FROM fit"))
    got = rounded(dict(levels=[list(r) for r in engine.rows("SELECT comparison, label, m, u, file_m, file_u FROM model ORDER BY comparison, gamma")],
                       fit=list(engine.rows("SELECT probability, fit_records FROM fit")[0]),
                       notes={k: notes[k] for k in ("filled", "skipped", "adjusted", "em_pairs", "file_adjusted")}))
    key, said = f"model_{'sampled' if sizes else 'whole'}", hashlib.sha256(json.dumps(got, sort_keys=True).encode()).hexdigest()[:16]
    if os.environ.get("NAYOSE_PARITY_WRITE"):
        EXPECTED.write_text(json.dumps({**json.loads(EXPECTED.read_text(encoding="utf-8")), key: said}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    assert said == json.loads(EXPECTED.read_text(encoding="utf-8"))[key]


def test_the_planned_keys_score_every_pair_at_the_floor_that_every_key_scores(tmp_path, population, monkeypatch):
    # plan.py leaves a generator out only where a cheaper key surely lists its pairs (score.sql's key_atoms and
    # level_atoms): a wrong atom there loses pairs, which listing with every generator finds. A floor of 4 points leaves
    # some out on the tests' population.
    population.df.to_parquet(tmp_path / "in.parquet", index=False)
    c = copy.deepcopy(nayose.config())
    c["score"].update(keep_from=4.0, search_floor=4.0)
    monkeypatch.setattr(nayose, "config", lambda: c)
    at_floor = "SELECT id_l, id_r, points FROM scored WHERE points >= 4 OR rule IS NOT NULL ORDER BY id_l, id_r"
    planned = DuckDB()
    nayose.build(planned, [tmp_path / "in.parquet"])
    left_out, plan = json.loads(planned.value("SELECT plan FROM key_plan"))["left_out"], plan_module.plan
    monkeypatch.setattr(plan_module, "plan", lambda given: json.dumps(dict(kept=json.loads(given)["generators"])))
    every = DuckDB()
    nayose.build(every, [tmp_path / "in.parquet"])
    assert left_out and len(json.loads(every.value("SELECT plan FROM key_plan"))["kept"]) == len(c["score"]["generators"])
    assert planned.rows(at_floor) == every.rows(at_floor)
    with pytest.raises(ValueError, match="key_atoms says nothing of x"):  # a generator no atom describes would list nothing
        plan(json.dumps(dict(model=[], prior_bits=0, floor=0, generators=[dict(g=0, name="x", cost=0)], keys=[], levels=[])))


def test_phone_s_another_number_is_counted_as_its_pairs_compare(tmp_path, population):
    # fit.sql counts the level by inclusion–exclusion over the numbers of each record's list; gamma_phone tests it pair
    # by pair. Phone lists as the real file holds them: a chain, each record's other number the next one's first, and
    # three records holding the same two numbers, two of them in the other order (a pair sharing both is one pair).
    lists = [[f"0311{i:06d}", f"0311{i + 1:06d}"] for i in range(60)] + [["0322000001", "0322000002"]] * 2
    lists += [["0322000002", "0322000001"]]
    df = population.df.copy()
    df["PHONE_NUM_PHONE"] = lists + [None] * (len(df) - len(lists))
    df.to_parquet(tmp_path / "in.parquet", index=False)
    engine = DuckDB()
    nayose.records(engine, [tmp_path / "in.parquet"])
    nayose.fit(engine)
    counted = engine.value("SELECT pairs FROM u_counted WHERE scope = 'file' AND comparison = 'phone' "
                           "AND label = 'another number'")
    paired = engine.value("SELECT COUNT(*) FROM compared AS x JOIN compared AS y ON x.id < y.id "
                          "WHERE gamma_phone(x, y) = 2")
    assert counted == paired > 0
    one = "SELECT gamma_phone(STRUCT(@a AS phone, @b AS other_phone), STRUCT(@c AS phone, @d AS other_phone))"
    for (a, b, c, d), level in {("1", None, "1", "2"): 3, ("1", "2", "3", "2"): 2, ("1", "2", "2", None): 2,
                                ("12", None, "13", "1"): 1, ("1234", "5", "5678", None): 0, (None, "1", "1", None): -1}.items():
        assert engine.value(one, dict(a=a, b=b, c=c, d=d)) == level, (a, b, c, d)


def test_a_rarer_name_weighs_more_and_the_names_u_average_to_the_level_s(tmp_path, population):
    # score.sql's name_bits: a pair of the same name weighs by the run's records that hold it. A name held by n of the
    # named records has u = (n − 1)/(named − 1); weighed by its n records, the names' u average to the level's u, which
    # fit.sql counts on the file. The bound takes a name two hold, so no pair's points pass it.
    population.df.to_parquet(tmp_path / "in.parquet", index=False)
    engine = DuckDB()
    nayose.build(engine, [tmp_path / "in.parquet"])
    bits = lambda n: engine.value("SELECT name_bits(6, @n, w) FROM level_bits AS w", {"n": n})
    level, named = engine.rows("SELECT bits, (SELECT SUM(n) FROM name_counts) FROM model "
                               "WHERE comparison = 'name' AND gamma = 6")[0]
    average = sum(n * 2 ** (level - bits(n)) for (n,) in engine.rows("SELECT n FROM name_counts WHERE n > 1")) / named
    assert bits(2) > bits(3) > bits(50) and abs(average - 1) < 1e-9
    over = engine.value("SELECT COUNT(*) FROM scored AS s JOIN compared AS x ON x.id = s.id_l "
                        "JOIN compared AS y ON y.id = s.id_r CROSS JOIN level_bits AS w "
                        "WHERE s.points > bound_of(x, y, w) + CAST(1e-9 AS FLOAT64)")
    same = engine.value("SELECT COUNT(*) FROM scored WHERE gamma_name = 6")
    assert over == 0 and same > 0


@pytest.mark.parametrize("cif_bits, left_out", [(0.0, ["customer_id_deletions"]), (3.0, [])])
def test_a_key_on_a_field_whose_agreement_weighs_nothing_lists_nothing(cif_bits, left_out):
    # A CIF one a record, handed out in sequence (prod's): one digit off is a neighbour, m = u, and its deletion key
    # listed 102M pairs by chance. Where the CIF is evidence, the key covers the patterns only it can.
    model = [dict(comparison="name", gamma=g, label=f"n{g}", bits=b) for g, b in [(0, -5.0), (1, 2.0), (2, 10.0)]] + [
        dict(comparison="cif", gamma=g, label=f"c{g}", bits=b) for g, b in [(0, 0.0), (1, cif_bits), (2, cif_bits)]]
    said = json.loads(plan_module.plan(json.dumps(dict(
        model=model, prior_bits=-5.0, floor=-7.0,
        generators=[dict(g=0, name="person_name", cost=100), dict(g=1, name="customer_id_deletions", cost=1)],
        keys=[dict(name="person_name", alt=0, atoms=["name_fold"]),
              dict(name="customer_id_deletions", alt=0, atoms=["cif_del1"])],
        levels=[dict(comparison="name", gamma=2, variant=0, sure=["name_fold"], likely=[]),
                dict(comparison="cif", gamma=2, variant=0, sure=["cif", "cif_del1"], likely=[]),
                dict(comparison="cif", gamma=1, variant=0, sure=["cif_del1"], likely=[])]))))
    assert said["left_out"] == left_out and said["kept"][0]["name"] == "person_name"


@pytest.mark.parametrize("module", ["em.py", "plan.py", "entities.py"])
def test_each_python_udf_is_a_python_3_11_module_of_the_standard_library_alone(module):  # BigQuery's: 3.11, no packages
    import ast
    import sys
    tree = ast.parse((nayose.HERE / module).read_text(encoding="utf-8"), feature_version=(3, 11))
    imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in getattr(n, "names", [])}
    assert imported <= sys.stdlib_module_names, imported - sys.stdlib_module_names


def test_a_model_given_is_refused_unless_its_levels_are_the_ones_fit_sql_compares():  # another version's model
    levels = [dict(position=4, comparison="phone", gamma=g, label=label)
              for g, label in [(2, "exact"), (1, "one digit off"), (0, "else")]]
    model = dict(levels=[dict(lv, m=0.5, u=0.1) for lv in levels])
    assert em.given(model, levels) is model
    with pytest.raises(ValueError, match="one digit off"):
        em.given(dict(levels=model["levels"][::2]), levels)


def test_a_closer_agreement_never_weighs_less_than_a_looser_one():
    levels = [dict(gamma=3, label="same address", agreement="exact", m=0.3396, u=7.65e-5),
              dict(gamma=2, label="address close", agreement="fuzzy", m=0.0024, u=1.57e-4),
              dict(gamma=1, label="same postal", agreement="exact", m=0.6444, u=4.65e-5),
              dict(gamma=0, label="else", agreement="else", m=0.0069, u=1.0)]  # report.txt's, 2026-12-09
    changed = em.at_least_looser("address", levels)
    ratios = [lv["m"] / lv["u"] for lv in levels]
    assert [c[1] for c in changed] == ["address close", "same address"]
    assert ratios[0] == pytest.approx(ratios[2]) and ratios[1] == pytest.approx(ratios[2]) and levels[3]["m"] == 0.0069
