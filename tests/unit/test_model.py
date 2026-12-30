"""The two modules of plain arithmetic: the model's weights (fit_model.py) and the choice of keys
(plan_keys.py). What they give on a whole run is in tests/functional/test_fit_and_score.py."""

import json
from typing import Any

import pytest

from nayose import fit_model, plan_keys

PHONE = [
    dict(comparison="phone", level=2, kind="equal", words="a number in common"),
    dict(comparison="phone", level=1, kind="close", words="one digit apart"),
    dict(comparison="phone", level=0, kind="different", words="different"),
]


def fitted_with(model_levels: list[dict[str, Any]]) -> dict[str, Any]:
    """Return what fit() gives for an empty file and a model given, which has these levels."""
    notes: dict[str, Any] = {"filled": {"u": [], "m": []}, "adjusted": []}
    model = dict(levels=model_levels, probability=0.1, fit_records=100, notes=notes)
    counts = dict(comparisons=["phone"], levels=PHONE, outside=[], counted=[], sampled=[])
    settings = dict(fit_u_max_pairs=10, u_max_pairs=10)
    said: dict[str, Any] = json.loads(fit_model.fit(*map(json.dumps, (counts, settings, {"model": model}))))
    return said


def test_a_model_given_is_kept_as_it_is() -> None:
    given = [level | dict(m=0.5, u=0.1) for level in PHONE]

    assert fitted_with(given)["model"]["levels"] == given


def test_a_model_given_without_one_of_the_levels_is_refused() -> None:
    """It comes from another version of the method."""
    with pytest.raises(ValueError, match="other levels"):
        fitted_with([level | dict(m=0.5, u=0.1) for level in PHONE if level["level"] != 1])


def test_a_closer_agreement_never_weighs_less_than_a_looser_one() -> None:
    """Left as they were counted, the same postal code would weigh more than the same address."""
    levels: list[dict[str, Any]] = [
        dict(comparison="address", level=3, kind="equal", m=0.3396, u=7.65e-5),
        dict(comparison="address", level=2, kind="close", m=0.0024, u=1.57e-4),
        dict(comparison="address", level=1, kind="equal", m=0.6444, u=4.65e-5),
        dict(comparison="address", level=0, kind="different", m=0.0069, u=1.0),
    ]

    changed = fit_model.sensible_m(dict(levels=levels), set())

    same_address, close, same_postal_code, other = (level["m"] / level["u"] for level in levels)
    assert [level for _, level, *_ in changed] == [2, 3]
    assert same_address == pytest.approx(same_postal_code)
    assert close == pytest.approx(same_postal_code)
    assert other == 0.0069


def test_the_pairs_that_share_two_fields_teach_a_level_before_those_that_share_one() -> None:
    """People of one home share a phone, and their names differ: the pairs of a phone alone take them for matches."""
    names = ["name", "phone", "birth date"]
    levels = [
        dict(comparison=name, level=level, kind="equal" if level else "different", u=0.001 if level else 0.999)
        for name in names
        for level in (1, 0)
    ]
    patterns: dict[str, list[tuple[Any, ...]]] = {
        "phone + birth date": [(1, None, None, 99), (0, None, None, 1)],
        "phone": [(1, None, -1, 60), (0, None, -1, 40)],
    }

    def differ(*sessions: str) -> float:
        """Return how often a match's names differ, as these sessions teach it."""
        model = dict(levels=[dict(level) for level in levels])
        fit_model.learn_m(model, [on.split(" + ") for on in sessions], patterns, names, lam=0.5)
        return float(model["levels"][1]["m"])

    assert differ("phone") > differ("phone + birth date")
    assert differ("phone + birth date", "phone") == differ("phone + birth date")


def test_matches_that_never_differ_say_that_they_hardly_do() -> None:
    """Without a pair that differs, the last level would keep the m of a session of other pairs, or its u."""
    seen = {("name", 1): 200.0}

    m = fit_model.maximise(seen, {("name", 1): 0.5, ("name", 0): 0.5}, ["name"])

    assert m["name", 0] == pytest.approx(1 / 2 / 201)
    assert fit_model.maximise({("name", 0): 200.0}, {("name", 1): 0.5, ("name", 0): 0.5}, ["name"])["name", 1] is None


