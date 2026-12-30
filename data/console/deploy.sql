CREATE OR REPLACE PROCEDURE `aig-sonpo-data-x.cif_dm_masked_data`.build(v_new_run BOOL)
BEGIN
SELECT ERROR('deploy: the last deploy did not finish; deploy again');
END;

CREATE OR REPLACE PROCEDURE `aig-sonpo-data-x.cif_dm_masked_data`.decide()
BEGIN
SELECT ERROR('deploy: the last deploy did not finish; deploy again');
END;

CREATE OR REPLACE PROCEDURE `aig-sonpo-data-x.cif_dm_masked_data`.match(v_threshold FLOAT64)
BEGIN
SELECT ERROR('deploy: the last deploy did not finish; deploy again');
END;

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.cl_jaro_winkler_cut(a STRING, b STRING, threshold FLOAT64) RETURNS FLOAT64 LANGUAGE js AS r"""// The character-level comparison functions as DuckDB's twins score them (engines.py: rapidfuzz 3), for
// BigQuery's JavaScript UDFs: each takes two strings (code points, not UTF-16 units). Jaro and Jaro–Winkler are float32s,
// as rapidfuzz's cpdist returns them, the rest as it does: so the last bit of the double, which rapidfuzz's builds round
// differently (arm64 fuses Jaro–Winkler's boost into one multiply-add), never reaches a comparison.
function chars(s) { return Array.from(s); }

function jaro_double(a, b) {
  const x = chars(a), y = chars(b);
  if (!x.length && !y.length) return 1.0;
  if (!x.length || !y.length) return 0.0;
  const window = Math.max(0, Math.floor(Math.max(x.length, y.length) / 2) - 1);
  const xm = new Array(x.length).fill(false), ym = new Array(y.length).fill(false);
  let m = 0;
  for (let i = 0; i < x.length; i++) {
    const lo = Math.max(0, i - window), hi = Math.min(y.length - 1, i + window);
    for (let j = lo; j <= hi; j++) {
      if (!ym[j] && x[i] === y[j]) { xm[i] = ym[j] = true; m++; break; }
    }
  }
  if (!m) return 0.0;
  let t = 0, k = 0;
  for (let i = 0; i < x.length; i++) {
    if (!xm[i]) continue;
    while (!ym[k]) k++;
    if (x[i] !== y[k]) t++;
    k++;
  }
  t = Math.floor(t / 2);
  return (m / x.length + m / y.length + (m - t) / m) / 3.0;
}

function jaro_winkler(a, b) {  // the prefix boost on Jaro past 0.7, the first four characters at most
  const sim = jaro_double(a, b), x = chars(a), y = chars(b);
  if (sim <= 0.7) return Math.fround(sim);
  let prefix = 0;
  while (prefix < 4 && prefix < x.length && prefix < y.length && x[prefix] === y[prefix]) prefix++;
  return Math.fround(sim + prefix * 0.1 * (1.0 - sim));
}

function damerau_levenshtein(a, b) {  // unrestricted (rapidfuzz's DamerauLevenshtein): adjacent swaps, any edits between
  const x = chars(a), y = chars(b), last = new Map(), max = x.length + y.length;
  const d = Array.from({length: x.length + 2}, () => new Array(y.length + 2).fill(0));
  d[0][0] = max;
  for (let i = 0; i <= x.length; i++) { d[i + 1][0] = max; d[i + 1][1] = i; }
  for (let j = 0; j <= y.length; j++) { d[0][j + 1] = max; d[1][j + 1] = j; }
  for (let i = 1; i <= x.length; i++) {
    let db = 0;
    for (let j = 1; j <= y.length; j++) {
      const i1 = last.get(y[j - 1]) || 0, j1 = db, cost = x[i - 1] === y[j - 1] ? 0 : 1;
      if (!cost) db = j;
      d[i + 1][j + 1] = Math.min(d[i][j] + cost, d[i + 1][j] + 1, d[i][j + 1] + 1, d[i1][j1] + (i - i1 - 1) + 1 + (j - j1 - 1));
    }
    last.set(x[i - 1], i);
  }
  return d[x.length + 1][y.length + 1];
}

function hamming(a, b) {  // rapidfuzz pads the shorter at its end: each missing character one more
  const x = chars(a), y = chars(b), n = Math.max(x.length, y.length);
  let dist = 0;
  for (let i = 0; i < n; i++) if (i >= x.length || i >= y.length || x[i] !== y[i]) dist++;
  return dist;
}

return a === null || b === null ? null : jaro_winkler(a, b);""";

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.cl_levenshtein_cut(a STRING, b STRING, threshold FLOAT64) AS (CAST(LEAST(EDIT_DISTANCE(a, b), FLOOR(threshold) + 1) AS FLOAT64));

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.cl_damerau_levenshtein_js(a STRING, b STRING, threshold FLOAT64) RETURNS FLOAT64 LANGUAGE js AS r"""// The character-level comparison functions as DuckDB's twins score them (engines.py: rapidfuzz 3), for
// BigQuery's JavaScript UDFs: each takes two strings (code points, not UTF-16 units). Jaro and Jaro–Winkler are float32s,
// as rapidfuzz's cpdist returns them, the rest as it does: so the last bit of the double, which rapidfuzz's builds round
// differently (arm64 fuses Jaro–Winkler's boost into one multiply-add), never reaches a comparison.
function chars(s) { return Array.from(s); }

function jaro_double(a, b) {
  const x = chars(a), y = chars(b);
  if (!x.length && !y.length) return 1.0;
  if (!x.length || !y.length) return 0.0;
  const window = Math.max(0, Math.floor(Math.max(x.length, y.length) / 2) - 1);
  const xm = new Array(x.length).fill(false), ym = new Array(y.length).fill(false);
  let m = 0;
  for (let i = 0; i < x.length; i++) {
    const lo = Math.max(0, i - window), hi = Math.min(y.length - 1, i + window);
    for (let j = lo; j <= hi; j++) {
      if (!ym[j] && x[i] === y[j]) { xm[i] = ym[j] = true; m++; break; }
    }
  }
  if (!m) return 0.0;
  let t = 0, k = 0;
  for (let i = 0; i < x.length; i++) {
    if (!xm[i]) continue;
    while (!ym[k]) k++;
    if (x[i] !== y[k]) t++;
    k++;
  }
  t = Math.floor(t / 2);
  return (m / x.length + m / y.length + (m - t) / m) / 3.0;
}

function jaro_winkler(a, b) {  // the prefix boost on Jaro past 0.7, the first four characters at most
  const sim = jaro_double(a, b), x = chars(a), y = chars(b);
  if (sim <= 0.7) return Math.fround(sim);
  let prefix = 0;
  while (prefix < 4 && prefix < x.length && prefix < y.length && x[prefix] === y[prefix]) prefix++;
  return Math.fround(sim + prefix * 0.1 * (1.0 - sim));
}

function damerau_levenshtein(a, b) {  // unrestricted (rapidfuzz's DamerauLevenshtein): adjacent swaps, any edits between
  const x = chars(a), y = chars(b), last = new Map(), max = x.length + y.length;
  const d = Array.from({length: x.length + 2}, () => new Array(y.length + 2).fill(0));
  d[0][0] = max;
  for (let i = 0; i <= x.length; i++) { d[i + 1][0] = max; d[i + 1][1] = i; }
  for (let j = 0; j <= y.length; j++) { d[0][j + 1] = max; d[1][j + 1] = j; }
  for (let i = 1; i <= x.length; i++) {
    let db = 0;
    for (let j = 1; j <= y.length; j++) {
      const i1 = last.get(y[j - 1]) || 0, j1 = db, cost = x[i - 1] === y[j - 1] ? 0 : 1;
      if (!cost) db = j;
      d[i + 1][j + 1] = Math.min(d[i][j] + cost, d[i + 1][j] + 1, d[i][j + 1] + 1, d[i1][j1] + (i - i1 - 1) + 1 + (j - j1 - 1));
    }
    last.set(x[i - 1], i);
  }
  return d[x.length + 1][y.length + 1];
}

function hamming(a, b) {  // rapidfuzz pads the shorter at its end: each missing character one more
  const x = chars(a), y = chars(b), n = Math.max(x.length, y.length);
  let dist = 0;
  for (let i = 0; i < n; i++) if (i >= x.length || i >= y.length || x[i] !== y[i]) dist++;
  return dist;
}

return a === null || b === null ? null : damerau_levenshtein(a, b);""";

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.cl_damerau_levenshtein_cut(a STRING, b STRING, threshold FLOAT64) AS (CAST(CASE WHEN a IS NULL OR b IS NULL THEN NULL
  WHEN threshold >= 2 THEN `aig-sonpo-data-x.cif_dm_masked_data`.cl_damerau_levenshtein_js(a, b, threshold)
  ELSE CASE WHEN a = b THEN 0
    WHEN EXISTS (SELECT 1 FROM UNNEST(GENERATE_ARRAY(1, GREATEST(LENGTH(a), LENGTH(b)))) AS i
                 WHERE CONCAT(LEFT(a, i - 1), SUBSTR(a, i + 1)) IN (b, CONCAT(LEFT(b, i - 1), SUBSTR(b, i + 1)))
                    OR CONCAT(LEFT(b, i - 1), SUBSTR(b, i + 1)) = a
                    OR CONCAT(LEFT(a, i - 1), SUBSTR(a, i + 1, 1), SUBSTR(a, i, 1), SUBSTR(a, i + 2)) = b) THEN 1
    ELSE 2 END END AS FLOAT64));

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.cl_hamming_js(a STRING, b STRING, threshold FLOAT64) RETURNS FLOAT64 LANGUAGE js AS r"""// The character-level comparison functions as DuckDB's twins score them (engines.py: rapidfuzz 3), for
// BigQuery's JavaScript UDFs: each takes two strings (code points, not UTF-16 units). Jaro and Jaro–Winkler are float32s,
// as rapidfuzz's cpdist returns them, the rest as it does: so the last bit of the double, which rapidfuzz's builds round
// differently (arm64 fuses Jaro–Winkler's boost into one multiply-add), never reaches a comparison.
function chars(s) { return Array.from(s); }

function jaro_double(a, b) {
  const x = chars(a), y = chars(b);
  if (!x.length && !y.length) return 1.0;
  if (!x.length || !y.length) return 0.0;
  const window = Math.max(0, Math.floor(Math.max(x.length, y.length) / 2) - 1);
  const xm = new Array(x.length).fill(false), ym = new Array(y.length).fill(false);
  let m = 0;
  for (let i = 0; i < x.length; i++) {
    const lo = Math.max(0, i - window), hi = Math.min(y.length - 1, i + window);
    for (let j = lo; j <= hi; j++) {
      if (!ym[j] && x[i] === y[j]) { xm[i] = ym[j] = true; m++; break; }
    }
  }
  if (!m) return 0.0;
  let t = 0, k = 0;
  for (let i = 0; i < x.length; i++) {
    if (!xm[i]) continue;
    while (!ym[k]) k++;
    if (x[i] !== y[k]) t++;
    k++;
  }
  t = Math.floor(t / 2);
  return (m / x.length + m / y.length + (m - t) / m) / 3.0;
}

function jaro_winkler(a, b) {  // the prefix boost on Jaro past 0.7, the first four characters at most
  const sim = jaro_double(a, b), x = chars(a), y = chars(b);
  if (sim <= 0.7) return Math.fround(sim);
  let prefix = 0;
  while (prefix < 4 && prefix < x.length && prefix < y.length && x[prefix] === y[prefix]) prefix++;
  return Math.fround(sim + prefix * 0.1 * (1.0 - sim));
}

function damerau_levenshtein(a, b) {  // unrestricted (rapidfuzz's DamerauLevenshtein): adjacent swaps, any edits between
  const x = chars(a), y = chars(b), last = new Map(), max = x.length + y.length;
  const d = Array.from({length: x.length + 2}, () => new Array(y.length + 2).fill(0));
  d[0][0] = max;
  for (let i = 0; i <= x.length; i++) { d[i + 1][0] = max; d[i + 1][1] = i; }
  for (let j = 0; j <= y.length; j++) { d[0][j + 1] = max; d[1][j + 1] = j; }
  for (let i = 1; i <= x.length; i++) {
    let db = 0;
    for (let j = 1; j <= y.length; j++) {
      const i1 = last.get(y[j - 1]) || 0, j1 = db, cost = x[i - 1] === y[j - 1] ? 0 : 1;
      if (!cost) db = j;
      d[i + 1][j + 1] = Math.min(d[i][j] + cost, d[i + 1][j] + 1, d[i][j + 1] + 1, d[i1][j1] + (i - i1 - 1) + 1 + (j - j1 - 1));
    }
    last.set(x[i - 1], i);
  }
  return d[x.length + 1][y.length + 1];
}

function hamming(a, b) {  // rapidfuzz pads the shorter at its end: each missing character one more
  const x = chars(a), y = chars(b), n = Math.max(x.length, y.length);
  let dist = 0;
  for (let i = 0; i < n; i++) if (i >= x.length || i >= y.length || x[i] !== y[i]) dist++;
  return dist;
}

return a === null || b === null ? null : hamming(a, b);""";

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.cl_hamming_cut(a STRING, b STRING, threshold FLOAT64) AS (CAST(CASE WHEN a IS NULL OR b IS NULL THEN NULL
  WHEN threshold >= 2 THEN `aig-sonpo-data-x.cif_dm_masked_data`.cl_hamming_js(a, b, threshold)
  ELSE CASE WHEN a = b THEN 0
    WHEN LENGTH(a) <> LENGTH(b)
      THEN IF(ABS(LENGTH(a) - LENGTH(b)) = 1 AND (STARTS_WITH(a, b) OR STARTS_WITH(b, a)), 1, 2)
    WHEN EXISTS (SELECT 1 FROM UNNEST(GENERATE_ARRAY(1, LENGTH(a))) AS i
                 WHERE LEFT(a, i - 1) = LEFT(b, i - 1) AND SUBSTR(a, i + 1) = SUBSTR(b, i + 1)) THEN 1
    ELSE 2 END END AS FLOAT64));

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.er_hash(x ANY TYPE) AS (CAST(CONCAT('0x', SUBSTR(TO_HEX(MD5(COALESCE(CAST(x AS STRING), ''))), 1, 15)) AS INT64));

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.key_hash(x STRING) AS (FARM_FINGERPRINT(x));

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.at_levels(agreement ANY TYPE, items ANY TYPE) AS (ARRAY(SELECT items[OFFSET(10 * place + level + 1)] FROM UNNEST(agreement) AS level WITH OFFSET AS place ORDER BY place));

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.total(a ANY TYPE) AS ((SELECT SUM(x) FROM UNNEST(a) AS x));

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.row_hash(r ANY TYPE) AS (FARM_FINGERPRINT(TO_JSON_STRING(r)));

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.nfkc(x STRING) AS (NORMALIZE(x, NFKC));

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.fit_model(counts STRING, settings STRING, given_fit STRING) RETURNS STRING LANGUAGE python OPTIONS (runtime_version = 'python-3.11', entry_point = 'fit') AS r'''"""Stage 2, model: learn the Fellegi–Sunter model from the counts of model.sql, to the same numbers Splink 5.0 gives.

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
''';

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.plan_keys(given STRING) RETURNS STRING LANGUAGE python OPTIONS (runtime_version = 'python-3.11', entry_point = 'plan') AS r'''"""Stage 3, pairs: choose the kinds of key that list the pairs.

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
''';

-- nayose in one place: what it compares, which records it looks at, and when two values agree. Every job runs this file
-- first, and the other files call its functions by name. docs/domain.md explains the words.
--
--   1. The lists       the comparisons, their levels, the kinds of blocking key and the strict rules
--   2. The agreement   how closely two records agree: their level in each comparison, in the order of comparisons()
--   3. The close tests of the strict rules
--   4. The intake      how a value of the source is read
--   5. The steps that several files share
--
-- To add a comparison, name it in comparisons(), give it its levels in levels() and its function in agreement_of(). Its
-- keys go to key_kinds(), its parts to pairs.sql, and what is counted of it to model.sql.


-- ==================== 1. The lists ====================

-- The comparisons, in the order of a pair's agreement.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.comparisons() AS (
  ['name', 'company', 'address', 'phone', 'customer number', 'birth date']
);


-- The levels of each comparison, the closest first.
--   kind     equal (the values are equal in some form), close (they are nearly equal) or different
--   words    how people read the level: on the page, in the report and in open_pairs
--   shares   the parts of a key (pairs.sql) that all pairs at the level have in common. ~ marks a part that nearly all
--            of them have, and | stands between two ways to reach the level
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.levels() AS ([
  STRUCT('name' AS comparison, 6 AS level, 'equal' AS kind, 'the same' AS words,
         'name name_first name_last name_typo' AS shares),
  STRUCT('name', 5, 'equal', 'the same but for voiced or small kana', 'name name_first name_last name_typo'),
  STRUCT('name', 4, 'equal', 'the same but for long vowels', 'name name_first name_last ~name_typo'),
  STRUCT('name', 3, 'close', 'nearly the same', 'name_first ~name_typo | name_last ~name_typo'),
  STRUCT('name', 2, 'equal', 'the same given name', 'given_name'),
  STRUCT('name', 1, 'close', 'similar', ''),
  STRUCT('name', 0, 'different', 'different', ''),
  STRUCT('company', 2, 'equal', 'the same but for the legal form', 'company'),
  STRUCT('company', 1, 'close', 'similar', ''),
  STRUCT('company', 0, 'different', 'different', ''),
  STRUCT('address', 3, 'equal', 'the same, building aside',
         'address_code ~postal_code ~address_start | address address_start ~postal_code'),
  STRUCT('address', 2, 'close', 'one or two characters apart', '~address_start'),
  STRUCT('address', 1, 'equal', 'the same postal code', 'postal_code'),
  STRUCT('address', 0, 'different', 'different', ''),
  STRUCT('phone', 2, 'equal', 'a number in common', 'phone phone_typo'),
  STRUCT('phone', 1, 'close', 'one digit apart', 'phone_typo'),
  STRUCT('phone', 0, 'different', 'different', ''),
  STRUCT('customer number', 2, 'equal', 'the same', 'customer_number customer_number_typo'),
  STRUCT('customer number', 1, 'close', 'one digit apart', 'customer_number_typo'),
  STRUCT('customer number', 0, 'different', 'different', ''),
  STRUCT('birth date', 2, 'equal', 'the same', 'birth_date birth_date_typo'),
  STRUCT('birth date', 1, 'close', 'one digit apart', 'birth_date_typo'),
  STRUCT('birth date', 0, 'different', 'different', '')
]);


-- The kinds of blocking key: the menu that each build chooses from (plan_keys.py). A kind's name says its parts, and
-- its place in the list, counted from 0, is its number. The list holds 62 kinds at most: a kind is a bit of an INT64.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.key_kinds() AS ([
  'name', 'rare_name', 'company', 'birth_date', 'phone', 'phone_typo', 'postal_code', 'address_code', 'address',
  'customer_number', 'customer_number_typo',
  -- a field alone, among the records that hold an address: a close address shares no value of its own
  'name_if_address', 'given_name_if_address', 'company_if_address', 'birth_date_if_address',
  'name_typo + address_start', 'name + birth_date_typo', 'given_name + birth_date', 'name_first + birth_date',
  'name_last + birth_date', 'company + birth_date_typo',
  'name + phone_typo', 'given_name + phone_typo', 'name_first + phone_typo', 'name_last + phone_typo',
  'company + phone_typo',
  'name + postal_code', 'given_name + postal_code', 'name_first + postal_code', 'name_last + postal_code',
  'company + postal_code',
  'name + address_code', 'given_name + address_code', 'name_first + address_code', 'name_last + address_code',
  'company + address_code',
  'name + address', 'given_name + address', 'name_first + address', 'name_last + address', 'company + address',
  -- two parts that each forgive a typo would make a key of each pair of their values: about a hundred for a record
  'birth_date + phone_typo', 'birth_date_typo + phone', 'birth_date_typo + postal_code',
  'birth_date_typo + address_code', 'birth_date_typo + address',
  'phone_typo + postal_code', 'phone_typo + address_code', 'phone_typo + address'
]);


-- The strict rules: the pairs that share the parts of one are kept, whatever their points. After ~ stand the fields
-- that must be close (section 3). If several rules find a pair, the first one names it. A rule with more parts is not
-- needless beside a wider one: a key that many records share is left out (pairs.sql), and the narrower key then still
-- finds its pairs.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.strict_rules() AS ([
  'customer_number + name', 'customer_number + company', 'customer_number + phone',
  'name + address_code + phone', 'company + address_code + phone', 'given_name + address_code + phone',
  'customer_number ~ name', 'address_code + phone ~ name', 'address_code + phone ~ company',
  'phone + address_start ~ name ~ address', 'name + address_code ~ phone', 'phone + postal_code ~ company'
]);



-- ==================== 2. The agreement ====================
-- Each function below gives two records' level in one comparison: the first level whose test they pass, or -1 if one of
-- them lacks the value. x and y are the two records. A record can hold several phones, addresses and customer numbers,
-- so the level is the best that any value of one reaches with any value of the other. The cl_*_cut functions measure
-- how alike two texts are, character by character (engines.py). They are the slowest part, so each CASE tries the cheap
-- tests first: equality, then the lengths, then the distance.

-- shares is TRUE if two lists hold a value in common, and both_hold if both hold any.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.shares(a ANY TYPE, b ANY TYPE) AS (
  EXISTS (SELECT 1 FROM UNNEST(a) AS v WHERE v IN UNNEST(b))
);

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.both_hold(a ANY TYPE, b ANY TYPE) AS (ARRAY_LENGTH(a) > 0 AND ARRAY_LENGTH(b) > 0);


-- may_be_one_edit and may_be_two_edits are TRUE if two values may be that many edits apart: an edit changes, adds or
-- drops one character, or swaps two neighbours. One edit leaves the first half or the last half of a value whole, and
-- two edits leave one of its three thirds whole. They use equalities alone, so they are quick.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.may_be_one_edit(a STRING, b STRING) AS (
  ABS(LENGTH(a) - LENGTH(b)) <= 1
  AND (LEFT(a, DIV(LEAST(LENGTH(a), LENGTH(b)) - 1, 2)) = LEFT(b, DIV(LEAST(LENGTH(a), LENGTH(b)) - 1, 2))
       OR RIGHT(a, DIV(LEAST(LENGTH(a), LENGTH(b)) - 1, 2)) = RIGHT(b, DIV(LEAST(LENGTH(a), LENGTH(b)) - 1, 2)))
);

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.may_be_two_edits(a STRING, b STRING) AS (
  ABS(LENGTH(a) - LENGTH(b)) <= 2
  AND (STRPOS(b, LEFT(a, DIV(LENGTH(a), 3))) > 0
       OR STRPOS(b, SUBSTR(a, DIV(LENGTH(a), 3) + 1, DIV(LENGTH(a), 3))) > 0
       OR STRPOS(b, SUBSTR(a, 2 * DIV(LENGTH(a), 3) + 1)) > 0)
);


-- one_typo is TRUE if two values are one edit apart (Damerau–Levenshtein).
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.one_typo(a STRING, b STRING) AS (
  CASE WHEN NOT `aig-sonpo-data-x.cif_dm_masked_data`.may_be_one_edit(a, b) THEN FALSE ELSE `aig-sonpo-data-x.cif_dm_masked_data`.cl_damerau_levenshtein_cut(a, b, 1) <= 1 END
);


-- name_most is the most that two names' Jaro–Winkler similarity can be: it never rules out a pair that would pass. Jaro
-- grows with the letters that match, and two names have no more matches than the letters that both hold (the 1s that
-- their masks share, records.sql), plus the smaller one's repeats. A common start of up to 4 letters raises it. A name
-- that isn't katakana alone has no mask, so its bound is 1.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.letters_in(x ANY TYPE) AS (
  BIT_COUNT(x.name_letters_lo) + BIT_COUNT(x.name_letters_hi)
);

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.common_start(a STRING, b STRING) AS (
  CASE WHEN LEFT(a, 4) = LEFT(b, 4) THEN 4 WHEN LEFT(a, 3) = LEFT(b, 3) THEN 3 WHEN LEFT(a, 2) = LEFT(b, 2) THEN 2
       WHEN LEFT(a, 1) = LEFT(b, 1) THEN 1 ELSE 0 END
);

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.name_most(x ANY TYPE, y ANY TYPE) AS (
  IF(x.name_one_byte IS NULL OR y.name_one_byte IS NULL, 1,
     1 - (1 - (LEAST(BIT_COUNT(x.name_letters_lo & y.name_letters_lo) + BIT_COUNT(x.name_letters_hi & y.name_letters_hi)
                     + LEAST(LENGTH(x.name_one_byte) - `aig-sonpo-data-x.cif_dm_masked_data`.letters_in(x), LENGTH(y.name_one_byte) - `aig-sonpo-data-x.cif_dm_masked_data`.letters_in(y)),
                     LENGTH(x.name_one_byte), LENGTH(y.name_one_byte))
               * (1 / LENGTH(x.name_one_byte) + 1 / LENGTH(y.name_one_byte)) + 1) / 3)
         * (1 - CAST(0.1 AS FLOAT64) * `aig-sonpo-data-x.cif_dm_masked_data`.common_start(x.name_folded, y.name_folded)))
);


