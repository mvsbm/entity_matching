"""Stage 3, pairs: choose the kinds of key that list the pairs.

plan() is a pure function, JSON in and JSON out, using the standard library only. pairs.sql calls it as plan_keys, on
BigQuery as a Python UDF (procedures.functions) and on DuckDB alike. It is a module of its own, apart from
fit_model.py, as BigQuery takes a function's body of 32,768 bytes at most and the deploy sends a module whole.
"""

import functools
import itertools
import json
import operator
import typing
from collections.abc import Iterable

Atoms = frozenset[str]  # what a pair shares, atom by atom
Level = tuple[str, int]  # a comparison and one of its levels
Given = dict[str, typing.Any]  # a JSON object that pairs.sql gives
NOTHING: list[tuple[Atoms, Atoms]] = [(frozenset(), frozenset())]  # a level whose pairs share nothing


class Case(typing.NamedTuple):
    """An agreement that reaches the floor (one way of it), and the kinds of key that list its pairs."""

    pattern: int  # its number
    points: float
    levels: tuple[str, ...]
    surely: tuple[str, ...]  # the kinds that surely list it, the cheapest first
    maybe: tuple[str, ...]  # those that only likely do
    best: tuple[str, ...]  # those to choose from: of the sure ones those without a gated block, else all, else maybe


def plan(given: str) -> str:
    """Return, as JSON, the kinds of key that a run lists its pairs with, and which agreements they leave uncertain.

    `given` is pairs.sql's key_plan. It holds the comparisons, their levels (levels(): shares says which parts of a key
    the pairs at a level have in common), and the model as weights has it: bits, name_most and prior_bits at the run's
    size, and the floor (@keep_from). It holds each kind of key with its number, its cost (the pairs its blocks hold)
    and whether any of its blocks is gated. And held has each agreement of a record with itself, with the records that
    have it: -1 says that the record can't be compared there. An agreement, one level of each comparison, reaches the
    floor if the prior and its levels' bits do (cases_of). A kind surely lists a case if the case's pairs surely share
    all its parts, and likely lists it if they nearly all do. The plan keeps the cheapest kinds that surely list every
    case that any kind surely lists, and likely list the others (cheapest_set). The gate may skip a block, so a kind
    with a gated block counts for a case only where no other surely lists it. O(P·V·G) for P agreements (at most
    10,240), V variants and G kinds, and O(G²·C) for C cases in the set's search."""
    given_plan = json.loads(given)
    cost = {x["name"]: x["cost"] for x in given_plan["kinds"]}
    cases = cases_of(given_plan, sorted(cost, key=lambda n: (cost[n], n)))
    kept = cheapest_set({c.best for c in cases if c.best}, cost)
    unsure = [c for c in cases if not c.surely]
    no_key = sorted({(c.points, c.levels) for c in unsure if not c.maybe}, key=lambda x: (-x[0], x[1]))
    likely_only = sorted({(c.points, c.levels, c.maybe) for c in unsure if c.maybe}, key=lambda x: (-x[0], x[1:]))
    return json.dumps(
        dict(
            kept=[x["kind"] for x in given_plan["kinds"] if x["name"] in kept],
            left_out=[n for n in sorted(cost, key=lambda n: (-cost[n], n)) if n not in kept],
            patterns=len({c.pattern for c in cases}),
            lists={n: len({c.pattern for c in cases if n in c.best}) for n in kept},
            holes=[dict(points=p, levels=lv) for p, lv in no_key[:10]],
            likely=[dict(points=p, levels=lv, keys=m) for p, lv, m in likely_only[:10]],
        )
    )