def planned(number_bits: float, number_gated: bool = False) -> dict[str, Any]:
    """Return plan()'s choice between a key on the whole name and one on a customer number a digit off, where one that
    agrees weighs `number_bits`, and the gate may skip a block of the number's if `number_gated`."""
    number = "customer number"
    given = dict(
        comparisons=["name", number],
        levels=[
            dict(comparison="name", level=6, words="the same", shares="name"),
            dict(comparison="name", level=0, words="different", shares=""),
            dict(comparison=number, level=2, words="the same", shares="customer_number customer_number_typo"),
            dict(comparison=number, level=1, words="one digit apart", shares="customer_number_typo"),
            dict(comparison=number, level=0, words="different", shares=""),
        ],
        bits=[0.0, -5.0, 0.0, 0.0, 0.0, 0.0, 0.0, 10.0, 0.0, 0.0, 0.0, 0.0, number_bits, number_bits, *[0.0] * 6],
        name_most=10.0,
        prior_bits=-5.0,
        floor=-7.0,
        held=[dict(agreement=[6, 2], n=10)],
        kinds=[
            dict(kind=0, name="name", cost=100, gated=False),
            dict(kind=10, name="customer_number_typo", cost=1, gated=number_gated),
        ],
    )
    choice: dict[str, Any] = json.loads(plan_keys.plan(json.dumps(given)))
    return choice


def test_a_key_on_a_field_that_weighs_something_is_kept() -> None:
    """It lists the pairs no other key surely lists."""
    choice = planned(number_bits=3.0)

    assert choice["kept"] == [0, 10]
    assert choice["left_out"] == []


def test_a_key_on_a_field_that_weighs_nothing_is_left_out() -> None:
    """Where customer numbers are handed out in sequence, a digit off is a neighbour's, and the key lists pairs that
    agree by chance."""
    choice = planned(number_bits=0.0)

    assert choice["kept"] == [0]
    assert choice["left_out"] == ["customer_number_typo"]


def test_a_key_whose_blocks_the_gate_may_skip_is_not_counted_on_where_another_lists_the_pairs() -> None:
    """A pair that only a skipped block holds would be lost. The name's key lists every pair of one name."""
    ways = {gated: planned(number_bits=3.0, number_gated=gated)["lists"] for gated in (False, True)}

    assert ways[True]["customer_number_typo"] < ways[False]["customer_number_typo"]
    assert ways[True]["name"] == ways[False]["name"]


@pytest.mark.parametrize(
    ("cost", "kept"),
    [
        (dict(a=10, b=10, ab=15, abc=100, c=1), {"ab", "c"}),  # one key for two cases costs less than two
        (dict(a=10, b=10, ab=30, abc=100, c=1), {"a", "b", "c"}),
        (dict(a=10, b=10, ab=30, abc=20, c=1), {"abc"}),
        (dict(a=0, b=0, ab=0, abc=0, c=0), {"abc"}),  # of keys that list nothing, the fewest
    ],
)
def test_the_cheapest_keys_that_list_every_case_together_are_kept(cost: dict[str, float], kept: set[str]) -> None:
    """The cheapest key of each case alone would keep a, b and c every time."""
    cases = [tuple(sorted(n for n in cost if case in n)) for case in "abc"]

    assert plan_keys.cheapest_set(cases, cost) == kept


def test_fields_that_no_two_records_hold_together_are_not_planned_for() -> None:
    held = [dict(agreement=[6, -1], n=9), dict(agreement=[-1, 2], n=9), dict(agreement=[6, 2], n=1)]

    together = plan_keys.fields_together(held, ["name", "company"])

    assert together == {frozenset(), frozenset({"name"}), frozenset({"company"})}


@pytest.mark.parametrize(
    ("levels", "others", "added"),
    [
        (dict(name=6), 0.0, {"rare_name"}),  # nothing but the name speaks for the pair
        ({"name": 6, "birth date": 2}, 14.0, set()),
        (dict(name=6, address=2), 14.0, {"name_if_address"}),
        (dict(name=5), 0.0, set()),  # only the same name weighs by how rare it is
    ],
)
def test_a_pair_shares_a_part_that_holds_under_a_condition(
    levels: dict[str, int], others: float, added: set[str]
) -> None:
    weights = {"name": 15.0} | {c: others for c in levels if c != "name"}

    atoms = plan_keys.with_conditions(frozenset({"name"}), levels, weights)

    assert atoms == {"name"} | added