-- The name has two functions, as BigQuery measures an argument once per pair. DuckDB measures it at each place that
-- reads it, so the test that most pairs fail comes first. name_similarity is NULL if an equality settles the level, and
-- 0 where name_most rules out 0.75. The bound is tested a hair under, as a score is a float32.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.name_similarity(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN x.person_name IS NULL OR y.person_name IS NULL OR x.name_reading = y.name_reading THEN NULL
    WHEN `aig-sonpo-data-x.cif_dm_masked_data`.name_most(x, y) < CAST(0.749999 AS FLOAT64) THEN CAST(0 AS FLOAT64)
    ELSE `aig-sonpo-data-x.cif_dm_masked_data`.cl_jaro_winkler_cut(IF(y.name_one_byte IS NULL, x.name_folded, COALESCE(x.name_one_byte, x.name_folded)),
                             IF(x.name_one_byte IS NULL, y.name_folded, COALESCE(y.name_one_byte, y.name_folded)),
                             CAST(0.75 AS FLOAT64))
  END
);

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.name_level(x ANY TYPE, y ANY TYPE, similarity FLOAT64) AS (
  CASE
    WHEN x.person_name IS NULL OR y.person_name IS NULL THEN -1
    WHEN x.person_name = y.person_name THEN 6
    WHEN x.name_folded = y.name_folded THEN 5
    WHEN x.name_reading = y.name_reading THEN 4
    WHEN similarity >= CAST(0.75 AS FLOAT64)
      THEN CASE WHEN similarity >= CAST(0.95 AS FLOAT64) THEN 3
                WHEN x.given_name_folded = y.given_name_folded THEN 2 ELSE 1 END
    WHEN x.given_name_folded = y.given_name_folded THEN 2
    ELSE 0
  END
);


CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.company_level(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN x.company_folded IS NULL OR y.company_folded IS NULL THEN -1
    WHEN x.company_folded = y.company_folded THEN 2
    WHEN `aig-sonpo-data-x.cif_dm_masked_data`.cl_jaro_winkler_cut(x.company_folded, y.company_folded, CAST(0.8 AS FLOAT64)) >= CAST(0.8 AS FLOAT64) THEN 1
    ELSE 0
  END
);


CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.address_level(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN NOT `aig-sonpo-data-x.cif_dm_masked_data`.both_hold(x.address_codes, y.address_codes) AND NOT `aig-sonpo-data-x.cif_dm_masked_data`.both_hold(x.streets, y.streets)
      AND NOT `aig-sonpo-data-x.cif_dm_masked_data`.both_hold(x.postal_codes, y.postal_codes) THEN -1
    WHEN `aig-sonpo-data-x.cif_dm_masked_data`.shares(x.address_codes, y.address_codes) OR `aig-sonpo-data-x.cif_dm_masked_data`.shares(x.streets, y.streets) THEN 3
    WHEN EXISTS (SELECT 1 FROM UNNEST(x.streets) AS p, UNNEST(y.streets) AS q
                 WHERE CASE WHEN NOT `aig-sonpo-data-x.cif_dm_masked_data`.may_be_two_edits(p, q) THEN FALSE ELSE `aig-sonpo-data-x.cif_dm_masked_data`.cl_levenshtein_cut(p, q, 2) <= 2 END)
      THEN 2
    WHEN `aig-sonpo-data-x.cif_dm_masked_data`.shares(x.postal_codes, y.postal_codes) THEN 1
    ELSE 0
  END
);


-- A phone is one digit apart by the Hamming distance, which pads the shorter number at its end.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.phone_level(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN NOT `aig-sonpo-data-x.cif_dm_masked_data`.both_hold(x.phones, y.phones) THEN -1
    WHEN `aig-sonpo-data-x.cif_dm_masked_data`.shares(x.phones, y.phones) THEN 2
    WHEN EXISTS (SELECT 1 FROM UNNEST(x.phones) AS p, UNNEST(y.phones) AS q
                 WHERE CASE WHEN NOT `aig-sonpo-data-x.cif_dm_masked_data`.may_be_one_edit(p, q) THEN FALSE ELSE `aig-sonpo-data-x.cif_dm_masked_data`.cl_hamming_cut(p, q, 1) <= 1 END) THEN 1
    ELSE 0
  END
);


CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.customer_number_level(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN NOT `aig-sonpo-data-x.cif_dm_masked_data`.both_hold(x.customer_numbers, y.customer_numbers) THEN -1
    WHEN `aig-sonpo-data-x.cif_dm_masked_data`.shares(x.customer_numbers, y.customer_numbers) THEN 2
    WHEN EXISTS (SELECT 1 FROM UNNEST(x.customer_numbers) AS p, UNNEST(y.customer_numbers) AS q WHERE `aig-sonpo-data-x.cif_dm_masked_data`.one_typo(p, q))
      THEN 1
    ELSE 0
  END
);


CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.birth_date_level(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN x.birth_date IS NULL OR y.birth_date IS NULL THEN -1
    WHEN x.birth_date = y.birth_date THEN 2
    WHEN `aig-sonpo-data-x.cif_dm_masked_data`.one_typo(x.birth_date, y.birth_date) THEN 1
    ELSE 0
  END
);


-- agreement_of is how two records agree as a whole. A pair keeps it as one value, a list of levels.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.agreement_of(x ANY TYPE, y ANY TYPE) AS ([
  `aig-sonpo-data-x.cif_dm_masked_data`.name_level(x, y, `aig-sonpo-data-x.cif_dm_masked_data`.name_similarity(x, y)), `aig-sonpo-data-x.cif_dm_masked_data`.company_level(x, y), `aig-sonpo-data-x.cif_dm_masked_data`.address_level(x, y), `aig-sonpo-data-x.cif_dm_masked_data`.phone_level(x, y),
  `aig-sonpo-data-x.cif_dm_masked_data`.customer_number_level(x, y), `aig-sonpo-data-x.cif_dm_masked_data`.birth_date_level(x, y)
]);



-- ==================== 3. The close tests of the strict rules ====================
-- A name is close within two edits, a company within one, and an address from a Jaro–Winkler similarity of 0.9. A phone
-- is close at any level above different. A name compares its one-byte copies if both have one, as they compare faster.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.near_name(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN x.name_folded IS NULL OR y.name_folded IS NULL THEN FALSE
    WHEN x.name_folded = y.name_folded THEN TRUE
    WHEN ABS(LENGTH(x.name_folded) - LENGTH(y.name_folded)) > 2 THEN FALSE
    ELSE `aig-sonpo-data-x.cif_dm_masked_data`.cl_damerau_levenshtein_cut(
      IF(y.name_one_byte IS NULL, x.name_folded, COALESCE(x.name_one_byte, x.name_folded)),
      IF(x.name_one_byte IS NULL, y.name_folded, COALESCE(y.name_one_byte, y.name_folded)), 2) <= 2
  END
);

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.near_company(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN x.company_folded IS NULL OR y.company_folded IS NULL THEN FALSE
    WHEN x.company_folded = y.company_folded THEN TRUE
    WHEN ABS(LENGTH(x.company_folded) - LENGTH(y.company_folded)) > 1 THEN FALSE
    ELSE `aig-sonpo-data-x.cif_dm_masked_data`.cl_levenshtein_cut(x.company_folded, y.company_folded, 1) <= 1
  END
);

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.near_address(x ANY TYPE, y ANY TYPE) AS (
  EXISTS (SELECT 1 FROM UNNEST(x.streets) AS p, UNNEST(y.streets) AS q
          WHERE CASE WHEN p = q THEN TRUE
                     ELSE `aig-sonpo-data-x.cif_dm_masked_data`.cl_jaro_winkler_cut(p, q, CAST(0.9 AS FLOAT64)) >= CAST(0.9 AS FLOAT64) END)
);


-- is_close tests every field that stands after a ~ in a rule's name.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.is_close(rule STRING, x ANY TYPE, y ANY TYPE) AS (
  CASE WHEN STRPOS(rule, '~ name') > 0 AND NOT `aig-sonpo-data-x.cif_dm_masked_data`.near_name(x, y) THEN FALSE
       WHEN STRPOS(rule, '~ company') > 0 AND NOT `aig-sonpo-data-x.cif_dm_masked_data`.near_company(x, y) THEN FALSE
       WHEN STRPOS(rule, '~ address') > 0 AND NOT `aig-sonpo-data-x.cif_dm_masked_data`.near_address(x, y) THEN FALSE
       WHEN STRPOS(rule, '~ phone') > 0 AND `aig-sonpo-data-x.cif_dm_masked_data`.phone_level(x, y) < 1 THEN FALSE
       ELSE TRUE END
);



-- ==================== 4. The intake ====================
-- mapping.sql reads every input column through read_value(value, numeric, @nulls), which fixes what can be fixed
-- without losing anything, in this order:
--   - A damaged value is missing: one that holds U+FFFD, as its bytes were decoded wrongly before.
--   - A value written as a list of plain items (["8700848"], ['大分市'], [0708612]) becomes its first filled item.
--   - Control characters, zero-width characters and BOMs are removed, and each run of tabs and line breaks becomes a
--     space.
--   - A null token ([input] nulls), or a value of spaces alone, is missing.
--   - In a column of numbers (numeric is TRUE), 12345.0 becomes 12345, and a number cut short (1.23E+11) is missing.
-- SP below stands for Python's whitespace, which the regexes spell [\t-\r\x{1c}-\x{1f}\x{85}\p{Z}].

-- blank(v) is TRUE if v is empty or holds only spaces (SP, of any width).
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.blank(v STRING) AS (REGEXP_CONTAINS(v, r'^[\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]*$'));


-- trimmed(v) returns v without its leading and trailing spaces (SP), as Python's str.strip removes them.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.trimmed(v STRING) AS (REGEXP_REPLACE(v, r'^[\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]+|[\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]+$', ''));


-- The two number steps are read_value's last steps. Each reads its argument once, because a function's argument is
-- copied into every place its body reads it. Their parameters are ANY TYPE because DuckDB binds a typed parameter's
-- argument twice, so each step nested in the next would double the time read_value takes to plan. A step that finds a
-- value missing writes CHR(1) in its place, and read_value makes CHR(1) missing at the end.
-- The two number steps change a value only if numeric is TRUE. cut_short_marked writes CHR(1) for a number cut short
-- in E notation (1.23E+11), whose digits are gone, and whole_number writes a whole number written as a float
-- (12345.0) as its digits. If numeric is FALSE, a step's regex is $^, which matches no value it is given (an empty
-- value is CHR(1) by then). whole_number's is ($^), which holds the group that its replacement \1 reads.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.cut_short_marked(v ANY TYPE, numeric ANY TYPE) AS (
  REGEXP_REPLACE(v, IF(numeric, r'^[ \x{3000}]*-?\p{Nd}(\.\p{Nd}+)?[eE]\+\p{Nd}+[ \x{3000}]*$', r'$^'), CHR(1))
);


CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.whole_number(v ANY TYPE, numeric ANY TYPE) AS (
  REGEXP_REPLACE(v, IF(numeric, r'^[ \x{3000}]*(-?\p{Nd}+)\.0+[ \x{3000}]*$', r'($^)'), r'\1')
);


-- item_read and unlisted read a value written as a list. unlisted, which read_value calls, returns a plain list's
-- first filled item. It returns any other value as it is, except that an empty or damaged value is missing.
--   A list is plain if JSON reads it as a list of strings, numbers and nulls (["a", 1, null]), or if Python reads it
--   as a list of strings (['a', "b",]). An item is filled if it holds more than spaces, and an escape counts as
--   filled.
--   shortcut: a list that JSON can't read is left as written if a string in it holds a backslash, although Python
--   would decode the escapes. Decode them if a records file ever holds such a list.
--   The regexes are made of these pieces. A JSON string is "(?:[^"\\]|\\["\\/bfnrt]|\\u[0-9a-fA-F]{4})*". A JSON
--   number is -?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?. A Python string is '…' or "…" without a
--   backslash or a line break, and the regexes write ' as \x{27}. A blank item is "SP*", 'SP*' or null. ws is the
--   space, a tab or a line break, and in a Python list also a form feed. The three plain lists read:
--     code list     SP* [ SP* digits SP* ] SP*
--     JSON list     SP* [ ws (item (ws , ws item)*)? ws ] SP*, each item a JSON string, a JSON number or null
--     Python list   SP* [ ws (string (ws , ws string)* (ws ,)?)? ws ] SP*, each string a Python string
--   A code with leading zeros, such as [0708612], isn't JSON.

-- item_read returns the value of the first filled item that unlisted found, written with its quotes, or NULL if no
-- item is filled. A string loses its quotes, and if it holds a backslash, JSON_VALUE decodes its escapes (\u5927
-- becomes 大). A number goes through read_value's two number steps, as in a column of numbers. So 12345.0 becomes
-- 12345, a number cut short like 1.23E+11 is missing, and any other stays as written.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.item_read(item STRING) RETURNS STRING AS (
  CASE
    WHEN item IS NULL THEN NULL
    WHEN NOT (STARTS_WITH(item, '"') OR STARTS_WITH(item, "'")) THEN  -- the item is a number
      NULLIF(`aig-sonpo-data-x.cif_dm_masked_data`.whole_number(`aig-sonpo-data-x.cif_dm_masked_data`.cut_short_marked(item, TRUE), TRUE), CHR(1))
    WHEN STRPOS(item, '\\') > 0 THEN JSON_VALUE(item)  -- JSON_VALUE decodes the escapes
    ELSE SUBSTR(item, 2, LENGTH(item) - 2)
  END
);


-- unlisted returns v, or its first filled item if v is a plain list. A code list keeps its digits as written.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.unlisted(v STRING) RETURNS STRING AS (
  CASE
    WHEN v IS NULL OR v = '' OR REGEXP_CONTAINS(v, r'\x{fffd}') THEN NULL  -- an empty or damaged value is missing
    WHEN NOT REGEXP_CONTAINS(v, r'\[') THEN v                              -- most values hold no list
    WHEN REGEXP_CONTAINS(v, r'^[\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]*\[[\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]*\p{Nd}+[\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]*\][\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]*$')  -- a code list
      THEN REGEXP_EXTRACT(v, r'(\p{Nd}+)')
    WHEN REGEXP_CONTAINS(v, r'^[\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]*\[[ \t\n\r]*(?:(?:"(?:[^"\\]|\\["\\/bfnrt]|\\u[0-9a-fA-F]{4})*"|-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?|null)(?:[ \t\n\r]*,[ \t\n\r]*(?:"(?:[^"\\]|\\["\\/bfnrt]|\\u[0-9a-fA-F]{4})*"|-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?|null))*)?[ \t\n\r]*\][\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]*$')  -- a JSON list
      OR REGEXP_CONTAINS(v, r'^[\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]*\[[ \t\n\r\x{0c}]*(?:(?:\x{27}[^\x{27}\\\r\n]*\x{27}|"[^"\\\r\n]*")(?:[ \t\n\r\x{0c}]*,[ \t\n\r\x{0c}]*(?:\x{27}[^\x{27}\\\r\n]*\x{27}|"[^"\\\r\n]*"))*(?:[ \t\n\r\x{0c}]*,)?)?[ \t\n\r\x{0c}]*\][\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]*$')  -- a Python list
      THEN `aig-sonpo-data-x.cif_dm_masked_data`.item_read(REGEXP_EXTRACT(v, r'^[\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]*\[[ \t\n\r\x{0c}]*(?:(?:"[\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]*"|\x{27}[\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]*\x{27}|null)[ \t\n\r\x{0c}]*,[ \t\n\r\x{0c}]*)*("(?:[^"\\]|\\.)*(?:[^"\\\t-\r\x{1c}-\x{1f}\x{85}\p{Z}]|\\.)(?:[^"\\]|\\.)*"|\x{27}[^\x{27}\\\r\n]*[^\x{27}\\\t-\r\x{1c}-\x{1f}\x{85}\p{Z}][^\x{27}\\\r\n]*\x{27}|-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)'))
    ELSE v
  END
);


-- read_value returns a value as read, with section 1's fixes in order: unlisted; then it removes control characters,
-- zero-width characters and BOMs, and makes each run of tabs and line breaks one space; then it writes CHR(1) for a
-- null token; then the two number steps. Last, NULLIF makes CHR(1) missing. No other value holds CHR(1) by then, as
-- the controls are gone. null_regex is the regex that method.null_regex makes of [input] nulls, and it also matches a
-- value of spaces alone. The parameter isn't named nulls, a word BigQuery reserves.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.read_value(v STRING, numeric BOOL, null_regex STRING) RETURNS STRING AS (
  NULLIF(`aig-sonpo-data-x.cif_dm_masked_data`.whole_number(`aig-sonpo-data-x.cif_dm_masked_data`.cut_short_marked(REGEXP_REPLACE(REGEXP_REPLACE(REGEXP_REPLACE(`aig-sonpo-data-x.cif_dm_masked_data`.unlisted(v),
    r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\x{200b}-\x{200d}\x{2060}\x{feff}]', ''), r'[\t\r\n]+', ' '),
    null_regex, CHR(1)), numeric), numeric), CHR(1))
);


-- ==================== 5. The steps that several files share ====================

-- digits_of removes what people write between digits, as in 03-1234-5678: spaces, hyphens, dashes, slashes, dots,
-- brackets and 〒. padded writes a one-digit part of a date with a leading zero, so 1990/1/2 becomes 1990/01/2: call it
-- twice.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.digits_of(v ANY TYPE) AS (
  REGEXP_REPLACE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(v), r'[\s\x{3000}\-\x{2010}-\x{2015}\x{2212}\x{30fc}/.()〒]', '')
);

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.padded(v ANY TYPE) AS (
  REGEXP_REPLACE(v, r'([^0-9])([0-9])([^0-9]|$)', r'\10\2\3')
);


-- pairs_of returns the number of pairs that n records make, and shown_list a list as people read it.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.pairs_of(n INT64) AS (DIV(n * (n - 1), 2));

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.shown_list(a ANY TYPE) AS (NULLIF(ARRAY_TO_STRING(a, ' | '), ''));


-- home_bits is what a phone and an address count twice. name, company, address and phone stand at 0 to 3.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.home_bits(agreement ANY TYPE, bits ANY TYPE) AS (
  IF(agreement[OFFSET(0)] IN (0, 1) OR agreement[OFFSET(1)] IN (0, 1),
     GREATEST(LEAST(bits[OFFSET(agreement[OFFSET(2)] + 21)], bits[OFFSET(agreement[OFFSET(3)] + 31)]), 0), 0)
);


-- rarity_bits is what a shared name is worth beyond its level's bits, by the records that hold it (2 at least).
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.rarity_bits(agreement ANY TYPE, held INT64, w ANY TYPE) AS (
  IF(agreement[OFFSET(0)] = 6, w.name_most - LOG(GREATEST(COALESCE(held, 2), 2) - 1, 2) - w.bits[OFFSET(7)], 0)
);


CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.points_of(agreement ANY TYPE, held INT64, w ANY TYPE) AS (
  w.prior_bits + `aig-sonpo-data-x.cif_dm_masked_data`.total(`aig-sonpo-data-x.cif_dm_masked_data`.at_levels(agreement, w.bits)) + `aig-sonpo-data-x.cif_dm_masked_data`.rarity_bits(agreement, held, w) - `aig-sonpo-data-x.cif_dm_masked_data`.home_bits(agreement, w.bits)
);


-- in_one_home is TRUE for a pair that may be two people of one home: they share an address or a phone, and they differ
-- by more than a typo in their birth date or their given name, or by more than two in the last three letters of their
-- names. A difference counts only if both records hold the value. It is a hint, and it changes no points.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.in_one_home(agreement ANY TYPE, x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN agreement[OFFSET(2)] < 3 AND agreement[OFFSET(3)] < 2 THEN FALSE
    WHEN agreement[OFFSET(5)] = 0 THEN TRUE
    WHEN NOT (x.given_name_folded = y.given_name_folded OR `aig-sonpo-data-x.cif_dm_masked_data`.one_typo(x.given_name_folded, y.given_name_folded)) THEN TRUE
    WHEN x.name_reading IS NULL OR y.name_reading IS NULL THEN FALSE
    ELSE `aig-sonpo-data-x.cif_dm_masked_data`.cl_damerau_levenshtein_cut(RIGHT(x.name_reading, 3), RIGHT(y.name_reading, 3), 2) > 2
  END
);

