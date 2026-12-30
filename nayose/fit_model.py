"""Stage 2, model: learn the Fellegi–Sunter model from the counts of model.sql, to the same numbers Splink 5.0 gives.

The model has three sorts of number:

    λ   how likely two random records are one customer: the file's pairs equal on the name and on the birth date (or the
        phone) beyond what chance gives, over the share m of matches equal on both, over the pairs that fill both.
    u   how often two different customers reach a level by chance: counted exactly where model.sql counts it, else
        measured on sampled pairs, else, when no sampled pair reached the level, an upper bound.
    m   how often one customer's two records reach a level: learned by EM sessions on the sample's pairs that share a
        value, each session starting from what the sessions before it learned. A level's m is the median of what the
        sure sessions learned, those whose pairs share two values, else of what the others did.

After learning, u is measured again on the file to be scored: in a bigger file, a field whose values grow with it agrees
by chance less often. An update scores with the model as the build left it.

fit() is a pure function, JSON in and JSON out, using the standard library only. model.sql calls it as fit_model, on
BigQuery as a Python UDF (procedures.functions) and on DuckDB alike. O(iterations · patterns · K) for K comparisons.
Sums are loops here, not sum(): Python 3.12 and later round sum() otherwise than BigQuery's 3.11.
"""

import copy
import itertools
import json
import math
import statistics
from typing import Any

START_M = 0.95  # Splink's first guess of m for a comparison's closest level
UNSEEN_M = 1e-6  # the m Splink gives a level that no pair of the session reached
MAX_ITERATIONS = 25  # Splink's max_iterations
CONVERGED = 1e-4  # Splink's em_convergence: stop once no m and no λ moves by more than this
LAMBDA_CAP = 1 - 1e-9  # the most the rescaled λ can be, a hair under 1, so that its log-odds stay finite (weights')
ANCHORS = ("birth date", "phone")  # the pairs equal on the name and on each of these are counted, exactly
REFITS = 2  # shortcut: m from λ, then λ from m, twice (START_M only starts λ off); raise it if λ still moves
DIFFERENT = 0  # the last level of each comparison

Row = dict[
    str, Any
]  # a row of one of model.sql's tables, or a level: comparison, level, kind, words; once fitted, m and u
Model = dict[str, Any]  # levels, probability (λ), fit_records and notes
Counts = dict[str, Any]  # model.sql's counts of one scope (scope_counts)
Key = tuple[str, int]  # a level, by its comparison and its number
Shares = dict[Key, float]  # each level's u
Pattern = tuple[Any, ...]  # each comparison's level in order (None: the session chose its pairs by it), then its pairs
Change = list[Any]  # a limit sensible_m held: the comparison, the level, why, the weight it had in bits


def fit(counts: str, settings: str, given_fit: str | None = None) -> str:
    """Fit the model and return it as JSON.

    `counts` holds model.sql's tables, each a list of rows; `settings` is config.toml's [model]. Without `given_fit` (a
    build), the model is learned on the sample (learn) and its u measured on the file (assemble). With `given_fit`, what
    fit returned for another file, that model is used and its u measured on this file.

    The result holds each level with m and u as fitted and as measured on the file (file_m, file_u, and bits: what a
    score adds), λ and its bits at the file's size (prior_bits), the sample's size, the notes the report reads, and the
    model."""
    tables, config = json.loads(counts), json.loads(settings)
    names = tables["comparisons"]
    levels = sorted(tables["levels"], key=lambda lv: (names.index(lv["comparison"]), -lv["level"]))
    sample = scope_counts(tables, "sample", float(config["fit_u_max_pairs"]))
    file = scope_counts(tables, "file", float(config["u_max_pairs"]))
    exact = exact_u(levels, file)
    if given_fit:
        model = json.loads(given_fit)["model"]
        if {key_of(lv) for lv in model["levels"]} != {key_of(lv) for lv in levels}:
            raise ValueError("the model given has other levels than this nayose compares: learn it with this version")
    else:
        model = learn(levels, sample, tables, config, exact)
    return fitted(model, assemble(model, file, {**sampled_u(levels, file), **exact}), file["records"])


