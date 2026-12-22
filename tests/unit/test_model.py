"""The two modules of plain arithmetic: the model's weights (fit_model.py) and the choice of keys
(plan_keys.py). What they give on a whole run is in tests/functional/test_fit_and_score.py."""

import json
from typing import Any

import pytest

from nayose import fit_model, plan_keys

PHONE_LEVELS = [
    dict(position=4, comparison="phone", gamma=2, label="exact"),
    dict(position=4, comparison="phone", gamma=1, label="one digit off"),
    dict(position=4, comparison="phone", gamma=0, label="else"),
]


def test_a_model_given_is_kept_as_it_is() -> None:
    model = dict(levels=[level | dict(m=0.5, u=0.1) for level in PHONE_LEVELS])

    assert fit_model.given(model, PHONE_LEVELS) is model


def test_a_model_given_without_one_of_the_levels_is_refused_by_the_level_s_name() -> None:
    """It comes from another version of the method."""
    model = dict(levels=[level | dict(m=0.5, u=0.1) for level in PHONE_LEVELS if level["gamma"] != 1])

    with pytest.raises(ValueError, match="one digit off"):
        fit_model.given(model, PHONE_LEVELS)


def test_a_closer_agreement_never_weighs_less_than_a_looser_one() -> None:
    """Left as they were counted, "same postal" would weigh more than "same address"."""
    levels: list[dict[str, Any]] = [
        dict(gamma=3, label="same address", agreement="exact", m=0.3396, u=7.65e-5),
        dict(gamma=2, label="address close", agreement="fuzzy", m=0.0024, u=1.57e-4),
        dict(gamma=1, label="same postal", agreement="exact", m=0.6444, u=4.65e-5),
        dict(gamma=0, label="else", agreement="else", m=0.0069, u=1.0),
    ]

    changed = fit_model.at_least_looser("address", levels)

    same_address, close, same_postal, other = (level["m"] / level["u"] for level in levels)
    assert [label for _, label, *_ in changed] == ["address close", "same address"]
    assert same_address == pytest.approx(same_postal)
    assert close == pytest.approx(same_postal)
    assert other == 0.0069


def test_the_pairs_that_share_two_fields_teach_a_level_before_those_that_share_one() -> None:
    """People of one home share a phone, and their names differ: the pairs of a phone alone take them for matches."""
    levels = [
        dict(comparison="name", gamma=1, label="exact", u=0.001),
        dict(comparison="name", gamma=0, label="else", u=0.999),
    ]
    sessions = [
        dict(field="phone_birth", start=[["name", "exact"], ["name", "exact"]]),
        dict(field="phone", start=[["name", "exact"]]),
    ]
    patterns: dict[str, list[tuple[Any, ...]]] = {"phone_birth": [(1, 99), (0, 1)], "phone": [(1, 60), (0, 40)]}

    learned, _ = fit_model.learn_m(dict(levels=levels), sessions, patterns, ["name"], lam=0.5)

    assert learned["phone"]["name", "else"] > learned["phone_birth"]["name", "else"]
    assert [level["m"] for level in levels] == [learned["phone_birth"]["name", x] for x in ("exact", "else")]


def test_matches_that_never_differ_say_that_they_hardly_do() -> None:
    """Without a pair that differs, the else level would keep the m of a session of other pairs, or its u."""
    seen = {("name", 1): 200.0}

    m = fit_model.maximise(seen, {("name", 1): 0.5, ("name", 0): 0.5}, ["name"])

    assert m["name", 0] == pytest.approx(1 / 2 / 201)
    assert fit_model.maximise({("name", 0): 200.0}, {("name", 1): 0.5, ("name", 0): 0.5}, ["name"])["name", 1] is None


def planned(cif_bits: float, cif_gated: bool = False) -> dict[str, Any]:
    """Return plan()'s choice between a key on the whole name and one on a customer ID a digit off, where one that
    agrees weighs `cif_bits`, and the gate may skip a block of the customer ID's if `cif_gated`."""
    weights = {"name": [-5.0, 2.0, 10.0], "cif": [0.0, cif_bits, cif_bits]}
    given = dict(
        model=[
            dict(comparison=name, gamma=gamma, label=f"{name} {gamma}", bits=bits)
            for name, its_bits in weights.items()
            for gamma, bits in enumerate(its_bits)
        ],
        prior_bits=-5.0,
        floor=-7.0,
        generators=[
            dict(g=0, name="name", parts=["name"], cost=100, gated=False),
            dict(g=1, name="cif_typo", parts=["cif_typo"], cost=1, gated=cif_gated),
        ],
        levels=[
            dict(comparison="name", gamma=2, variant=0, sure=["name"], likely=[]),
            dict(comparison="cif", gamma=2, variant=0, sure=["cif", "cif_typo"], likely=[]),
            dict(comparison="cif", gamma=1, variant=0, sure=["cif_typo"], likely=[]),
        ],
        held=[dict(name=True, cif=True, n=10)],
    )
    choice: dict[str, Any] = json.loads(plan_keys.plan(json.dumps(given)))
    return choice


def test_a_key_on_a_field_that_weighs_something_is_kept() -> None:
    """It lists the pairs no other key surely lists."""
    choice = planned(cif_bits=3.0)

    assert [key["name"] for key in choice["kept"]] == ["name", "cif_typo"]
    assert choice["left_out"] == []


def test_a_key_on_a_field_that_weighs_nothing_is_left_out() -> None:
    """Where customer IDs are handed out in sequence, a digit off is a neighbour's, and the key lists pairs that agree
    by chance."""
    choice = planned(cif_bits=0.0)

    assert [key["name"] for key in choice["kept"]] == ["name"]
    assert choice["left_out"] == ["cif_typo"]


def test_a_key_whose_blocks_the_gate_may_skip_is_not_counted_on_where_another_lists_the_pairs() -> None:
    """A pair that only a skipped block holds would be lost. The name's key lists every pair of one name."""
    ways = {gated: planned(cif_bits=3.0, cif_gated=gated)["lists"] for gated in (False, True)}

    assert ways[True]["cif_typo"] < ways[False]["cif_typo"]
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
    held = [
        dict(name=True, company=False, n=9),
        dict(name=False, company=True, n=9),
        dict(name=True, company=True, n=1),
    ]

    together = plan_keys.fields_together(held, ["name", "company"])

    assert together == {frozenset(), frozenset({"name"}), frozenset({"company"})}


@pytest.mark.parametrize(
    ("levels", "others", "added"),
    [
        (dict(name=6), 0.0, {"rare_name"}),  # nothing but the name speaks for the pair
        (dict(name=6, birth=2), 14.0, set()),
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