CREATE OR REPLACE PROCEDURE `aig-sonpo-data-x.cif_dm_masked_data`.build(v_new_run BOOL) OPTIONS (strict_mode = FALSE)
BEGIN
DECLARE v_nulls STRING DEFAULT '^[ \\x{3000}]*(?:NULL|null|Null|\\\\N|NaN|nan|None|none|N/A|n/a|\\#N/A|\\-|－)[ \\x{3000}]*$|^[\\t-\\r\\x{1c}-\\x{20}\\x{85}\\x{a0}\\x{1680}\\x{2000}-\\x{200a}\\x{2028}\\x{2029}\\x{202f}\\x{205f}\\x{3000}]*$';
DECLARE v_hiragana STRING DEFAULT 'ぁあぃいぅうぇえぉおかがきぎくぐけげこごさざしじすずせぜそぞただちぢっつづてでとどなにぬねのはばぱひびぴふぶぷへべぺほぼぽまみむめもゃやゅゆょよらりるれろゎわゐゑをんゔゕゖ';
DECLARE v_katakana STRING DEFAULT 'ァアィイゥウェエォオカガキギクグケゲコゴサザシジスズセゼソゾタダチヂッツヅテデトドナニヌネノハバパヒビピフブプヘベペホボポマミムメモャヤュユョヨラリルレロヮワヰヱヲンヴヵヶ';
DECLARE v_katakana_block STRING DEFAULT '゠ァアィイゥウェエォオカガキギクグケゲコゴサザシジスズセゼソゾタダチヂッツヅテデトドナニヌネノハバパヒビピフブプヘベペホボポマミムメモャヤュユョヨラリルレロヮワヰヱヲンヴヵヶヷヸヹヺ・ーヽヾヿ';
DECLARE v_one_byte STRING DEFAULT '\U00000001\U00000002\U00000003\U00000004\U00000005\U00000006\U00000007\U00000008\U00000009\U0000000a\U0000000b\U0000000c\U0000000d\U0000000e\U0000000f\U00000010\U00000011\U00000012\U00000013\U00000014\U00000015\U00000016\U00000017\U00000018\U00000019\U0000001a\U0000001b\U0000001c\U0000001d\U0000001e\U0000001f !"#$%&\'()*+,-./0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_`';
DECLARE v_kana_fold_from STRING DEFAULT 'ガギグゲゴザジズゼゾダヂヅデドバビブベボパピプペポヴァィゥェォッャュョヮヵヶヲー';
DECLARE v_kana_fold_to STRING DEFAULT 'カキクケコサシスセソタチツテトハヒフヘホハヒフヘホフアイウエオツヤユヨワカケオウ';
DECLARE v_legal_regex STRING DEFAULT 'コクリツケンキュウカイハツホウジン|コクリツケンキユウカイハツホウジン|ユウゲンセキニンチュウカンホウジン|ユウゲンセキニンチユウカンホウジン|トクテイヒエイリカツドウホウジン|ムゲンセキニンチュウカンホウジン|ムゲンセキニンチユウカンホウジン|シャカイホケンロウムシホウジン|シヤカイホケンロウムシホウジン|ドクリツギョウセイホウジン|ドクリツギヨウセイホウジン|イッパンザイダンホウジン|イッパンシャダンホウジン|イツパンザイダンホウジン|イツパンシヤダンホウジン|イリョウホウジンザイダン|イリョウホウジンシャダン|イリヨウホウジンザイダン|イリヨウホウジンシヤダン|ギョウセイショシホウジン|ギヨウセイシヨシホウジン|コウエキザイダンホウジン|コウエキシャダンホウジン|コウエキシヤダンホウジン|コウリツダイガクホウジン|コクリツダイガクホウジン|カンリクミアイホウジン|シャカイフクシホウジン|シヤカイフクシホウジン|ノウジクミアイホウジン|コウセイホゴホウジン|シホウショシホウジン|シホウシヨシホウジン|シュウキョウホウジン|シユウキヨウホウジン|特定非営利活動法人|イリョウホウジン|イリヨウホウジン|カブシキガイシャ|カブシキガイシヤ|ガッコウホウジン|ガツコウホウジン|ゴウドウガイシャ|ゴウドウガイシヤ|ゴウメイガイシャ|ゴウメイガイシヤ|ゼイリシホウジン|ベンゴシホウジン|ユウゲンガイシャ|ユウゲンガイシヤ|ゴウシガイシャ|ゴウシガイシヤ|ソウゴガイシャ|ソウゴガイシヤ|一般社団法人|一般財団法人|公益社団法人|公益財団法人|医療法人社団|医療法人財団|社会福祉法人|\\(シホウ\\)|\\(ギヨ\\)|\\(ケン\\)|\\(ゼイ\\)|\\(ダイ\\)|\\(ノウ\\)|\\(ホゴ\\)|医療法人|合同会社|合名会社|合資会社|学校法人|宗教法人|有限会社|株式会社|相互会社|\\(カ\\)|\\(シ\\)|\\(ソ\\)|\\(ド\\)|\\(メ\\)|\\(ユ\\)|\\(同\\)|\\(名\\)|\\(有\\)|\\(株\\)|\\(資\\)|カ\\)|ユ\\)|^(?:シユウ|トクヒ|シホウ|チユウ|ザイ|シヤ|ガク|フク|ホゴ|ドク|ベン|ギヨ|ゼイ|ダイ|ノウ|ケン|カ|ユ|メ|シ|ド|ソ|イ)\\)|\\((?:シホウ|カンリ|ロウム|ギヨ|ゼイ|ダイ|ノウ|カ|ユ|メ|シ|ド|ソ|イ)$';
DECLARE v_prefecture_regex STRING DEFAULT '^(?:北海道|青森県|岩手県|宮城県|秋田県|山形県|福島県|茨城県|栃木県|群馬県|埼玉県|千葉県|東京都|神奈川県|新潟県|富山県|石川県|福井県|山梨県|長野県|岐阜県|静岡県|愛知県|三重県|滋賀県|京都府|大阪府|兵庫県|奈良県|和歌山県|鳥取県|島根県|岡山県|広島県|山口県|徳島県|香川県|愛媛県|高知県|福岡県|佐賀県|長崎県|熊本県|大分県|宮崎県|鹿児島県|沖縄県)';
DECLARE v_dummy_min INT64 DEFAULT 64;
DECLARE v_spread INT64 DEFAULT 10;
DECLARE v_crowd INT64 DEFAULT 64;
DECLARE v_lookup BOOL DEFAULT FALSE;
DECLARE v_keep_from FLOAT64 DEFAULT CAST(4.0 AS FLOAT64);
DECLARE v_search_floor FLOAT64 DEFAULT CAST(4.0 AS FLOAT64);
DECLARE v_oversized INT64 DEFAULT 64;
DECLARE v_largest_listed INT64 DEFAULT 2000;
DECLARE v_outside INT64 DEFAULT 0;
DECLARE v_given BOOL DEFAULT FALSE;
DECLARE v_look_fields ARRAY<STRING> DEFAULT ARRAY<STRING>['person_name', 'given_name', 'company_name', 'address', 'address_code', 'postal_code', 'phone', 'customer_number', 'birth_date'];
DECLARE v_looks ARRAY<STRING> DEFAULT ARRAY<STRING>['^[ァ-ヴー・ｦ-ﾟ\\s\U00003000]+$', '^[ァ-ヴーｦ-ﾟ]{1,12}$', '^[ァ-ヴー・ｦ-ﾟA-Za-zＡ-Ｚａ-ｚ0-9０-９&＆.．,，\\-－\\s\U00003000()（）]+$', '[都道府県市区町村].*[0-9０-９]', '^[0-9]{5,}$', '^〒?[0-9０-９]{3}[-－]?[0-9０-９]{4}$', '^(0[0-9]{9,10}|[0-9]{4})$', '^[0-9]{8,}$', '^((19|20)?[0-9]{2})[-/.]?[01][0-9][-/.]?[0-3][0-9]$'];
DECLARE v_edges ARRAY<FLOAT64> DEFAULT ARRAY<FLOAT64>[CAST(-20.0 AS FLOAT64), CAST(-10.0 AS FLOAT64), CAST(0.0 AS FLOAT64), CAST(4.0 AS FLOAT64), CAST(6.0 AS FLOAT64), CAST(8.0 AS FLOAT64), CAST(10.0 AS FLOAT64), CAST(14.0 AS FLOAT64), CAST(18.0 AS FLOAT64)];
DECLARE v_floor FLOAT64 DEFAULT CAST(4.0 AS FLOAT64);
DECLARE v_sample_records INT64 DEFAULT 10000;
DECLARE v_patterns_shown INT64 DEFAULT 12;
DECLARE v_condition_1 BOOL DEFAULT FALSE;
DECLARE v_condition_2 BOOL DEFAULT FALSE;
DECLARE v_fit_records INT64 DEFAULT 125000;
DECLARE v_seed STRING DEFAULT '0';
DECLARE v_fit_u_max_pairs FLOAT64 DEFAULT CAST(1000000.0 AS FLOAT64);
DECLARE v_u_max_pairs FLOAT64 DEFAULT CAST(10000000.0 AS FLOAT64);
DECLARE v_settings STRING DEFAULT '{"fit_records": 125000, "fit_u_max_pairs": 1000000, "u_max_pairs": 10000000, "rebuild_after": 0.1, "seed": 0, "em_sessions": ["name + birth date", "name + phone", "phone + birth date", "phone", "address", "birth date", "name"]}';
DECLARE v_refit BOOL DEFAULT TRUE;
DECLARE v_given_fit STRING DEFAULT '';
IF v_new_run THEN
DROP TABLE IF EXISTS `aig-sonpo-data-x.cif_dm_masked_data`.method;
-- This file reads the columns of the source as the fields of a record. A deployment may keep its own mapping, in the
-- same form. nayose reads only the columns below, and a column that a file lacks is read as missing (config.toml's
-- [input]).
--
-- Every column is read through read_value (definitions.sql), which reads damaged values and null tokens as missing. Its
-- second argument is TRUE for a column of numbers: 12345.0 is then read as 12345. A column that isn't text is cast
-- first. A list column holds one item for each of the record's rows in the related table, so item n of each address
-- column is one address. An item is taken by SAFE_OFFSET, which counts from 0. A bare list[1] is refused, as BigQuery
-- reads it as the second item.
--
-- mapped has one row for each item of a record's lists: row `item` holds that item of each list, and every other column
-- whole. records.sql gathers a record's rows again.
CREATE OR REPLACE TEMP TABLE mapped AS
WITH measured AS (
  SELECT *,
    GREATEST(1, COALESCE(ARRAY_LENGTH(STD_ADDRESS), 0), COALESCE(ARRAY_LENGTH(ORIGINAL_ADDRESS), 0),
             COALESCE(ARRAY_LENGTH(SOURCE_ADDR_CD), 0), COALESCE(ARRAY_LENGTH(POST_CD), 0),
             COALESCE(ARRAY_LENGTH(POST_CD_KANA), 0), COALESCE(ARRAY_LENGTH(PHONE_NUM), 0),
             COALESCE(ARRAY_LENGTH(PHONE_NUM_4), 0), COALESCE(ARRAY_LENGTH(CIF_ID), 0)) AS items,
    EXISTS (SELECT 1 FROM UNNEST(PHONE_NUM) AS p WHERE `aig-sonpo-data-x.cif_dm_masked_data`.read_value(CAST(p AS STRING), TRUE, v_nulls) IS NOT NULL)
      AS holds_number
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.input_records
),
source AS (
  SELECT
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(CONT_ID, TRUE, v_nulls) AS id, item, items, holds_number,
    TRIM(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(`aig-sonpo-data-x.cif_dm_masked_data`.read_value(PERSON_ORG_CODE, TRUE, v_nulls))) AS code,  -- ２ and 2 alike
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(FULL_NAME_KANA, FALSE, v_nulls) AS full_name,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(O_PERSON_NAME_KANA, FALSE, v_nulls) AS o_person_name,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(LAST_NAME_KANA, FALSE, v_nulls) || `aig-sonpo-data-x.cif_dm_masked_data`.read_value(GIVEN_NAME_KANA, FALSE, v_nulls) AS joined_name,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(GIVEN_NAME_KANA, FALSE, v_nulls) AS given_name,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(NYS_CNV_P_NAME_KANA, FALSE, v_nulls) AS converted_person,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(NYS_CNV_O_NAME_KANA, FALSE, v_nulls) AS converted_organization,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(ORG_NAME_KANA, FALSE, v_nulls) AS organization,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(CAST(STD_ADDRESS[SAFE_OFFSET(item)] AS STRING), FALSE, v_nulls) AS standard_address,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(CAST(ORIGINAL_ADDRESS[SAFE_OFFSET(item)] AS STRING), FALSE, v_nulls) AS original_address,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(CAST(SOURCE_ADDR_CD[SAFE_OFFSET(item)] AS STRING), TRUE, v_nulls) AS address_code,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(CAST(POST_CD[SAFE_OFFSET(item)] AS STRING), TRUE, v_nulls) AS postal_code,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(CAST(POST_CD_KANA[SAFE_OFFSET(item)] AS STRING), TRUE, v_nulls) AS postal_code_kana,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(CAST(PHONE_NUM[SAFE_OFFSET(item)] AS STRING), TRUE, v_nulls) AS phone,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(CAST(PHONE_NUM_4[SAFE_OFFSET(item)] AS STRING), TRUE, v_nulls) AS last_four_digits,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(CAST(CIF_ID[SAFE_OFFSET(item)] AS STRING), TRUE, v_nulls) AS customer_number,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(BIRTH_DT, TRUE, v_nulls) AS birth_date
  FROM measured, UNNEST(GENERATE_ARRAY(0, items - 1)) AS item
)
-- The code says whose record it is: 1 a person's, 2 an organization's.
-- - A person's record holds no company name. A name in its organization columns is the person's own, or someone else's,
--   as an employer's: it is read only where no person column holds one.
-- - An organization's record holds no person name. Its name, whichever column holds it, is the company's.
-- - A record without a code is read by its columns. The converted person's name is a company's only where no other
--   person column is filled, and records.sql then keeps it once.
SELECT
  id, item, items,
  CASE code
    WHEN '2' THEN NULL
    WHEN '1' THEN COALESCE(full_name, o_person_name, joined_name, converted_person, converted_organization,
                           organization)
    ELSE COALESCE(full_name, o_person_name, joined_name, converted_person)
  END AS person_name,
  IF(code = '2', NULL, given_name) AS given_name,
  CASE code
    WHEN '1' THEN NULL
    WHEN '2' THEN COALESCE(converted_organization, organization, full_name, converted_person, o_person_name)
    ELSE COALESCE(IF(COALESCE(full_name, o_person_name, joined_name) IS NULL, converted_person, NULL),
                  converted_organization, organization)
  END AS company_name,
  COALESCE(standard_address, original_address) AS address, address_code,
  COALESCE(postal_code, postal_code_kana) AS postal_code,
  -- the last four digits stand in only for a record without a whole number, as many customers share them
  COALESCE(phone, IF(holds_number, NULL, last_four_digits)) AS phone, customer_number, birth_date
FROM source;
-- Stage 1, records: read a batch of input records, and add them to the run's records.
--
-- A record is a set of facts: a name, a phone, an address and so on. This file sets aside the rows that it can't tell
-- apart, writes each fact in one form, reads dummy values as missing, and gathers each record's facts into one row.
-- A build is a run's first batch. O(Δ·L) for a batch of Δ records whose values are L long, plus O(N) to count dummy
-- values over all N records of the run.
--
-- A statement under a `-- when: <condition>` line runs only if the condition holds.
--
-- Reads: mapped (mapping.sql), input (only if a row is set aside), and the run's records and dummy_values. Values:
-- config.toml's [records], the regexes that method.py builds from its lists, and v_nulls. With v_lookup, the batch
--   is the record asked about (lookup.py), and none of its values becomes a dummy value.
-- Writes: set_aside, dummy_values and records. For the job's later stages, this_batch (the batch's number) and
--   batch_records (the records this job writes, with their batch).


CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.records (
  id STRING, person_name STRING, given_name STRING, company_name STRING, birth_date STRING,
  addresses ARRAY<STRING>, address_codes ARRAY<STRING>, postal_codes ARRAY<STRING>, phones ARRAY<STRING>,
  customer_numbers ARRAY<STRING>, streets ARRAY<STRING>, address_starts ARRAY<STRING>,
  name_folded STRING, name_reading STRING, name_one_byte STRING, name_letters_lo INT64, name_letters_hi INT64,
  given_name_folded STRING, company_folded STRING, customer STRING, batch INT64
) CLUSTER BY id;  -- On BigQuery, a lookup by ID then reads only the blocks that hold those IDs.;

CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.dummy_values (field STRING, value STRING, n INT64, batch INT64);

CREATE OR REPLACE TEMP TABLE this_batch AS SELECT COALESCE(MAX(batch) + 1, 0) AS batch FROM `aig-sonpo-data-x.cif_dm_masked_data`.records;


-- ==================== 1. The rows set aside ====================
-- A row is set aside if it has no ID, if its ID is in the run already, or if another row gives its ID with other
-- values: the run can't tell which row is right. So a batch given twice adds nothing the second time. flagged holds
-- each such ID with the reason. A missing ID is CHR(31) there, which no value holds (read_value).
CREATE OR REPLACE TEMP TABLE flagged AS
WITH mapped_once AS (SELECT DISTINCT * FROM mapped),
twice AS (SELECT id FROM mapped_once WHERE id IS NOT NULL GROUP BY id, item HAVING COUNT(*) > 1)
SELECT DISTINCT COALESCE(id, CHR(31)) AS id,
  CASE WHEN id IS NULL OR `aig-sonpo-data-x.cif_dm_masked_data`.blank(id) THEN 'no ID'
       WHEN id IN (SELECT id FROM `aig-sonpo-data-x.cif_dm_masked_data`.records) THEN 'already in the run'
       ELSE 'the same ID with different content' END AS reason
FROM mapped_once
WHERE id IS NULL OR `aig-sonpo-data-x.cif_dm_masked_data`.blank(id) OR id IN (SELECT id FROM `aig-sonpo-data-x.cif_dm_masked_data`.records) OR id IN (SELECT id FROM twice);
SET v_condition_1 = (EXISTS(SELECT 1 FROM flagged));
IF v_condition_1 THEN

-- set_aside holds those rows as the input gives them. It reads input only if there is one, as BigQuery bills a scan of
-- a table whole.
CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.set_aside AS
SELECT given_row.*, flagged.reason
FROM `aig-sonpo-data-x.cif_dm_masked_data`.input_records AS given_row JOIN flagged ON COALESCE(`aig-sonpo-data-x.cif_dm_masked_data`.read_value(given_row.`CONT_ID`, TRUE, v_nulls), CHR(31)) = flagged.id
WHERE TRUE QUALIFY ROW_NUMBER() OVER (PARTITION BY `aig-sonpo-data-x.cif_dm_masked_data`.row_hash(given_row)) = 1;
END IF;
IF NOT v_condition_1 THEN

CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.set_aside AS
SELECT given_row.*, CAST(NULL AS STRING) AS reason FROM `aig-sonpo-data-x.cif_dm_masked_data`.input_records AS given_row WHERE FALSE;
END IF;


-- ==================== 2. Each fact in one form ====================
-- The same fact written in two ways must compare equal. So a name loses its spaces, and its hiragana becomes katakana.
-- A number loses what people write between digits: spaces, hyphens, dashes, slashes, dots, brackets and 〒. A birth date
-- loses its time of day, and 1990/1/2 becomes 19900102. nfkc makes full-width and half-width characters equal.
CREATE OR REPLACE TEMP TABLE standardized AS
SELECT
  id, item,
  NULLIF(REGEXP_REPLACE(TRANSLATE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(person_name), v_hiragana, v_katakana), r'[\s\x{3000}]+', ''), '') AS person_name,
  NULLIF(REGEXP_REPLACE(TRANSLATE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(given_name), v_hiragana, v_katakana), r'[\s\x{3000}]+', ''), '') AS given_name,
  NULLIF(REGEXP_REPLACE(TRANSLATE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(company_name), v_hiragana, v_katakana), r'[\s\x{3000}]+', ''), '') AS company_name,
  NULLIF(address, '') AS address, NULLIF(address_code, '') AS address_code,
  NULLIF(`aig-sonpo-data-x.cif_dm_masked_data`.digits_of(postal_code), '') AS postal_code, NULLIF(`aig-sonpo-data-x.cif_dm_masked_data`.digits_of(phone), '') AS phone,
  NULLIF(`aig-sonpo-data-x.cif_dm_masked_data`.digits_of(customer_number), '') AS customer_number,
  NULLIF(`aig-sonpo-data-x.cif_dm_masked_data`.digits_of(`aig-sonpo-data-x.cif_dm_masked_data`.padded(`aig-sonpo-data-x.cif_dm_masked_data`.padded(REGEXP_REPLACE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(birth_date), r'[ T][0-9]{1,2}:[0-9]{2}.*$', '')))), '')
    AS birth_date
FROM (SELECT DISTINCT * FROM mapped)
WHERE id IS NOT NULL AND NOT `aig-sonpo-data-x.cif_dm_masked_data`.blank(id) AND id NOT IN (SELECT id FROM flagged);

-- facts holds each fact of the batch once: a record, a field, a value, and the value's place in the record's list.
-- A name counts once, even if it is in two fields: a person field and the company field hold the same name if one of
-- them begins the other, both folded and without a legal form such as 株式会社. It is the company's if it holds a written
-- legal form there, else the person's, the longer of the two.
CREATE OR REPLACE TEMP TABLE facts AS
WITH folded AS (
  SELECT id, person_name, given_name, company_name, birth_date,
    COALESCE(REGEXP_CONTAINS(company_name, v_legal_regex), FALSE) AS written,
    NULLIF(TRANSLATE(REGEXP_REPLACE(person_name, v_legal_regex, ''), v_kana_fold_from, v_kana_fold_to), '') AS p,
    NULLIF(TRANSLATE(REGEXP_REPLACE(company_name, v_legal_regex, ''), v_kana_fold_from, v_kana_fold_to), '') AS c
  FROM standardized WHERE item = 0
),
named AS (SELECT *, COALESCE(STARTS_WITH(p, c) OR STARTS_WITH(c, p), FALSE) AS same FROM folded)
SELECT id, f.field, f.value, 0 AS place
FROM named, UNNEST([
  STRUCT('person_name' AS field,
         IF(same AND written, NULL, IF(same AND LENGTH(c) >= LENGTH(p), company_name, person_name)) AS value),
  STRUCT('given_name', given_name), STRUCT('company_name', IF(same AND NOT written, NULL, company_name)),
  STRUCT('birth_date', birth_date)
]) AS f
WHERE f.value IS NOT NULL
UNION ALL
SELECT id, f.field, f.value, MIN(item)
FROM standardized, UNNEST([
  STRUCT('address' AS field, address AS value), STRUCT('address_code', address_code), STRUCT('postal_code', postal_code),
  STRUCT('phone', phone), STRUCT('customer_number', customer_number)
]) AS f
WHERE f.value IS NOT NULL GROUP BY id, f.field, f.value;

-- batch_records holds each record of the batch. customer says whose it is as far as its own values tell: its first
-- customer number, else the record itself. Dummy values are counted by it.
CREATE OR REPLACE TEMP TABLE batch_records AS
SELECT r.id, COALESCE('c' || n.first_number, 'r' || r.id) AS customer, (SELECT batch FROM this_batch) AS batch
FROM (SELECT DISTINCT id FROM standardized) AS r
LEFT JOIN (SELECT id, MIN_BY(value, place) AS first_number FROM facts WHERE field = 'customer_number' GROUP BY id) AS n
  USING (id);

-- run_facts reads the facts of the run's records from their rows.
CREATE OR REPLACE VIEW `aig-sonpo-data-x.cif_dm_masked_data`.run_facts AS
SELECT r.id, f.field, value, place, r.customer
FROM `aig-sonpo-data-x.cif_dm_masked_data`.records AS r, UNNEST([
  STRUCT('person_name' AS field, [r.person_name] AS items), STRUCT('given_name', [r.given_name]),
  STRUCT('company_name', [r.company_name]), STRUCT('birth_date', [r.birth_date]), STRUCT('address', r.addresses),
  STRUCT('address_code', r.address_codes), STRUCT('postal_code', r.postal_codes), STRUCT('phone', r.phones),
  STRUCT('customer_number', r.customer_numbers)
]) AS f, UNNEST(f.items) AS value WITH OFFSET AS place
WHERE value IS NOT NULL;


-- ==================== 3. The dummy values ====================
-- A dummy value is held by so many records that it can't be one customer's, so it says nothing. A value is crowded if
-- v_dummy_min records hold it, or v_spread times the field's records per value if that is more, and at least v_crowd
-- customers do. A crowded value is a dummy value if its own pairs outnumber the pairs of all the field's values that
-- aren't crowded. A customer number needs only the first test. With n a value's records, its pairs are n(n − 1)/2.
-- The run's dummy values stay, each with the records that hold it and the batch that brought it. Their records were
-- stored without them, so they count by their n. So an update finds what a build of the same records would.
CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.dummy_values AS
WITH held AS (
  SELECT field, value, customer FROM `aig-sonpo-data-x.cif_dm_masked_data`.run_facts WHERE NOT v_lookup
  UNION ALL SELECT f.field, f.value, b.customer FROM facts AS f JOIN batch_records AS b USING (id)
),
counted AS (
  SELECT field, value, COUNT(*) AS n, COUNT(DISTINCT customer) AS customers
  FROM held WHERE field NOT IN ('given_name', 'postal_code') GROUP BY field, value
),
valued AS (  -- every value, and every dummy value of the run (known), with its records now
  SELECT COALESCE(c.field, d.field) AS field, COALESCE(c.value, d.value) AS value, c.customers,
         IF(d.field IS NULL, c.n, d.n + IF(v_lookup, 0, COALESCE(c.n, 0))) AS n, d.field IS NOT NULL AS known, d.batch
  FROM counted AS c FULL JOIN `aig-sonpo-data-x.cif_dm_masked_data`.dummy_values AS d ON d.field = c.field AND d.value = c.value
),
barred AS (  -- each value with its field's bar, and the pairs that all the field's values make
  SELECT *, GREATEST(v_dummy_min, CEIL(v_spread * SUM(n) OVER (PARTITION BY field)
                                            / COUNT(*) OVER (PARTITION BY field))) AS bar,
         SUM(`aig-sonpo-data-x.cif_dm_masked_data`.pairs_of(n)) OVER (PARTITION BY field) AS all_pairs
  FROM valued
),
flagged_values AS (
  SELECT *, n >= bar AND (field = 'customer_number' OR known OR customers >= v_crowd) AS crowded FROM barred
),
others AS (
  SELECT *, all_pairs - SUM(IF(crowded, `aig-sonpo-data-x.cif_dm_masked_data`.pairs_of(n), 0)) OVER (PARTITION BY field) AS other_pairs FROM flagged_values
)
SELECT field, value, n, IF(known, batch, (SELECT batch FROM this_batch)) AS batch
FROM others
WHERE known OR (NOT v_lookup AND crowded AND (field = 'customer_number' OR `aig-sonpo-data-x.cif_dm_masked_data`.pairs_of(n) > other_pairs));


-- ==================== 4. The records ====================
-- Each record's facts, less the dummy values, become one row. It also gets the forms that keys and comparisons read:
--   streets          each address up to the first space after its street number, so without the building and the room,
--                    in one form: 東京都千代田区丸の内1丁目2番3号 ABCビル5F becomes 千代田区丸の内1-2-3
--   address_starts   the first three characters of each street
--   …_folded         voiced kana as unvoiced, small kana as large, and ー as ウ. A company also loses its legal form
--   name_reading     a long vowel written one way, so サトウ, サトオ and サトー read alike
--   name_one_byte    each katakana as a one-byte character of its own, so that DuckDB's own distance, which counts
--                    bytes, compares it. It is NULL unless the name is katakana alone
--   name_letters_…   the katakana that the name holds, as two bit masks (definitions.sql's name_most)
INSERT INTO `aig-sonpo-data-x.cif_dm_masked_data`.records
WITH kept AS (
  SELECT f.id, f.field, f.value, f.place
  FROM facts AS f LEFT JOIN `aig-sonpo-data-x.cif_dm_masked_data`.dummy_values AS d ON d.field = f.field AND d.value = f.value WHERE d.value IS NULL
),
shortened AS (  -- each address as its street
  SELECT id, place,
    NULLIF(REGEXP_REPLACE(REPLACE(REGEXP_REPLACE(`aig-sonpo-data-x.cif_dm_masked_data`.trimmed(
      REGEXP_REPLACE(REGEXP_REPLACE(REGEXP_REPLACE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(value), r'(\d+)丁目', r'\1-'), r'(\d+)番地?', r'\1-'), r'(\d+)号', r'\1')),
      r'^(.*?[0-9][^ ]*) .*$', r'\1'), ' ', ''), v_prefecture_regex, ''), '') AS value
  FROM kept WHERE field = 'address'
),
gathered AS (
  SELECT id, MAX(IF(field = 'person_name', value, NULL)) AS person_name,
    MAX(IF(field = 'given_name', value, NULL)) AS given_name,
    MAX(IF(field = 'company_name', value, NULL)) AS company_name,
    MAX(IF(field = 'birth_date', value, NULL)) AS birth_date,
    ARRAY_AGG(IF(field = 'address', value, NULL) IGNORE NULLS ORDER BY place) AS addresses,
    ARRAY_AGG(IF(field = 'address_code', value, NULL) IGNORE NULLS ORDER BY place) AS address_codes,
    ARRAY_AGG(IF(field = 'postal_code', value, NULL) IGNORE NULLS ORDER BY place) AS postal_codes,
    ARRAY_AGG(IF(field = 'phone', value, NULL) IGNORE NULLS ORDER BY place) AS phones,
    ARRAY_AGG(IF(field = 'customer_number', value, NULL) IGNORE NULLS ORDER BY place) AS customer_numbers,
    ARRAY_AGG(IF(field = 'street', value, NULL) IGNORE NULLS ORDER BY place) AS streets,
    ARRAY_AGG(IF(field = 'address_start', value, NULL) IGNORE NULLS ORDER BY place) AS address_starts
  FROM (
    SELECT id, field, value, place FROM kept
    UNION ALL SELECT id, 'street', value, MIN(place) FROM shortened GROUP BY id, value
    UNION ALL SELECT id, 'address_start', SUBSTR(value, 1, 3), MIN(place) FROM shortened
              GROUP BY id, SUBSTR(value, 1, 3)
  )
  GROUP BY id
),
folded AS (
  SELECT *,
    NULLIF(TRANSLATE(person_name, v_kana_fold_from, v_kana_fold_to), '') AS name_folded,
    NULLIF(TRANSLATE(given_name, v_kana_fold_from, v_kana_fold_to), '') AS given_name_folded,
    NULLIF(TRANSLATE(REGEXP_REPLACE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(company_name), v_legal_regex, ''), v_kana_fold_from, v_kana_fold_to), '')
      AS company_folded
  FROM gathered
),
read AS (
  SELECT *,
    NULLIF(REGEXP_REPLACE(REGEXP_REPLACE(name_folded, r'([オコソトノホモヨロ])[ウオ]', r'\1ウ'),
                          r'([エケセテネヘメレ])[イエ]', r'\1イ'), '') AS name_reading,
    IF(REGEXP_CONTAINS(name_folded, r'^[\x{30a0}-\x{30ff}]+$'), TRANSLATE(name_folded, v_katakana_block, v_one_byte), NULL)
      AS name_one_byte
  FROM folded
),
lettered AS (
  SELECT *, (SELECT STRUCT(BIT_OR(IF(UNICODE(c) < 64, CAST(1 AS INT64) << (UNICODE(c) - 1), 0)) AS lo,
                           BIT_OR(IF(UNICODE(c) >= 64, CAST(1 AS INT64) << (UNICODE(c) - 64), 0)) AS hi)
             FROM UNNEST(SPLIT(name_one_byte, '')) AS c) AS letters
  FROM read
)
SELECT
  b.id, person_name, given_name, company_name, birth_date,
  COALESCE(addresses, ARRAY<STRING>[]) AS addresses, COALESCE(address_codes, ARRAY<STRING>[]) AS address_codes,
  COALESCE(postal_codes, ARRAY<STRING>[]) AS postal_codes, COALESCE(phones, ARRAY<STRING>[]) AS phones,
  COALESCE(customer_numbers, ARRAY<STRING>[]) AS customer_numbers, COALESCE(streets, ARRAY<STRING>[]) AS streets,
  COALESCE(address_starts, ARRAY<STRING>[]) AS address_starts,
  name_folded, name_reading, name_one_byte, IF(name_one_byte IS NULL, NULL, letters.lo) AS name_letters_lo,
  IF(name_one_byte IS NULL, NULL, letters.hi) AS name_letters_hi, given_name_folded, company_folded, b.customer, b.batch