def fitted(model: Model, scoring: Model, n: int) -> str:
    """Return what fit gives back, as JSON: the model as scored on a file of `n` records."""
    # λ is a per-pair rate, so it is rescaled to the file's size (pairs.sql's weights rescales it the same way)
    lam = min(model["probability"] * (model["fit_records"] - 1) / max(n - 1, 1), LAMBDA_CAP)
    levels = [
        dict(lv, file_m=f["m"], file_u=f["u"], bits=bits(f["m"], f["u"]))
        for lv, f in zip(model["levels"], scoring["levels"], strict=True)
    ]
    return json.dumps(
        dict(
            levels=levels,
            probability=model["probability"],
            fit_records=model["fit_records"],
            records=n,
            prior_bits=math.log2(lam / (1 - lam)),
            notes=dict(model["notes"], file_adjusted=scoring["notes"]["adjusted"]),
            model=model,
        )
    )


def key_of(lv: Row) -> Key:
    """Return a level's comparison and number."""
    return lv["comparison"], lv["level"]


def bits(m: float, u: float) -> float:
    """Return a level's weight as Splink writes it: log2(m/u), each clamped at 1e-300."""
    return math.log2(max(m, 1e-300) / max(u, 1e-300))


def of(levels: list[Row], name: str) -> list[Row]:
    """Return one comparison's levels, the closest first."""
    return [lv for lv in levels if lv["comparison"] == name]


# ---------- u: the counts made into shares ----------


def scope_counts(tables: dict[str, Any], scope: str, max_pairs: float) -> Counts:
    """Return model.sql's counts of one scope (sample, file), with the most pairs its sample was drawn to hold."""

    def rows_of(table: str) -> list[Row]:
        return [r for r in tables[table] or [] if r["scope"] == scope]

    outside = rows_of("outside")
    return dict(
        records=outside[0]["records"] if outside else 0,
        max_pairs=max_pairs,
        filled={r["comparison"]: r["filled"] for r in outside},
        outside={r["comparison"]: r["pairs"] for r in outside},
        counted={key_of(r): r["pairs"] for r in rows_of("counted")},
        sampled={key_of(r): r["pairs"] for r in rows_of("sampled")},
    )


def exact_u(levels: list[Row], counts: Counts) -> Shares:
    """Return the u of the levels that model.sql counted exactly: each a share of the pairs its comparison can compare.

    A comparison is counted from its closest level down to the first one that isn't. A level counted with no pair has no
    u. Where every level is counted, the last level's u is the rest.
    """
    out: Shares = {}
    for name, outside in ((name, pairs) for name, pairs in counts["outside"].items() if pairs):
        keys = [key_of(lv) for lv in of(levels, name)]
        counted = list(itertools.takewhile(lambda key: key in counts["counted"], keys))
        total = 0.0
        for key in (key for key in counted if counts["counted"][key] > 0):
            out[key] = float(counts["counted"][key]) / float(outside)
            total += out[key]
        if counted == keys[:-1] and total < 1:  # the one level that is never counted
            out[keys[-1]] = 1 - total
    return out


def sampled_u(levels: list[Row], counts: Counts) -> Shares:
    """Return the u of the levels that the sampled pairs reached: their pairs over the pairs that could be compared."""
    out: Shares = {}
    for name in counts["outside"]:
        its = {key_of(lv): counts["sampled"].get(key_of(lv), 0) for lv in of(levels, name)}
        out |= {key: pairs / sum(its.values()) for key, pairs in its.items() if pairs}
    return out


def u_bound(counts: Counts, name: str) -> float:
    """Return a 95% upper bound on u for a level no sampled pair reached: zero hits among the sampled pairs where the
    comparison is filled, of which there are at least the sample times its fill share squared."""
    n = counts["records"]
    filled_pairs = min(counts["max_pairs"], n * (n - 1) / 2) * (counts["filled"].get(name, 0) / n if n else 0.0) ** 2
    bound: float = 1 - 0.05 ** (1 / max(1, int(filled_pairs)))
    return bound


# ---------- the model learned on the sample ----------