def cases_of(given_plan: Given, cheapest_first: list[str]) -> list[Case]:
    """Return the agreements that reach the floor, each with the kinds of key that list its pairs.

    An agreement that compares fields no two records hold together is left out, as no pair can have it. A level that is
    reached in two ways (the same address: by its code or by its street) gives a case for each.
    """
    order = given_plan["comparisons"]
    bits = {(c, i % 10 - 1): b for i, b in enumerate(given_plan["bits"]) for c in [order[i // 10]]}
    bits["name", 6] = given_plan["name_most"]  # at its most, as only two records hold the name
    words = {(lv["comparison"], lv["level"]): lv["words"] for lv in given_plan["levels"]}
    atoms = atoms_of(given_plan["levels"], bits)
    parts = {x["name"]: frozenset(x["name"].split(" + ")) for x in given_plan["kinds"]}
    gated = {x["name"] for x in given_plan["kinds"] if x["gated"]}
    possible = fields_together(given_plan["held"], order)
    cases = []
    for pattern, combo in enumerate(itertools.product(*([-1, *sorted(g for c, g in words if c == n)] for n in order))):
        at = {c: g for c, g in zip(order, combo, strict=True) if g >= 0}  # each comparison with its level
        weights = {c: bits[c, g] for c, g in at.items()}
        points = given_plan["prior_bits"] + sum(weights.values())
        if points < given_plan["floor"] or frozenset(at) not in possible:
            continue
        shown = tuple(f"{c}: {words[c, g]}" for c, g in at.items())
        for variant in itertools.product(*(atoms.get(level, NOTHING) for level in at.items())):
            sure = with_conditions(frozenset().union(*(s for s, _ in variant)), at, weights)
            likely = sure | with_conditions(frozenset().union(*(lk for _, lk in variant)), at, weights)
            surely = tuple(n for n in cheapest_first if parts[n] <= sure)
            maybe = tuple(n for n in cheapest_first if parts[n] <= likely and not parts[n] <= sure)
            best = tuple(n for n in surely if n not in gated) or surely or maybe
            cases.append(Case(pattern, round(points, 2), shown, surely, maybe, best))
    return cases


def atoms_of(levels: list[Given], bits: dict[Level, float]) -> dict[Level, list[tuple[Atoms, Atoms]]]:
    """Return what the pairs at each level share, for each way to reach it: the parts that all have, and the likely
    ones.

    A comparison none of whose agreeing levels weighs more than 0 bits (m = u: the fit saw no match agree on it, so its
    agreements fall on matches and non-matches alike, as IDs handed out one per record in sequence do) lends its parts
    to no level: its keys would list pairs by chance, as many as its neighbouring values make.
    """
    evidence = {c for (c, g), b in bits.items() if g > 0 and b > 0}  # a comparison whose agreement says something
    atoms: dict[Level, list[tuple[Atoms, Atoms]]] = {}
    for lv in (lv for lv in levels if lv["comparison"] in evidence and lv["shares"]):
        for way in lv["shares"].split(" | "):
            sure = frozenset(x for x in way.split() if not x.startswith("~"))
            likely = frozenset(x[1:] for x in way.split() if x.startswith("~"))
            atoms.setdefault((lv["comparison"], lv["level"]), []).append((sure, likely))
    return atoms


def fields_together(held: list[Given], order: list[str]) -> set[Atoms]:
    """Return the sets of comparisons whose fields two records or more hold together."""
    holders = [({c for c, g in zip(order, x["agreement"], strict=True) if g >= 0}, x["n"]) for x in held]
    return {
        frozenset(fields)
        for size in range(len(order) + 1)
        for fields in itertools.combinations(order, size)
        if sum(n for has, n in holders if has.issuperset(fields)) > 1
    }


def with_conditions(atoms: Atoms, at: dict[str, int], weights: dict[str, float]) -> Atoms:
    """Return the atoms with those that hold under a condition on the pattern: …_if_address where both records hold an
    address, and rare_name where nothing but an equal name speaks for the pair, which reaches the floor only if few
    records hold the name (its bits are given at their most)."""
    more = {f"{atom}_if_address" for atom in atoms} if "address" in at else set()
    others = sum(b for c, b in weights.items() if c != "name")
    if at.get("name") == 6 and others <= 0 and "name" in atoms:
        more.add("rare_name")
    return atoms | more


def cheapest_set(cases: Iterable[tuple[str, ...]], cost: dict[str, float]) -> set[str]:
    """Return a cheap set of kinds that lists every case, each case given as the kinds that list it.

    The cheapest set of all takes too long to find (it is the weighted set cover). This one takes the kind with the
    most new cases for its cost, again and again, then leaves one out, or trades it for one or two cheaper ones, for as
    long as that is cheaper. Of equal choices it takes the first by name, so the same counts give the same keys.
    """
    numbered = sorted(set(cases))
    lists = {n: sum(1 << i for i, names in enumerate(numbered) if n in names) for n in sorted(cost)}
    every, listed, kept = (1 << len(numbered)) - 1, 0, set[str]()
    while listed != every:
        best = max(sorted(lists), key=lambda n: (lists[n] & ~listed).bit_count() / (cost[n] + 1))
        kept.add(best)
        listed |= lists[best]
    while (better := cheaper(kept, lists, cost, every)) is not None:
        kept = better
    return kept


def cheaper(kept: set[str], lists: dict[str, int], cost: dict[str, float], every: int) -> set[str] | None:
    """Return the set with one kind left out or traded for one or two that cost less together, or None."""
    for name in sorted(kept, key=lambda n: (-cost[n], n)):
        rest, missing = kept - {name}, every
        for n in rest:
            missing &= ~lists[n]
        if not missing:
            return rest
        if trade := trade_for(name, missing, {n: x for n, x in lists.items() if n not in kept}, cost):
            return rest | trade
    return None


def trade_for(name: str, missing: int, lists: dict[str, int], cost: dict[str, float]) -> set[str]:
    """Return the cheapest one or two of `lists` that list the cases `missing` for less than `name` costs, or none."""
    able = [n for n in lists if lists[n] & missing and cost[n] < cost[name]]
    trades = [
        (sum(cost[n] + 1 for n in trade), sorted(trade))
        for trade in ({a, b} for a, b in itertools.combinations_with_replacement(able, 2))
        if not missing & ~functools.reduce(operator.or_, (lists[n] for n in trade))
    ]
    best = min(trades, default=(cost[name] + 1, []))
    return set(best[1]) if best[0] < cost[name] + 1 else set()