FROM batch_records AS b LEFT JOIN lettered USING (id);
-- Stage 2, model: learn what each level of agreement is worth, without known answers.
--
-- The model is Fellegi–Sunter's, learned as Splink 5.0 learns it (fit_model.py), from three sorts of number:
--   λ   how likely two random records are one customer
--   m   how often the two records of one customer reach a level
--   u   how often two different customers reach it by chance
-- A level's bits are log2(m / u), and a pair's points add them up. This file only counts: λ from the pairs equal on a
-- name and a birth date, or a name and a phone; m from the pairs of a sample that share a value; and u from pairs that
-- are counted exactly or sampled. u is counted on the sample, which the model is learned with, and on the whole file,
-- which the scores use: in a bigger file, two strangers share a phone less often. Every count is an exact integer.
--
-- A build runs this stage, and an update scores with the model that the build left. A build given a model (v_refit is
-- FALSE, scripts/benchmark.py's) learns none: its sample is empty, and only its u is counted.
-- O(n + P·K) on the sample of n records and its P pairs, and O(N + max_pairs·K) on the file of N records.
--
-- Reads: records. Values: config.toml's [model], as v_fit_records (the sample's size), v_seed, v_fit_u_max_pairs and
-- v_u_max_pairs (about how
--   many pairs u samples on the sample and on the file) and v_settings (all of [model] as JSON). v_given_fit is the model
--   given, or an empty text. A value that v_oversized records hold is no one customer's.
-- Writes: compared (a view), model (each level with its m, u and bits) and fit (one row: λ, the prior and the notes).


-- compared holds the columns that the comparisons read, so that BigQuery bills these alone.
CREATE OR REPLACE VIEW `aig-sonpo-data-x.cif_dm_masked_data`.compared AS
SELECT id, person_name, name_folded, name_reading, name_one_byte, name_letters_lo, name_letters_hi, given_name_folded,
       company_folded, address_codes, streets, postal_codes, phones, customer_numbers, birth_date
FROM `aig-sonpo-data-x.cif_dm_masked_data`.records;

-- The sample takes whole postal areas (else names) by hash, so a household's records stay together, and cuts the last.
CREATE OR REPLACE TEMP TABLE fit_sample AS
SELECT compared.* FROM `aig-sonpo-data-x.cif_dm_masked_data`.compared
JOIN (SELECT id FROM `aig-sonpo-data-x.cif_dm_masked_data`.records WHERE v_refit
      ORDER BY `aig-sonpo-data-x.cif_dm_masked_data`.er_hash(COALESCE(SUBSTR(postal_codes[SAFE_OFFSET(0)], 1, 3), name_folded, company_folded)), `aig-sonpo-data-x.cif_dm_masked_data`.er_hash(id)
      LIMIT 125000)
  USING (id);

-- u_one_typo counts the pairs one typo off, for the phone, the customer number and the birth date. It counts by keys
-- made from each distinct value (u_values), whose values are held by n records each.
--   changed   two values of one length that differ in one character share one key: the value without its i-th
--             character, with i. The key makes ((Σn)² − Σn²) / 2 pairs of records whose values differ.
--   swapped   two neighbours swapped are one typo too, but not in a phone, which counts changed digits alone. Two such
--             values share the value with those two characters put in order, with i.
--   shorter   a value one character longer than another holds it with one character left out: its key is itself less
--             one character, and the other's key is itself (whole). A phone loses its last character alone. In a run of
--             equal characters any gives the same value, so only the first is left out.
-- own_pairs takes away the records that hold two such values themselves.
CREATE OR REPLACE TEMP TABLE u_values AS
WITH u_records AS (SELECT 'sample' AS scope, * FROM fit_sample UNION ALL SELECT 'file', * FROM `aig-sonpo-data-x.cif_dm_masked_data`.compared)
SELECT scope, f.comparison, x, COUNT(*) AS n, LENGTH(x) AS len
FROM u_records, UNNEST([STRUCT('phone' AS comparison, phones AS items), STRUCT('customer number', customer_numbers),
                        STRUCT('birth date', [birth_date])]) AS f, UNNEST(f.items) AS x
WHERE x IS NOT NULL GROUP BY scope, f.comparison, x;


-- ==================== 2. u, sampled ====================
-- The other levels' u comes from random pairs, drawn as Splink draws them. k records make k(k − 1)/2 pairs, so about
-- max_pairs pairs take (√(8 · max_pairs + 1) + 1) / 2 records. A record is drawn if its hash falls under its scope's
-- share, read in billionths. It leaves out what is counted whole above.
CREATE OR REPLACE TEMP TABLE u_drawn AS
WITH u_records AS (SELECT 'sample' AS scope, * FROM fit_sample UNION ALL SELECT 'file', * FROM `aig-sonpo-data-x.cif_dm_masked_data`.compared),
shares_drawn AS (
  SELECT scope, CAST(0.5 AS FLOAT64) * (SQRT(8 * max_pairs + 1) + 1) / GREATEST(records, 1) AS share
  FROM (SELECT 'sample' AS scope, v_fit_u_max_pairs AS max_pairs, (SELECT COUNT(*) FROM fit_sample) AS records
        UNION ALL SELECT 'file', v_u_max_pairs, (SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.records))
)
SELECT * REPLACE (ARRAY<STRING>[] AS phones, ARRAY<STRING>[] AS customer_numbers, CAST(NULL AS STRING) AS birth_date)
FROM u_records JOIN shares_drawn USING (scope)
WHERE share >= 1 OR MOD(`aig-sonpo-data-x.cif_dm_masked_data`.er_hash(id || '_' || v_seed), 1000000000) < GREATEST(1, ROUND(share * 1000000000));


-- ==================== 3. λ, m and the model ====================
-- fit_model learns from all these counts at once and returns the model as one JSON text. BigQuery may call a function
-- again wherever its answer is named, but it computes an aggregate once, so fit takes its columns from an aggregate.
CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.fit AS
WITH
-- u_sampled counts the drawn pairs at each level. drawn_pairs groups the IDs before they are compared: u_drawn is
-- small, so BigQuery would otherwise compare all its pairs on one worker.
u_sampled AS (
WITH drawn_pairs AS (
  SELECT x.scope, x.id AS l, y.id AS r
  FROM u_drawn AS x JOIN u_drawn AS y ON x.scope = y.scope AND x.id < y.id GROUP BY x.scope, x.id, y.id
),
patterns AS (
  SELECT scope, agreement, COUNT(*) AS pairs
  FROM (SELECT p.scope, `aig-sonpo-data-x.cif_dm_masked_data`.agreement_of(x, y) AS agreement
        FROM drawn_pairs AS p JOIN u_drawn AS x ON x.scope = p.scope AND x.id = p.l
        JOIN u_drawn AS y ON y.scope = p.scope AND y.id = p.r)
  GROUP BY scope, agreement
)
SELECT scope, `aig-sonpo-data-x.cif_dm_masked_data`.comparisons()[SAFE_OFFSET(place)] AS comparison, level, SUM(pairs) AS pairs
FROM patterns, UNNEST(agreement) AS level WITH OFFSET AS place WHERE level >= 0 GROUP BY scope, comparison, level
),
u_one_typo AS (
WITH places AS (SELECT scope, comparison, x, n, len, i FROM u_values, UNNEST(GENERATE_ARRAY(1, len)) AS i),
changed AS (
  SELECT scope, comparison, DIV(SUM(n) * SUM(n) - SUM(n * n), 2) AS pairs
  FROM places GROUP BY scope, comparison, len, i, SUBSTR(x, 1, i - 1) || SUBSTR(x, i + 1)
),
swapped AS (
  SELECT scope, comparison, DIV(SUM(n) * SUM(n) - SUM(n * n), 2) AS pairs
  FROM places
  WHERE comparison <> 'phone' AND i < len AND SUBSTR(x, i, 1) <> SUBSTR(x, i + 1, 1)
  GROUP BY scope, comparison, len, i,
           SUBSTR(x, 1, i - 1) || LEAST(SUBSTR(x, i, 1), SUBSTR(x, i + 1, 1))
           || GREATEST(SUBSTR(x, i, 1), SUBSTR(x, i + 1, 1)) || SUBSTR(x, i + 2)
),
shorter AS (
  SELECT scope, comparison, SUM(IF(whole, 0, n)) * SUM(IF(whole, n, 0)) AS pairs
  FROM (
    SELECT scope, comparison, SUBSTR(x, 1, i - 1) || SUBSTR(x, i + 1) AS key, n, FALSE AS whole
    FROM places
    WHERE IF(comparison = 'phone', i = len, i = 1 OR SUBSTR(x, i - 1, 1) <> SUBSTR(x, i, 1))
      AND EXISTS (SELECT 1 FROM (SELECT DISTINCT scope, comparison, len FROM u_values) AS v
                  WHERE v.scope = places.scope AND v.comparison = places.comparison AND v.len = places.len - 1)
    UNION ALL SELECT scope, comparison, x, n, TRUE FROM u_values
  )
  GROUP BY scope, comparison, key
),
own_pairs AS (
  SELECT scope, f.comparison, -COUNT(*) AS pairs
  FROM (SELECT 'sample' AS scope, * FROM fit_sample UNION ALL SELECT 'file', * FROM `aig-sonpo-data-x.cif_dm_masked_data`.compared),
    UNNEST([STRUCT('phone' AS comparison, phones AS items), STRUCT('customer number', customer_numbers)]) AS f,
    UNNEST(f.items) AS a, UNNEST(f.items) AS b
  WHERE a < b AND CASE WHEN NOT `aig-sonpo-data-x.cif_dm_masked_data`.may_be_one_edit(a, b) THEN FALSE
                       WHEN f.comparison = 'phone' THEN `aig-sonpo-data-x.cif_dm_masked_data`.cl_hamming_cut(a, b, 1) <= 1
                       ELSE `aig-sonpo-data-x.cif_dm_masked_data`.one_typo(a, b) END
  GROUP BY scope, f.comparison
)
SELECT scope, comparison, 1 AS level, SUM(pairs) AS pairs
FROM (SELECT * FROM changed UNION ALL SELECT * FROM swapped
      UNION ALL SELECT * FROM shorter UNION ALL SELECT * FROM own_pairs)
GROUP BY scope, comparison
),
-- u_counted counts the pairs at each equal level. The pairs equal on a value that n records hold are n(n − 1)/2 (sums).
-- A level counts only the pairs that no level above it holds (terms: sign adds or takes away a sum). The names equal as
-- written are among those equal once folded, and these among those that read alike. The level 'the same address' counts
-- the pairs equal on the code or on the street, so it takes away those equal on both. A pair that shares several values
-- of a list is counted at each. counted_again joins the records that hold several, and takes the extra counts away: a
-- pair that shares c codes and s streets was counted c + s − c·s times. shortcut: a value that v_oversized of those
-- records or more hold is left out there, so its pairs may stay counted twice.
u_counted AS (
WITH u_records AS (SELECT 'sample' AS scope, * FROM fit_sample UNION ALL SELECT 'file', * FROM `aig-sonpo-data-x.cif_dm_masked_data`.compared),
held AS (
  SELECT scope, f.equal_on, value
  FROM u_records, UNNEST([
    STRUCT('name' AS equal_on, [person_name] AS items), STRUCT('folded', [name_folded]),
    STRUCT('reading', [name_reading]), STRUCT('company', [company_folded]), STRUCT('birth date', [birth_date]),
    STRUCT('code', address_codes), STRUCT('street', streets), STRUCT('phone', phones),
    STRUCT('customer number', customer_numbers)
  ]) AS f, UNNEST(f.items) AS value
  WHERE value IS NOT NULL
  UNION ALL
  SELECT scope, 'code and street', code || CHR(31) || street
  FROM u_records, UNNEST(address_codes) AS code, UNNEST(streets) AS street
),
sums AS (
  SELECT scope, equal_on, SUM(`aig-sonpo-data-x.cif_dm_masked_data`.pairs_of(n)) AS pairs
  FROM (SELECT scope, equal_on, value, COUNT(*) AS n FROM held GROUP BY scope, equal_on, value)
  GROUP BY scope, equal_on
),
terms AS (
  SELECT * FROM UNNEST([
    STRUCT('name' AS comparison, 6 AS level, 'name' AS equal_on, 1 AS sign),
    STRUCT('name', 5, 'folded', 1), STRUCT('name', 5, 'name', -1),
    STRUCT('name', 4, 'reading', 1), STRUCT('name', 4, 'folded', -1),
    STRUCT('company', 2, 'company', 1),
    STRUCT('address', 3, 'code', 1), STRUCT('address', 3, 'street', 1), STRUCT('address', 3, 'code and street', -1),
    STRUCT('phone', 2, 'phone', 1), STRUCT('customer number', 2, 'customer number', 1),
    STRUCT('birth date', 2, 'birth date', 1)
  ])
),
several AS (  -- the values of the records that hold several
  SELECT scope, f.comparison, f.level, f.street, value, id
  FROM u_records, UNNEST([
    STRUCT('address' AS comparison, 3 AS level, 0 AS street, address_codes AS items,
           ARRAY_LENGTH(address_codes) > 1 OR ARRAY_LENGTH(streets) > 1 AS several),
    STRUCT('address', 3, 1, streets, ARRAY_LENGTH(address_codes) > 1 OR ARRAY_LENGTH(streets) > 1),
    STRUCT('phone', 2, 0, phones, ARRAY_LENGTH(phones) > 1),
    STRUCT('customer number', 2, 0, customer_numbers, ARRAY_LENGTH(customer_numbers) > 1)
  ]) AS f, UNNEST(f.items) AS value
  WHERE f.several
  QUALIFY COUNT(*) OVER (PARTITION BY scope, f.comparison, f.street, value) < v_oversized
),
counted_again AS (
  SELECT scope, comparison, level, SUM(codes + streets - codes * streets - 1) AS pairs
  FROM (
    SELECT a.scope, a.comparison, a.level, SUM(1 - a.street) AS codes, SUM(a.street) AS streets
    FROM several AS a JOIN several AS b
      ON b.scope = a.scope AND b.comparison = a.comparison AND b.street = a.street AND b.value = a.value AND a.id < b.id
    GROUP BY a.scope, a.comparison, a.level, a.id, b.id
  )
  GROUP BY scope, comparison, level
)
SELECT scope, comparison, level, SUM(pairs) AS pairs
FROM (SELECT scope, comparison, level, sign * pairs AS pairs FROM sums JOIN terms USING (equal_on)
      UNION ALL SELECT scope, comparison, level, -pairs FROM counted_again)
GROUP BY scope, comparison, level
),
-- ==================== 1. u, counted exactly ====================
-- An agreement rarer than one pair in a billion would be missed by a sample of pairs. So the equal levels at the top of
-- a comparison are counted from how many records hold each value, never pair by pair, and so is the level one typo off.