def learn(levels: list[Row], counts: Counts, tables: dict[str, Any], settings: Row, file_exact: Shares) -> Model:
    """Learn the model on the sample: u, then m by the EM sessions in order and λ from the anchors, REFITS times, then m
    once more at the λ it is given with.

    `file_exact` is each counted level's u on the file, where the anchors are counted. Raises ValueError when no
    session's values join two records of the sample, or no anchor gives evidence (anchor_counts, usable)."""
    names, prior = tables["comparisons"], tables["prior"][0]
    u = {**sampled_u(levels, counts), **exact_u(levels, counts)}
    model: Model = dict(
        levels=[dict(lv, u=u.get(key_of(lv)) or u_bound(counts, lv["comparison"]), m=None) for lv in levels]
    )
    records, sessions = prior["records"], [on.split(" + ") for on in settings["em_sessions"]]
    patterns_of: dict[str, list[Pattern]] = {}
    for p in tables["patterns"] or []:
        chosen = p["session"].split(" + ")
        seen_levels = (None if name in chosen else lv for name, lv in zip(names, p["agreement"], strict=True))
        patterns_of.setdefault(p["session"], []).append((*seen_levels, p["pairs"]))
    with_pairs = [on for on in sessions if " + ".join(on) in patterns_of]
    if not with_pairs:
        raise ValueError(
            f"no two records of the {records:,} the fit samples share {' or '.join(settings['em_sessions'])}, "
            "the pairs it learns from: map those fields to filled columns"
        )
    # λ is a per-pair rate: counted on the file, it is rescaled to the sample's size, as fitted() rescales it back
    scale = (prior["file_records"] - 1) / max(records - 1, 1)
    found = anchor_counts(prior, levels, file_exact)
    anchor, lam = found[0], prior_rate(found[0], [START_M, START_M]) * scale
    for _ in range(REFITS):
        filled_m = learn_m(model, with_pairs, patterns_of, names, min(lam, LAMBDA_CAP))
        anchor, m = usable(model, found, filled_m)
        lam = prior_rate(anchor, m) * scale
    filled_m = learn_m(model, with_pairs, patterns_of, names, min(lam, LAMBDA_CAP))
    adjusted = sensible_m(model, filled_m)
    em_pairs = {" + ".join(on): sum(p[-1] for p in patterns_of[" + ".join(on)]) for on in with_pairs}
    return dict(
        model,
        probability=min(lam, LAMBDA_CAP),
        fit_records=records,
        notes=dict(
            fit_records=records,
            filled=dict(u=[key_of(lv) for lv in levels if key_of(lv) not in u], m=sorted(filled_m)),
            skipped=[on for on in settings["em_sessions"] if on not in em_pairs],
            adjusted=adjusted,
            em_pairs=em_pairs,
            prior=anchor,
        ),
    )


def anchor_counts(prior: Row, levels: list[Row], file_exact: Shares) -> list[Row]:
    """Return the file's evidence for λ: the anchors with matches beyond chance, the surest first.

    For each anchor, the name with one of ANCHORS: the pairs equal on both, those chance gives, and the pairs that fill
    both. Chance is the two levels' u on the file, multiplied: two different people agree on a name and on a birth date
    (or a phone) independently. The surest has the most matches beyond chance for the noise in its count (its square
    root). Raises ValueError when no anchor's pairs are more than chance gives.
    """
    found = []
    for other in ANCHORS:
        name = other.replace(" ", "_")
        anchored, agree = prior[f"{name}_anchored"], prior[f"{name}_pairs"]
        u_name, u_other = (file_exact.get(key_of(of(levels, x)[0])) for x in ("name", other))
        if u_name is None or u_other is None:
            continue  # a level that no pair of the file reached has no chance to take away
        filled = anchored * (anchored - 1) / 2
        chance = filled * u_name * u_other
        if agree - chance >= 1:
            found.append(dict(anchor=other, agree=agree, chance=chance, filled=filled))
    if not found:
        raise ValueError(
            f"no more pairs of the {prior['file_records']:,} records agree on name and "
            f"{' or on name and '.join(ANCHORS)} than chance gives, so the chance that two records match "
            "can't be estimated: map person_name, and birth_date or phone, to filled columns"
        )
    return sorted(found, key=lambda a: -(a["agree"] - a["chance"]) / math.sqrt(a["agree"]))


def usable(model: Model, found: list[Row], filled_m: set[Key]) -> tuple[Row, list[float]]:
    """Return the surest of the anchors `found` whose two closest levels EM learned, with those levels' m. Raises
    ValueError when there is none. `filled_m` holds the levels no session learned."""
    for a in found:
        closest = [of(model["levels"], name)[0] for name in ("name", a["anchor"])]
        if not any(key_of(lv) in filled_m for lv in closest):
            return a, [lv["m"] for lv in closest]
    raise ValueError(
        f"no EM session learned how often a match's name and {' or '.join(a['anchor'] for a in found)} "
        "are the same, which λ is counted by: add a session ([model] em_sessions) on another field"
    )


def prior_rate(anchor: Row, m: list[float]) -> float:
    """Return λ on the file: the pairs equal on both of the anchor's values beyond chance, over the share `m` of matches
    that are, over the pairs that fill both."""
    rate: float = anchor["agree"] - anchor["chance"]
    for share_of in [*m, anchor["filled"]]:
        rate = rate / share_of
    return rate


