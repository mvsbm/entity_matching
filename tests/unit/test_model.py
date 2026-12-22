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


def planned(cif_bits: float) -> dict[str, Any]:
    """Return plan()'s choice between a key on the whole name and one on a customer ID a digit off, where one that
    agrees weighs `cif_bits`."""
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
            dict(g=0, name="person_name", shares=["name_fold"], cost=100),
            dict(g=1, name="customer_id_deletions", shares=["cif_del1"], cost=1),
        ],
        levels=[
            dict(comparison="name", gamma=2, variant=0, sure=["name_fold"], likely=[]),
            dict(comparison="cif", gamma=2, variant=0, sure=["cif", "cif_del1"], likely=[]),
            dict(comparison="cif", gamma=1, variant=0, sure=["cif_del1"], likely=[]),
        ],
    )
    choice: dict[str, Any] = json.loads(plan_keys.plan(json.dumps(given)))
    return choice


def test_a_key_on_a_field_that_weighs_something_is_kept() -> None:
    """It lists the pairs no other key surely lists."""
    choice = planned(cif_bits=3.0)

    assert [key["name"] for key in choice["kept"]] == ["person_name", "customer_id_deletions"]
    assert choice["left_out"] == []


def test_a_key_on_a_field_that_weighs_nothing_is_left_out() -> None:
    """Where customer IDs are handed out in sequence, a digit off is a neighbour's, and the key lists pairs that agree
    by chance."""
    choice = planned(cif_bits=0.0)

    assert [key["name"] for key in choice["kept"]] == ["person_name"]
    assert choice["left_out"] == ["customer_id_deletions"]