-- u_outside counts the pairs that a comparison can compare: every pair less those where one side lacks the value. A
-- record's mask has a bit for each column of the comparison that it fills, and two records can't be compared if their
-- masks share no bit. filled is how many records fill the comparison's fullest column.
u_outside AS (
WITH u_records AS (SELECT 'sample' AS scope, * FROM fit_sample UNION ALL SELECT 'file', * FROM `aig-sonpo-data-x.cif_dm_masked_data`.compared),
masks AS (
  SELECT scope, f.comparison, f.mask, COUNT(*) AS n
  FROM u_records, UNNEST([
    STRUCT('name' AS comparison, IF(person_name IS NULL, 0, 1) AS mask),
    STRUCT('company', IF(company_folded IS NULL, 0, 1)),
    STRUCT('address', IF(ARRAY_LENGTH(address_codes) = 0, 0, 1) + IF(ARRAY_LENGTH(streets) = 0, 0, 2)
                      + IF(ARRAY_LENGTH(postal_codes) = 0, 0, 4)),
    STRUCT('phone', IF(ARRAY_LENGTH(phones) = 0, 0, 1)),
    STRUCT('customer number', IF(ARRAY_LENGTH(customer_numbers) = 0, 0, 1)),
    STRUCT('birth date', IF(birth_date IS NULL, 0, 1))
  ]) AS f
  GROUP BY scope, f.comparison, f.mask
),
missing AS (
  SELECT a.scope, a.comparison, SUM(IF(a.mask = b.mask, `aig-sonpo-data-x.cif_dm_masked_data`.pairs_of(a.n), a.n * b.n)) AS pairs
  FROM masks AS a JOIN masks AS b
    ON a.scope = b.scope AND a.comparison = b.comparison AND a.mask <= b.mask AND (a.mask & b.mask) = 0
  GROUP BY a.scope, a.comparison
)
SELECT c.scope, c.comparison, c.records, c.filled, `aig-sonpo-data-x.cif_dm_masked_data`.pairs_of(c.records) - COALESCE(missing.pairs, 0) AS pairs
FROM (SELECT scope, comparison, CAST(SUM(n) AS INT64) AS records,
             GREATEST(SUM(IF(mask & 1 > 0, n, 0)), SUM(IF(mask & 2 > 0, n, 0)), SUM(IF(mask & 4 > 0, n, 0))) AS filled
      FROM masks GROUP BY scope, comparison) AS c
LEFT JOIN missing USING (scope, comparison)
),
-- λ comes from anchors, counted on the whole file: the pairs equal on the name and the birth date, and those equal on
-- the name and a phone. Two different people rarely share both, so the pairs beyond what chance gives are matches. A
-- pair that shares a name and several phones counts once: the records that hold several tell how often it was counted.
phone_anchors AS (
  SELECT person_name, phone, id, ARRAY_LENGTH(phones) > 1 AS several
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.compared, UNNEST(phones) AS phone WHERE v_refit AND person_name IS NOT NULL
),
prior AS (
  SELECT
    (SELECT COUNT(*) FROM fit_sample) AS records, COUNT(*) AS file_records,
    COUNT(CASE WHEN person_name IS NOT NULL AND birth_date IS NOT NULL THEN 1 END) AS birth_date_anchored,
    (SELECT COALESCE(SUM(`aig-sonpo-data-x.cif_dm_masked_data`.pairs_of(n)), 0) FROM (SELECT COUNT(*) AS n FROM `aig-sonpo-data-x.cif_dm_masked_data`.compared
       WHERE v_refit AND person_name IS NOT NULL AND birth_date IS NOT NULL GROUP BY person_name, birth_date))
      AS birth_date_pairs,
    COUNT(CASE WHEN person_name IS NOT NULL AND ARRAY_LENGTH(phones) > 0 THEN 1 END) AS phone_anchored,
    (SELECT COALESCE(SUM(`aig-sonpo-data-x.cif_dm_masked_data`.pairs_of(n)), 0) FROM (SELECT COUNT(*) AS n FROM phone_anchors GROUP BY person_name, phone))
    - (SELECT COALESCE(SUM(shared - 1), 0)
       FROM (SELECT COUNT(*) AS shared
             FROM phone_anchors AS a JOIN phone_anchors AS b
               ON b.person_name = a.person_name AND b.phone = a.phone AND a.id < b.id
             WHERE a.several AND b.several GROUP BY a.id, b.id)) AS phone_pairs
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.compared WHERE v_refit
),
-- m is learned in sessions (config.toml's em_sessions). Each session takes the sample's pairs that share a value, or
-- two, and learns every comparison but those that chose its pairs, as all its pairs agree on them. A value that
-- v_oversized sampled records or more hold is left out.
em_values AS (
  SELECT f.session, value, x.id
  FROM fit_sample AS x,
    UNNEST([STRUCT('phone' AS session, x.phones AS items), STRUCT('address', x.streets),
            STRUCT('birth date', [x.birth_date]), STRUCT('name', [x.person_name]),
            STRUCT('name + birth date', [x.person_name || CHR(31) || x.birth_date]),
            STRUCT('name + phone', ARRAY(SELECT x.person_name || CHR(31) || p FROM UNNEST(x.phones) AS p)),
            STRUCT('phone + birth date', ARRAY(SELECT p || CHR(31) || x.birth_date FROM UNNEST(x.phones) AS p))
           ]) AS f, UNNEST(f.items) AS value
  WHERE value IS NOT NULL
  QUALIFY COUNT(*) OVER (PARTITION BY f.session, value) < v_oversized
),
patterns AS (
  SELECT session, agreement, COUNT(*) AS pairs
  FROM (SELECT p.session, `aig-sonpo-data-x.cif_dm_masked_data`.agreement_of(x, y) AS agreement
        FROM (SELECT DISTINCT a.session, a.id AS l, b.id AS r
              FROM em_values AS a JOIN em_values AS b
                ON a.session = b.session AND a.value = b.value AND a.id < b.id) AS p
        JOIN fit_sample AS x ON x.id = p.l JOIN fit_sample AS y ON y.id = p.r)
  GROUP BY session, agreement
),
learned AS (
  SELECT `aig-sonpo-data-x.cif_dm_masked_data`.fit_model(TO_JSON_STRING(STRUCT(
    `aig-sonpo-data-x.cif_dm_masked_data`.comparisons() AS comparisons, (SELECT ARRAY_AGG(t) FROM UNNEST(`aig-sonpo-data-x.cif_dm_masked_data`.levels()) AS t) AS levels,
    (SELECT ARRAY_AGG(t) FROM prior AS t) AS prior, (SELECT ARRAY_AGG(t) FROM patterns AS t) AS patterns,
    (SELECT ARRAY_AGG(t) FROM u_outside AS t) AS outside, (SELECT ARRAY_AGG(t) FROM u_sampled AS t) AS sampled,
    (SELECT ARRAY_AGG(t) FROM (SELECT * FROM u_counted UNION ALL SELECT * FROM u_one_typo) AS t) AS counted
  )), v_settings, v_given_fit) AS answer
)
SELECT CAST(JSON_VALUE(fitted, '$.probability') AS FLOAT64) AS probability,
       CAST(JSON_VALUE(fitted, '$.fit_records') AS INT64) AS fit_records,
       CAST(JSON_VALUE(fitted, '$.records') AS INT64) AS records,
       CAST(JSON_VALUE(fitted, '$.prior_bits') AS FLOAT64) AS prior_bits, JSON_QUERY(fitted, '$.notes') AS notes, fitted
FROM (SELECT ANY_VALUE(answer) AS fitted FROM learned);

CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.model AS
SELECT
  JSON_VALUE(lv, '$.comparison') AS comparison, CAST(JSON_VALUE(lv, '$.level') AS INT64) AS level,
  JSON_VALUE(lv, '$.kind') AS kind, JSON_VALUE(lv, '$.words') AS words,
  CAST(JSON_VALUE(lv, '$.m') AS FLOAT64) AS m, CAST(JSON_VALUE(lv, '$.u') AS FLOAT64) AS u,
  CAST(JSON_VALUE(lv, '$.file_m') AS FLOAT64) AS file_m, CAST(JSON_VALUE(lv, '$.file_u') AS FLOAT64) AS file_u,
  CAST(JSON_VALUE(lv, '$.bits') AS FLOAT64) AS bits
FROM `aig-sonpo-data-x.cif_dm_masked_data`.fit, UNNEST(JSON_QUERY_ARRAY(fitted, '$.levels')) AS lv;
-- Stage 3, pairs: find the pairs worth comparing, and give each one its points. Nothing merges here: the pairs kept are
-- the ones that people can review.
--
--   1. The points       what a pair's agreement is worth
--   2. The keys         what two records must share to be compared
--   3. The key plan     the cheapest kinds of key that find every pair worth keeping
--   4. The gate         a big block is listed only if a sample of its pairs holds a good one
--   5. The scores       each pair found, with its agreement and its points
--
-- The pairs are those of the batch's records with all the run's records. In a build, every record is the batch's. A
-- lookup runs this file on temporary tables that hold only its record's blocks (lookup.py).
--
-- Reads: records, this_batch and batch_records (records.sql), compared, model and fit (model.sql), block_size (a
--   lookup's).
-- Values (config.toml's [pairs]): a pair with v_keep_from points or more is kept. A block of v_oversized records or more
--   is big. It is listed if a sampled pair has v_search_floor points, and never if it holds more than v_largest_listed
--   records. v_lookup is TRUE in a lookup, and v_outside is how many of the run's records it didn't read.
-- Writes, for later jobs: blocking_keys (every record's keys: the index), chosen_keys (the kinds of key in it),
--   name_counts (how many records hold each name) and scored_pairs (every pair kept, of every batch).
--
-- x and y are a pair's two records, and l and r their IDs, the lower first. in_batch says that a record is one of
-- batch_records. A strict rule is a key too: its number is 100 and its place in strict_rules().
-- O(Δ·(b + L)) for Δ records of the batch and b the pairs of a record's keys, plus O(C·K·L²) to score C pairs.


-- ==================== 1. The points ====================
-- A pair's points are its log2 odds of being one customer: the prior, plus the bits of its level in each comparison.
-- Two things make them more exact:
--   - The same name weighs by how rare it is. Two records share a name that n of the run's named records hold by chance
--     (n − 1)/(named − 1) of the time. That is the name's own u, in place of the level's.
--   - Two people who share a home share its phone and its address. So where the names differ or are only similar, the
--     two are one piece of evidence, and the weaker one is taken off again.

CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.name_counts CLUSTER BY person_name AS
SELECT person_name, COUNT(*) AS n FROM `aig-sonpo-data-x.cif_dm_masked_data`.records WHERE person_name IS NOT NULL GROUP BY person_name;

-- weights holds the model in one row. bits has ten places for each comparison: level's bits are at 10 · the
-- comparison's place + level + 1, so a missing side (-1) weighs 0. name_most is what a name that only two records hold
-- is worth.
CREATE OR REPLACE TEMP TABLE weights AS
WITH size AS (SELECT COUNT(*) + v_outside AS records, (SELECT SUM(n) FROM `aig-sonpo-data-x.cif_dm_masked_data`.name_counts) AS named FROM `aig-sonpo-data-x.cif_dm_masked_data`.records),
rate AS (  -- λ is a rate per pair, so it is rescaled to the run's size, and held under 1 (fit_model.py's fitted)
  SELECT LEAST(f.probability * (f.fit_records - 1) / GREATEST(size.records - 1, 1),
               1 - CAST(0.000000001 AS FLOAT64)) AS rate
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.fit AS f, size
)
SELECT
  IF(f.records = size.records, f.prior_bits, LOG(rate.rate / (1 - rate.rate), 2)) AS prior_bits,
  ARRAY(SELECT COALESCE(m.bits, 0)
        FROM UNNEST(GENERATE_ARRAY(0, 10 * ARRAY_LENGTH(`aig-sonpo-data-x.cif_dm_masked_data`.comparisons()) - 1)) AS place
        LEFT JOIN `aig-sonpo-data-x.cif_dm_masked_data`.model AS m
          ON m.comparison = `aig-sonpo-data-x.cif_dm_masked_data`.comparisons()[SAFE_OFFSET(DIV(place, 10))] AND m.level = MOD(place, 10) - 1
        ORDER BY place) AS bits,
  (SELECT m.bits + LOG(m.file_u * GREATEST(size.named - 1, 1), 2) FROM `aig-sonpo-data-x.cif_dm_masked_data`.model AS m, size
   WHERE m.comparison = 'name' AND m.level = 6) AS name_most
FROM `aig-sonpo-data-x.cif_dm_masked_data`.fit AS f, size, rate;


-- ==================== 2. The keys ====================
-- The records that share a key form a block, and the pairs of a block are worth a look.

-- chosen_keys holds the kinds of key in the index. lists is TRUE for those that the build's plan keeps (section 3). The
-- others are there for a lookup, which may be asked for a name or a phone alone. Until a build's plan, it holds none.
CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.chosen_keys (kind INT64, lists BOOL);

-- made_keys makes the keys of the batch's records (in a lookup, of every record) from their parts. A record has a part
-- for each of its phones, addresses and customer numbers. The parts:
--   name_first, name_last    the first and the last letter of the name's reading
--   rare_name                a name that so few records hold that it reaches v_keep_from with nothing else
--   …_typo                   the value whole, and the value with each character left out in turn, so that two values
--                            one typo apart share one. In a run of equal characters only the first is left out
--   …_if_address             the field of a record that holds an address
-- The letters and the given name are made only for a record that holds more than a name. A customer number makes keys
-- only if the model gives its agreement some weight: numbers handed out in sequence are typos of each other by chance.
-- same is how many keys two records with the same values share, on one of those keys, and NULL on the others: the key
-- plan counts such a pair once.
CREATE OR REPLACE TEMP TABLE made_keys AS
WITH keyed AS (
  SELECT r.*, ARRAY_LENGTH(address_codes) + ARRAY_LENGTH(streets) + ARRAY_LENGTH(postal_codes) > 0 AS has_address,
         NOT v_lookup AND w.prior_bits + w.bits[OFFSET(7)]
           + `aig-sonpo-data-x.cif_dm_masked_data`.rarity_bits([6], n.n, w) >= v_keep_from AS is_rare
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.records AS r LEFT JOIN `aig-sonpo-data-x.cif_dm_masked_data`.name_counts AS n USING (person_name) CROSS JOIN weights AS w
  WHERE v_lookup OR TRUE
),
plain AS (
  SELECT id, p.part, v
  FROM (SELECT *, has_address OR birth_date IS NOT NULL OR ARRAY_LENGTH(phones) > 0 AS has_more FROM keyed) AS k,
    UNNEST([
      STRUCT('name' AS part, [name_reading] AS items), STRUCT('rare_name', [IF(is_rare, person_name, NULL)]),
      STRUCT('name_first', [IF(has_more, SUBSTR(name_reading, 1, 1), NULL)]),
      STRUCT('name_last', [IF(has_more, SUBSTR(name_reading, -1), NULL)]),
      STRUCT('given_name', [IF(has_more, given_name_folded, NULL)]), STRUCT('company', [company_folded]),
      STRUCT('birth_date', [birth_date]), STRUCT('name_if_address', [IF(has_address, name_reading, NULL)]),
      STRUCT('given_name_if_address', [IF(has_address, given_name_folded, NULL)]),
      STRUCT('company_if_address', [IF(has_address, company_folded, NULL)]),
      STRUCT('birth_date_if_address', [IF(has_address, birth_date, NULL)]),
      STRUCT('phone', phones), STRUCT('postal_code', postal_codes), STRUCT('address_code', address_codes),
      STRUCT('address', streets), STRUCT('address_start', address_starts), STRUCT('customer_number', customer_numbers)
    ]) AS p, UNNEST(p.items) AS v
  WHERE v IS NOT NULL
),
typos AS (
  SELECT id, part, i > LENGTH(v) AS whole, SUBSTR(v, 1, i - 1) || SUBSTR(v, i + 1) AS v, ARRAY_LENGTH(cuts) AS made
  FROM (SELECT id, part || '_typo' AS part, v,  -- cuts: the places left out, and one past the end for the whole value
               ARRAY(SELECT i FROM UNNEST(GENERATE_ARRAY(1, LENGTH(v) + 1)) AS i
                     WHERE i = 1 OR i > LENGTH(v) OR SUBSTR(v, i - 1, 1) <> SUBSTR(v, i, 1)) AS cuts
        FROM (SELECT id, part, v FROM plain WHERE part IN ('birth_date', 'phone', 'customer_number')
              UNION ALL SELECT id, 'name', name_folded FROM keyed WHERE has_address AND name_folded IS NOT NULL)),
    UNNEST(cuts) AS i
),
parts AS (SELECT id, part, v, 1 AS same FROM plain UNION ALL SELECT id, part, v, IF(whole, made, NULL) FROM typos),
kinds AS (  -- the kinds that this job makes: every one until a build's plan, else the index's
  SELECT kind, SPLIT(name, ' + ')[OFFSET(0)] AS part_a, SPLIT(name, ' + ')[SAFE_OFFSET(1)] AS part_b,
         SPLIT(name, ' + ')[SAFE_OFFSET(2)] AS part_c
  FROM (SELECT kind, name FROM UNNEST(`aig-sonpo-data-x.cif_dm_masked_data`.key_kinds()) AS name WITH OFFSET AS kind
        WHERE (kind IN (SELECT kind FROM `aig-sonpo-data-x.cif_dm_masked_data`.chosen_keys) OR NOT EXISTS (SELECT 1 FROM `aig-sonpo-data-x.cif_dm_masked_data`.chosen_keys))
          AND (name NOT LIKE 'customer_number%'
               OR EXISTS (SELECT 1 FROM `aig-sonpo-data-x.cif_dm_masked_data`.model WHERE comparison = 'customer number' AND bits > 0))
        UNION ALL SELECT 100 + i, SPLIT(rule, ' ~ ')[OFFSET(0)] FROM UNNEST(`aig-sonpo-data-x.cif_dm_masked_data`.strict_rules()) AS rule WITH OFFSET AS i)
)
-- A key is kept as the hash of its text, an INT64, as every join below moves it. Two texts with one hash put their
-- blocks together, which lists more pairs for the model to score.
SELECT k.kind, `aig-sonpo-data-x.cif_dm_masked_data`.key_hash(a.v || COALESCE(CHR(31) || b.v, '') || COALESCE(CHR(31) || c.v, '')) AS key, a.id,
       a.same * IF(k.part_b IS NULL, 1, b.same) * IF(k.part_c IS NULL, 1, c.same) AS same
FROM kinds AS k JOIN parts AS a ON a.part = k.part_a
LEFT JOIN parts AS b ON b.part = k.part_b AND b.id = a.id LEFT JOIN parts AS c ON c.part = k.part_c AND c.id = a.id
WHERE (k.part_b IS NULL OR b.id IS NOT NULL) AND (k.part_c IS NULL OR c.id IS NOT NULL);

-- blocking_keys is the index: every record's keys. An update writes its batch's here, and a build does once it has its
-- plan.
CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.blocking_keys CLUSTER BY key AS SELECT kind, key, id FROM made_keys WHERE FALSE;

CREATE OR REPLACE TEMP TABLE blocks AS
SELECT kind, key, id, TRUE AS in_batch, n, IF(same > 1, (alike - 1) * (same - 1), 0) AS again
FROM (SELECT kind, key, id, same, COUNT(*) OVER (PARTITION BY kind, key) AS n,
             COUNT(same) OVER (PARTITION BY kind, key) AS alike FROM made_keys)
WHERE n > 1;


-- ==================== 3. The key plan ====================
-- Every kind of key would list most pairs many times. So plan_keys (plan_keys.py) takes each agreement that reaches
-- v_keep_from, and the kinds of key that its pairs surely share (levels()). It keeps the cheapest kinds that together
-- list them all. A kind costs the pairs of its blocks. An agreement counts only if two records hold its fields together
-- (held). The gate may skip a big block, so a kind without one goes first. An update lists with the build's kinds: a
-- bigger run has a lower prior, so fewer agreements reach v_keep_from. A lookup lists with every kind of the index.
-- shortcut: a batch that brings the first records to hold two fields together may make pairs that share no key, and an
-- agreement that no key surely lists loses the pairs without the key that it likely shares. report.txt's KEY PLAN names
-- those agreements.
CREATE OR REPLACE TEMP TABLE key_plan AS
WITH costs AS (SELECT kind, SUM(n - 1 - again) AS cost, MAX(n) >= v_oversized AS gated FROM blocks GROUP BY kind),
held AS (  -- which comparisons a record can be compared in: its agreement with itself says it
  SELECT agreement, COUNT(*) AS n FROM (SELECT `aig-sonpo-data-x.cif_dm_masked_data`.agreement_of(x, x) AS agreement FROM `aig-sonpo-data-x.cif_dm_masked_data`.compared AS x) GROUP BY agreement
),
planned AS (  -- it reads no table itself: BigQuery would then refuse the join of a list with a table in a subquery
  SELECT `aig-sonpo-data-x.cif_dm_masked_data`.plan_keys(TO_JSON_STRING(STRUCT(
    `aig-sonpo-data-x.cif_dm_masked_data`.comparisons() AS comparisons, (SELECT ARRAY_AGG(t) FROM UNNEST(`aig-sonpo-data-x.cif_dm_masked_data`.levels()) AS t) AS levels,
    (SELECT bits FROM weights) AS bits, (SELECT name_most FROM weights) AS name_most,
    (SELECT prior_bits FROM weights) AS prior_bits, v_keep_from AS floor, (SELECT ARRAY_AGG(t) FROM held AS t) AS held,
    (SELECT ARRAY_AGG(STRUCT(k AS name, i AS kind, COALESCE(c.cost, 0) AS cost, COALESCE(c.gated, FALSE) AS gated)
                      ORDER BY i)
     FROM UNNEST(`aig-sonpo-data-x.cif_dm_masked_data`.key_kinds()) AS k WITH OFFSET AS i LEFT JOIN costs AS c ON c.kind = i) AS kinds
  ))) AS answer
)
SELECT plan, ARRAY(SELECT CAST(k AS INT64) FROM UNNEST(JSON_VALUE_ARRAY(plan, '$.kept')) AS k) AS kept
FROM (SELECT ANY_VALUE(answer) AS plan FROM planned);

CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.chosen_keys AS
SELECT kind, kind IN UNNEST(p.kept) AS lists FROM key_plan AS p, UNNEST(`aig-sonpo-data-x.cif_dm_masked_data`.key_kinds()) AS name WITH OFFSET AS kind
WHERE kind IN UNNEST(p.kept) OR name IN ('name', 'company', 'birth_date', 'phone');

INSERT INTO `aig-sonpo-data-x.cif_dm_masked_data`.blocking_keys
SELECT kind, key, id FROM made_keys WHERE kind >= 100 OR kind IN (SELECT kind FROM `aig-sonpo-data-x.cif_dm_masked_data`.chosen_keys);

-- big_blocks is a table of its own, as BigQuery bills a scan of blocks whole, whatever its WHERE keeps.
CREATE OR REPLACE TEMP TABLE big_blocks AS
SELECT b.*, b.kind IN UNNEST((SELECT kept FROM key_plan)) AS lists
FROM blocks AS b WHERE b.n >= v_oversized AND b.kind IN (SELECT kind FROM `aig-sonpo-data-x.cif_dm_masked_data`.chosen_keys);

-- listed holds every pair of the smaller blocks that the batch is in. mask has a bit for each kind of key that lists
-- it.
CREATE OR REPLACE TEMP TABLE listed AS
SELECT LEAST(a.id, b.id) AS l, GREATEST(a.id, b.id) AS r, BIT_OR(CAST(1 AS INT64) << a.kind) AS mask
FROM (SELECT kind, key, id FROM blocks
      WHERE in_batch AND n < v_oversized AND kind IN (SELECT kind FROM key_plan, UNNEST(kept) AS kind)) AS a
JOIN blocks AS b ON a.kind = b.kind AND a.key = b.key AND a.id <> b.id AND (NOT b.in_batch OR a.id < b.id)
GROUP BY l, r;


-- ==================== 4. The gate ====================
-- A block of v_oversized records or more is a common value, such as a big family's name. Few of its pairs are matches,
-- and they grow with the square of its size. So the gate scores a sample first: the block's first v_oversized records of
-- the batch by hash, with its first v_oversized records, less the pairs already listed. shortcut: a block of more than
-- v_largest_listed records is never listed, and a pair that only it holds is lost.
CREATE OR REPLACE TEMP TABLE gated AS
WITH ranked AS (
  SELECT kind, key, id, ROW_NUMBER() OVER (PARTITION BY kind, key ORDER BY `aig-sonpo-data-x.cif_dm_masked_data`.er_hash(id)) AS nth_in_block,
         IF(in_batch, ROW_NUMBER() OVER (PARTITION BY kind, key, in_batch ORDER BY `aig-sonpo-data-x.cif_dm_masked_data`.er_hash(id)), NULL) AS nth_in_batch
  FROM big_blocks WHERE lists AND n <= v_largest_listed
),
sampled AS (
  SELECT DISTINCT a.kind, a.key, LEAST(a.id, b.id) AS l, GREATEST(a.id, b.id) AS r
  FROM ranked AS a JOIN ranked AS b ON a.kind = b.kind AND a.key = b.key AND a.id <> b.id
  WHERE a.nth_in_batch <= v_oversized AND b.nth_in_block <= v_oversized
    AND NOT EXISTS (SELECT 1 FROM listed AS seen WHERE seen.l = LEAST(a.id, b.id) AND seen.r = GREATEST(a.id, b.id))
),
scored AS (
  SELECT p.l, p.r, `aig-sonpo-data-x.cif_dm_masked_data`.points_of(`aig-sonpo-data-x.cif_dm_masked_data`.agreement_of(x, y), n.n, w) AS points
  FROM (SELECT DISTINCT l, r FROM sampled) AS p JOIN `aig-sonpo-data-x.cif_dm_masked_data`.compared AS x ON x.id = p.l JOIN `aig-sonpo-data-x.cif_dm_masked_data`.compared AS y ON y.id = p.r
  LEFT JOIN `aig-sonpo-data-x.cif_dm_masked_data`.name_counts AS n ON n.person_name = x.person_name CROSS JOIN weights AS w
),
stats AS (
  SELECT kind, key, COUNT(*) AS sampled, MAX(points) AS best FROM sampled JOIN scored USING (l, r) GROUP BY kind, key
)
SELECT z.kind, z.key, z.n AS records, COALESCE(s.sampled, 0) AS sampled, s.best,
       CASE WHEN NOT z.lists THEN 'skipped: a cheaper key lists its pairs'
            WHEN z.n > v_largest_listed THEN 'skipped: too big to list whole'
            WHEN s.best >= v_search_floor THEN 'listed'
            WHEN s.best IS NULL THEN 'skipped: other keys list its sampled pairs'
            ELSE 'skipped: no sampled pair reaches the floor' END AS verdict
FROM (SELECT DISTINCT kind, key, n, lists FROM big_blocks) AS z LEFT JOIN stats AS s USING (kind, key);


-- ==================== 5. The scores ====================
-- candidates holds each pair once, with the names of the kinds of key that list it.
CREATE OR REPLACE TEMP TABLE candidates AS
WITH pairs AS (
  SELECT l, r, BIT_OR(mask) AS mask
  FROM (SELECT l, r, mask FROM listed
        UNION ALL
        SELECT LEAST(a.id, b.id), GREATEST(a.id, b.id), CAST(1 AS INT64) << a.kind
        FROM big_blocks AS a
        JOIN big_blocks AS b ON a.kind = b.kind AND a.key = b.key AND a.id <> b.id AND (NOT b.in_batch OR a.id < b.id)
        JOIN gated AS z ON z.kind = a.kind AND z.key = a.key
        WHERE a.in_batch AND z.verdict = 'listed')
  GROUP BY l, r
),
named AS (
  SELECT m.mask, STRING_AGG(name, ', ' ORDER BY kind) AS found_by
  FROM (SELECT DISTINCT mask FROM pairs) AS m JOIN UNNEST(`aig-sonpo-data-x.cif_dm_masked_data`.key_kinds()) AS name WITH OFFSET AS kind
    ON (m.mask >> kind) & 1 = 1
  GROUP BY m.mask
)
SELECT l, r, found_by FROM pairs JOIN named USING (mask);

-- batch_pairs gives each candidate, and each pair that a strict rule finds, its agreement and its points. It keeps the
-- pair if it has v_keep_from points or a rule. A key that v_oversized records or more hold can't be one customer's, so a
-- rule leaves it out.
CREATE OR REPLACE TEMP TABLE batch_pairs AS
WITH ruled AS (
  SELECT LEAST(a.id, b.id) AS l, GREATEST(a.id, b.id) AS r, MIN(a.kind) AS rule
  FROM blocks AS a
  JOIN blocks AS b ON a.kind = b.kind AND a.key = b.key AND a.id <> b.id AND (NOT b.in_batch OR a.id < b.id)
  JOIN `aig-sonpo-data-x.cif_dm_masked_data`.compared AS x ON x.id = a.id JOIN `aig-sonpo-data-x.cif_dm_masked_data`.compared AS y ON y.id = b.id
  WHERE a.kind >= 100 AND a.in_batch AND a.n < v_oversized
    AND `aig-sonpo-data-x.cif_dm_masked_data`.is_close(`aig-sonpo-data-x.cif_dm_masked_data`.strict_rules()[SAFE_OFFSET(a.kind - 100)], x, y)
  GROUP BY l, r
),
compared_pairs AS (
  SELECT p.l, p.r, p.found_by, `aig-sonpo-data-x.cif_dm_masked_data`.strict_rules()[SAFE_OFFSET(p.rule - 100)] AS rule,
         `aig-sonpo-data-x.cif_dm_masked_data`.agreement_of(x, y) AS agreement, n.n AS held
  FROM (SELECT l, r, c.found_by, ruled.rule FROM candidates AS c FULL JOIN ruled USING (l, r)) AS p
  JOIN `aig-sonpo-data-x.cif_dm_masked_data`.compared AS x ON x.id = p.l JOIN `aig-sonpo-data-x.cif_dm_masked_data`.compared AS y ON y.id = p.r
  LEFT JOIN `aig-sonpo-data-x.cif_dm_masked_data`.name_counts AS n ON n.person_name = x.person_name
)
SELECT id_l, id_r, points, agreement, found_by, rule
FROM (SELECT l AS id_l, r AS id_r, `aig-sonpo-data-x.cif_dm_masked_data`.points_of(agreement, held, w) AS points, agreement, found_by, rule
      FROM compared_pairs CROSS JOIN weights AS w)
WHERE points >= v_keep_from OR rule IS NOT NULL;

-- scored_pairs holds every batch's pairs. A pair of a record that was made again is scored again, in place of what was
-- there.

CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.scored_pairs AS
SELECT * FROM batch_pairs;
-- The decide job: store people's decisions on pairs, and make the entities from them.
--
-- An entity is the records that match decisions connect, directly or through other records, and its ID is its smallest
-- record ID. Nothing merges by itself, so a record that no decision joins is an entity alone. A later no_match on a
-- pair parts what only that pair joined. A build and an update run this file without v_given, from the decisions that
-- the run holds: they skip sections 1 and 2. O(R·D + N) for D decisions and R passes of section 3.
--
-- Reads: new_decisions (id_l, id_r, decision and why: the job's table, with v_given alone), and records. Writes:
-- decisions (each decision that changed its pair's standing, with its round, and each pair's latest flagged) and
--   entities (each record's entity). A round is one call of this job.

CREATE TABLE IF NOT EXISTS `aig-sonpo-data-x.cif_dm_masked_data`.decisions (id_l STRING, id_r STRING, decision STRING, why STRING, round INT64, latest BOOL);


-- ==================== 3. The entities ====================
-- joined holds each record that a match names, with the records it is matched with (neighbours). It starts as its own
-- entity. A decision kept from an earlier run may name records that the run no longer holds: those join nothing.
CREATE OR REPLACE TEMP TABLE joined AS
SELECT id, id AS entity, TRUE AS moved, ARRAY_AGG(other) AS neighbours
FROM (
  SELECT IF(way, d.id_l, d.id_r) AS id, IF(way, d.id_r, d.id_l) AS other
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.decisions AS d, UNNEST([TRUE, FALSE]) AS way
  WHERE d.latest AND d.decision = 'match'
    AND d.id_l IN (SELECT id FROM `aig-sonpo-data-x.cif_dm_masked_data`.records) AND d.id_r IN (SELECT id FROM `aig-sonpo-data-x.cif_dm_masked_data`.records)
)
GROUP BY id;
WHILE EXISTS (SELECT 1 FROM joined WHERE moved) DO

-- In each pass, a record takes the smallest entity among its own and its neighbours', and then the entity that the
-- record of that ID held, which shortens a long chain. The passes stop when no entity moves, and each record then holds
-- the smallest ID of all that it is connected to.
CREATE OR REPLACE TEMP TABLE joined AS
WITH pairs AS (SELECT id, other FROM joined, UNNEST(neighbours) AS other),
nearest AS (SELECT p.id, MIN(n.entity) AS entity FROM pairs AS p JOIN joined AS n ON p.other = n.id GROUP BY p.id),
hooked AS (
  SELECT o.id, o.neighbours, o.entity AS was, LEAST(o.entity, m.entity) AS entity
  FROM joined AS o JOIN nearest AS m ON o.id = m.id
)
SELECT h.id, LEAST(h.entity, j.entity) AS entity, LEAST(h.entity, j.entity) < h.was AS moved, h.neighbours
FROM hooked AS h JOIN joined AS j ON h.entity = j.id;
END WHILE;

CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.entities CLUSTER BY id AS  -- a lookup reads the entities by their records' IDs
SELECT r.id, COALESCE(j.entity, r.id) AS entity FROM `aig-sonpo-data-x.cif_dm_masked_data`.records AS r LEFT JOIN joined AS j USING (id);
-- report.txt's numbers: what the run holds, and how its latest batch went. No number holds a record's value.
-- reporting.py sets them out as a page. O(N·F) for the fields' fill, and O(C) over the batch's pairs.
--
-- Reads: records, this_batch, set_aside, entities, decisions, candidates, batch_pairs, blocks, chosen_keys and gated.
-- Values: v_look_fields and v_looks (each field, and the regex that its values look like: config.toml's [report.looks]),
--   v_edges (the points at which each band starts), v_floor (the review floor), v_keep_from and v_oversized (pairs.sql),
--   v_sample_records and v_patterns_shown ([report]).
-- Writes report, one row that reporting.py reads: counts, one struct, and the lists fields, scores, patterns, kinds and
--   sizes. It is one statement, as BigQuery waits over a second before each one.
CREATE OR REPLACE TEMP TABLE report AS
WITH
filled AS (  -- each field's first value in each record
  SELECT r.id, f.field, f.v
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.records AS r, UNNEST([
    STRUCT('person_name' AS field, r.person_name AS v), STRUCT('given_name', r.given_name),
    STRUCT('company_name', r.company_name), STRUCT('address', r.addresses[SAFE_OFFSET(0)]),
    STRUCT('address_code', r.address_codes[SAFE_OFFSET(0)]), STRUCT('postal_code', r.postal_codes[SAFE_OFFSET(0)]),
    STRUCT('phone', r.phones[SAFE_OFFSET(0)]), STRUCT('customer_number', r.customer_numbers[SAFE_OFFSET(0)]),
    STRUCT('birth_date', r.birth_date)
  ]) AS f
),
counts AS (
  SELECT
    (SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.records) AS records,
    (SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.records WHERE batch = (SELECT batch FROM this_batch)) AS added,
    (SELECT batch FROM this_batch) AS batch, (SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.set_aside) AS set_aside,
    (SELECT COUNT(*) FROM candidates) AS candidates, (SELECT COUNT(*) FROM batch_pairs) AS kept,
    (SELECT COUNT(*) FROM batch_pairs WHERE rule IS NOT NULL) AS ruled,
    (SELECT COUNT(DISTINCT entity) FROM `aig-sonpo-data-x.cif_dm_masked_data`.entities) AS entities,
    (SELECT MAX(n) FROM (SELECT COUNT(*) AS n FROM `aig-sonpo-data-x.cif_dm_masked_data`.entities GROUP BY entity)) AS largest,
    (SELECT COALESCE(SUM(n), 0) FROM (SELECT COUNT(*) AS n FROM `aig-sonpo-data-x.cif_dm_masked_data`.entities GROUP BY entity) WHERE n > 1) AS joined,
    (SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.decisions WHERE latest) AS decided,
    (SELECT COUNT(*) FROM gated WHERE verdict = 'listed') AS big_listed,
    (SELECT COUNT(*) FROM gated WHERE verdict <> 'listed') AS big_skipped
),
-- fields describes each field: how many records fill it, and on a sample by hash the share of its values that match its
-- look, that its commonest value holds, and that hold no letter or digit, with the values' mean and longest length.
sampled AS (
  SELECT field, v, look, COUNT(*) OVER (PARTITION BY field, v) AS same
  FROM filled JOIN (SELECT id FROM `aig-sonpo-data-x.cif_dm_masked_data`.records ORDER BY `aig-sonpo-data-x.cif_dm_masked_data`.er_hash(id) LIMIT 10000) USING (id)
  JOIN (SELECT name AS field, v_looks[OFFSET(i)] AS look FROM UNNEST(v_look_fields) AS name WITH OFFSET AS i)
    USING (field)
  WHERE v IS NOT NULL
),
fields AS (
  SELECT f.field, f.filled, s.* EXCEPT (field)
  FROM (SELECT field, COUNT(v) AS filled FROM filled GROUP BY field) AS f
  LEFT JOIN (SELECT field, AVG(CAST(REGEXP_CONTAINS(v, look) AS INT64)) AS looks_right,
                    MAX(same) / COUNT(*) AS top_value,
                    AVG(CAST(NOT REGEXP_CONTAINS(v, r'[\pL\pN]') AS INT64)) AS no_letters, AVG(LENGTH(v)) AS length,
                    MAX(LENGTH(v)) AS longest
             FROM sampled GROUP BY field) AS s USING (field)
),
-- scores counts the batch's pairs by band: a pair is in band k if k of v_edges are at or below its points. Band -1 holds
-- the pairs below v_keep_from.
scores AS (
  SELECT band, COUNT(*) AS pairs
  FROM (SELECT ARRAY_LENGTH(ARRAY(SELECT e FROM UNNEST(v_edges) AS e WHERE e <= points)) AS band
        FROM batch_pairs WHERE points >= v_keep_from)
  GROUP BY band
  UNION ALL
  SELECT -1, (SELECT COUNT(*) FROM candidates)
             + (SELECT COUNT(CASE WHEN found_by IS NULL THEN 1 END) - COUNT(CASE WHEN points >= v_keep_from THEN 1 END)
                FROM batch_pairs)
),
-- patterns holds the commonest agreements below the review floor and from it up, with the pairs and mean points of
-- each.
patterns AS (
  SELECT * FROM (
    SELECT *, SUM(n) OVER (PARTITION BY up) AS total, COUNT(*) OVER (PARTITION BY up) AS patterns,
           ROW_NUMBER() OVER (PARTITION BY up ORDER BY n DESC, mean_points DESC, TO_JSON_STRING(agreement)) AS nth
    FROM (SELECT points >= v_floor AS up, agreement, COUNT(*) AS n, AVG(points) AS mean_points
          FROM batch_pairs WHERE points >= v_keep_from GROUP BY up, agreement)
  ) WHERE nth <= v_patterns_shown
),
-- kinds describes each kind of key: the pairs it lists, its largest block and its big blocks.
kinds AS (
  SELECT i AS kind, name, COALESCE(p.pairs, 0) AS pairs, COALESCE(b.largest, 0) AS largest, COALESCE(b.big, 0) AS big
  FROM UNNEST(`aig-sonpo-data-x.cif_dm_masked_data`.key_kinds()) AS name WITH OFFSET AS i
  LEFT JOIN (SELECT name, COUNT(*) AS pairs FROM candidates, UNNEST(SPLIT(found_by, ', ')) AS name GROUP BY name) AS p
    USING (name)
  LEFT JOIN (SELECT kind, MAX(n) AS largest, COUNT(DISTINCT CASE WHEN n >= v_oversized THEN key END) AS big
             FROM blocks WHERE kind < 100 GROUP BY kind) AS b ON b.kind = i
  WHERE i IN (SELECT kind FROM `aig-sonpo-data-x.cif_dm_masked_data`.chosen_keys) OR (SELECT batch FROM this_batch) = 0
),
sizes AS (SELECT n AS size, COUNT(*) AS entities FROM (SELECT COUNT(*) AS n FROM `aig-sonpo-data-x.cif_dm_masked_data`.entities GROUP BY entity) GROUP BY n)
SELECT
  (SELECT t FROM counts AS t) AS counts, (SELECT ARRAY_AGG(t) FROM fields AS t) AS fields,
  (SELECT ARRAY_AGG(t) FROM scores AS t) AS scores, (SELECT ARRAY_AGG(t) FROM patterns AS t) AS patterns,
  (SELECT ARRAY_AGG(t) FROM kinds AS t) AS kinds, (SELECT ARRAY_AGG(t) FROM sizes AS t) AS sizes;
CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.method AS SELECT '7aebfbda81b31462f4504866ce3b41abe9ffe6af89037239df3548bfe1581237' AS fingerprint;
ELSE
SELECT IF((SELECT fingerprint FROM `aig-sonpo-data-x.cif_dm_masked_data`.method) IS DISTINCT FROM '7aebfbda81b31462f4504866ce3b41abe9ffe6af89037239df3548bfe1581237', ERROR('the method, its values or the mapping changed since the run was built: this code would read its tables, and score its batches, otherwise; build the run again'), 0);
-- This file reads the columns of the source as the fields of a record. A deployment may keep its own mapping, in the
-- same form. nayose reads only the columns below, and a column that a file lacks is read as missing (config.toml's
-- [input]).
--
-- Every column is read through read_value (definitions.sql), which reads damaged values and null tokens as missing. Its
-- second argument is TRUE for a column of numbers: 12345.0 is then read as 12345. A column that isn't text is cast
-- first. A list column holds one item for each of the record's rows in the related table, so item n of each address
-- column is one address. An item is taken by SAFE_OFFSET, which counts from 0. A bare list[1] is refused, as BigQuery
-- reads it as the second item.
--
-- mapped has one row for each item of a record's lists: row `item` holds that item of each list, and every other column
-- whole. records.sql gathers a record's rows again.
CREATE OR REPLACE TEMP TABLE mapped AS
WITH measured AS (
  SELECT *,
    GREATEST(1, COALESCE(ARRAY_LENGTH(STD_ADDRESS), 0), COALESCE(ARRAY_LENGTH(ORIGINAL_ADDRESS), 0),
             COALESCE(ARRAY_LENGTH(SOURCE_ADDR_CD), 0), COALESCE(ARRAY_LENGTH(POST_CD), 0),
             COALESCE(ARRAY_LENGTH(POST_CD_KANA), 0), COALESCE(ARRAY_LENGTH(PHONE_NUM), 0),
             COALESCE(ARRAY_LENGTH(PHONE_NUM_4), 0), COALESCE(ARRAY_LENGTH(CIF_ID), 0)) AS items,
    EXISTS (SELECT 1 FROM UNNEST(PHONE_NUM) AS p WHERE `aig-sonpo-data-x.cif_dm_masked_data`.read_value(CAST(p AS STRING), TRUE, v_nulls) IS NOT NULL)
      AS holds_number
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.input_records
),
source AS (
  SELECT
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(CONT_ID, TRUE, v_nulls) AS id, item, items, holds_number,
    TRIM(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(`aig-sonpo-data-x.cif_dm_masked_data`.read_value(PERSON_ORG_CODE, TRUE, v_nulls))) AS code,  -- ２ and 2 alike
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(FULL_NAME_KANA, FALSE, v_nulls) AS full_name,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(O_PERSON_NAME_KANA, FALSE, v_nulls) AS o_person_name,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(LAST_NAME_KANA, FALSE, v_nulls) || `aig-sonpo-data-x.cif_dm_masked_data`.read_value(GIVEN_NAME_KANA, FALSE, v_nulls) AS joined_name,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(GIVEN_NAME_KANA, FALSE, v_nulls) AS given_name,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(NYS_CNV_P_NAME_KANA, FALSE, v_nulls) AS converted_person,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(NYS_CNV_O_NAME_KANA, FALSE, v_nulls) AS converted_organization,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(ORG_NAME_KANA, FALSE, v_nulls) AS organization,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(CAST(STD_ADDRESS[SAFE_OFFSET(item)] AS STRING), FALSE, v_nulls) AS standard_address,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(CAST(ORIGINAL_ADDRESS[SAFE_OFFSET(item)] AS STRING), FALSE, v_nulls) AS original_address,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(CAST(SOURCE_ADDR_CD[SAFE_OFFSET(item)] AS STRING), TRUE, v_nulls) AS address_code,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(CAST(POST_CD[SAFE_OFFSET(item)] AS STRING), TRUE, v_nulls) AS postal_code,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(CAST(POST_CD_KANA[SAFE_OFFSET(item)] AS STRING), TRUE, v_nulls) AS postal_code_kana,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(CAST(PHONE_NUM[SAFE_OFFSET(item)] AS STRING), TRUE, v_nulls) AS phone,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(CAST(PHONE_NUM_4[SAFE_OFFSET(item)] AS STRING), TRUE, v_nulls) AS last_four_digits,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(CAST(CIF_ID[SAFE_OFFSET(item)] AS STRING), TRUE, v_nulls) AS customer_number,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(BIRTH_DT, TRUE, v_nulls) AS birth_date
  FROM measured, UNNEST(GENERATE_ARRAY(0, items - 1)) AS item
)
-- The code says whose record it is: 1 a person's, 2 an organization's.
-- - A person's record holds no company name. A name in its organization columns is the person's own, or someone else's,
--   as an employer's: it is read only where no person column holds one.
-- - An organization's record holds no person name. Its name, whichever column holds it, is the company's.
-- - A record without a code is read by its columns. The converted person's name is a company's only where no other
--   person column is filled, and records.sql then keeps it once.
SELECT
  id, item, items,
  CASE code
    WHEN '2' THEN NULL
    WHEN '1' THEN COALESCE(full_name, o_person_name, joined_name, converted_person, converted_organization,
                           organization)
    ELSE COALESCE(full_name, o_person_name, joined_name, converted_person)
  END AS person_name,
  IF(code = '2', NULL, given_name) AS given_name,
  CASE code
    WHEN '1' THEN NULL
    WHEN '2' THEN COALESCE(converted_organization, organization, full_name, converted_person, o_person_name)
    ELSE COALESCE(IF(COALESCE(full_name, o_person_name, joined_name) IS NULL, converted_person, NULL),
                  converted_organization, organization)
  END AS company_name,
  COALESCE(standard_address, original_address) AS address, address_code,
  COALESCE(postal_code, postal_code_kana) AS postal_code,
  -- the last four digits stand in only for a record without a whole number, as many customers share them
  COALESCE(phone, IF(holds_number, NULL, last_four_digits)) AS phone, customer_number, birth_date
FROM source;
-- Stage 1, records: read a batch of input records, and add them to the run's records.
--
-- A record is a set of facts: a name, a phone, an address and so on. This file sets aside the rows that it can't tell
-- apart, writes each fact in one form, reads dummy values as missing, and gathers each record's facts into one row.
-- A build is a run's first batch. O(Δ·L) for a batch of Δ records whose values are L long, plus O(N) to count dummy
-- values over all N records of the run.
--
-- A statement under a `-- when: <condition>` line runs only if the condition holds.
--
-- Reads: mapped (mapping.sql), input (only if a row is set aside), and the run's records and dummy_values. Values:
-- config.toml's [records], the regexes that method.py builds from its lists, and v_nulls. With v_lookup, the batch
--   is the record asked about (lookup.py), and none of its values becomes a dummy value.
-- Writes: set_aside, dummy_values and records. For the job's later stages, this_batch (the batch's number) and
--   batch_records (the records this job writes, with their batch).


CREATE TABLE IF NOT EXISTS `aig-sonpo-data-x.cif_dm_masked_data`.records (
  id STRING, person_name STRING, given_name STRING, company_name STRING, birth_date STRING,
  addresses ARRAY<STRING>, address_codes ARRAY<STRING>, postal_codes ARRAY<STRING>, phones ARRAY<STRING>,
  customer_numbers ARRAY<STRING>, streets ARRAY<STRING>, address_starts ARRAY<STRING>,
  name_folded STRING, name_reading STRING, name_one_byte STRING, name_letters_lo INT64, name_letters_hi INT64,
  given_name_folded STRING, company_folded STRING, customer STRING, batch INT64
) CLUSTER BY id;  -- On BigQuery, a lookup by ID then reads only the blocks that hold those IDs.;

CREATE TABLE IF NOT EXISTS `aig-sonpo-data-x.cif_dm_masked_data`.dummy_values (field STRING, value STRING, n INT64, batch INT64);

CREATE OR REPLACE TEMP TABLE this_batch AS SELECT COALESCE(MAX(batch) + 1, 0) AS batch FROM `aig-sonpo-data-x.cif_dm_masked_data`.records;


-- ==================== 1. The rows set aside ====================
-- A row is set aside if it has no ID, if its ID is in the run already, or if another row gives its ID with other
-- values: the run can't tell which row is right. So a batch given twice adds nothing the second time. flagged holds
-- each such ID with the reason. A missing ID is CHR(31) there, which no value holds (read_value).
CREATE OR REPLACE TEMP TABLE flagged AS
WITH mapped_once AS (SELECT DISTINCT * FROM mapped),
twice AS (SELECT id FROM mapped_once WHERE id IS NOT NULL GROUP BY id, item HAVING COUNT(*) > 1)
SELECT DISTINCT COALESCE(id, CHR(31)) AS id,
  CASE WHEN id IS NULL OR `aig-sonpo-data-x.cif_dm_masked_data`.blank(id) THEN 'no ID'
       WHEN id IN (SELECT id FROM `aig-sonpo-data-x.cif_dm_masked_data`.records) THEN 'already in the run'
       ELSE 'the same ID with different content' END AS reason
FROM mapped_once
WHERE id IS NULL OR `aig-sonpo-data-x.cif_dm_masked_data`.blank(id) OR id IN (SELECT id FROM `aig-sonpo-data-x.cif_dm_masked_data`.records) OR id IN (SELECT id FROM twice);
SET v_condition_1 = (EXISTS(SELECT 1 FROM flagged));
IF v_condition_1 THEN

-- set_aside holds those rows as the input gives them. It reads input only if there is one, as BigQuery bills a scan of
-- a table whole.
CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.set_aside AS
SELECT given_row.*, flagged.reason
FROM `aig-sonpo-data-x.cif_dm_masked_data`.input_records AS given_row JOIN flagged ON COALESCE(`aig-sonpo-data-x.cif_dm_masked_data`.read_value(given_row.`CONT_ID`, TRUE, v_nulls), CHR(31)) = flagged.id
WHERE TRUE QUALIFY ROW_NUMBER() OVER (PARTITION BY `aig-sonpo-data-x.cif_dm_masked_data`.row_hash(given_row)) = 1;
END IF;
IF NOT v_condition_1 THEN

CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.set_aside AS
SELECT given_row.*, CAST(NULL AS STRING) AS reason FROM `aig-sonpo-data-x.cif_dm_masked_data`.input_records AS given_row WHERE FALSE;
END IF;


-- ==================== 2. Each fact in one form ====================
-- The same fact written in two ways must compare equal. So a name loses its spaces, and its hiragana becomes katakana.
-- A number loses what people write between digits: spaces, hyphens, dashes, slashes, dots, brackets and 〒. A birth date
-- loses its time of day, and 1990/1/2 becomes 19900102. nfkc makes full-width and half-width characters equal.
CREATE OR REPLACE TEMP TABLE standardized AS
SELECT
  id, item,
  NULLIF(REGEXP_REPLACE(TRANSLATE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(person_name), v_hiragana, v_katakana), r'[\s\x{3000}]+', ''), '') AS person_name,
  NULLIF(REGEXP_REPLACE(TRANSLATE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(given_name), v_hiragana, v_katakana), r'[\s\x{3000}]+', ''), '') AS given_name,
  NULLIF(REGEXP_REPLACE(TRANSLATE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(company_name), v_hiragana, v_katakana), r'[\s\x{3000}]+', ''), '') AS company_name,
  NULLIF(address, '') AS address, NULLIF(address_code, '') AS address_code,
  NULLIF(`aig-sonpo-data-x.cif_dm_masked_data`.digits_of(postal_code), '') AS postal_code, NULLIF(`aig-sonpo-data-x.cif_dm_masked_data`.digits_of(phone), '') AS phone,
  NULLIF(`aig-sonpo-data-x.cif_dm_masked_data`.digits_of(customer_number), '') AS customer_number,
  NULLIF(`aig-sonpo-data-x.cif_dm_masked_data`.digits_of(`aig-sonpo-data-x.cif_dm_masked_data`.padded(`aig-sonpo-data-x.cif_dm_masked_data`.padded(REGEXP_REPLACE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(birth_date), r'[ T][0-9]{1,2}:[0-9]{2}.*$', '')))), '')
    AS birth_date
FROM (SELECT DISTINCT * FROM mapped)
WHERE id IS NOT NULL AND NOT `aig-sonpo-data-x.cif_dm_masked_data`.blank(id) AND id NOT IN (SELECT id FROM flagged);

-- facts holds each fact of the batch once: a record, a field, a value, and the value's place in the record's list.
-- A name counts once, even if it is in two fields: a person field and the company field hold the same name if one of
-- them begins the other, both folded and without a legal form such as 株式会社. It is the company's if it holds a written
-- legal form there, else the person's, the longer of the two.
CREATE OR REPLACE TEMP TABLE facts AS
WITH folded AS (
  SELECT id, person_name, given_name, company_name, birth_date,
    COALESCE(REGEXP_CONTAINS(company_name, v_legal_regex), FALSE) AS written,
    NULLIF(TRANSLATE(REGEXP_REPLACE(person_name, v_legal_regex, ''), v_kana_fold_from, v_kana_fold_to), '') AS p,
    NULLIF(TRANSLATE(REGEXP_REPLACE(company_name, v_legal_regex, ''), v_kana_fold_from, v_kana_fold_to), '') AS c
  FROM standardized WHERE item = 0
),
named AS (SELECT *, COALESCE(STARTS_WITH(p, c) OR STARTS_WITH(c, p), FALSE) AS same FROM folded)
SELECT id, f.field, f.value, 0 AS place
FROM named, UNNEST([
  STRUCT('person_name' AS field,
         IF(same AND written, NULL, IF(same AND LENGTH(c) >= LENGTH(p), company_name, person_name)) AS value),
  STRUCT('given_name', given_name), STRUCT('company_name', IF(same AND NOT written, NULL, company_name)),
  STRUCT('birth_date', birth_date)
]) AS f
WHERE f.value IS NOT NULL
UNION ALL
SELECT id, f.field, f.value, MIN(item)
FROM standardized, UNNEST([
  STRUCT('address' AS field, address AS value), STRUCT('address_code', address_code), STRUCT('postal_code', postal_code),
  STRUCT('phone', phone), STRUCT('customer_number', customer_number)
]) AS f
WHERE f.value IS NOT NULL GROUP BY id, f.field, f.value;

-- batch_records holds each record of the batch. customer says whose it is as far as its own values tell: its first
-- customer number, else the record itself. Dummy values are counted by it.
CREATE OR REPLACE TEMP TABLE batch_records AS
SELECT r.id, COALESCE('c' || n.first_number, 'r' || r.id) AS customer, (SELECT batch FROM this_batch) AS batch
FROM (SELECT DISTINCT id FROM standardized) AS r
LEFT JOIN (SELECT id, MIN_BY(value, place) AS first_number FROM facts WHERE field = 'customer_number' GROUP BY id) AS n
  USING (id);

-- run_facts reads the facts of the run's records from their rows.
CREATE OR REPLACE VIEW `aig-sonpo-data-x.cif_dm_masked_data`.run_facts AS
SELECT r.id, f.field, value, place, r.customer
FROM `aig-sonpo-data-x.cif_dm_masked_data`.records AS r, UNNEST([
  STRUCT('person_name' AS field, [r.person_name] AS items), STRUCT('given_name', [r.given_name]),
  STRUCT('company_name', [r.company_name]), STRUCT('birth_date', [r.birth_date]), STRUCT('address', r.addresses),
  STRUCT('address_code', r.address_codes), STRUCT('postal_code', r.postal_codes), STRUCT('phone', r.phones),
  STRUCT('customer_number', r.customer_numbers)
]) AS f, UNNEST(f.items) AS value WITH OFFSET AS place
WHERE value IS NOT NULL;


-- ==================== 3. The dummy values ====================
-- A dummy value is held by so many records that it can't be one customer's, so it says nothing. A value is crowded if
-- v_dummy_min records hold it, or v_spread times the field's records per value if that is more, and at least v_crowd
-- customers do. A crowded value is a dummy value if its own pairs outnumber the pairs of all the field's values that
-- aren't crowded. A customer number needs only the first test. With n a value's records, its pairs are n(n − 1)/2.
-- The run's dummy values stay, each with the records that hold it and the batch that brought it. Their records were
-- stored without them, so they count by their n. So an update finds what a build of the same records would.
CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.dummy_values AS
WITH held AS (
  SELECT field, value, customer FROM `aig-sonpo-data-x.cif_dm_masked_data`.run_facts WHERE NOT v_lookup
  UNION ALL SELECT f.field, f.value, b.customer FROM facts AS f JOIN batch_records AS b USING (id)
),
counted AS (
  SELECT field, value, COUNT(*) AS n, COUNT(DISTINCT customer) AS customers
  FROM held WHERE field NOT IN ('given_name', 'postal_code') GROUP BY field, value
),
valued AS (  -- every value, and every dummy value of the run (known), with its records now
  SELECT COALESCE(c.field, d.field) AS field, COALESCE(c.value, d.value) AS value, c.customers,
         IF(d.field IS NULL, c.n, d.n + IF(v_lookup, 0, COALESCE(c.n, 0))) AS n, d.field IS NOT NULL AS known, d.batch
  FROM counted AS c FULL JOIN `aig-sonpo-data-x.cif_dm_masked_data`.dummy_values AS d ON d.field = c.field AND d.value = c.value
),
barred AS (  -- each value with its field's bar, and the pairs that all the field's values make
  SELECT *, GREATEST(v_dummy_min, CEIL(v_spread * SUM(n) OVER (PARTITION BY field)
                                            / COUNT(*) OVER (PARTITION BY field))) AS bar,
         SUM(`aig-sonpo-data-x.cif_dm_masked_data`.pairs_of(n)) OVER (PARTITION BY field) AS all_pairs
  FROM valued
),
flagged_values AS (
  SELECT *, n >= bar AND (field = 'customer_number' OR known OR customers >= v_crowd) AS crowded FROM barred
),
others AS (
  SELECT *, all_pairs - SUM(IF(crowded, `aig-sonpo-data-x.cif_dm_masked_data`.pairs_of(n), 0)) OVER (PARTITION BY field) AS other_pairs FROM flagged_values
)
SELECT field, value, n, IF(known, batch, (SELECT batch FROM this_batch)) AS batch
FROM others
WHERE known OR (NOT v_lookup AND crowded AND (field = 'customer_number' OR `aig-sonpo-data-x.cif_dm_masked_data`.pairs_of(n) > other_pairs));

-- A record of the run that holds a dummy value found now is made again without it: it joins the batch's records, and
-- its earlier batch tells it from them.
INSERT INTO batch_records (id, customer, batch)
SELECT id, customer, batch FROM `aig-sonpo-data-x.cif_dm_masked_data`.records
WHERE id IN (SELECT f.id FROM `aig-sonpo-data-x.cif_dm_masked_data`.run_facts AS f JOIN `aig-sonpo-data-x.cif_dm_masked_data`.dummy_values AS d ON d.field = f.field AND d.value = f.value
             WHERE d.batch = (SELECT batch FROM this_batch));
SET v_condition_2 = (EXISTS(SELECT 1 FROM batch_records WHERE batch < (SELECT batch FROM this_batch)));
IF v_condition_2 THEN

INSERT INTO facts (id, field, value, place)
SELECT id, field, value, place FROM `aig-sonpo-data-x.cif_dm_masked_data`.run_facts WHERE id IN (SELECT id FROM batch_records);
END IF;
IF v_condition_2 THEN

DELETE FROM `aig-sonpo-data-x.cif_dm_masked_data`.records WHERE id IN (SELECT id FROM batch_records);
END IF;


-- ==================== 4. The records ====================
-- Each record's facts, less the dummy values, become one row. It also gets the forms that keys and comparisons read:
--   streets          each address up to the first space after its street number, so without the building and the room,
--                    in one form: 東京都千代田区丸の内1丁目2番3号 ABCビル5F becomes 千代田区丸の内1-2-3
--   address_starts   the first three characters of each street
--   …_folded         voiced kana as unvoiced, small kana as large, and ー as ウ. A company also loses its legal form
--   name_reading     a long vowel written one way, so サトウ, サトオ and サトー read alike
--   name_one_byte    each katakana as a one-byte character of its own, so that DuckDB's own distance, which counts
--                    bytes, compares it. It is NULL unless the name is katakana alone
--   name_letters_…   the katakana that the name holds, as two bit masks (definitions.sql's name_most)
INSERT INTO `aig-sonpo-data-x.cif_dm_masked_data`.records
WITH kept AS (
  SELECT f.id, f.field, f.value, f.place
  FROM facts AS f LEFT JOIN `aig-sonpo-data-x.cif_dm_masked_data`.dummy_values AS d ON d.field = f.field AND d.value = f.value WHERE d.value IS NULL
),
shortened AS (  -- each address as its street
  SELECT id, place,
    NULLIF(REGEXP_REPLACE(REPLACE(REGEXP_REPLACE(`aig-sonpo-data-x.cif_dm_masked_data`.trimmed(
      REGEXP_REPLACE(REGEXP_REPLACE(REGEXP_REPLACE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(value), r'(\d+)丁目', r'\1-'), r'(\d+)番地?', r'\1-'), r'(\d+)号', r'\1')),
      r'^(.*?[0-9][^ ]*) .*$', r'\1'), ' ', ''), v_prefecture_regex, ''), '') AS value
  FROM kept WHERE field = 'address'
),
gathered AS (
  SELECT id, MAX(IF(field = 'person_name', value, NULL)) AS person_name,
    MAX(IF(field = 'given_name', value, NULL)) AS given_name,
    MAX(IF(field = 'company_name', value, NULL)) AS company_name,
    MAX(IF(field = 'birth_date', value, NULL)) AS birth_date,
    ARRAY_AGG(IF(field = 'address', value, NULL) IGNORE NULLS ORDER BY place) AS addresses,
    ARRAY_AGG(IF(field = 'address_code', value, NULL) IGNORE NULLS ORDER BY place) AS address_codes,
    ARRAY_AGG(IF(field = 'postal_code', value, NULL) IGNORE NULLS ORDER BY place) AS postal_codes,
    ARRAY_AGG(IF(field = 'phone', value, NULL) IGNORE NULLS ORDER BY place) AS phones,
    ARRAY_AGG(IF(field = 'customer_number', value, NULL) IGNORE NULLS ORDER BY place) AS customer_numbers,
    ARRAY_AGG(IF(field = 'street', value, NULL) IGNORE NULLS ORDER BY place) AS streets,
    ARRAY_AGG(IF(field = 'address_start', value, NULL) IGNORE NULLS ORDER BY place) AS address_starts
  FROM (
    SELECT id, field, value, place FROM kept
    UNION ALL SELECT id, 'street', value, MIN(place) FROM shortened GROUP BY id, value
    UNION ALL SELECT id, 'address_start', SUBSTR(value, 1, 3), MIN(place) FROM shortened
              GROUP BY id, SUBSTR(value, 1, 3)
  )
  GROUP BY id
),
folded AS (
  SELECT *,
    NULLIF(TRANSLATE(person_name, v_kana_fold_from, v_kana_fold_to), '') AS name_folded,
    NULLIF(TRANSLATE(given_name, v_kana_fold_from, v_kana_fold_to), '') AS given_name_folded,
    NULLIF(TRANSLATE(REGEXP_REPLACE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(company_name), v_legal_regex, ''), v_kana_fold_from, v_kana_fold_to), '')
      AS company_folded
  FROM gathered
),
read AS (
  SELECT *,
    NULLIF(REGEXP_REPLACE(REGEXP_REPLACE(name_folded, r'([オコソトノホモヨロ])[ウオ]', r'\1ウ'),
                          r'([エケセテネヘメレ])[イエ]', r'\1イ'), '') AS name_reading,
    IF(REGEXP_CONTAINS(name_folded, r'^[\x{30a0}-\x{30ff}]+$'), TRANSLATE(name_folded, v_katakana_block, v_one_byte), NULL)
      AS name_one_byte
  FROM folded
),
lettered AS (
  SELECT *, (SELECT STRUCT(BIT_OR(IF(UNICODE(c) < 64, CAST(1 AS INT64) << (UNICODE(c) - 1), 0)) AS lo,
                           BIT_OR(IF(UNICODE(c) >= 64, CAST(1 AS INT64) << (UNICODE(c) - 64), 0)) AS hi)
             FROM UNNEST(SPLIT(name_one_byte, '')) AS c) AS letters
  FROM read
)
SELECT
  b.id, person_name, given_name, company_name, birth_date,
  COALESCE(addresses, ARRAY<STRING>[]) AS addresses, COALESCE(address_codes, ARRAY<STRING>[]) AS address_codes,
  COALESCE(postal_codes, ARRAY<STRING>[]) AS postal_codes, COALESCE(phones, ARRAY<STRING>[]) AS phones,
  COALESCE(customer_numbers, ARRAY<STRING>[]) AS customer_numbers, COALESCE(streets, ARRAY<STRING>[]) AS streets,
  COALESCE(address_starts, ARRAY<STRING>[]) AS address_starts,
  name_folded, name_reading, name_one_byte, IF(name_one_byte IS NULL, NULL, letters.lo) AS name_letters_lo,
  IF(name_one_byte IS NULL, NULL, letters.hi) AS name_letters_hi, given_name_folded, company_folded, b.customer, b.batch