def learn_m(
    model: Model, with_pairs: list[list[str]], patterns_of: dict[str, list[Pattern]], names: list[str], lam: float
) -> set[Key]:
    """Learn each level's m by the EM sessions `with_pairs`, in order: the median of what the sure ones learned, else of
    what the others did, else its u. Return the levels whose m is their u.

    A session is sure if its pairs share two values. The pairs of the others hold people who share a home, and EM can't
    tell them from matches where little else is filled.
    """
    trained: dict[Key, list[float]] = {}  # each level's m, as each session so far learned it
    sure: dict[Key, list[float]] = {}  # the same, by the sure sessions alone
    for on in with_pairs:
        for key, value in session(model, patterns_of[" + ".join(on)], names, on, lam, trained).items():
            trained.setdefault(key, []).append(value)
            if len(on) > 1:
                sure.setdefault(key, []).append(value)
    trained |= sure
    for lv in model["levels"]:
        lv["m"] = statistics.median(trained[key_of(lv)]) if key_of(lv) in trained else lv["u"]
    return {key_of(lv) for lv in model["levels"]} - trained.keys()


def session(
    model: Model, patterns: list[Pattern], names: list[str], on: list[str], lam: float, trained: dict[Key, list[float]]
) -> dict[Key, float]:
    """Run one EM session on the pairs that share the values of the comparisons `on`, and return each level's m after
    its last iteration. A level no pair reached is left out.

    λ among these pairs starts from λ with the evidence of the closest level of each comparison in `on`: λ's odds times
    their m/u. An address gives none, as its pairs share a street, and its level's u counts the shared codes too. Each
    iteration guesses each pattern's chance of a match from λ's bits and its levels' bits (E), then counts m from those
    guesses (M). The session stops once nothing moves by CONVERGED, or after MAX_ITERATIONS.
    """

    def first_m(lv: Row) -> float:
        """Return the m a level starts from: the median of what earlier sessions learned, else Splink's guess."""
        if earlier := trained.get(key_of(lv)):
            return statistics.median(earlier)
        n = len(of(model["levels"], lv["comparison"]))
        return START_M if lv["level"] == n - 1 else (1 - START_M) / (n - 1)

    prior_odds = odds(lam)
    for lv in (of(model["levels"], name)[0] for name in on if name != "address"):
        prior_odds = (first_m(lv) / lv["u"] if lv["u"] != 0 else math.inf) * prior_odds
    lam_s = prior_odds / (1 + prior_odds)
    learns = [i for i, name in enumerate(names) if name not in on]
    order = [names[i] for i in learns]
    u = {key_of(lv): lv["u"] for lv in model["levels"] if lv["comparison"] in order}
    m: dict[Key, float | None] = {key_of(lv): first_m(lv) for lv in model["levels"] if key_of(lv) in u}
    rows = [(list(x[:-1]), x[-1]) for x in sorted((*(p[i] for i in learns), p[-1]) for p in patterns)]
    for _ in range(MAX_ITERATIONS):
        bits_at_level = {key: bits(seen(m[key]), u[key]) for key in m}
        bits_at_level |= {(n, -1): 0.0 for n in order}  # a missing comparison weighs nothing
        matches, pairs, expected = expect(rows, order, bits_at_level, math.log2(odds(lam_s)))
        new, new_lam = maximise(expected, m, order), matches / pairs
        moved = [abs(seen(new[k]) - seen(m[k])) for k in m] + [abs(new_lam - lam_s)]
        m, lam_s = new, new_lam
        if max((x for x in moved if not math.isnan(x)), default=0.0) < CONVERGED:
            break
    return {key: v for key, v in m.items() if v is not None}


def odds(p: float) -> float:
    """Return the odds of a chance `p`."""
    return p / (1 - p) if p != 1 else math.inf


def seen(m: float | None) -> float:
    """Return a level's m, or UNSEEN_M where no pair of the session reached it (None)."""
    return UNSEEN_M if m is None else m


def expect(
    rows: list[tuple[list[int], int]], order: list[str], bits_at_level: dict[Key, float], prior_bits: float
) -> tuple[float, int, dict[Key, float]]:
    """E: guess each pattern's chance of a match from its points, λ's bits and its levels' bits added left to right.

    Returns the matches expected among the pairs, the pairs, and the matches expected at each level.
    """
    expected: dict[Key, float] = {}
    matches, pairs = 0.0, 0
    for agreement, count in rows:
        total = prior_bits
        for key in zip(order, agreement, strict=True):
            total = total + bits_at_level[key]
        p = 1.0 / (1.0 + 2.0**-total) if total >= 0 else 2.0**total / (1.0 + 2.0**total)  # 2^total never overflows
        matches += p * count
        pairs += count
        for key in zip(order, agreement, strict=True):
            expected[key] = expected.get(key, 0.0) + p * count
    return matches, pairs, expected


