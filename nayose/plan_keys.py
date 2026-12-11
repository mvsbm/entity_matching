"""Stage 3, score: choose the generators whose keys list the pairs.

plan() is a pure function, JSON in and JSON out, using the standard library only. score.sql calls it as plan_keys, on
BigQuery as a Python UDF (nayose.procedures.functions) and on DuckDB alike. It is a module of its own, apart from
fit_model.py, as BigQuery takes a function's body of 32,768 bytes at most and the deploy sends a module whole.
"""

import itertools
import json
import typing

Atoms = frozenset[str]  # what a pair shares, atom by atom


class Case(typing.NamedTuple):
    """A pattern of levels that reaches the floor (one variant of it), and the keys that list its pairs."""

    pattern: int  # its number
    points: float
    levels: tuple[str, ...]
    surely: tuple[str, ...]  # the generators used that surely cover it, the cheapest first
    maybe: tuple[str, ...]  # those that only likely do
    trials: tuple[str, ...]  # the trials that surely do


def plan(given: str) -> str:
    """Return, as JSON, the generators a score lists pairs with, and what the pairs at its floor share.

    `given` is score.sql's key_plan: the model's levels (comparison, gamma, label, bits), prior_bits at the run's size,
    the floor (@keep_from), each generator (g, its position; used: false for a trial, which lists nothing) with its
    cost (the pairs its blocks hold with the batch's records) and what two records that share one of its keys share
    (shares: one alternative or more, each its atoms joined by +), and each level's atoms (level_atoms: what every
    pair at the level shares, sure, and what most do, likely).
    A pattern, one level of each comparison, reaches the floor if the prior and its levels' bits do. A level with
    variants (address's same address: the code's or the address's equality) gives a case for each. A comparison none
    of whose agreeing levels weighs more than 0 bits (m = u: the fit saw no match agree on it, so its agreements fall
    on matches and non-matches alike, as IDs handed out one per record in sequence do) lends its atoms to no case: its
    keys would list pairs by chance, as many as its neighbouring values make. A generator
    surely covers a case if all atoms of one of its alternatives are among the case's sure atoms, and likely covers
    it if they are among its sure and likely atoms. Each case keeps its cheapest generator that surely covers it, or,
    if none does, its cheapest that likely does. Every other generator is left out: what it would list, a cheaper key
    lists, so a crowded field's generator (a birth date's at a billion records) lists nothing once the keys that pair
    it with another field cover its cases. A floor reached by fewer patterns, as in a bigger run, leaves out more.
    For each trial (report.txt's TRIAL KEYS), the plan counts the patterns it would surely cover that no generator
    used surely covers.
    O(P·V·G·A) for P patterns (at most 10,240), V variants, G generators and A alternatives.
    """
    given_plan = json.loads(given)
    bits = {(lv["comparison"], lv["gamma"]): lv["bits"] for lv in given_plan["model"]}
    labels = {(lv["comparison"], lv["gamma"]): lv["label"] for lv in given_plan["model"]}
    order = list(dict.fromkeys(lv["comparison"] for lv in given_plan["model"]))
    levels = [[-1, *sorted(g for c, g in bits if c == name)] for name in order]
    evidence = {c for (c, g), b in bits.items() if g > 0 and b > 0}  # a comparison whose agreement says something
    atoms: dict[tuple[str, int], list[tuple[Atoms, Atoms]]] = {}  # each level's variants: sure, likely
    for a in given_plan["levels"]:
        if a["comparison"] in evidence:
            atoms.setdefault((a["comparison"], a["gamma"]), []).append((frozenset(a["sure"]), frozenset(a["likely"])))
    cost = {x["name"]: x["cost"] for x in given_plan["generators"] if x.get("used", True)}
    trials = sorted(x["name"] for x in given_plan["generators"] if not x.get("used", True))
    alternatives = {x["name"]: [frozenset(s.split("+")) for s in x["shares"]] for x in given_plan["generators"]}
    cheapest_first = sorted(cost, key=lambda n: (cost[n], n))
    nothing: list[tuple[Atoms, Atoms]] = [(frozenset(), frozenset())]
    cases = []
    for pattern, combo in enumerate(itertools.product(*levels)):
        at = list(zip(order, combo, strict=True))  # each comparison with its level in this pattern
        points = given_plan["prior_bits"] + sum(bits[c, g] for c, g in at if g >= 0)
        if points < given_plan["floor"]:
            continue
        shown = tuple(f"{c} {labels[c, g]}" for c, g in at if g >= 0)
        for variant in itertools.product(*(atoms.get((c, g), nothing) for c, g in at)):
            sure = frozenset().union(*(s for s, _ in variant))
            likely = sure.union(*(lk for _, lk in variant))
            surely = tuple(n for n in cheapest_first if any(alt <= sure for alt in alternatives[n]))
            able = tuple(n for n in cheapest_first if any(alt <= likely for alt in alternatives[n]))
            maybe = tuple(n for n in able if n not in surely)
            tried = tuple(n for n in trials if any(alt <= sure for alt in alternatives[n]))
            cases.append(Case(pattern, round(points, 2), shown, surely, maybe, tried))
    listed = [(c.pattern, c.surely or c.maybe) for c in cases]
    chosen = {(pattern, keys[0]) for pattern, keys in listed if keys}  # a pattern's variants may keep one key twice
    kept = {n for _, n in chosen}
    unsure = [c for c in cases if not c.surely]
    no_key = sorted({(c.points, c.levels) for c in unsure if not c.maybe}, key=lambda x: (-x[0], x[1]))
    likely_only = sorted({(c.points, c.levels, c.maybe) for c in unsure if c.maybe}, key=lambda x: (-x[0], x[1:]))
    gains = {n: len({c.pattern for c in unsure if n in c.trials}) for n in trials}
    return json.dumps(
        dict(
            kept=[x for x in given_plan["generators"] if x["name"] in kept],
            left_out=[n for n in sorted(cost, key=lambda n: (-cost[n], n)) if n not in kept],
            patterns=len({c.pattern for c in cases}),
            cheapest={n: sum(1 for _, x in chosen if x == n) for n in cheapest_first if n in kept},
            holes=[dict(points=p, levels=lv) for p, lv in no_key[:10]],
            likely=[dict(points=p, levels=lv, keys=m) for p, lv, m in likely_only[:10]],
            trials=gains,
        )
    )