FROM batch_records AS b LEFT JOIN lettered USING (id);
-- Stage 3, pairs: find the pairs worth comparing, and give each one its points. Nothing merges here: the pairs kept are
-- the ones that people can review.
--
--   1. The points       what a pair's agreement is worth
--   2. The keys         what two records must share to be compared
--   3. The key plan     the cheapest kinds of key that find every pair worth keeping
--   4. The gate         a big block is listed only if a sample of its pairs holds a good one
--   5. The scores       each pair found, with its agreement and its points
--
-- The pairs are those of the batch's records with all the run's records. In a build, every record is the batch's. A
-- lookup runs this file on temporary tables that hold only its record's blocks (lookup.py).
--
-- Reads: records, this_batch and batch_records (records.sql), compared, model and fit (model.sql), block_size (a
--   lookup's).
-- Values (config.toml's [pairs]): a pair with v_keep_from points or more is kept. A block of v_oversized records or more
--   is big. It is listed if a sampled pair has v_search_floor points, and never if it holds more than v_largest_listed
--   records. v_lookup is TRUE in a lookup, and v_outside is how many of the run's records it didn't read.
-- Writes, for later jobs: blocking_keys (every record's keys: the index), chosen_keys (the kinds of key in it),
--   name_counts (how many records hold each name) and scored_pairs (every pair kept, of every batch).
--
-- x and y are a pair's two records, and l and r their IDs, the lower first. in_batch says that a record is one of
-- batch_records. A strict rule is a key too: its number is 100 and its place in strict_rules().
-- O(Δ·(b + L)) for Δ records of the batch and b the pairs of a record's keys, plus O(C·K·L²) to score C pairs.


-- ==================== 1. The points ====================
-- A pair's points are its log2 odds of being one customer: the prior, plus the bits of its level in each comparison.
-- Two things make them more exact:
--   - The same name weighs by how rare it is. Two records share a name that n of the run's named records hold by chance
--     (n − 1)/(named − 1) of the time. That is the name's own u, in place of the level's.
--   - Two people who share a home share its phone and its address. So where the names differ or are only similar, the
--     two are one piece of evidence, and the weaker one is taken off again.

CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.name_counts CLUSTER BY person_name AS
SELECT person_name, COUNT(*) AS n FROM `aig-sonpo-data-x.cif_dm_masked_data`.records WHERE person_name IS NOT NULL GROUP BY person_name;

-- weights holds the model in one row. bits has ten places for each comparison: level's bits are at 10 · the
-- comparison's place + level + 1, so a missing side (-1) weighs 0. name_most is what a name that only two records hold
-- is worth.
CREATE OR REPLACE TEMP TABLE weights AS
WITH size AS (SELECT COUNT(*) + v_outside AS records, (SELECT SUM(n) FROM `aig-sonpo-data-x.cif_dm_masked_data`.name_counts) AS named FROM `aig-sonpo-data-x.cif_dm_masked_data`.records),
rate AS (  -- λ is a rate per pair, so it is rescaled to the run's size, and held under 1 (fit_model.py's fitted)
  SELECT LEAST(f.probability * (f.fit_records - 1) / GREATEST(size.records - 1, 1),
               1 - CAST(0.000000001 AS FLOAT64)) AS rate
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.fit AS f, size
)
SELECT
  IF(f.records = size.records, f.prior_bits, LOG(rate.rate / (1 - rate.rate), 2)) AS prior_bits,
  ARRAY(SELECT COALESCE(m.bits, 0)
        FROM UNNEST(GENERATE_ARRAY(0, 10 * ARRAY_LENGTH(`aig-sonpo-data-x.cif_dm_masked_data`.comparisons()) - 1)) AS place
        LEFT JOIN `aig-sonpo-data-x.cif_dm_masked_data`.model AS m
          ON m.comparison = `aig-sonpo-data-x.cif_dm_masked_data`.comparisons()[SAFE_OFFSET(DIV(place, 10))] AND m.level = MOD(place, 10) - 1
        ORDER BY place) AS bits,
  (SELECT m.bits + LOG(m.file_u * GREATEST(size.named - 1, 1), 2) FROM `aig-sonpo-data-x.cif_dm_masked_data`.model AS m, size
   WHERE m.comparison = 'name' AND m.level = 6) AS name_most
FROM `aig-sonpo-data-x.cif_dm_masked_data`.fit AS f, size, rate;

-- made_keys makes the keys of the batch's records (in a lookup, of every record) from their parts. A record has a part
-- for each of its phones, addresses and customer numbers. The parts:
--   name_first, name_last    the first and the last letter of the name's reading
--   rare_name                a name that so few records hold that it reaches v_keep_from with nothing else
--   …_typo                   the value whole, and the value with each character left out in turn, so that two values
--                            one typo apart share one. In a run of equal characters only the first is left out
--   …_if_address             the field of a record that holds an address
-- The letters and the given name are made only for a record that holds more than a name. A customer number makes keys
-- only if the model gives its agreement some weight: numbers handed out in sequence are typos of each other by chance.
-- same is how many keys two records with the same values share, on one of those keys, and NULL on the others: the key
-- plan counts such a pair once.
CREATE OR REPLACE TEMP TABLE made_keys AS
WITH keyed AS (
  SELECT r.*, ARRAY_LENGTH(address_codes) + ARRAY_LENGTH(streets) + ARRAY_LENGTH(postal_codes) > 0 AS has_address,
         NOT v_lookup AND w.prior_bits + w.bits[OFFSET(7)]
           + `aig-sonpo-data-x.cif_dm_masked_data`.rarity_bits([6], n.n, w) >= v_keep_from AS is_rare
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.records AS r LEFT JOIN `aig-sonpo-data-x.cif_dm_masked_data`.name_counts AS n USING (person_name) CROSS JOIN weights AS w
  WHERE v_lookup OR id IN (SELECT id FROM batch_records)
),
plain AS (
  SELECT id, p.part, v
  FROM (SELECT *, has_address OR birth_date IS NOT NULL OR ARRAY_LENGTH(phones) > 0 AS has_more FROM keyed) AS k,
    UNNEST([
      STRUCT('name' AS part, [name_reading] AS items), STRUCT('rare_name', [IF(is_rare, person_name, NULL)]),
      STRUCT('name_first', [IF(has_more, SUBSTR(name_reading, 1, 1), NULL)]),
      STRUCT('name_last', [IF(has_more, SUBSTR(name_reading, -1), NULL)]),
      STRUCT('given_name', [IF(has_more, given_name_folded, NULL)]), STRUCT('company', [company_folded]),
      STRUCT('birth_date', [birth_date]), STRUCT('name_if_address', [IF(has_address, name_reading, NULL)]),
      STRUCT('given_name_if_address', [IF(has_address, given_name_folded, NULL)]),
      STRUCT('company_if_address', [IF(has_address, company_folded, NULL)]),
      STRUCT('birth_date_if_address', [IF(has_address, birth_date, NULL)]),
      STRUCT('phone', phones), STRUCT('postal_code', postal_codes), STRUCT('address_code', address_codes),
      STRUCT('address', streets), STRUCT('address_start', address_starts), STRUCT('customer_number', customer_numbers)
    ]) AS p, UNNEST(p.items) AS v
  WHERE v IS NOT NULL
),
typos AS (
  SELECT id, part, i > LENGTH(v) AS whole, SUBSTR(v, 1, i - 1) || SUBSTR(v, i + 1) AS v, ARRAY_LENGTH(cuts) AS made
  FROM (SELECT id, part || '_typo' AS part, v,  -- cuts: the places left out, and one past the end for the whole value
               ARRAY(SELECT i FROM UNNEST(GENERATE_ARRAY(1, LENGTH(v) + 1)) AS i
                     WHERE i = 1 OR i > LENGTH(v) OR SUBSTR(v, i - 1, 1) <> SUBSTR(v, i, 1)) AS cuts
        FROM (SELECT id, part, v FROM plain WHERE part IN ('birth_date', 'phone', 'customer_number')
              UNION ALL SELECT id, 'name', name_folded FROM keyed WHERE has_address AND name_folded IS NOT NULL)),
    UNNEST(cuts) AS i
),
parts AS (SELECT id, part, v, 1 AS same FROM plain UNION ALL SELECT id, part, v, IF(whole, made, NULL) FROM typos),
kinds AS (  -- the kinds that this job makes: every one until a build's plan, else the index's
  SELECT kind, SPLIT(name, ' + ')[OFFSET(0)] AS part_a, SPLIT(name, ' + ')[SAFE_OFFSET(1)] AS part_b,
         SPLIT(name, ' + ')[SAFE_OFFSET(2)] AS part_c
  FROM (SELECT kind, name FROM UNNEST(`aig-sonpo-data-x.cif_dm_masked_data`.key_kinds()) AS name WITH OFFSET AS kind
        WHERE (kind IN (SELECT kind FROM `aig-sonpo-data-x.cif_dm_masked_data`.chosen_keys) OR NOT EXISTS (SELECT 1 FROM `aig-sonpo-data-x.cif_dm_masked_data`.chosen_keys))
          AND (name NOT LIKE 'customer_number%'
               OR EXISTS (SELECT 1 FROM `aig-sonpo-data-x.cif_dm_masked_data`.model WHERE comparison = 'customer number' AND bits > 0))
        UNION ALL SELECT 100 + i, SPLIT(rule, ' ~ ')[OFFSET(0)] FROM UNNEST(`aig-sonpo-data-x.cif_dm_masked_data`.strict_rules()) AS rule WITH OFFSET AS i)
)
-- A key is kept as the hash of its text, an INT64, as every join below moves it. Two texts with one hash put their
-- blocks together, which lists more pairs for the model to score.
SELECT k.kind, `aig-sonpo-data-x.cif_dm_masked_data`.key_hash(a.v || COALESCE(CHR(31) || b.v, '') || COALESCE(CHR(31) || c.v, '')) AS key, a.id,
       a.same * IF(k.part_b IS NULL, 1, b.same) * IF(k.part_c IS NULL, 1, c.same) AS same
FROM kinds AS k JOIN parts AS a ON a.part = k.part_a
LEFT JOIN parts AS b ON b.part = k.part_b AND b.id = a.id LEFT JOIN parts AS c ON c.part = k.part_c AND c.id = a.id
WHERE (k.part_b IS NULL OR b.id IS NOT NULL) AND (k.part_c IS NULL OR c.id IS NOT NULL);

-- blocking_keys is the index: every record's keys. An update writes its batch's here, and a build does once it has its
-- plan.
CREATE TABLE IF NOT EXISTS `aig-sonpo-data-x.cif_dm_masked_data`.blocking_keys CLUSTER BY key AS SELECT kind, key, id FROM made_keys WHERE FALSE;
IF v_condition_2 THEN

DELETE FROM `aig-sonpo-data-x.cif_dm_masked_data`.blocking_keys WHERE id IN (SELECT id FROM batch_records);
END IF;

INSERT INTO `aig-sonpo-data-x.cif_dm_masked_data`.blocking_keys SELECT kind, key, id FROM made_keys;

-- block_size gives the whole size of a block that a lookup read only a part of. In an update it is empty.
CREATE TEMP TABLE IF NOT EXISTS block_size (kind INT64, key INT64, n INT64);

-- blocks holds every record of each block that the batch is in, and n, the block's size in the run. A block of one
-- makes no pair, so it is left out, but a lookup keeps its own record's. again, which only a build's plan needs, is how
-- many of the record's pairs in the block it would count again, as they share the kind's other keys too.
CREATE OR REPLACE TEMP TABLE blocks AS
WITH touched AS (
  SELECT e.kind, e.key, e.id, COUNT(*) OVER (PARTITION BY e.kind, e.key) AS held
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.blocking_keys AS e
  JOIN (SELECT DISTINCT kind, key FROM made_keys WHERE id IN (SELECT id FROM batch_records)) USING (kind, key)
  WHERE v_lookup OR e.kind >= 100 OR e.kind IN (SELECT kind FROM `aig-sonpo-data-x.cif_dm_masked_data`.chosen_keys WHERE lists)
)
SELECT t.kind, t.key, t.id, t.id IN (SELECT id FROM batch_records) AS in_batch, COALESCE(u.n, t.held) AS n, 0 AS again
FROM touched AS t LEFT JOIN block_size AS u USING (kind, key)
WHERE (t.held > 1 OR v_lookup)
  AND (COALESCE(u.n, t.held) > 1 OR t.id IN (SELECT id FROM batch_records));

CREATE OR REPLACE TEMP TABLE key_plan AS
SELECT CAST(NULL AS STRING) AS plan, ARRAY_AGG(kind) AS kept FROM `aig-sonpo-data-x.cif_dm_masked_data`.chosen_keys WHERE lists OR v_lookup;

-- big_blocks is a table of its own, as BigQuery bills a scan of blocks whole, whatever its WHERE keeps.
CREATE OR REPLACE TEMP TABLE big_blocks AS
SELECT b.*, b.kind IN UNNEST((SELECT kept FROM key_plan)) AS lists
FROM blocks AS b WHERE b.n >= v_oversized AND b.kind IN (SELECT kind FROM `aig-sonpo-data-x.cif_dm_masked_data`.chosen_keys);

-- listed holds every pair of the smaller blocks that the batch is in. mask has a bit for each kind of key that lists
-- it.
CREATE OR REPLACE TEMP TABLE listed AS
SELECT LEAST(a.id, b.id) AS l, GREATEST(a.id, b.id) AS r, BIT_OR(CAST(1 AS INT64) << a.kind) AS mask
FROM (SELECT kind, key, id FROM blocks
      WHERE in_batch AND n < v_oversized AND kind IN (SELECT kind FROM key_plan, UNNEST(kept) AS kind)) AS a
JOIN blocks AS b ON a.kind = b.kind AND a.key = b.key AND a.id <> b.id AND (NOT b.in_batch OR a.id < b.id)
GROUP BY l, r;


-- ==================== 4. The gate ====================
-- A block of v_oversized records or more is a common value, such as a big family's name. Few of its pairs are matches,
-- and they grow with the square of its size. So the gate scores a sample first: the block's first v_oversized records of
-- the batch by hash, with its first v_oversized records, less the pairs already listed. shortcut: a block of more than
-- v_largest_listed records is never listed, and a pair that only it holds is lost.
CREATE OR REPLACE TEMP TABLE gated AS
WITH ranked AS (
  SELECT kind, key, id, ROW_NUMBER() OVER (PARTITION BY kind, key ORDER BY `aig-sonpo-data-x.cif_dm_masked_data`.er_hash(id)) AS nth_in_block,
         IF(in_batch, ROW_NUMBER() OVER (PARTITION BY kind, key, in_batch ORDER BY `aig-sonpo-data-x.cif_dm_masked_data`.er_hash(id)), NULL) AS nth_in_batch
  FROM big_blocks WHERE lists AND n <= v_largest_listed
),
sampled AS (
  SELECT DISTINCT a.kind, a.key, LEAST(a.id, b.id) AS l, GREATEST(a.id, b.id) AS r
  FROM ranked AS a JOIN ranked AS b ON a.kind = b.kind AND a.key = b.key AND a.id <> b.id
  WHERE a.nth_in_batch <= v_oversized AND b.nth_in_block <= v_oversized
    AND NOT EXISTS (SELECT 1 FROM listed AS seen WHERE seen.l = LEAST(a.id, b.id) AND seen.r = GREATEST(a.id, b.id))
),
scored AS (
  SELECT p.l, p.r, `aig-sonpo-data-x.cif_dm_masked_data`.points_of(`aig-sonpo-data-x.cif_dm_masked_data`.agreement_of(x, y), n.n, w) AS points
  FROM (SELECT DISTINCT l, r FROM sampled) AS p JOIN `aig-sonpo-data-x.cif_dm_masked_data`.compared AS x ON x.id = p.l JOIN `aig-sonpo-data-x.cif_dm_masked_data`.compared AS y ON y.id = p.r
  LEFT JOIN `aig-sonpo-data-x.cif_dm_masked_data`.name_counts AS n ON n.person_name = x.person_name CROSS JOIN weights AS w
),
stats AS (
  SELECT kind, key, COUNT(*) AS sampled, MAX(points) AS best FROM sampled JOIN scored USING (l, r) GROUP BY kind, key
)
SELECT z.kind, z.key, z.n AS records, COALESCE(s.sampled, 0) AS sampled, s.best,
       CASE WHEN NOT z.lists THEN 'skipped: a cheaper key lists its pairs'
            WHEN z.n > v_largest_listed THEN 'skipped: too big to list whole'
            WHEN s.best >= v_search_floor THEN 'listed'
            WHEN s.best IS NULL THEN 'skipped: other keys list its sampled pairs'
            ELSE 'skipped: no sampled pair reaches the floor' END AS verdict
FROM (SELECT DISTINCT kind, key, n, lists FROM big_blocks) AS z LEFT JOIN stats AS s USING (kind, key);


-- ==================== 5. The scores ====================
-- candidates holds each pair once, with the names of the kinds of key that list it.
CREATE OR REPLACE TEMP TABLE candidates AS
WITH pairs AS (
  SELECT l, r, BIT_OR(mask) AS mask
  FROM (SELECT l, r, mask FROM listed
        UNION ALL
        SELECT LEAST(a.id, b.id), GREATEST(a.id, b.id), CAST(1 AS INT64) << a.kind
        FROM big_blocks AS a
        JOIN big_blocks AS b ON a.kind = b.kind AND a.key = b.key AND a.id <> b.id AND (NOT b.in_batch OR a.id < b.id)
        JOIN gated AS z ON z.kind = a.kind AND z.key = a.key
        WHERE a.in_batch AND z.verdict = 'listed')
  GROUP BY l, r
),
named AS (
  SELECT m.mask, STRING_AGG(name, ', ' ORDER BY kind) AS found_by
  FROM (SELECT DISTINCT mask FROM pairs) AS m JOIN UNNEST(`aig-sonpo-data-x.cif_dm_masked_data`.key_kinds()) AS name WITH OFFSET AS kind
    ON (m.mask >> kind) & 1 = 1
  GROUP BY m.mask
)
SELECT l, r, found_by FROM pairs JOIN named USING (mask);

-- batch_pairs gives each candidate, and each pair that a strict rule finds, its agreement and its points. It keeps the
-- pair if it has v_keep_from points or a rule. A key that v_oversized records or more hold can't be one customer's, so a
-- rule leaves it out.
CREATE OR REPLACE TEMP TABLE batch_pairs AS
WITH ruled AS (
  SELECT LEAST(a.id, b.id) AS l, GREATEST(a.id, b.id) AS r, MIN(a.kind) AS rule
  FROM blocks AS a
  JOIN blocks AS b ON a.kind = b.kind AND a.key = b.key AND a.id <> b.id AND (NOT b.in_batch OR a.id < b.id)
  JOIN `aig-sonpo-data-x.cif_dm_masked_data`.compared AS x ON x.id = a.id JOIN `aig-sonpo-data-x.cif_dm_masked_data`.compared AS y ON y.id = b.id
  WHERE a.kind >= 100 AND a.in_batch AND a.n < v_oversized
    AND `aig-sonpo-data-x.cif_dm_masked_data`.is_close(`aig-sonpo-data-x.cif_dm_masked_data`.strict_rules()[SAFE_OFFSET(a.kind - 100)], x, y)
  GROUP BY l, r
),
compared_pairs AS (
  SELECT p.l, p.r, p.found_by, `aig-sonpo-data-x.cif_dm_masked_data`.strict_rules()[SAFE_OFFSET(p.rule - 100)] AS rule,
         `aig-sonpo-data-x.cif_dm_masked_data`.agreement_of(x, y) AS agreement, n.n AS held
  FROM (SELECT l, r, c.found_by, ruled.rule FROM candidates AS c FULL JOIN ruled USING (l, r)) AS p
  JOIN `aig-sonpo-data-x.cif_dm_masked_data`.compared AS x ON x.id = p.l JOIN `aig-sonpo-data-x.cif_dm_masked_data`.compared AS y ON y.id = p.r
  LEFT JOIN `aig-sonpo-data-x.cif_dm_masked_data`.name_counts AS n ON n.person_name = x.person_name
)
SELECT id_l, id_r, points, agreement, found_by, rule
FROM (SELECT l AS id_l, r AS id_r, `aig-sonpo-data-x.cif_dm_masked_data`.points_of(agreement, held, w) AS points, agreement, found_by, rule
      FROM compared_pairs CROSS JOIN weights AS w)
WHERE points >= v_keep_from OR rule IS NOT NULL;

-- scored_pairs holds every batch's pairs. A pair of a record that was made again is scored again, in place of what was
-- there.
CREATE TABLE IF NOT EXISTS `aig-sonpo-data-x.cif_dm_masked_data`.scored_pairs AS SELECT * FROM batch_pairs WHERE FALSE;
IF v_condition_2 THEN

DELETE FROM `aig-sonpo-data-x.cif_dm_masked_data`.scored_pairs
WHERE id_l IN (SELECT id FROM batch_records) OR id_r IN (SELECT id FROM batch_records);
END IF;

INSERT INTO `aig-sonpo-data-x.cif_dm_masked_data`.scored_pairs SELECT * FROM batch_pairs;
-- The decide job: store people's decisions on pairs, and make the entities from them.
--
-- An entity is the records that match decisions connect, directly or through other records, and its ID is its smallest
-- record ID. Nothing merges by itself, so a record that no decision joins is an entity alone. A later no_match on a
-- pair parts what only that pair joined. A build and an update run this file without v_given, from the decisions that
-- the run holds: they skip sections 1 and 2. O(R·D + N) for D decisions and R passes of section 3.
--
-- Reads: new_decisions (id_l, id_r, decision and why: the job's table, with v_given alone), and records. Writes:
-- decisions (each decision that changed its pair's standing, with its round, and each pair's latest flagged) and
--   entities (each record's entity). A round is one call of this job.

CREATE TABLE IF NOT EXISTS `aig-sonpo-data-x.cif_dm_masked_data`.decisions (id_l STRING, id_r STRING, decision STRING, why STRING, round INT64, latest BOOL);


-- ==================== 3. The entities ====================
-- joined holds each record that a match names, with the records it is matched with (neighbours). It starts as its own
-- entity. A decision kept from an earlier run may name records that the run no longer holds: those join nothing.
CREATE OR REPLACE TEMP TABLE joined AS
SELECT id, id AS entity, TRUE AS moved, ARRAY_AGG(other) AS neighbours
FROM (
  SELECT IF(way, d.id_l, d.id_r) AS id, IF(way, d.id_r, d.id_l) AS other
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.decisions AS d, UNNEST([TRUE, FALSE]) AS way
  WHERE d.latest AND d.decision = 'match'
    AND d.id_l IN (SELECT id FROM `aig-sonpo-data-x.cif_dm_masked_data`.records) AND d.id_r IN (SELECT id FROM `aig-sonpo-data-x.cif_dm_masked_data`.records)
)
GROUP BY id;
WHILE EXISTS (SELECT 1 FROM joined WHERE moved) DO

-- In each pass, a record takes the smallest entity among its own and its neighbours', and then the entity that the
-- record of that ID held, which shortens a long chain. The passes stop when no entity moves, and each record then holds
-- the smallest ID of all that it is connected to.
CREATE OR REPLACE TEMP TABLE joined AS
WITH pairs AS (SELECT id, other FROM joined, UNNEST(neighbours) AS other),
nearest AS (SELECT p.id, MIN(n.entity) AS entity FROM pairs AS p JOIN joined AS n ON p.other = n.id GROUP BY p.id),
hooked AS (
  SELECT o.id, o.neighbours, o.entity AS was, LEAST(o.entity, m.entity) AS entity
  FROM joined AS o JOIN nearest AS m ON o.id = m.id
)
SELECT h.id, LEAST(h.entity, j.entity) AS entity, LEAST(h.entity, j.entity) < h.was AS moved, h.neighbours
FROM hooked AS h JOIN joined AS j ON h.entity = j.id;
END WHILE;

CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.entities CLUSTER BY id AS  -- a lookup reads the entities by their records' IDs
SELECT r.id, COALESCE(j.entity, r.id) AS entity FROM `aig-sonpo-data-x.cif_dm_masked_data`.records AS r LEFT JOIN joined AS j USING (id);
-- report.txt's numbers: what the run holds, and how its latest batch went. No number holds a record's value.
-- reporting.py sets them out as a page. O(N·F) for the fields' fill, and O(C) over the batch's pairs.
--
-- Reads: records, this_batch, set_aside, entities, decisions, candidates, batch_pairs, blocks, chosen_keys and gated.
-- Values: v_look_fields and v_looks (each field, and the regex that its values look like: config.toml's [report.looks]),
--   v_edges (the points at which each band starts), v_floor (the review floor), v_keep_from and v_oversized (pairs.sql),
--   v_sample_records and v_patterns_shown ([report]).
-- Writes report, one row that reporting.py reads: counts, one struct, and the lists fields, scores, patterns, kinds and
--   sizes. It is one statement, as BigQuery waits over a second before each one.
CREATE OR REPLACE TEMP TABLE report AS
WITH
filled AS (  -- each field's first value in each record
  SELECT r.id, f.field, f.v
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.records AS r, UNNEST([
    STRUCT('person_name' AS field, r.person_name AS v), STRUCT('given_name', r.given_name),
    STRUCT('company_name', r.company_name), STRUCT('address', r.addresses[SAFE_OFFSET(0)]),
    STRUCT('address_code', r.address_codes[SAFE_OFFSET(0)]), STRUCT('postal_code', r.postal_codes[SAFE_OFFSET(0)]),
    STRUCT('phone', r.phones[SAFE_OFFSET(0)]), STRUCT('customer_number', r.customer_numbers[SAFE_OFFSET(0)]),
    STRUCT('birth_date', r.birth_date)
  ]) AS f
),
counts AS (
  SELECT
    (SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.records) AS records,
    (SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.records WHERE batch = (SELECT batch FROM this_batch)) AS added,
    (SELECT batch FROM this_batch) AS batch, (SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.set_aside) AS set_aside,
    (SELECT COUNT(*) FROM candidates) AS candidates, (SELECT COUNT(*) FROM batch_pairs) AS kept,
    (SELECT COUNT(*) FROM batch_pairs WHERE rule IS NOT NULL) AS ruled,
    (SELECT COUNT(DISTINCT entity) FROM `aig-sonpo-data-x.cif_dm_masked_data`.entities) AS entities,
    (SELECT MAX(n) FROM (SELECT COUNT(*) AS n FROM `aig-sonpo-data-x.cif_dm_masked_data`.entities GROUP BY entity)) AS largest,
    (SELECT COALESCE(SUM(n), 0) FROM (SELECT COUNT(*) AS n FROM `aig-sonpo-data-x.cif_dm_masked_data`.entities GROUP BY entity) WHERE n > 1) AS joined,
    (SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.decisions WHERE latest) AS decided,
    (SELECT COUNT(*) FROM gated WHERE verdict = 'listed') AS big_listed,
    (SELECT COUNT(*) FROM gated WHERE verdict <> 'listed') AS big_skipped
),
-- fields describes each field: how many records fill it, and on a sample by hash the share of its values that match its
-- look, that its commonest value holds, and that hold no letter or digit, with the values' mean and longest length.
sampled AS (
  SELECT field, v, look, COUNT(*) OVER (PARTITION BY field, v) AS same
  FROM filled JOIN (SELECT id FROM `aig-sonpo-data-x.cif_dm_masked_data`.records ORDER BY `aig-sonpo-data-x.cif_dm_masked_data`.er_hash(id) LIMIT 10000) USING (id)
  JOIN (SELECT name AS field, v_looks[OFFSET(i)] AS look FROM UNNEST(v_look_fields) AS name WITH OFFSET AS i)
    USING (field)
  WHERE v IS NOT NULL
),
fields AS (
  SELECT f.field, f.filled, s.* EXCEPT (field)
  FROM (SELECT field, COUNT(v) AS filled FROM filled GROUP BY field) AS f
  LEFT JOIN (SELECT field, AVG(CAST(REGEXP_CONTAINS(v, look) AS INT64)) AS looks_right,
                    MAX(same) / COUNT(*) AS top_value,
                    AVG(CAST(NOT REGEXP_CONTAINS(v, r'[\pL\pN]') AS INT64)) AS no_letters, AVG(LENGTH(v)) AS length,
                    MAX(LENGTH(v)) AS longest
             FROM sampled GROUP BY field) AS s USING (field)
),
-- scores counts the batch's pairs by band: a pair is in band k if k of v_edges are at or below its points. Band -1 holds
-- the pairs below v_keep_from.
scores AS (
  SELECT band, COUNT(*) AS pairs
  FROM (SELECT ARRAY_LENGTH(ARRAY(SELECT e FROM UNNEST(v_edges) AS e WHERE e <= points)) AS band
        FROM batch_pairs WHERE points >= v_keep_from)
  GROUP BY band
  UNION ALL
  SELECT -1, (SELECT COUNT(*) FROM candidates)
             + (SELECT COUNT(CASE WHEN found_by IS NULL THEN 1 END) - COUNT(CASE WHEN points >= v_keep_from THEN 1 END)
                FROM batch_pairs)
),
-- patterns holds the commonest agreements below the review floor and from it up, with the pairs and mean points of
-- each.
patterns AS (
  SELECT * FROM (
    SELECT *, SUM(n) OVER (PARTITION BY up) AS total, COUNT(*) OVER (PARTITION BY up) AS patterns,
           ROW_NUMBER() OVER (PARTITION BY up ORDER BY n DESC, mean_points DESC, TO_JSON_STRING(agreement)) AS nth
    FROM (SELECT points >= v_floor AS up, agreement, COUNT(*) AS n, AVG(points) AS mean_points
          FROM batch_pairs WHERE points >= v_keep_from GROUP BY up, agreement)
  ) WHERE nth <= v_patterns_shown
),
-- kinds describes each kind of key: the pairs it lists, its largest block and its big blocks.
kinds AS (
  SELECT i AS kind, name, COALESCE(p.pairs, 0) AS pairs, COALESCE(b.largest, 0) AS largest, COALESCE(b.big, 0) AS big
  FROM UNNEST(`aig-sonpo-data-x.cif_dm_masked_data`.key_kinds()) AS name WITH OFFSET AS i
  LEFT JOIN (SELECT name, COUNT(*) AS pairs FROM candidates, UNNEST(SPLIT(found_by, ', ')) AS name GROUP BY name) AS p
    USING (name)
  LEFT JOIN (SELECT kind, MAX(n) AS largest, COUNT(DISTINCT CASE WHEN n >= v_oversized THEN key END) AS big
             FROM blocks WHERE kind < 100 GROUP BY kind) AS b ON b.kind = i
  WHERE i IN (SELECT kind FROM `aig-sonpo-data-x.cif_dm_masked_data`.chosen_keys) OR (SELECT batch FROM this_batch) = 0
),
sizes AS (SELECT n AS size, COUNT(*) AS entities FROM (SELECT COUNT(*) AS n FROM `aig-sonpo-data-x.cif_dm_masked_data`.entities GROUP BY entity) GROUP BY n)
SELECT
  (SELECT t FROM counts AS t) AS counts, (SELECT ARRAY_AGG(t) FROM fields AS t) AS fields,
  (SELECT ARRAY_AGG(t) FROM scores AS t) AS scores, (SELECT ARRAY_AGG(t) FROM patterns AS t) AS patterns,
  (SELECT ARRAY_AGG(t) FROM kinds AS t) AS kinds, (SELECT ARRAY_AGG(t) FROM sizes AS t) AS sizes;
END IF;
END;

CREATE OR REPLACE PROCEDURE `aig-sonpo-data-x.cif_dm_masked_data`.decide() OPTIONS (strict_mode = FALSE)
BEGIN
DECLARE v_given BOOL DEFAULT TRUE;
SELECT IF((SELECT fingerprint FROM `aig-sonpo-data-x.cif_dm_masked_data`.method) IS DISTINCT FROM '7aebfbda81b31462f4504866ce3b41abe9ffe6af89037239df3548bfe1581237', ERROR('the method, its values or the mapping changed since the run was built: this code would read its tables, and score its batches, otherwise; build the run again'), 0);
-- The decide job: store people's decisions on pairs, and make the entities from them.
--
-- An entity is the records that match decisions connect, directly or through other records, and its ID is its smallest
-- record ID. Nothing merges by itself, so a record that no decision joins is an entity alone. A later no_match on a
-- pair parts what only that pair joined. A build and an update run this file without v_given, from the decisions that
-- the run holds: they skip sections 1 and 2. O(R·D + N) for D decisions and R passes of section 3.
--
-- Reads: new_decisions (id_l, id_r, decision and why: the job's table, with v_given alone), and records. Writes:
-- decisions (each decision that changed its pair's standing, with its round, and each pair's latest flagged) and
--   entities (each record's entity). A round is one call of this job.

CREATE TABLE IF NOT EXISTS `aig-sonpo-data-x.cif_dm_masked_data`.decisions (id_l STRING, id_r STRING, decision STRING, why STRING, round INT64, latest BOOL);


-- ==================== 1. What people said ====================
-- given_text reads each value as text. A blank value is missing. An ID that lost its leading zeros (151 for 0000000151)
-- names no record, and the check below refuses it. said holds each decided pair once, with the lower ID first.
CREATE OR REPLACE TEMP TABLE given_text AS
SELECT IF(`aig-sonpo-data-x.cif_dm_masked_data`.blank(l), NULL, l) AS id_l, IF(`aig-sonpo-data-x.cif_dm_masked_data`.blank(r), NULL, r) AS id_r,
       NULLIF(LOWER(`aig-sonpo-data-x.cif_dm_masked_data`.trimmed(d)), '') AS decision, NULLIF(`aig-sonpo-data-x.cif_dm_masked_data`.trimmed(why), '') AS why
FROM (SELECT CAST(id_l AS STRING) AS l, CAST(id_r AS STRING) AS r, CAST(decision AS STRING) AS d,
             CAST(why AS STRING) AS why
      FROM `aig-sonpo-data-x.cif_dm_masked_data`.new_decisions);

CREATE OR REPLACE TEMP TABLE said AS
SELECT LEAST(id_l, id_r) AS id_l, GREATEST(id_l, id_r) AS id_r, decision, MIN(why) AS why
FROM given_text WHERE decision IS NOT NULL GROUP BY 1, 2, 3;

-- The check refuses the table and says what to do, for the first fault that it finds. It is one statement, as BigQuery
-- spends about a second on each.
SELECT CASE
  WHEN lacking > 0 THEN ERROR(CONCAT('new_decisions: ', CAST(lacking AS STRING), ' decided rows lack an ID; fill in both IDs of each decided row, or clear its decision'))
  WHEN given_rows > 0 AND decided = 0 THEN ERROR('new_decisions: no row has a decision; write match or no_match in the decision column')
  WHEN other_decisions IS NOT NULL THEN ERROR(CONCAT('new_decisions: a decision is match or no_match, not ', other_decisions,
                                                     '; correct those rows, or leave them empty'))
  WHEN both_ways > 0 THEN ERROR(CONCAT('new_decisions: ', CAST(both_ways AS STRING), ' pairs decided both ways, as ', both_l, ' and ', both_r,
                                       '; keep one decision per pair'))
  WHEN unknown > 0 THEN ERROR(CONCAT('new_decisions: ', CAST(unknown AS STRING), ' IDs name no record of the run, as ', unknown_id,
                                     '; give each ID as the run wrote it, with its leading zeros: 0000000151, not 151'))
  ELSE 0 END
FROM (SELECT COUNT(CASE WHEN decision IS NOT NULL AND (id_l IS NULL OR id_r IS NULL) THEN 1 END) AS lacking,
             COUNT(*) AS given_rows, COUNT(decision) AS decided FROM given_text),
     (SELECT STRING_AGG(DISTINCT decision, ', ') AS other_decisions FROM said WHERE decision NOT IN ('match', 'no_match')),
     (SELECT COUNT(*) AS both_ways, MIN(id_l) AS both_l, MIN(id_r) AS both_r
      FROM (SELECT id_l, id_r FROM said GROUP BY id_l, id_r HAVING COUNT(*) > 1)),
     (SELECT COUNT(*) AS unknown, MIN(id) AS unknown_id
      FROM (SELECT id_l AS id FROM said UNION DISTINCT SELECT id_r FROM said) WHERE id NOT IN (SELECT id FROM `aig-sonpo-data-x.cif_dm_masked_data`.records));


-- ==================== 2. The decisions ====================
-- Each new decision that changes its pair's standing is added, so a table given twice adds nothing.
CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.decisions AS
WITH stored_and_said AS (
  SELECT id_l, id_r, decision, why, round FROM `aig-sonpo-data-x.cif_dm_masked_data`.decisions
  UNION ALL
  SELECT s.id_l, s.id_r, s.decision, s.why, (SELECT COALESCE(MAX(round), -1) + 1 FROM `aig-sonpo-data-x.cif_dm_masked_data`.decisions)
  FROM said AS s
  WHERE NOT EXISTS (SELECT 1 FROM `aig-sonpo-data-x.cif_dm_masked_data`.decisions AS d
                    WHERE d.latest AND d.id_l = s.id_l AND d.id_r = s.id_r AND d.decision = s.decision)
)
SELECT *, ROW_NUMBER() OVER (PARTITION BY id_l, id_r ORDER BY round DESC) = 1 AS latest FROM stored_and_said;


-- ==================== 3. The entities ====================
-- joined holds each record that a match names, with the records it is matched with (neighbours). It starts as its own
-- entity. A decision kept from an earlier run may name records that the run no longer holds: those join nothing.
CREATE OR REPLACE TEMP TABLE joined AS
SELECT id, id AS entity, TRUE AS moved, ARRAY_AGG(other) AS neighbours
FROM (
  SELECT IF(way, d.id_l, d.id_r) AS id, IF(way, d.id_r, d.id_l) AS other
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.decisions AS d, UNNEST([TRUE, FALSE]) AS way
  WHERE d.latest AND d.decision = 'match'
    AND d.id_l IN (SELECT id FROM `aig-sonpo-data-x.cif_dm_masked_data`.records) AND d.id_r IN (SELECT id FROM `aig-sonpo-data-x.cif_dm_masked_data`.records)
)
GROUP BY id;
WHILE EXISTS (SELECT 1 FROM joined WHERE moved) DO

-- In each pass, a record takes the smallest entity among its own and its neighbours', and then the entity that the
-- record of that ID held, which shortens a long chain. The passes stop when no entity moves, and each record then holds
-- the smallest ID of all that it is connected to.
CREATE OR REPLACE TEMP TABLE joined AS
WITH pairs AS (SELECT id, other FROM joined, UNNEST(neighbours) AS other),
nearest AS (SELECT p.id, MIN(n.entity) AS entity FROM pairs AS p JOIN joined AS n ON p.other = n.id GROUP BY p.id),
hooked AS (
  SELECT o.id, o.neighbours, o.entity AS was, LEAST(o.entity, m.entity) AS entity
  FROM joined AS o JOIN nearest AS m ON o.id = m.id
)
SELECT h.id, LEAST(h.entity, j.entity) AS entity, LEAST(h.entity, j.entity) < h.was AS moved, h.neighbours
FROM hooked AS h JOIN joined AS j ON h.entity = j.id;
END WHILE;

CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.entities CLUSTER BY id AS  -- a lookup reads the entities by their records' IDs
SELECT r.id, COALESCE(j.entity, r.id) AS entity FROM `aig-sonpo-data-x.cif_dm_masked_data`.records AS r LEFT JOIN joined AS j USING (id);
END;

CREATE OR REPLACE PROCEDURE `aig-sonpo-data-x.cif_dm_masked_data`.match(v_threshold FLOAT64) OPTIONS (strict_mode = FALSE)
BEGIN
SELECT IF((SELECT fingerprint FROM `aig-sonpo-data-x.cif_dm_masked_data`.method) IS DISTINCT FROM '7aebfbda81b31462f4504866ce3b41abe9ffe6af89037239df3548bfe1581237', ERROR('the method, its values or the mapping changed since the run was built: this code would read its tables, and score its batches, otherwise; build the run again'), 0);

CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.open_pairs AS
WITH
-- The match job: list the open pairs, for people to decide.
--
-- An open pair has v_threshold points or more, its records are not one entity yet, and its latest decision is not
-- no_match. Each row holds an empty decision and an empty why for people to fill in, the pair with its points, the
-- evidence for them in words, and both records side by side. People give the filled table back to the decide job
-- (entities.sql). It is not sorted, as BigQuery can fail to sort millions of rows: whoever reads the table sorts it.
-- O(C) to scan the C scored pairs, plus O(P·F) to join the P open ones to their records' F fields.
--
-- Reads: scored_pairs, records, model, decisions and entities.
-- Values: v_threshold, in points. The job refuses one below [pairs] keep_from, as the run keeps no pair below that.
-- Writes: open_pairs.

-- level_words holds, in one row, what the evidence says of each level: ' · birth date: the same +12.1'. The dot joins
-- it to the level before it. A missing side says nothing: it is an empty text, as BigQuery stores no NULL in a list.
-- The points are written from whole tenths, as BigQuery would write 9.0 as 9.
level_words AS (
SELECT ARRAY(
  SELECT IF(m.level IS NULL, '',
            CONCAT(' · ', m.comparison, ': ', m.words, ' ', IF(m.bits < 0, '−', '+'),
                   CAST(DIV(m.tenths, 10) AS STRING), '.', CAST(MOD(m.tenths, 10) AS STRING)))
  FROM UNNEST(GENERATE_ARRAY(0, 10 * ARRAY_LENGTH(`aig-sonpo-data-x.cif_dm_masked_data`.comparisons()) - 1)) AS place
  LEFT JOIN (SELECT *, CAST(ROUND(ABS(bits) * 10) AS INT64) AS tenths FROM `aig-sonpo-data-x.cif_dm_masked_data`.model) AS m
    ON m.comparison = `aig-sonpo-data-x.cif_dm_masked_data`.comparisons()[SAFE_OFFSET(DIV(place, 10))] AND m.level = MOD(place, 10) - 1
  ORDER BY place) AS words
),
shown AS (
  SELECT id, entity, given_name_folded, name_reading,
         person_name, given_name, company_name, birth_date, `aig-sonpo-data-x.cif_dm_masked_data`.shown_list(addresses) AS address,
         `aig-sonpo-data-x.cif_dm_masked_data`.shown_list(address_codes) AS address_code, `aig-sonpo-data-x.cif_dm_masked_data`.shown_list(postal_codes) AS postal_code,
         `aig-sonpo-data-x.cif_dm_masked_data`.shown_list(phones) AS phone, `aig-sonpo-data-x.cif_dm_masked_data`.shown_list(customer_numbers) AS customer_number
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.records JOIN `aig-sonpo-data-x.cif_dm_masked_data`.entities USING (id)
)
SELECT
  CAST(NULL AS STRING) AS decision, CAST(NULL AS STRING) AS why, s.id_l, s.id_r, s.points,
  SUBSTR(ARRAY_TO_STRING(`aig-sonpo-data-x.cif_dm_masked_data`.at_levels(s.agreement, w.words), ''), 4) AS evidence, s.rule,
  `aig-sonpo-data-x.cif_dm_masked_data`.in_one_home(s.agreement, x, y) AS maybe_household,
  x.person_name AS person_name_l, y.person_name AS person_name_r,
  x.given_name AS given_name_l, y.given_name AS given_name_r,
  x.company_name AS company_name_l, y.company_name AS company_name_r, x.address AS address_l, y.address AS address_r,
  x.address_code AS address_code_l, y.address_code AS address_code_r,
  x.postal_code AS postal_code_l, y.postal_code AS postal_code_r, x.phone AS phone_l, y.phone AS phone_r,
  x.customer_number AS customer_number_l, y.customer_number AS customer_number_r,
  x.birth_date AS birth_date_l, y.birth_date AS birth_date_r
FROM `aig-sonpo-data-x.cif_dm_masked_data`.scored_pairs AS s JOIN shown AS x ON x.id = s.id_l JOIN shown AS y ON y.id = s.id_r CROSS JOIN level_words AS w
WHERE s.points >= v_threshold AND x.entity <> y.entity
  AND NOT EXISTS (SELECT 1 FROM `aig-sonpo-data-x.cif_dm_masked_data`.decisions AS d
                  WHERE d.id_l = s.id_l AND d.id_r = s.id_r AND d.latest AND d.decision = 'no_match');
END;