def maximise(expected: dict[Key, float], m: dict[Key, float | None], order: list[str]) -> dict[Key, float | None]:
    """M: count each level's m from E's guesses (share); None where no pair reached it.

    The last level is the exception. Where matches agree and none differs, that is evidence too: they differ less often
    than once in all of them, which is what add-one smoothing gives the level.
    """
    new: dict[Key, float | None] = {}
    for name in order:
        filled = 0.0
        for key in sorted(k for k in expected if k[0] == name and k[1] >= 0):
            filled += expected[key]
        its = [k for k in m if k[0] == name]
        for key in its:
            new[key] = share(expected, key, filled, len(its))
        if new[name, DIFFERENT] is None and new[max(its)] is not None:
            none = {**expected, (name, DIFFERENT): 0.0}
            new[name, DIFFERENT] = share(none, (name, DIFFERENT), filled, len(its), least=0.0)
    return new


def share(expected: dict[Key, float], key: Key, filled: float, levels: int, least: float = 1e-300) -> float | None:
    """Return a level's m: its expected matches over its comparison's `filled`; None where no pair reached it.

    One match more is shared out among the comparison's `levels` (add-one smoothing). Among thousands of matches it
    moves no m by much, but a level that a few matches never reached can't weigh -50 bits: m is at least 1/(levels ·
    (filled + 1))."""
    if key not in expected or not filled or expected[key] / filled < least:
        return None  # no pair reached it, or only pairs whose chance of a match is nothing
    return (expected[key] + 1 / levels) / (filled + 1)


# ---------- m held to what makes sense ----------


def sensible_m(model: Model, filled: set[Key]) -> list[Change]:
    """Hold EM's m to three limits, each where the sample gave EM nothing to go by, and return what changed.

    - A close level stands for a typo in a value that matches share. Where no match was equal in training (each equal
      level's m was filled as its u), a close one only means neighbouring values, such as IDs handed out in sequence: no
      evidence, so m = u and the level weighs 0 bits.
    - Partial agreement is never more evidence against a match than none: a level weighs at least what "different" does.
    - A closer agreement is never less evidence than a looser one: a level weighs at least each level below it.
    """
    out: list[Change] = []
    for name in dict.fromkeys(lv["comparison"] for lv in model["levels"]):
        its = of(model["levels"], name)
        out += close_without_equal(its, filled) + at_least_looser(its)
    return out


def close_without_equal(its: list[Row], filled: set[Key]) -> list[Change]:
    """Give the close levels of a comparison no weight where no match was equal in training. Return what changed."""
    if any(key_of(lv) not in filled for lv in its if lv["kind"] == "equal"):
        return []
    close = [lv for lv in its if lv["kind"] == "close" and lv["m"] != lv["u"]]
    return [held(lv, lv["u"], "no equal value among matches: 0 bits") for lv in close]


def at_least_looser(its: list[Row]) -> list[Change]:
    """Give each level of a comparison, the closest first, at least the weight of each level below it. Return what
    changed."""
    out: list[Change] = []
    *closer, different = its
    floor, why = different["m"] / different["u"], "less than no agreement: that weight"
    for lv in reversed(closer):
        if lv["m"] / lv["u"] < floor:
            out.append(held(lv, lv["u"] * floor, why))
        if lv["m"] / lv["u"] > floor:
            floor, why = lv["m"] / lv["u"], "less than a looser agreement: that level's weight"
    return out


def held(lv: Row, m: float, why: str) -> Change:
    """Set a level's m, and return the change with the weight that the level had."""
    change = [lv["comparison"], lv["level"], why, round(math.log2(lv["m"] / lv["u"]), 2)]
    lv["m"] = m
    return change


def assemble(model: Model, counts: Counts, u: Shares) -> Model:
    """Return the model with each level's u measured on the file, else the bound. A level never seen in training keeps
    m = u, 0 bits. m and λ stay as fitted, within sensible_m's limits again."""
    filled_m = {(name, level) for name, level in model["notes"]["filled"]["m"]}
    out = copy.deepcopy(model)
    for lv in out["levels"]:
        lv["u"] = u.get(key_of(lv)) or u_bound(counts, lv["comparison"])
        if key_of(lv) in filled_m:
            lv["m"] = lv["u"]
    out["notes"] = {**out["notes"], "adjusted": sensible_m(out, filled_m)}
    return out
