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

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.first_item(a ANY TYPE) AS ((SELECT CAST(x AS STRING) FROM UNNEST(a) AS x WITH OFFSET AS i WHERE x IS NOT NULL ORDER BY i LIMIT 1));

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.row_hash(r ANY TYPE) AS (FARM_FINGERPRINT(TO_JSON_STRING(r)));

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.nfkc(x STRING) AS (NORMALIZE(x, NFKC));

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.fit_model(counts STRING, settings STRING, given_fit STRING) RETURNS STRING LANGUAGE python OPTIONS (runtime_version = 'python-3.11', entry_point = 'fit') AS r'''"""Stage 2, fit: learn the Fellegi–Sunter model from the counts fit.sql leaves, to the same numbers Splink 5.0 gives.

The model has three sorts of number:

    λ   how likely two random records are one entity: the file's pairs equal on the name and on the birth date (or the
        phone) beyond what chance gives, over the share m of matches equal on both, over the pairs that fill both.
    u   how often two different entities fall into a level by chance: counted exactly where fit.sql counts it, else
        measured on sampled pairs, else, when no sampled pair reached the level, an upper bound.
    m   how often one entity's two records fall into a level: learned by EM sessions on the sample's pairs that
        share a field, each session starting from what the sessions before it learned. A level's m is the median of
        what the sure sessions learned, those whose pairs share two exact levels, else of what the others did.

After learning, u is measured again on the file to be scored: in a bigger file, a field whose values grow with it
agrees by chance less often. An update scores with the model as the build left it, as a saved model is reused;
building again measures u on the run as it has grown.

fit() is a pure function, JSON in and JSON out, using the standard library only. fit.sql calls it as fit_model, on
BigQuery as a Python UDF (procedures.functions) and on DuckDB alike. Cost:
O(iterations · patterns · K) for K comparisons.
"""

import copy
import json
import math
import statistics
from typing import Any

START_M = 0.95  # Splink's first guess of m for a comparison's first level
UNSEEN_M = 1e-6  # the m Splink gives a level that no pair of the session reached
MAX_ITERATIONS = 25  # Splink's max_iterations
CONVERGED = 1e-4  # Splink's em_convergence: stop once no m and no λ moves by more than this
ELSE = "else"  # the label of each comparison's last level: none of the others
SAMPLED = -1  # the gamma of the row that fit.sql's u_sampled holds for each comparison it sampled, with no pairs
LAMBDA_CAP = 1 - 1e-9  # the most the rescaled λ can be, a hair under 1, so that its log-odds stay finite (score.sql's)
ANCHORS = ("birth", "phone")  # fit_prior counts pairs equal on the person's name and on each of these, exactly
REFITS = 2  # shortcut: m from λ, then λ from m, twice (START_M only starts λ off); raise it if λ still moves

# What the functions pass each other: JSON objects, and the tuples that name a level
Row = dict[str, Any]  # a row of one of fit.sql's tables
Level = dict[str, Any]  # a comparison's level: comparison, position, gamma, label, agreement; once fitted, m and u
Model = dict[str, Any]  # levels, probability (λ), fit_records and notes
Counts = dict[str, Any]  # fit.sql's u counts of one scope (scope_counts)
Shares = dict[str, dict[str, float]]  # by comparison, then by level label: each level's u
ByGamma = tuple[str, int]  # a level, by its comparison and its gamma
ByLabel = tuple[str, str]  # a level, by its comparison and its label
Pattern = tuple[Any, ...]  # each comparison's gamma in order (None: the session's field fixes it), then its pairs
Change = list[Any]  # a limit sensible_m held: the comparison, the level's label, why, the weight it had in bits


def fit(counts: str, settings: str, given_fit: str | None = None) -> str:
    """Fit the model and return it as JSON.

    `counts` holds fit.sql's tables, each a list of rows; `settings` is config.toml's [fit]. Without `given_fit` (a
    build), the model is learned on the sample (learn) and its u measured on the file (assemble). With `given_fit`,
    what fit returned for another file (as scripts/benchmark.py fits one on a train split), that model is used and its
    u measured on this file whole.

    The result holds each level with m and u as fitted and as measured on the file (file_m, file_u, and bits: what a
    score adds), λ and its bits at the file's size (prior_bits), the sample's size, the notes the report reads, and the
    model as fitted.
    """
    tables, config = json.loads(counts), json.loads(settings)
    # by comparison, then the strongest level first
    levels = sorted(tables["levels"], key=lambda lv: (lv["position"], -lv["gamma"]))
    sample = scope_counts(tables, "sample", float(config["fit_u_max_pairs"]))
    file = scope_counts(tables, "file", float(config["u_max_pairs"]))
    exact = exact_u(levels, file)
    model = (
        given(json.loads(given_fit)["model"], levels)
        if given_fit
        else learn(levels, sample, tables["prior"][0], tables["patterns"] or [], config, exact)
    )
    sampled = sampled_u(levels, file, [x for x in comparisons(levels) if ELSE not in exact.get(x, {})])
    return fitted(model, assemble(model, file, sampled), file["n"])


def given(model: Model, levels: list[Level]) -> Model:
    """Return a model fitted elsewhere, refused unless its levels are the ones fit.sql compares (`levels`): a model of
    another version of the method would weigh a level it lacks, or one renamed, as no other."""
    theirs, ours = ({(lv["comparison"], lv["gamma"], lv["label"]) for lv in lvs} for lvs in (model["levels"], levels))
    if theirs != ours:
        raise ValueError(
            f"the model given has other levels than this nayose compares ({sorted(theirs ^ ours)}): "
            "learn it with this version"
        )
    return model


def fitted(model: Model, scoring: Model, n: int) -> str:
    """Return what fit gives back, as JSON: the model as scored on a file of `n` records."""
    # λ is a per-pair rate, so it is rescaled to the file's size (score.sql's level_bits rescales it the same way)
    lam = min(model["probability"] * (model["fit_records"] - 1) / max(n - 1, 1), LAMBDA_CAP)
    levels = [
        dict(lv, file_m=f["m"], file_u=f["u"], bits=bits(f["m"], f["u"]))
        for lv, f in zip(model["levels"], scoring["levels"], strict=True)
    ]
    notes = dict(model["notes"], file_adjusted=scoring["notes"]["adjusted"])
    return json.dumps(
        dict(
            levels=levels,
            probability=model["probability"],
            fit_records=model["fit_records"],
            records=n,
            prior_bits=math.log2(lam / (1 - lam)),
            notes=notes,
            model=model,
        )
    )


def bits(m: float, u: float) -> float:
    """Return a level's weight as Splink writes it: log2(m/u), each clamped at 1e-300."""
    return math.log2(max(m, 1e-300) / max(u, 1e-300))


# ---------- u: the counts made into shares ----------


def scope_counts(tables: dict[str, Any], scope: str, max_pairs: float) -> Counts:
    """Return fit.sql's u counts of one scope (sample, file), each table's rows by comparison and level, with the most
    pairs its sample was drawn to hold."""

    def rows_of(table: str) -> list[Row]:
        return [r for r in tables.get(table) or [] if r["scope"] == scope]

    filled = next(iter(rows_of("filled")), {"records": 0})
    return dict(
        n=filled["records"],
        max_pairs=max_pairs,
        filled=filled,
        outside={r["comparison"]: r["pairs"] for r in rows_of("outside")},
        counted={(r["comparison"], r["label"]): r["pairs"] for r in rows_of("counted")},
        one_edit={(r["comparison"], r["label"]): r["pairs"] for r in rows_of("one_edit")},
        sampled={(r["comparison"], r["gamma"]): r["pairs"] for r in rows_of("sampled")},
    )


def exact_u(levels: list[Level], counts: Counts) -> Shares:
    """Return the u of each comparison's levels that fit.sql counted exactly.

    Each u is a share of the pairs outside the comparison's missing level. When every level is counted, the else
    level's u is the rest. A comparison with no level counted is left out.
    """
    out: Shares = {}
    for name in comparisons(levels):
        counted_levels = [lv for lv in levels if lv["comparison"] == name and lv["agreement"] != ELSE]
        if u_of := counted_u(name, counted_levels, counts):
            out[name] = u_of
    return out


def counted_u(name: str, counted_levels: list[Level], counts: Counts) -> dict[str, float]:
    """Return the u of `counted_levels`, one comparison's levels but its else level, that fit.sql counted, in order.

    A level counted with no pair has no u. When some level has a u and every one does, the else level's u is the rest.
    """
    outside = float(counts["outside"][name])
    if not outside:
        return {}
    u_of: dict[str, float] = {}
    for lv in counted_levels:
        pairs = counts["counted"].get((name, lv["label"]), counts["one_edit"].get((name, lv["label"])))
        if pairs is None:
            break  # a level not counted: neither is any after it
        if pairs > 0:
            u_of[lv["label"]] = float(pairs) / outside
    if not u_of or any(lv["label"] not in u_of for lv in counted_levels):
        return u_of  # no rest unless some level has a u, and every one does: the else level is sampled
    counted = 0.0
    for u in u_of.values():  # added in turn: Python 3.12+'s sum() rounds otherwise, and BigQuery runs 3.11
        counted += u
    rest = 1 - counted
    if rest > 0:
        u_of[ELSE] = rest  # every level counted: nothing is left to sample
    return u_of


def sampled_u(levels: list[Level], counts: Counts, names: list[str]) -> Shares:
    """Return the u of these comparisons' levels in the sampled pairs.

    A level's u is its pairs over the pairs with the comparison filled. A level no pair reached has none.
    """
    out = {}
    for name in names:
        its_levels = [lv for lv in levels if lv["comparison"] == name]
        if (name, SAMPLED) not in counts["sampled"]:
            raise RuntimeError(
                f"fit.sql counted {name} to its else level and sampled none of its pairs, where nayose.em samples it"
            )
        sampled = counts["sampled"]
        filled = sum(sampled.get((name, lv["gamma"]), 0) for lv in its_levels)
        out[name] = {
            lv["label"]: sampled[name, lv["gamma"]] / filled for lv in its_levels if sampled.get((name, lv["gamma"]))
        }
    return out


def u_bound(counts: Counts, name: str) -> float:
    """Return a 95% upper bound on u for a level no sampled pair reached.

    The bound counts zero hits among the sampled pairs where the comparison is filled, of which there are at least the
    sample times its fill share squared.
    """
    n = counts["n"]
    filled_pairs = min(counts["max_pairs"], n * (n - 1) / 2) * (counts["filled"][name] / n if n else 0.0) ** 2
    bound: float = 1 - 0.05 ** (1 / max(1, int(filled_pairs)))
    return bound


def comparisons(levels: list[Level]) -> list[str]:
    """Return the comparisons, in the model's order."""
    return list(dict.fromkeys(lv["comparison"] for lv in levels))


# ---------- the model learned on the sample ----------


def learn(
    levels: list[Level],
    counts: Counts,
    prior_counts: Row,
    patterns: list[Row],
    settings: dict[str, Any],
    file_exact: Shares,
) -> Model:
    """Learn the model on the sample: u, then m by the EM sessions in order and λ from the anchors, REFITS times,
    then m once more at the λ it is given with.

    `file_exact` is each counted level's u on the file, where the anchors are counted. Raises ValueError when no
    session's field joins two records of the sample, or no anchor gives evidence (anchor_counts, usable).
    """
    names = comparisons(levels)
    model, filled_u = sample_u(levels, counts, names)
    records = prior_counts["records"]
    sessions = [s["field"] for s in settings["em_sessions"]]
    patterns_of = {s: [(*(p[n] for n in names), p["pairs"]) for p in patterns if p["session"] == s] for s in sessions}
    em_pairs = {s: sum(p[-1] for p in patterns_of[s]) for s in sessions if patterns_of[s]}
    if not em_pairs:
        raise ValueError(
            f"no two records of the {records:,} the fit samples share {' or '.join(sessions)}, "
            "the pairs it learns from: map those fields to filled columns"
        )
    with_pairs = [s for s in settings["em_sessions"] if s["field"] in em_pairs]
    # λ is a per-pair rate: counted on the file, it is rescaled to the sample's size, as fitted() rescales it back
    scale = (prior_counts["file_records"] - 1) / max(records - 1, 1)
    found = anchor_counts(prior_counts, file_exact)
    anchors, lam = found[0], prior_rate(found[0], [START_M, START_M]) * scale
    for _ in range(REFITS):
        _, filled_m = learn_m(model, with_pairs, patterns_of, names, min(lam, LAMBDA_CAP))
        anchors, m = usable(model, found, filled_m)
        lam = prior_rate(anchors, m) * scale
    learned, filled_m = learn_m(model, with_pairs, patterns_of, names, min(lam, LAMBDA_CAP))
    adjusted = sensible_m(model, {(name, label) for name, label in filled_m})
    skipped = [s for s in sessions if s not in em_pairs]
    by_session = {s: [[name, label, m] for (name, label), m in m_of.items()] for s, m_of in learned.items()}
    return dict(
        model,
        probability=min(lam, LAMBDA_CAP),
        fit_records=records,
        notes=dict(
            fit_records=records,
            filled=dict(u=filled_u, m=filled_m),
            skipped=skipped,
            adjusted=adjusted,
            em_pairs=em_pairs,
            em_sessions=by_session,
            prior=anchors,
        ),
    )


def sample_u(levels: list[Level], counts: Counts, names: list[str]) -> tuple[Model, list[list[str]]]:
    """Return the model before EM, each level's u on the sample and its m unknown, and the levels whose u is a bound."""
    exact = exact_u(levels, counts)
    skip = {name for name, u in exact.items() if ELSE in u}
    u = {**{name: {} for name in skip}, **sampled_u(levels, counts, [x for x in names if x not in skip])}
    u = {name: {**u_of, **exact.get(name, {})} for name, u_of in u.items()}
    filled_u = [[lv["comparison"], lv["label"]] for lv in levels if lv["label"] not in u[lv["comparison"]]]
    model = dict(
        levels=[
            dict(lv, u=u[lv["comparison"]].get(lv["label"]) or u_bound(counts, lv["comparison"]), m=None)
            for lv in levels
        ]
    )
    return model, filled_u


def anchor_counts(prior_counts: Row, file_exact: Shares) -> list[Row]:
    """Return the file's evidence for λ: the anchors with matches beyond chance, the surest first.

    For each anchor, the name with one of ANCHORS: the pairs equal on both, those chance gives, and the pairs that fill
    both. Chance is the two levels' u on the file, multiplied: two different people agree on a name and on a birth date
    (or a phone) independently. An anchor whose two levels weren't both counted on the file has no chance to take
    away, so it gives no evidence. The surest has the most matches beyond chance for the noise in its count (its square
    root). Raises ValueError when no anchor's pairs are more than chance gives.
    """
    found, uncounted = [], []
    for other in ANCHORS:
        anchored, agree = prior_counts[f"{other}_anchored"], prior_counts[f"{other}_pairs"]
        u_name, u_other = file_exact.get("name", {}).get("exact"), file_exact.get(other, {}).get("exact")
        if u_name is None or u_other is None:
            uncounted.append(other)
            continue
        filled = anchored * (anchored - 1) / 2
        chance = filled * u_name * u_other
        if agree - chance >= 1:
            found.append(dict(anchor=other, agree=agree, chance=chance, filled=filled, anchored=anchored))
    if not found:
        raise ValueError(
            f"no more pairs of the {prior_counts['file_records']:,} records agree on name and "
            f"{' or on name and '.join(ANCHORS)} than chance gives, so the chance that two records match "
            "can't be estimated: map person_name, and birth_date or phone, to filled columns"
            + (
                f" (the file has no pair counted at the name's and {' and '.join(uncounted)}'s exact "
                "levels, labelled exact in config.toml)"
                if uncounted
                else ""
            )
        )
    return sorted(found, key=lambda a: -(a["agree"] - a["chance"]) / math.sqrt(a["agree"]))


def usable(model: Model, found: list[Row], filled_m: list[list[str]]) -> tuple[Row, list[float]]:
    """Return the surest of the anchors `found` whose two exact levels EM learned, with those levels' m.

    `filled_m` holds the levels no session learned, whose m learn_m filled as u. Raises ValueError when no anchor's
    two levels were both learned.
    """
    m_of = {lv["comparison"]: lv["m"] for lv in model["levels"] if lv["label"] == "exact"}
    for a in found:
        if not any([name, "exact"] in filled_m for name in ("name", a["anchor"])):
            return a, [m_of["name"], m_of[a["anchor"]]]
    raise ValueError(
        f"no EM session learned how often a match's name and {' or '.join(a['anchor'] for a in found)} "
        "are exact, which λ is counted by: add a session ([fit] em_sessions) on another field"
    )


def prior_rate(anchors: Row, m: list[float]) -> float:
    """Return λ on the file: the pairs equal on both anchors beyond chance, over the share `m` of matches that are,
    over the pairs that fill both."""
    rate: float = anchors["agree"] - anchors["chance"]
    for share_of in [*m, anchors["filled"]]:
        rate = rate / share_of
    return rate


def learn_m(
    model: Model, with_pairs: list[Row], patterns_of: dict[str, list[Pattern]], names: list[str], lam: float
) -> tuple[dict[str, dict[ByLabel, float]], list[list[str]]]:
    """Learn each level's m by the EM sessions `with_pairs`, in order: the median of what the sure ones learned, else of
    what the others did, else its u.

    A session is sure if its pairs share two exact levels (its `start`). The pairs of the others hold people who share
    a home, and EM can't tell them from matches where little else is filled.

    Returns what each session learned, and the levels whose m is their u.
    """
    trained: dict[ByLabel, list[float]] = {}  # each level's m, as each session so far learned it
    sure: dict[ByLabel, list[float]] = {}  # the same, by the sure sessions alone
    learned = {}
    for s in with_pairs:
        learned[s["field"]] = session(model, patterns_of[s["field"]], names, s, lam, trained)
        for key, value in learned[s["field"]].items():
            trained.setdefault(key, []).append(value)
            if len(s["start"]) > 1:
                sure.setdefault(key, []).append(value)
    trained |= sure
    filled_m = []
    for lv in model["levels"]:
        if (lv["comparison"], lv["label"]) in trained:
            lv["m"] = statistics.median(trained[lv["comparison"], lv["label"]])
        else:
            lv["m"] = lv["u"]
            filled_m.append([lv["comparison"], lv["label"]])
    return learned, filled_m


def first_m(model: Model, name: str, gamma: int, trained: dict[ByLabel, list[float]]) -> float:
    """Return the m a session starts a level from: the median of what earlier sessions learned, else Splink's guess."""
    lv = next(x for x in model["levels"] if x["comparison"] == name and x["gamma"] == gamma)
    if earlier := trained.get((name, lv["label"])):
        return statistics.median(earlier)
    n = sum(1 for x in model["levels"] if x["comparison"] == name)
    return START_M if gamma == n - 1 else (1 - START_M) / (n - 1)


def odds(p: float) -> float:
    """Return the odds of a chance `p`."""
    return p / (1 - p) if p != 1 else math.inf


def session(
    model: Model, patterns: list[Pattern], names: list[str], s: Row, lam: float, trained: dict[ByLabel, list[float]]
) -> dict[ByLabel, float]:
    """Run one EM session on the pairs that share its field, and return each level's m after its last iteration.

    `patterns` holds each pattern of levels with its count, in order; a comparison the field fixed is None. λ among
    these pairs starts from λ with the evidence of the exact levels the field guarantees. Each iteration guesses each
    pattern's chance of a match from λ's bits and its levels' bits, added left to right (E), then counts m from those
    guesses (M). The session stops once nothing moves by CONVERGED, or after MAX_ITERATIONS. A level no pair reached is
    left out of the result.
    """
    learns = [i for i, name in enumerate(names) if all(p[i] is not None for p in patterns)]  # its field fixed the rest
    order = [names[i] for i in learns]
    # λ among the session's pairs, from their prior odds: λ's odds times the evidence m/u of each exact level the
    # field guarantees, prior_odds = λ/(1 − λ) · Π m/u, so λ_s = prior_odds / (1 + prior_odds)
    prior_odds = odds(lam)
    for name, label in s["start"]:
        lv = next(x for x in model["levels"] if x["comparison"] == name and x["label"] == label)
        evidence = first_m(model, name, lv["gamma"], trained) / lv["u"] if lv["u"] != 0 else math.inf
        prior_odds = evidence * prior_odds
    lam_s = prior_odds / (1 + prior_odds)
    u = {(lv["comparison"], lv["gamma"]): lv["u"] for lv in model["levels"] if lv["comparison"] in order}
    label_of = {(lv["comparison"], lv["gamma"]): lv["label"] for lv in model["levels"]}
    m: dict[ByGamma, float | None] = {key: first_m(model, key[0], key[1], trained) for key in u}
    # in order, as SQL's ORDER BY ALL sorts them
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
    return {(key[0], label_of[key]): v for key, v in m.items() if v is not None}


def seen(m: float | None) -> float:
    """Return a level's m, or UNSEEN_M where no pair of the session reached it (None)."""
    return UNSEEN_M if m is None else m


def expect(
    rows: list[tuple[list[int], int]], order: list[str], bits_at_level: dict[ByGamma, float], prior_bits: float
) -> tuple[float, int, dict[ByGamma, float]]:
    """E: guess each pattern's chance of a match from its points, λ's bits and its levels' bits added left to right.

    Returns the matches expected among the pairs, the pairs, and the matches expected at each level.
    """
    expected: dict[ByGamma, float] = {}
    matches, pairs = 0.0, 0
    for gammas, count in rows:  # loops, not sum(): Python 3.12+'s sum() rounds otherwise, and BigQuery runs 3.11
        total = prior_bits
        for name, gamma in zip(order, gammas, strict=True):
            total = total + bits_at_level[name, gamma]
        p = 1.0 / (1.0 + 2.0**-total) if total >= 0 else 2.0**total / (1.0 + 2.0**total)  # 2^total never overflows
        matches += p * count
        pairs += count
        for name, gamma in zip(order, gammas, strict=True):
            expected[name, gamma] = expected.get((name, gamma), 0.0) + p * count
    return matches, pairs, expected


def maximise(
    expected: dict[ByGamma, float], m: dict[ByGamma, float | None], order: list[str]
) -> dict[ByGamma, float | None]:
    """M: count each level's m from E's guesses (share); None where no pair reached it.

    The else level is the exception. Where matches agree exactly and none differs, that is evidence too: they differ
    less often than once in all of them, which is what add-one smoothing gives the level.
    """
    new: dict[ByGamma, float | None] = {}
    for name in order:
        filled = 0.0
        for key in sorted(k for k in expected if k[0] == name and k[1] >= 0):  # a loop, not sum(), as in expect
            filled += expected[key]
        its = [k for k in m if k[0] == name]
        for key in its:
            new[key] = share(expected, key, filled, len(its))
        exact, other = (name, max(gamma for _, gamma in its)), (name, 0)
        if new[other] is None and new[exact] is not None:
            new[other] = share({**expected, other: 0.0}, other, filled, len(its), least=0.0)
    return new


def share(
    expected: dict[ByGamma, float], key: ByGamma, filled: float, levels: int, least: float = 1e-300
) -> float | None:
    """Return a level's m: its expected matches over its comparison's `filled`; None where no pair reached it.

    One match more is shared out among the comparison's `levels` (add-one smoothing). Among thousands of matches it
    moves no m by much, but a level that a few matches never reached can't weigh -50 bits: m is at least
    1/(levels · (filled + 1)).
    """
    if key not in expected or not filled or expected[key] / filled < least:
        return None  # no pair reached it, or only pairs whose chance of a match is nothing
    return (expected[key] + 1 / levels) / (filled + 1)


def sensible_m(model: Model, filled: set[ByLabel]) -> list[Change]:
    """Hold EM's m to two limits, each where the sample gave EM nothing to go by, and return what changed.

    - A fuzzy level stands for a typo in a value that matches share. Where no match agreed exactly in training (each
      exact level's m was filled as its u), a fuzzy agreement only means neighbouring values, such as IDs handed out
      in sequence: no evidence, so m = u and the level weighs 0 bits.
    - Partial agreement is never more evidence against a match than none: a level weighs at least its else level.
    - A closer agreement is never less evidence than a looser one: a level weighs at least each level the comparison
      reads after it (a same address at least a same postal code), so more points never mean a match less likely.
    """
    out = []
    for name in comparisons(model["levels"]):
        its_levels = [lv for lv in model["levels"] if lv["comparison"] == name]
        out += fuzzy_without_exact(name, its_levels, filled)
        out += at_least_else(name, its_levels)
        out += at_least_looser(name, its_levels)
    return out


def fuzzy_without_exact(name: str, its_levels: list[Level], filled: set[ByLabel]) -> list[Change]:
    """Give a comparison's fuzzy levels m = u where each of its exact levels' m was filled as u; return what changed."""
    exact = [lv for lv in its_levels if lv["agreement"] == "exact"]
    if not exact or not all((name, lv["label"]) in filled for lv in exact):
        return []
    out = []
    for lv in its_levels:
        if lv["agreement"] == "fuzzy" and lv["m"] != lv["u"]:
            was = round(math.log2(lv["m"] / lv["u"]), 2)
            out.append([name, lv["label"], "no exact agreement among matches: 0 bits", was])
            lv["m"] = lv["u"]
    return out


def at_least_else(name: str, its_levels: list[Level]) -> list[Change]:
    """Raise each level of a comparison that weighs less than its else level to that weight; return what changed."""
    other = next((lv for lv in its_levels if lv["agreement"] == ELSE), None)
    if other is None:
        return []
    out = []
    floor = other["m"] / other["u"]
    for lv in its_levels:
        if lv is not other and lv["m"] / lv["u"] < floor:
            was = round(math.log2(lv["m"] / lv["u"]), 2)
            out.append([name, lv["label"], "less than no agreement: the else level's weight", was])
            lv["m"] = lv["u"] * floor
    return out


def at_least_looser(name: str, its_levels: list[Level]) -> list[Change]:
    """Raise each level of a comparison that weighs less than a level read after it (a lower gamma, not else) to that
    weight; return what changed."""
    out, floor = [], 0.0
    for lv in sorted((lv for lv in its_levels if lv["agreement"] != ELSE), key=lambda lv: lv["gamma"]):
        if floor and lv["m"] / lv["u"] < floor:
            was = round(math.log2(lv["m"] / lv["u"]), 2)
            out.append([name, lv["label"], "less than a looser agreement: that level's weight", was])
            lv["m"] = lv["u"] * floor
        floor = max(floor, lv["m"] / lv["u"])
    return out


# ---------- u on the file to be scored ----------


def assemble(model: Model, counts: Counts, sampled: Shares) -> Model:
    """Return the model with each level's u measured on the file.

    A level's u is counted exactly, else taken from `sampled`, else the bound on the file. A level never seen in
    training keeps m = u, 0 bits. m and λ stay as fitted, within sensible_m's limits again.
    """
    exact = exact_u(model["levels"], counts)
    filled_m = {tuple(x) for x in model["notes"]["filled"]["m"]}
    out = copy.deepcopy(model)
    for lv in out["levels"]:
        name, label = lv["comparison"], lv["label"]
        lv["u"] = exact.get(name, {}).get(label) or sampled.get(name, {}).get(label) or u_bound(counts, name)
        if (name, label) in filled_m:
            lv["m"] = lv["u"]
    out["notes"] = {**out["notes"], "adjusted": sensible_m(out, filled_m)}
    return out
''';

CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.plan_keys(given STRING) RETURNS STRING LANGUAGE python OPTIONS (runtime_version = 'python-3.11', entry_point = 'plan') AS r'''"""Stage 3, score: choose the generators whose keys list the pairs.

plan() is a pure function, JSON in and JSON out, using the standard library only. score.sql calls it as plan_keys, on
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
Level = tuple[str, int]  # a comparison and one of its levels, by its gamma
Given = dict[str, typing.Any]  # a JSON object that score.sql gives
NOTHING: list[tuple[Atoms, Atoms]] = [(frozenset(), frozenset())]  # a level whose pairs share nothing


class Case(typing.NamedTuple):
    """A pattern of levels that reaches the floor (one variant of it), and the keys that list its pairs."""

    pattern: int  # its number
    points: float
    levels: tuple[str, ...]
    surely: tuple[str, ...]  # the generators that surely list it, the cheapest first
    maybe: tuple[str, ...]  # those that only likely do
    best: tuple[str, ...]  # those to choose from: of the sure ones those without a gated block, else all, else maybe


def plan(given: str) -> str:
    """Return, as JSON, the generators a score lists pairs with, and what the pairs at its floor share.

    `given` is score.sql's key_plan. It holds the model's levels (comparison, gamma, label, bits), prior_bits at the
    run's size and the floor (@keep_from). It holds each generator (g, its position) with its cost (the pairs its blocks
    hold), whether any of its blocks is gated, and its parts (what two records that share one of its keys share). It
    holds each level's atoms in the parts' words (level_atoms: what every pair at the level shares, sure, and what most
    do, likely). And held has a row for each set of fields that records hold together: TRUE for each comparison whose
    field they hold, and their number n.
    A pattern, one level of each comparison, reaches the floor if the prior and its levels' bits do (cases_of). A
    generator surely lists a case if all its parts are among the case's sure atoms, and likely lists it if they are
    among its sure and likely atoms. The plan keeps the cheapest set of generators that surely lists every case that
    any generator surely lists, and likely lists the others that one likely does (cheapest_set). The gate may skip a
    block, so a generator with a gated block counts for a case only where no other surely lists it. Every other
    generator is left out, as what it would list, the kept ones list. A floor reached by fewer patterns, as in a bigger
    run, leaves out more.
    O(P·V·G) for P patterns (at most 10,240), V variants and G generators, and O(G²·C) for C cases in the set's search.
    """
    given_plan = json.loads(given)
    cost = {x["name"]: x["cost"] for x in given_plan["generators"]}
    cases = cases_of(given_plan, sorted(cost, key=lambda n: (cost[n], n)))
    kept = cheapest_set({c.best for c in cases if c.best}, cost)
    unsure = [c for c in cases if not c.surely]
    no_key = sorted({(c.points, c.levels) for c in unsure if not c.maybe}, key=lambda x: (-x[0], x[1]))
    likely_only = sorted({(c.points, c.levels, c.maybe) for c in unsure if c.maybe}, key=lambda x: (-x[0], x[1:]))
    return json.dumps(
        dict(
            kept=[x for x in given_plan["generators"] if x["name"] in kept],
            left_out=[n for n in sorted(cost, key=lambda n: (-cost[n], n)) if n not in kept],
            patterns=len({c.pattern for c in cases}),
            lists={n: len({c.pattern for c in cases if n in c.best}) for n in kept},
            holes=[dict(points=p, levels=lv) for p, lv in no_key[:10]],
            likely=[dict(points=p, levels=lv, keys=m) for p, lv, m in likely_only[:10]],
        )
    )


def cases_of(given_plan: Given, cheapest_first: list[str]) -> list[Case]:
    """Return the patterns of levels that reach the floor, each with the generators that list its pairs.

    A pattern that compares fields no two records hold together is left out, as no pair can have it. A level with
    variants (address's same address: the code's or the address's equality) gives a case for each.
    """
    bits = {(lv["comparison"], lv["gamma"]): lv["bits"] for lv in given_plan["model"]}
    labels = {(lv["comparison"], lv["gamma"]): lv["label"] for lv in given_plan["model"]}
    order = list(dict.fromkeys(lv["comparison"] for lv in given_plan["model"]))
    levels = [[-1, *sorted(g for c, g in bits if c == name)] for name in order]
    atoms = atoms_of(given_plan["levels"], bits)
    parts = {x["name"]: frozenset(x["parts"]) for x in given_plan["generators"]}
    gated = {x["name"] for x in given_plan["generators"] if x["gated"]}
    possible = fields_together(given_plan["held"], order)
    cases = []
    for pattern, combo in enumerate(itertools.product(*levels)):
        at = {c: g for c, g in zip(order, combo, strict=True) if g >= 0}  # each comparison with its level
        weights = {c: bits[c, g] for c, g in at.items()}
        points = given_plan["prior_bits"] + sum(weights.values())
        if points < given_plan["floor"] or frozenset(at) not in possible:
            continue
        shown = tuple(f"{c} {labels[c, g]}" for c, g in at.items())
        for variant in itertools.product(*(atoms.get(level, NOTHING) for level in at.items())):
            sure = with_conditions(frozenset().union(*(s for s, _ in variant)), at, weights)
            likely = sure | with_conditions(frozenset().union(*(lk for _, lk in variant)), at, weights)
            surely = tuple(n for n in cheapest_first if parts[n] <= sure)
            maybe = tuple(n for n in cheapest_first if parts[n] <= likely and not parts[n] <= sure)
            best = tuple(n for n in surely if n not in gated) or surely or maybe
            cases.append(Case(pattern, round(points, 2), shown, surely, maybe, best))
    return cases


def atoms_of(level_atoms: list[Given], bits: dict[Level, float]) -> dict[Level, list[tuple[Atoms, Atoms]]]:
    """Return what the pairs at each level share, a level's variants each with its sure atoms and its likely ones.

    A comparison none of whose agreeing levels weighs more than 0 bits (m = u: the fit saw no match agree on it, so its
    agreements fall on matches and non-matches alike, as IDs handed out one per record in sequence do) lends its atoms
    to no level: its keys would list pairs by chance, as many as its neighbouring values make.
    """
    evidence = {c for (c, g), b in bits.items() if g > 0 and b > 0}  # a comparison whose agreement says something
    atoms: dict[Level, list[tuple[Atoms, Atoms]]] = {}
    for a in level_atoms:
        if a["comparison"] in evidence:
            atoms.setdefault((a["comparison"], a["gamma"]), []).append((frozenset(a["sure"]), frozenset(a["likely"])))
    return atoms


def fields_together(held: list[Given], order: list[str]) -> set[Atoms]:
    """Return the sets of comparisons whose fields two records or more hold together."""
    return {
        frozenset(fields)
        for size in range(len(order) + 1)
        for fields in itertools.combinations(order, size)
        if sum(x["n"] for x in held if all(x[c] for c in fields)) > 1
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
    """Return a cheap set of generators that lists every case, each case given as the generators that list it.

    The cheapest set of all takes too long to find (it is the weighted set cover). This one takes the generator with the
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
    """Return the set with one generator left out or traded for one or two that cost less together, or None."""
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

-- The functions that the other SQL files call, each written once. Every job runs this file first. It has four sections.
--
-- 1. The intake. mapping.sql reads every input column through read_value(value, numeric, @nulls), which fixes what
--    can be fixed without losing anything. O(bytes). It applies these fixes in order:
--    - Damaged values. A value that holds U+FFFD is missing. U+FFFD means that bytes were decoded wrongly upstream,
--      or weren't UTF-8.
--    - Lists. A value written as a list of plain items (["8700848"], ['大分市'], [0708612]) becomes its first filled
--      item, and the other items are dropped. If no item is filled, the value is missing.
--    - Controls. Control characters, zero-width characters and BOMs are removed. Each run of tabs and line breaks
--      becomes one space.
--    - Null tokens. A value written as a null token ([input] nulls), or made of spaces alone (any width), is missing.
--    - Numbers. These fixes apply only in a column of numbers (numeric is TRUE; the mapping says which). A whole
--      number written as a float (12345.0) becomes its digits. A number cut short in E notation
--      (1.23E+11) is missing, because its digits are gone.
--    In the comments below, SP stands for Python's whitespace (the characters str.strip removes). The regexes spell
--    it as [\t-\r\x{1c}-\x{1f}\x{85}\p{Z}], \p{Z} being Unicode's space, line and paragraph separators.
--
-- 2. The model's comparisons, which the fit (stage 2) and the scores call. Each compares two records on its fields,
--    and takes both records whole, as rows (x and y). Each returns a gamma, the level the pair lands in. The level is
--    -1 if either side is missing. The other levels count down from the highest to 0, the else level.
--    A record can hold several phones, addresses and customer IDs, each field's as a list. A pair's level is then the
--    best that any value of one record reaches with any value of the other, so the order of a list says nothing.
--    The cl_*_cut functions compare by character (engines.py). In BigQuery they run as JavaScript, or as BigQuery's
--    own EDIT_DISTANCE for Levenshtein. Damerau–Levenshtein with a threshold below 2, which the birth date and the
--    customer ID ask, runs as SQL (procedures.py's ONE_EDIT). In DuckDB they run as DuckDB's own functions if both
--    strings take one byte a character, and as rapidfuzz otherwise. A similarity passes at its threshold or above,
--    and a distance passes at its threshold or below. A score that passes its threshold is exact. If the score fails,
--    another failing score may come back, so that the function can stop early.
--    An edit distance is never less than the difference of the two lengths. So the functions test the lengths first,
--    and skip the call if it can't pass. The levels come out the same. A fuzzy level costs O(L²) a pair, for strings
--    of L characters.
--
-- 3. The rules' fuzzy tests, which score.sql calls. Each says whether two names, companies, addresses or phones are
--    close enough.
--
-- 4. The steps that the stages share: pairs_of, which counts the pairs a block's records make, home_bits, which says
--    what a pair's phone and address count twice, and the steps of the
--    birth date (padded) and of the address copy (records.sql).
--
-- Writes: no table. The table of the levels that section 2 numbers is fit.sql's (levels), its one reader.


-- ---------- 1. The intake ----------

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



-- ---------- 2. The comparisons ----------

-- cut_from(t) is a hair under a similarity's threshold t, where a cl_*_cut keeps a score (engines.py's cut twin): a
-- bound tested against it keeps every score that passes t, as rapidfuzz's scores are float32.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.cut_from(t FLOAT64) AS (t - CAST(0.000001 AS FLOAT64));


-- The next five functions bound a Jaro–Winkler score from above: if a bound is below a threshold, so is the score.
-- winkler's parameters are ANY TYPE, as read_value's steps' are, because its arguments nest.
-- common_start returns the number of leading characters that two strings share, up to 4.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.common_start(a STRING, b STRING) AS (
  IF(LEFT(a, 1) = LEFT(b, 1),
     IF(LEFT(a, 2) = LEFT(b, 2), IF(LEFT(a, 3) = LEFT(b, 3), IF(LEFT(a, 4) = LEFT(b, 4), 4, 3), 2), 1),
     0)
);


-- winkler raises a Jaro score by a common start of up to 4 characters, as 1 - (1 - jaro)(1 - 0.1 · start).
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.winkler(jaro ANY TYPE, start ANY TYPE) AS (
  1 - (1 - jaro) * (1 - CAST(0.1 AS FLOAT64) * start)
);


-- jaro_winkler_most returns an upper bound of two strings' Jaro–Winkler score, from their lengths and common start
-- alone. Jaro is at most (2 + r)/3, with r the shorter length divided by the longer. Jaro reaches that bound if every
-- character of the shorter string matches, in order.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.jaro_winkler_most(a STRING, b STRING) AS (
  `aig-sonpo-data-x.cif_dm_masked_data`.winkler((2 + LEAST(LENGTH(a), LENGTH(b)) / GREATEST(LENGTH(a), LENGTH(b), 1)) / 3, `aig-sonpo-data-x.cif_dm_masked_data`.common_start(a, b))
);


-- letter_count returns how many distinct katakana a name holds: the 1s in its letters columns' masks (records.sql).
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.letter_count(x ANY TYPE) AS (
  BIT_COUNT(x.person_name__kana_fold_letters_lo) + BIT_COUNT(x.person_name__kana_fold_letters_hi)
);


-- name_jw_most returns an upper bound of two names' Jaro–Winkler score. If either name isn't katakana (has no one-byte
-- copy), the bound is jaro_winkler_most's, from the lengths alone. If both are, it is tighter: the Jaro of the most
-- matches m Jaro can find, raised by the common start. Two strings of lengths a and b, m of their characters matched
-- and none transposed, have Jaro (m/a + m/b + 1)/3. Jaro's matches pair equal letters, so a pair has no more matches
-- than the letters both names hold, each counted as often as the name that holds it fewer times. So m is the distinct
-- letters both names hold (the 1s both names' letters masks share), plus the smaller of the two names' repeats, and no
-- more than the shorter name's length. A name's repeats are its length less its distinct letters.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.name_jw_most(x ANY TYPE, y ANY TYPE) AS (
  IF(x.person_name__kana_fold_one_byte IS NULL OR y.person_name__kana_fold_one_byte IS NULL,
     `aig-sonpo-data-x.cif_dm_masked_data`.jaro_winkler_most(x.person_name__kana_fold, y.person_name__kana_fold),
     `aig-sonpo-data-x.cif_dm_masked_data`.winkler((LEAST(BIT_COUNT(x.person_name__kana_fold_letters_lo & y.person_name__kana_fold_letters_lo)
                    + BIT_COUNT(x.person_name__kana_fold_letters_hi & y.person_name__kana_fold_letters_hi)
                    + LEAST(LENGTH(x.person_name__kana_fold_one_byte) - `aig-sonpo-data-x.cif_dm_masked_data`.letter_count(x),
                            LENGTH(y.person_name__kana_fold_one_byte) - `aig-sonpo-data-x.cif_dm_masked_data`.letter_count(y)),
                    LENGTH(x.person_name__kana_fold_one_byte), LENGTH(y.person_name__kana_fold_one_byte))
              * (1 / LENGTH(x.person_name__kana_fold_one_byte) + 1 / LENGTH(y.person_name__kana_fold_one_byte))
              + 1) / 3,
             `aig-sonpo-data-x.cif_dm_masked_data`.common_start(x.person_name__kana_fold, y.person_name__kana_fold)))
);


-- The comparison name tests the person's names as written, then folded (kana_fold), then as read (long_vowel), and last
-- by the folded names' Jaro–Winkler score. It takes two functions, so that Jaro–Winkler is called once a pair.
-- name_score returns the folded names' score, exact from 0.75 up. Below 0.75 it may return 0 instead. It returns NULL
-- if an equality settles the level. The caller computes it once, as the column s_name, and name_level then reads the
-- level from it. name_jw_most's bound is tested against cut_from(0.75), as the cl_* cut tests a score.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.name_score(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN x.person_name IS NULL OR y.person_name IS NULL OR x.person_name = y.person_name
      OR x.person_name__kana_fold = y.person_name__kana_fold
      OR x.person_name__kana_fold_long_vowel = y.person_name__kana_fold_long_vowel THEN NULL
    WHEN `aig-sonpo-data-x.cif_dm_masked_data`.name_jw_most(x, y) < `aig-sonpo-data-x.cif_dm_masked_data`.cut_from(CAST(0.75 AS FLOAT64)) THEN CAST(0 AS FLOAT64)  -- the bound rules out 0.75
    ELSE `aig-sonpo-data-x.cif_dm_masked_data`.cl_jaro_winkler_cut(x.person_name__kana_fold, y.person_name__kana_fold, CAST(0.75 AS FLOAT64))
  END
);


CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.name_level(x ANY TYPE, y ANY TYPE, s FLOAT64) AS (
  CASE
    WHEN x.person_name IS NULL OR y.person_name IS NULL THEN -1
    WHEN x.person_name = y.person_name THEN 6                                                -- exact
    WHEN x.person_name__kana_fold = y.person_name__kana_fold THEN 5                          -- fold exact
    WHEN x.person_name__kana_fold_long_vowel = y.person_name__kana_fold_long_vowel THEN 4    -- same reading
    WHEN s >= CAST(0.95 AS FLOAT64) THEN 3                                                   -- fold JW high
    WHEN x.given_name__kana_fold = y.given_name__kana_fold THEN 2                            -- given name
    WHEN s >= CAST(0.75 AS FLOAT64) THEN 1                                                   -- fold JW low
    ELSE 0
  END
);


-- The comparison company tests the companies' names in NFKC form, with their legal forms removed, and folded (the
-- column company_name__nfkc_strip_legal_form_kana_fold). A name that is a legal form alone is missing.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.gamma_company(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN x.company_name__nfkc_strip_legal_form_kana_fold IS NULL
      OR y.company_name__nfkc_strip_legal_form_kana_fold IS NULL THEN -1  -- missing
    WHEN x.company_name__nfkc_strip_legal_form_kana_fold = y.company_name__nfkc_strip_legal_form_kana_fold
      THEN 2  -- exact
    WHEN `aig-sonpo-data-x.cif_dm_masked_data`.cl_jaro_winkler_cut(x.company_name__nfkc_strip_legal_form_kana_fold,
                             y.company_name__nfkc_strip_legal_form_kana_fold,
                             CAST(0.8 AS FLOAT64)) >= CAST(0.8 AS FLOAT64) THEN 1  -- JW low
    ELSE 0
  END
);


-- shares is TRUE if two lists hold a value in common.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.shares(a ANY TYPE, b ANY TYPE) AS (
  EXISTS (SELECT 1 FROM UNNEST(a) AS v WHERE v IN UNNEST(b))
);


-- both_hold is TRUE if both lists hold a value.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.both_hold(a ANY TYPE, b ANY TYPE) AS (ARRAY_LENGTH(a) > 0 AND ARRAY_LENGTH(b) > 0);


-- may_be_two_edits is TRUE if a and b may be two edits apart at most. Two edits change at most two of a's three parts,
-- so they leave one of them whole in b. A part of a short value may be empty, which any value holds.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.may_be_two_edits(a STRING, b STRING) AS (
  ABS(LENGTH(a) - LENGTH(b)) <= 2
  AND (STRPOS(b, LEFT(a, DIV(LENGTH(a), 3))) > 0
       OR STRPOS(b, SUBSTR(a, DIV(LENGTH(a), 3) + 1, DIV(LENGTH(a), 3))) > 0
       OR STRPOS(b, SUBSTR(a, 2 * DIV(LENGTH(a), 3) + 1)) > 0)
);


-- address_close is TRUE if an address of each record are two edits apart at most (Levenshtein). The costliest test runs
-- last.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.address_close(x ANY TYPE, y ANY TYPE) AS (
  EXISTS (SELECT 1 FROM UNNEST(x.addresses__address) AS p, UNNEST(y.addresses__address) AS q
          WHERE CASE WHEN NOT `aig-sonpo-data-x.cif_dm_masked_data`.may_be_two_edits(p, q) THEN FALSE ELSE `aig-sonpo-data-x.cif_dm_masked_data`.cl_levenshtein_cut(p, q, 2) <= 2 END)
);


-- The comparison address is missing only if the address code, the address and the postal code are each missing on
-- one side or both. The address is the one compared (addresses__address), so a prefecture alone is missing. Each level
-- tests one part of the addresses, so no level joins the parts of two addresses.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.gamma_address(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN NOT `aig-sonpo-data-x.cif_dm_masked_data`.both_hold(x.address_codes, y.address_codes)
      AND NOT `aig-sonpo-data-x.cif_dm_masked_data`.both_hold(x.addresses__address, y.addresses__address)
      AND NOT `aig-sonpo-data-x.cif_dm_masked_data`.both_hold(x.postal_codes, y.postal_codes) THEN -1
    WHEN `aig-sonpo-data-x.cif_dm_masked_data`.shares(x.address_codes, y.address_codes)
      OR `aig-sonpo-data-x.cif_dm_masked_data`.shares(x.addresses__address, y.addresses__address) THEN 3                                   -- same address
    WHEN `aig-sonpo-data-x.cif_dm_masked_data`.address_close(x, y) THEN 2                                                                  -- address close
    WHEN `aig-sonpo-data-x.cif_dm_masked_data`.shares(x.postal_codes, y.postal_codes) THEN 1                                               -- same postal
    ELSE 0
  END
);


-- may_be_one_edit is TRUE if a and b may be one edit apart. One edit (a character changed, added or dropped, or two
-- neighbours swapped) changes the length by one at most, and leaves whole either the first h characters or the last h,
-- with h = ⌊(the shorter length − 1)/2⌋. So two values one edit apart differ in length by one at most, and share
-- their first h characters or their last h. The test uses lengths and string equalities alone, so an edit distance
-- is computed only for a pair that passes it. Two random 13-digit IDs rarely pass.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.may_be_one_edit(a STRING, b STRING) AS (
  ABS(LENGTH(a) - LENGTH(b)) <= 1
  AND (LEFT(a, DIV(LEAST(LENGTH(a), LENGTH(b)) - 1, 2)) = LEFT(b, DIV(LEAST(LENGTH(a), LENGTH(b)) - 1, 2))
       OR RIGHT(a, DIV(LEAST(LENGTH(a), LENGTH(b)) - 1, 2)) = RIGHT(b, DIV(LEAST(LENGTH(a), LENGTH(b)) - 1, 2)))
);


-- The comparisons phone, cif and birth are exact, or one digit off. phone measures that by Hamming distance, which
-- pads the shorter value at its end. cif and birth use Damerau–Levenshtein, which also counts two swapped neighbours
-- as one edit. Each test has its own CASE branch, because both engines try a CASE's branches in order. So the
-- distance is computed only if the cheaper tests don't settle the level.
-- phone_one_off and cif_one_off are TRUE if a value of each list are one digit off.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.phone_one_off(a ANY TYPE, b ANY TYPE) AS (
  EXISTS (SELECT 1 FROM UNNEST(a) AS p, UNNEST(b) AS q
          WHERE CASE WHEN NOT `aig-sonpo-data-x.cif_dm_masked_data`.may_be_one_edit(p, q) THEN FALSE ELSE `aig-sonpo-data-x.cif_dm_masked_data`.cl_hamming_cut(p, q, 1) <= 1 END)
);


CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.cif_one_off(a ANY TYPE, b ANY TYPE) AS (
  EXISTS (SELECT 1 FROM UNNEST(a) AS p, UNNEST(b) AS q
          WHERE CASE WHEN NOT `aig-sonpo-data-x.cif_dm_masked_data`.may_be_one_edit(p, q) THEN FALSE ELSE `aig-sonpo-data-x.cif_dm_masked_data`.cl_damerau_levenshtein_cut(p, q, 1) <= 1 END)
);


CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.gamma_phone(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN NOT `aig-sonpo-data-x.cif_dm_masked_data`.both_hold(x.phones, y.phones) THEN -1
    WHEN `aig-sonpo-data-x.cif_dm_masked_data`.shares(x.phones, y.phones) THEN 2                                                             -- exact
    WHEN `aig-sonpo-data-x.cif_dm_masked_data`.phone_one_off(x.phones, y.phones) THEN 1                                                      -- one digit off
    ELSE 0
  END
);


CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.gamma_cif(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN NOT `aig-sonpo-data-x.cif_dm_masked_data`.both_hold(x.customer_ids, y.customer_ids) THEN -1
    WHEN `aig-sonpo-data-x.cif_dm_masked_data`.shares(x.customer_ids, y.customer_ids) THEN 2                                                 -- exact
    WHEN `aig-sonpo-data-x.cif_dm_masked_data`.cif_one_off(x.customer_ids, y.customer_ids) THEN 1                                            -- one digit off
    ELSE 0
  END
);


CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.gamma_birth(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN x.birth_date IS NULL OR y.birth_date IS NULL THEN -1
    WHEN x.birth_date = y.birth_date THEN 2                                                            -- exact
    WHEN NOT `aig-sonpo-data-x.cif_dm_masked_data`.may_be_one_edit(x.birth_date, y.birth_date) THEN 0
    WHEN `aig-sonpo-data-x.cif_dm_masked_data`.cl_damerau_levenshtein_cut(x.birth_date, y.birth_date, 1) <= 1 THEN 1                        -- one digit off
    ELSE 0
  END
);



-- ---------- 3. The rules' fuzzy tests (score.sql) ----------

-- near_name is TRUE if two persons' folded names are at most two edits apart (Damerau–Levenshtein). near_company is
-- TRUE if two companies' names are at most one edit apart (Levenshtein). near_address is TRUE if an address of each
-- record score 0.9 or more by Jaro–Winkler, and near_phone if a phone of each are one digit off at most (Hamming).
-- Each tests equality first, then the lengths (near_address skips them), and calls the distance last. near_name
-- compares the one-byte copies if both names have one. Each test has its own CASE branch, so the distance is computed
-- only if the cheaper tests don't settle the answer.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.near_name(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN x.person_name__kana_fold IS NULL OR y.person_name__kana_fold IS NULL THEN FALSE
    WHEN x.person_name__kana_fold = y.person_name__kana_fold THEN TRUE
    WHEN ABS(LENGTH(x.person_name__kana_fold) - LENGTH(y.person_name__kana_fold)) > 2 THEN FALSE
    ELSE IF(x.person_name__kana_fold_one_byte IS NOT NULL AND y.person_name__kana_fold_one_byte IS NOT NULL,
            `aig-sonpo-data-x.cif_dm_masked_data`.cl_damerau_levenshtein_cut(x.person_name__kana_fold_one_byte, y.person_name__kana_fold_one_byte, 2),
            `aig-sonpo-data-x.cif_dm_masked_data`.cl_damerau_levenshtein_cut(x.person_name__kana_fold, y.person_name__kana_fold, 2)) <= 2
  END
);


CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.near_company(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN x.company_name__nfkc_strip_legal_form_kana_fold IS NULL
      OR y.company_name__nfkc_strip_legal_form_kana_fold IS NULL THEN FALSE
    WHEN x.company_name__nfkc_strip_legal_form_kana_fold = y.company_name__nfkc_strip_legal_form_kana_fold THEN TRUE
    WHEN ABS(LENGTH(x.company_name__nfkc_strip_legal_form_kana_fold)
             - LENGTH(y.company_name__nfkc_strip_legal_form_kana_fold)) > 1 THEN FALSE
    ELSE `aig-sonpo-data-x.cif_dm_masked_data`.cl_levenshtein_cut(x.company_name__nfkc_strip_legal_form_kana_fold,
                            y.company_name__nfkc_strip_legal_form_kana_fold, 1) <= 1
  END
);


CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.near_address(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN `aig-sonpo-data-x.cif_dm_masked_data`.shares(x.addresses__address, y.addresses__address) THEN TRUE
    ELSE EXISTS (SELECT 1 FROM UNNEST(x.addresses__address) AS p, UNNEST(y.addresses__address) AS q
                 WHERE `aig-sonpo-data-x.cif_dm_masked_data`.cl_jaro_winkler_cut(p, q, CAST(0.9 AS FLOAT64)) >= CAST(0.9 AS FLOAT64))
  END
);


CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.near_phone(x ANY TYPE, y ANY TYPE) AS (
  CASE WHEN `aig-sonpo-data-x.cif_dm_masked_data`.shares(x.phones, y.phones) THEN TRUE ELSE `aig-sonpo-data-x.cif_dm_masked_data`.phone_one_off(x.phones, y.phones) END
);



-- ---------- 4. The steps that the stages share ----------

-- pairs_of(n) returns the number of pairs that n records make, n(n − 1)/2.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.pairs_of(n INT64) AS (DIV(n * (n - 1), 2));


-- shown_list writes a list as people read it: its values in order, with a bar between them, or NULL if it holds none.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.shown_list(a ANY TYPE) AS (NULLIF(ARRAY_TO_STRING(a, ' | '), ''));


-- home_bits gives the bits that a pair's phone and address count twice. Two people who share a home share both. So
-- where the names differ or are only similar (levels 0 and 1, as relatives' are), the phone and the address are one
-- piece of evidence: the stronger counts, and score.sql takes the weaker off again.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.home_bits(gamma_name INT64, gamma_company INT64, address FLOAT64, phone FLOAT64) AS (
  IF(gamma_name IN (0, 1) OR gamma_company IN (0, 1), GREATEST(LEAST(address, phone), 0), 0)
);


-- 2d. The other levels' u is sampled as Splink samples it. A scope's records are drawn if the hash of their ID and
--     @seed falls under the scope's cut. Every pair of a scope's drawn records that both fill a comparison gets its
--     level in it, and the levels are counted. A comparison isn't sampled if all its levels are counted exactly. That
--     happens if its counted level (exact) and its one-edit level both hold pairs, and some pairs are left for its else
--     level (shortcut: a pair that shares a value and also holds two one digit off is counted at both, and the else
--     level's u is that much short). The comparisons with other fuzzy levels are always sampled.
--     A comparison that no record of a scope fills has no exact count (u_counts), so it is sampled, and its u is the
--     bound, as fit_model.py gives a level that no pair reached.

-- records_for_pairs returns how many records make about max_pairs pairs. k records make k(k−1)/2 pairs, so about
-- max_pairs pairs take k = (√(8·max_pairs + 1) + 1) / 2 records.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.records_for_pairs(max_pairs FLOAT64) AS (
  CAST(0.5 AS FLOAT64) * (SQRT(8 * max_pairs + 1) + 1)
);

-- Stage 3, score: find the pairs worth comparing, and give each one its points. Nothing merges here: the pairs kept
-- are the ones a match job can offer people.
--
-- A job pairs the records of its batch with all the run's records. In a build, every record is the batch's. A lookup
-- runs this file on temporary tables that hold only its record's blocks (lookup.py).
--
-- The steps, each under its heading below:
--   1. The rules        the pairs that share a rule's key: near certain, kept whatever their points
--   2. The points       what a pair's levels of agreement are worth
--   3. The keys         each record's keys, and the blocks (the records that share a key) the batch is in
--   4. The key plan     the cheapest set of keys that finds every pair worth keeping, and the pairs those keys list
--   5. The gate         a big block is listed only if a sample of its pairs holds a good one
--   6. The candidates   every pair the keys list
--   7. The scores       each candidate's and rule pair's levels and points
--
-- Reads: records, this_batch and batch_records (records.sql), compared, model and fit (fit.sql), block_size (a
-- lookup's).
-- Writes, for later jobs:
--   rule_keys, every_key   every record's keys: the index that updates and lookups read by key
--   planned_keys           the generators whose keys the index holds, and whether they list pairs
--   name_counts            how many records hold each name
--   cands                  the batch's candidate pairs, each with the generators that listed it
--   scored                 every pair kept, of every batch
-- Values (config.toml [score]):
--   @keep_from        a pair with this many points or more is kept
--   @search_floor     a big block is listed if a sampled pair of it has this many points or more
--   @oversized        a block of this many records or more is big; the gate samples as many of its records
--   @largest_listed   a block of more records than this is never listed
--   @lookup           true in a lookup: every key of its record is kept, so that lookup.sql can report it
--   @outside          how many of the run's records a lookup didn't read; 0 in any other job
--
-- In every step: x and y are a pair's two records, and l and r their IDs, the lower first (never the records too: a
-- WHERE clause reads a name l as DuckDB's column but BigQuery's table). in_batch says that a record is one of
-- batch_records: the batch's own, and the run's records that records.sql made again, whose pairs are scored again with
-- their values as they are now. A statement under a `-- when: <condition>` line runs only if the condition holds.
-- this_batch's batch is 0 in a build.
-- It costs O(Δ·(b + L)) for Δ records of the batch, b the pairs a record's keys list and L a value's length, a scan of
-- the index, and O(C·K·L²) to score C candidates on K comparisons (6). On BigQuery a DELETE bills its table whole, so
-- each runs only if there is a record to delete.


-- ==================== 1. The rules ====================
-- A rule pairs the records that share its key. An X rule is exact: its key is enough. An F rule is fuzzy: it also
-- tests the fields marked ~ in its name (step 7). A key that @oversized records or more hold can't be one person's,
-- so a rule leaves it out; the model can still match those records.
-- rule_names lists them in order (a rule's place is its i): if several find a pair, the first names it. To run without
-- a rule, delete its name here.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.rule_names() AS ([
  'X1_CIF_FULL_NAME', 'X2_CIF_COMPANY_NAME', 'X3_CIF_PHONE', 'X4_FULL_NAME_ADDRCD_PHONE',
  'X5_COMPANY_NAME_ADDRCD_PHONE', 'F1_NAME~_ADDRCD_PHONE', 'F2_NAME~_ADDRESS~_PHONE', 'F3_NAME~_CIF',
  'F4_NAME_ADDRCD_PHONE~', 'F5_COMPANY~_PHONE_POSTAL', 'F6_COMPANY~_ADDRCD_PHONE', 'X6_GIVEN_ADDRCD_PHONE'
]);


-- bits_at gives a level's bits. gamma is ANY TYPE, as DuckDB computes a typed parameter's argument twice, and here the
-- argument is a whole comparison.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.bits_at(levels ANY TYPE, gamma ANY TYPE) AS (levels[OFFSET(gamma + 1)]);


-- name_bits gives the name's bits: by held, the records that hold it, if the names are the same (2 at least, as the
-- pair's own two do), else the level's.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.name_bits(gamma_name INT64, held INT64, w ANY TYPE) AS (
  IF(gamma_name = 6, w.name_most - LOG(GREATEST(COALESCE(held, 2), 2) - 1, 2), `aig-sonpo-data-x.cif_dm_masked_data`.bits_at(w.name, gamma_name))
);


-- points_of gives a pair's points. Its parameters are called gamma_…, as DuckDB would put a parameter called name in
-- place of the field w.name too.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.points_of(gamma_name INT64, name_held INT64, gamma_company INT64, gamma_address INT64,
                                          gamma_phone INT64, gamma_cif INT64, gamma_birth INT64, w ANY TYPE) AS (
  w.prior_bits + `aig-sonpo-data-x.cif_dm_masked_data`.name_bits(gamma_name, name_held, w) + `aig-sonpo-data-x.cif_dm_masked_data`.bits_at(w.company, gamma_company)
  + `aig-sonpo-data-x.cif_dm_masked_data`.bits_at(w.address, gamma_address)
  + `aig-sonpo-data-x.cif_dm_masked_data`.bits_at(w.phone, gamma_phone) + `aig-sonpo-data-x.cif_dm_masked_data`.bits_at(w.cif, gamma_cif) + `aig-sonpo-data-x.cif_dm_masked_data`.bits_at(w.birth, gamma_birth)
  - `aig-sonpo-data-x.cif_dm_masked_data`.home_bits(gamma_name, gamma_company, `aig-sonpo-data-x.cif_dm_masked_data`.bits_at(w.address, gamma_address), `aig-sonpo-data-x.cif_dm_masked_data`.bits_at(w.phone, gamma_phone))
);


-- probability_of turns points into a probability, 1 / (1 + 2^-points), in two forms so that POWER never overflows.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.probability_of(points FLOAT64) AS (
  CASE WHEN points >= 0 THEN CAST(1 AS FLOAT64) / (CAST(1 AS FLOAT64) + POWER(CAST(2 AS FLOAT64), -points))
       ELSE POWER(CAST(2 AS FLOAT64), points) / (CAST(1 AS FLOAT64) + POWER(CAST(2 AS FLOAT64), points))
  END
);


-- key_generators is the menu that the key plan chooses from. A generator's parts say what its key is made of, one part
-- or two, and so what two records with the same key share. To add one, give it a number of its own (g: its bit in a
-- pair's mask, an INT64, so 62 at most). To run without one, delete its line.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.key_generators() AS ([
  STRUCT(0 AS g, 'name' AS name, ['name'] AS parts), STRUCT(1, 'rare_name', ['rare_name']),
  STRUCT(2, 'company', ['company']), STRUCT(3, 'birth', ['birth']), STRUCT(4, 'phone', ['phone']),
  STRUCT(5, 'phone_typo', ['phone_typo']), STRUCT(6, 'postal', ['postal']),
  STRUCT(7, 'address_code', ['address_code']), STRUCT(8, 'address', ['address']), STRUCT(9, 'cif', ['cif']),
  STRUCT(10, 'cif_typo', ['cif_typo']),
  -- a field alone, among the records that hold an address: a close address shares no value of its own
  STRUCT(11, 'name_if_address', ['name_if_address']), STRUCT(12, 'given_if_address', ['given_if_address']),
  STRUCT(13, 'company_if_address', ['company_if_address']), STRUCT(14, 'birth_if_address', ['birth_if_address']),
  STRUCT(15, 'name_typo_address_start', ['name_typo', 'address_start']),
  STRUCT(16, 'name_birth', ['name', 'birth_typo']), STRUCT(17, 'given_birth', ['given', 'birth']),
  STRUCT(18, 'first_birth', ['name_first', 'birth']), STRUCT(19, 'last_birth', ['name_last', 'birth']),
  STRUCT(20, 'company_birth', ['company', 'birth_typo']),
  STRUCT(21, 'name_phone', ['name', 'phone_typo']), STRUCT(22, 'given_phone', ['given', 'phone_typo']),
  STRUCT(23, 'first_phone', ['name_first', 'phone_typo']), STRUCT(24, 'last_phone', ['name_last', 'phone_typo']),
  STRUCT(25, 'company_phone', ['company', 'phone_typo']),
  STRUCT(26, 'name_postal', ['name', 'postal']), STRUCT(27, 'given_postal', ['given', 'postal']),
  STRUCT(28, 'first_postal', ['name_first', 'postal']), STRUCT(29, 'last_postal', ['name_last', 'postal']),
  STRUCT(30, 'company_postal', ['company', 'postal']),
  STRUCT(31, 'name_code', ['name', 'address_code']), STRUCT(32, 'given_code', ['given', 'address_code']),
  STRUCT(33, 'first_code', ['name_first', 'address_code']), STRUCT(34, 'last_code', ['name_last', 'address_code']),
  STRUCT(35, 'company_code', ['company', 'address_code']),
  STRUCT(36, 'name_address', ['name', 'address']), STRUCT(37, 'given_address', ['given', 'address']),
  STRUCT(38, 'first_address', ['name_first', 'address']), STRUCT(39, 'last_address', ['name_last', 'address']),
  STRUCT(40, 'company_address', ['company', 'address']),
  -- two parts that each forgive a typo would make a key of each pair of their values: about a hundred for a record
  STRUCT(41, 'birth_phone', ['birth', 'phone_typo']), STRUCT(48, 'birth_typo_phone', ['birth_typo', 'phone']),
  STRUCT(42, 'birth_postal', ['birth_typo', 'postal']),
  STRUCT(43, 'birth_code', ['birth_typo', 'address_code']), STRUCT(44, 'birth_address', ['birth_typo', 'address']),
  STRUCT(45, 'phone_postal', ['phone_typo', 'postal']), STRUCT(46, 'phone_code', ['phone_typo', 'address_code']),
  STRUCT(47, 'phone_address', ['phone_typo', 'address'])
]);



-- ==================== 4. The key plan ====================
-- Listing the pairs of every generator would list most pairs many times. The plan (plan_keys.py) takes each pattern of
-- levels, one a comparison, that reaches @keep_from at the run's size, and which generators' keys its pairs surely
-- share. It keeps the cheapest set of generators that together list every pattern. So each build chooses its keys from
-- its own model, its own blocks and the fields that its records hold together. A generator's cost is the pairs that its
-- blocks hold.
--   - A pattern compares only fields that two records or more hold together: if no record holds a person's name and a
--     company's, no pair can agree on both.
--   - The gate may skip a block of @oversized records or more (step 5). So where a generator without such a block lists
--     a pattern too, the plan counts on that one.
--   - An update lists with the build's keys. A bigger run has a lower prior, so fewer patterns reach @keep_from.
--   - shortcut: the plan knows only the fields that the build's records hold together. If a batch brings the first
--     records that hold two others together, their pairs may share no key: build again.
--   - A comparison whose agreement weighs nothing (m = u) counts for no key: in a file whose IDs were handed out in
--     sequence, a …_typo key on the ID lists neighbours by chance.
--   - A lookup plans nothing: it lists with every generator of the index, as those keys are what it reports.
--   - shortcut: a pair at a pattern that no key surely lists is lost if it doesn't share the key that likely does.
--     report.txt's COVERAGE names those patterns.

-- level_atoms says what the pairs at a level share, as functions.sql tests the level: all of them (sure) or nearly all
-- (likely). The words are the parts of key_generators. A level that shares nothing has no row.
--   name      equal names also read alike. Two names with a high Jaro–Winkler (level 3) share their first letter or
--             their last, two variants, unless both ends are written wrong. They are nearly always one typo apart.
--   address   the same address (level 3) is an equal code or an equal address: two variants. A close address (level 2)
--             nearly always starts with the same three characters.
--   phone, cif, birth   one digit off (level 1) is one typo apart.
-- plan_keys.py adds two words: rare_name, where nothing but an equal name speaks for the pair, and …_if_address, where
-- both records hold an address.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.level_atoms() AS ([
  STRUCT('name' AS comparison, 6 AS gamma, 0 AS variant, ['name', 'name_first', 'name_last', 'name_typo'] AS sure,
         ARRAY<STRING>[] AS likely),
  STRUCT('name', 5, 0, ['name', 'name_first', 'name_last', 'name_typo'], ARRAY<STRING>[]),
  STRUCT('name', 4, 0, ['name', 'name_first', 'name_last'], ['name_typo']),
  STRUCT('name', 3, 0, ['name_first'], ['name_typo']), STRUCT('name', 3, 1, ['name_last'], ['name_typo']),
  STRUCT('name', 2, 0, ['given'], ARRAY<STRING>[]),
  STRUCT('company', 2, 0, ['company'], ARRAY<STRING>[]),
  STRUCT('address', 3, 0, ['address_code'], ['postal', 'address_start']),
  STRUCT('address', 3, 1, ['address', 'address_start'], ['postal']),
  STRUCT('address', 2, 0, ARRAY<STRING>[], ['address_start']),
  STRUCT('address', 1, 0, ['postal'], ARRAY<STRING>[]),
  STRUCT('phone', 2, 0, ['phone', 'phone_typo'], ARRAY<STRING>[]),
  STRUCT('phone', 1, 0, ['phone_typo'], ARRAY<STRING>[]),
  STRUCT('cif', 2, 0, ['cif', 'cif_typo'], ARRAY<STRING>[]), STRUCT('cif', 1, 0, ['cif_typo'], ARRAY<STRING>[]),
  STRUCT('birth', 2, 0, ['birth', 'birth_typo'], ARRAY<STRING>[]),
  STRUCT('birth', 1, 0, ['birth_typo'], ARRAY<STRING>[])
]);

-- The match job. It makes one table of pairs for people to decide on. The table holds every pair the run scored at
-- @threshold points or more, except the pairs whose latest decision is no_match and the pairs whose two records are
-- one entity already (gold): people's match decisions joined them, directly or through other records, so deciding such
-- a pair again changes no entity. To part records an entity joined, give the decide job no_match for the pair whose
-- match joined them (decisions). The table is not sorted: BigQuery's guide says that a sort of millions of rows with
-- no LIMIT can fail with "Resources exceeded". Whatever reads the table sorts it, best first: the job's file, and
-- run.sql with a LIMIT.
-- Each row holds:
--   an empty decision, for people to fill in with match or no_match, and an empty why, for a reason if they like;
--   the pair, its points and its probability;
--   the rule that also joins the pair, if one does, and the generators whose keys listed it;
--   whether a name was compared (named), and whether the pair may be two people of one household;
--   both records' fields side by side, and each comparison's level with the bits it earned.
-- People give the filled table back to the decide job (decide.sql).
-- O(C) to scan scored, plus O(P·F) to join the P pairs kept to their records' F fields.
--
-- Reads: scored (score.sql), records, model (each level's label and bits), decisions and gold (decide.sql).
-- Values: @threshold, in points. The job refuses a threshold below [score] keep_from, because the run keeps no pair
-- below that.
-- Writes: matched.


-- household marks a pair that may be two people of one household. Its records share an address code, an address or
-- a phone, and they differ in their given name (two edits or more), in the last three characters of their name's
-- reading (three edits or more) or in their birth date (two edits or more). A difference counts only if both sides
-- are filled. household is a label only, and it changes no score.
-- Each test has its own CASE branch, as functions.sql's gamma_birth does, so the edit distance (JavaScript on
-- BigQuery from a threshold of 2) is computed only where the shared fields, the equalities and may_be_one_edit leave
-- the answer open.
-- two_edits_apart is TRUE if a and b are both filled and two edits apart or more.
CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.two_edits_apart(a STRING, b STRING) AS (
  CASE WHEN a IS NULL OR b IS NULL OR a = b THEN FALSE
       WHEN NOT `aig-sonpo-data-x.cif_dm_masked_data`.may_be_one_edit(a, b) THEN TRUE
       ELSE `aig-sonpo-data-x.cif_dm_masked_data`.cl_damerau_levenshtein_cut(a, b, 1) > 1 END
);


CREATE OR REPLACE FUNCTION `aig-sonpo-data-x.cif_dm_masked_data`.household(x ANY TYPE, y ANY TYPE) AS (
  CASE
    WHEN NOT (`aig-sonpo-data-x.cif_dm_masked_data`.shares(x.address_codes, y.address_codes) OR `aig-sonpo-data-x.cif_dm_masked_data`.shares(x.addresses__address, y.addresses__address)
              OR `aig-sonpo-data-x.cif_dm_masked_data`.shares(x.phones, y.phones)) THEN FALSE
    WHEN `aig-sonpo-data-x.cif_dm_masked_data`.two_edits_apart(x.given_name__kana_fold, y.given_name__kana_fold) THEN TRUE
    WHEN `aig-sonpo-data-x.cif_dm_masked_data`.two_edits_apart(x.birth_date, y.birth_date) THEN TRUE
    WHEN x.person_name__kana_fold_long_vowel_last3 IS NULL OR y.person_name__kana_fold_long_vowel_last3 IS NULL
         OR x.person_name__kana_fold_long_vowel_last3 = y.person_name__kana_fold_long_vowel_last3 THEN FALSE
    ELSE `aig-sonpo-data-x.cif_dm_masked_data`.cl_damerau_levenshtein_cut(x.person_name__kana_fold_long_vowel_last3,
                                    y.person_name__kana_fold_long_vowel_last3, 2) > 2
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
DECLARE v_placeholder_min INT64 DEFAULT 64;
DECLARE v_spread INT64 DEFAULT 10;
DECLARE v_crowd INT64 DEFAULT 64;
DECLARE v_lookup BOOL DEFAULT FALSE;
DECLARE v_keep_from FLOAT64 DEFAULT CAST(4.0 AS FLOAT64);
DECLARE v_search_floor FLOAT64 DEFAULT CAST(4.0 AS FLOAT64);
DECLARE v_oversized INT64 DEFAULT 64;
DECLARE v_largest_listed INT64 DEFAULT 2000;
DECLARE v_outside INT64 DEFAULT 0;
DECLARE v_given BOOL DEFAULT FALSE;
DECLARE v_looks STRING DEFAULT '{"full_name": "^[ァ-ヴー・ｦ-ﾟ\\\\s\U00003000]+$", "person_name": "^[ァ-ヴー・ｦ-ﾟ\\\\s\U00003000]+$", "given_name": "^[ァ-ヴーｦ-ﾟ]{1,12}$", "company_name": "^[ァ-ヴー・ｦ-ﾟA-Za-zＡ-Ｚａ-ｚ0-9０-９&＆.．,，\\\\-－\\\\s\U00003000()（）]+$", "any_name": "^[ァ-ヴー・ｦ-ﾟ\\\\s\U00003000()（）]+$", "address": "[都道府県市区町村].*[0-9０-９]", "address_code": "^[0-9]{5,}$", "postal_code": "^〒?[0-9０-９]{3}[-－]?[0-9０-９]{4}$", "prefecture": "^(北海道|東京都|京都府|大阪府|.{2,3}県)$", "town_code": "^[0-9]{10,11}$", "city": "[市区町村郡]$", "phone": "^(0[0-9]{9,10}|[0-9]{4})$", "customer_id": "^[0-9]{8,}$", "birth_date": "^((19|20)?[0-9]{2})[-/.]?[01][0-9][-/.]?[0-3][0-9]$"}';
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
DECLARE v_settings STRING DEFAULT '{"fit_records": 125000, "fit_u_max_pairs": 1000000, "u_max_pairs": 10000000, "rebuild_after": 0.1, "seed": 0, "em_sessions": [{"field": "name_birth", "start": [["name", "exact"], ["birth", "exact"]]}, {"field": "name_phone", "start": [["name", "exact"], ["phone", "exact"]]}, {"field": "phone_birth", "start": [["phone", "exact"], ["birth", "exact"]]}, {"field": "phone", "start": [["phone", "exact"]]}, {"field": "address", "start": []}, {"field": "birth", "start": [["birth", "exact"]]}, {"field": "name", "start": [["name", "exact"]]}]}';
DECLARE v_refit BOOL DEFAULT TRUE;
DECLARE v_given_fit STRING DEFAULT '';
IF v_new_run THEN
DROP TABLE IF EXISTS `aig-sonpo-data-x.cif_dm_masked_data`.method;
-- This file maps the input's columns to the fields that records.sql reads. Its columns have the names that the source
-- tables give them, and a column that a file lacks is read as missing. It reads two inputs alike:
-- - a wide file, whose related tables' columns are lists (config.toml's [input] lists). A person's name columns may
--   hold an organization's name too, which also has columns of its own;
-- - the generated data, which scripts/generate.py writes. Its columns are plain, and a plain value of a list column is
--   read as a list of that one item.
-- A deployment may keep its own mapping, in the same form, in Secret Manager.
--
-- Every column is read through read_value (functions.sql). It reads damaged values and null tokens (v_nulls, from
-- config.toml's [input] nulls) as missing, takes the first filled item of a list written as text, and removes control
-- characters. If its second argument is TRUE, for a column of numbers, it also reads 12345.0 as 12345 and a number cut
-- short in E notation as missing.
-- A column that isn't text is cast to text first. A float column of codes, for example, is cast as CAST(CAST(x AS
-- INT64) AS STRING). A list column (config.toml's [input] lists: an array) holds one item for each of the record's
-- rows in the related table, so item n of each address column is one address. An item is taken by SAFE_OFFSET, which
-- counts from 0. A bare list[1] is refused, as BigQuery reads it as OFFSET(1), the second item.
-- Each field takes the first of its sources, in order, whose columns are all filled. A source of two columns joins
-- them, as a family name and a given name.
-- config.toml's [input] columns lists every column read here, and its id the column a record's ID is read from, as
-- read_value(<id>, TRUE, v_nulls): records.sql reads it so to find the rows it sets aside.

-- mapped holds one row for each item of a record's lists: row `item`, counted from 0, holds item `item` of each list,
-- and every other column whole. items is the record's number of rows, its longest list's length, or 1 if every list
-- is empty. records.sql gathers a record's rows again.
CREATE OR REPLACE TEMP TABLE mapped AS
WITH measured AS (
  SELECT *,
    GREATEST(
      1,
      COALESCE(ARRAY_LENGTH(STD_ADDRESS), 0),
      COALESCE(ARRAY_LENGTH(ORIGINAL_ADDRESS), 0),
      COALESCE(ARRAY_LENGTH(SOURCE_ADDR_CD), 0),
      COALESCE(ARRAY_LENGTH(POST_CD), 0),
      COALESCE(ARRAY_LENGTH(POST_CD_KANA), 0),
      COALESCE(ARRAY_LENGTH(ADDRESS_ONE), 0),
      COALESCE(ARRAY_LENGTH(ADDR_CD), 0),
      COALESCE(ARRAY_LENGTH(ADDRESS_TWO), 0),
      COALESCE(ARRAY_LENGTH(PHONE_NUM), 0),
      COALESCE(ARRAY_LENGTH(PHONE_NUM_4), 0),
      COALESCE(ARRAY_LENGTH(CIF_ID), 0)
    ) AS items,
    EXISTS (SELECT 1 FROM UNNEST(PHONE_NUM) AS p WHERE `aig-sonpo-data-x.cif_dm_masked_data`.read_value(CAST(p AS STRING), TRUE, v_nulls) IS NOT NULL)
      AS holds_number
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.input_records
),
itemized AS (
  SELECT * REPLACE (
    CAST(STD_ADDRESS[SAFE_OFFSET(item)] AS STRING) AS STD_ADDRESS,
    CAST(ORIGINAL_ADDRESS[SAFE_OFFSET(item)] AS STRING) AS ORIGINAL_ADDRESS,
    CAST(SOURCE_ADDR_CD[SAFE_OFFSET(item)] AS STRING) AS SOURCE_ADDR_CD,
    CAST(POST_CD[SAFE_OFFSET(item)] AS STRING) AS POST_CD,
    CAST(POST_CD_KANA[SAFE_OFFSET(item)] AS STRING) AS POST_CD_KANA,
    CAST(ADDRESS_ONE[SAFE_OFFSET(item)] AS STRING) AS ADDRESS_ONE,
    CAST(ADDR_CD[SAFE_OFFSET(item)] AS STRING) AS ADDR_CD,
    CAST(ADDRESS_TWO[SAFE_OFFSET(item)] AS STRING) AS ADDRESS_TWO,
    CAST(PHONE_NUM[SAFE_OFFSET(item)] AS STRING) AS PHONE_NUM,
    CAST(PHONE_NUM_4[SAFE_OFFSET(item)] AS STRING) AS PHONE_NUM_4,
    CAST(CIF_ID[SAFE_OFFSET(item)] AS STRING) AS CIF_ID
  )
  FROM measured, UNNEST(GENERATE_ARRAY(0, items - 1)) AS item
),
source AS (
  SELECT
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(CONT_ID, TRUE, v_nulls) AS id, item, items, holds_number,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(FULL_NAME_KANA, FALSE, v_nulls) AS FULL_NAME_KANA,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(O_PERSON_NAME_KANA, FALSE, v_nulls) AS O_PERSON_NAME_KANA,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(LAST_NAME_KANA, FALSE, v_nulls) AS LAST_NAME_KANA,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(GIVEN_NAME_KANA, FALSE, v_nulls) AS GIVEN_NAME_KANA,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(NYS_CNV_P_NAME_KANA, FALSE, v_nulls) AS NYS_CNV_P_NAME_KANA,  -- a person's (P)
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(NYS_CNV_O_NAME_KANA, FALSE, v_nulls) AS NYS_CNV_O_NAME_KANA,  -- an organization's (O)
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(ORG_NAME_KANA, FALSE, v_nulls) AS ORG_NAME_KANA,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(STD_ADDRESS, FALSE, v_nulls) AS STD_ADDRESS,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(ORIGINAL_ADDRESS, FALSE, v_nulls) AS ORIGINAL_ADDRESS,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(SOURCE_ADDR_CD, TRUE, v_nulls) AS SOURCE_ADDR_CD,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(POST_CD, TRUE, v_nulls) AS POST_CD,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(POST_CD_KANA, TRUE, v_nulls) AS POST_CD_KANA,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(ADDRESS_ONE, FALSE, v_nulls) AS ADDRESS_ONE,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(ADDR_CD, TRUE, v_nulls) AS ADDR_CD,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(ADDRESS_TWO, FALSE, v_nulls) AS ADDRESS_TWO,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(PHONE_NUM, TRUE, v_nulls) AS PHONE_NUM,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(PHONE_NUM_4, TRUE, v_nulls) AS PHONE_NUM_4,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(CIF_ID, TRUE, v_nulls) AS CIF_ID,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(BIRTH_DT, TRUE, v_nulls) AS BIRTH_DT,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(BIRTH_DATE, TRUE, v_nulls) AS BIRTH_DATE,  -- the generated data's
    TRIM(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(`aig-sonpo-data-x.cif_dm_masked_data`.read_value(PERSON_ORG_CODE, TRUE, v_nulls))) AS PERSON_ORG_CODE  -- ２ and 2 alike
  FROM itemized
)
-- The record's code says whose it is: 1 a person's, 2 an organization's.
-- - A person's record holds no company name. A name in its organization columns is the person's own, written another
--   way, or someone else's, as an employer's: it is read as the person's name only where no person column holds one.
-- - An organization's record holds no person name: its name, whichever column holds it, is the company's.
-- - A record with neither code is read by its columns alone: a name held only by the column of a person's converted
--   name is the person's or the company's, and records.sql keeps it in the company field if it holds a written legal
--   form. Where a person's columns are filled, it is their name again, written its own way, and is not read as a
--   company's.
SELECT
  id, item, items,
  IF(PERSON_ORG_CODE = '2', NULL, FULL_NAME_KANA) AS full_name,
  CASE PERSON_ORG_CODE
    WHEN '2' THEN NULL
    WHEN '1' THEN COALESCE(FULL_NAME_KANA, O_PERSON_NAME_KANA, LAST_NAME_KANA || GIVEN_NAME_KANA, NYS_CNV_P_NAME_KANA,
                           NYS_CNV_O_NAME_KANA, ORG_NAME_KANA)
    ELSE COALESCE(FULL_NAME_KANA, O_PERSON_NAME_KANA, LAST_NAME_KANA || GIVEN_NAME_KANA, NYS_CNV_P_NAME_KANA)
  END AS person_name,
  IF(PERSON_ORG_CODE = '2', NULL, GIVEN_NAME_KANA) AS given_name,
  CASE PERSON_ORG_CODE
    WHEN '1' THEN NULL
    WHEN '2' THEN COALESCE(NYS_CNV_O_NAME_KANA, ORG_NAME_KANA, FULL_NAME_KANA, NYS_CNV_P_NAME_KANA, O_PERSON_NAME_KANA)
    ELSE COALESCE(IF(COALESCE(FULL_NAME_KANA, O_PERSON_NAME_KANA, LAST_NAME_KANA || GIVEN_NAME_KANA) IS NULL,
                     NYS_CNV_P_NAME_KANA, NULL), NYS_CNV_O_NAME_KANA, ORG_NAME_KANA)
  END AS company_name,
  COALESCE(FULL_NAME_KANA, O_PERSON_NAME_KANA, LAST_NAME_KANA || GIVEN_NAME_KANA, NYS_CNV_P_NAME_KANA,
           NYS_CNV_O_NAME_KANA, ORG_NAME_KANA) AS any_name,
  COALESCE(STD_ADDRESS, ORIGINAL_ADDRESS) AS address,
  SOURCE_ADDR_CD AS address_code,
  COALESCE(POST_CD, POST_CD_KANA) AS postal_code,
  ADDRESS_ONE AS prefecture,
  ADDR_CD AS town_code,
  ADDRESS_TWO AS city,
  -- the whole number. The last four digits stand in only for a record without one, as many customers share them.
  COALESCE(PHONE_NUM, IF(holds_number, NULL, PHONE_NUM_4)) AS phone,
  CIF_ID AS customer_id,
  COALESCE(BIRTH_DT, BIRTH_DATE) AS birth_date
FROM source;
-- This is stage 1, records. It adds a batch of input records to the run's records. It sets aside the rows it can't
-- resolve, standardizes each field, keeps each name in one field and reads placeholders as missing. Then it writes
-- each record with the copies of its fields that the keys and comparisons read. A build is a run's first batch.
-- It costs O(Δ·L) for a batch of Δ records whose values are L characters long, plus O(N) to count placeholders over
-- all N of the run's records.
--
-- A statement that follows a `-- when: <condition>` line runs only if the condition holds: a local run checks it,
-- and the deployed procedure wraps the statement in IF … END IF.
--
-- Reads:
--   mapped, the batch as mapping.sql maps it, and input, the batch as given, only if a row is set aside;
--   the run's records and placeholders, which are empty before the run's first batch.
-- Values: config.toml's [records], and the regexes that method.py builds from its lists (legal_regex,
--   prefecture_regex); v_nulls, as mapping.sql reads it. In set_aside, given_row's column stands for config.toml's
--   [input] id, which method.py writes in its place. With v_lookup, the batch holds the records asked about
--   (lookup.py). They are prepared as the run's own records are, but none of their values becomes a placeholder,
--   and every table is written as a temporary table.
-- Writes:
--   set_aside, the batch's rows that are set aside, each with its reason;
--   placeholders, the run's placeholders and the new ones this batch brings;
--   records, one row per record with its fields, its copies, its customer and its batch;
--   for the job's later stages, this_batch (this batch's number) and batch_records (the records this job writes).


-- 0. The run's records and placeholders start empty. This batch's number is one more than the last batch's, or 0 for
--    the run's first.
CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.records (
  id STRING, given_name STRING, any_name STRING, address STRING, address_code STRING, postal_code STRING,
  prefecture STRING, town_code STRING, city STRING, phone STRING, customer_id STRING, birth_date STRING,
  full_name STRING, person_name STRING, company_name STRING,
  phones ARRAY<STRING>, customer_ids ARRAY<STRING>, address_codes ARRAY<STRING>, addresses ARRAY<STRING>,
  postal_codes ARRAY<STRING>, prefectures ARRAY<STRING>, addresses__address ARRAY<STRING>,
  addresses__address_first3 ARRAY<STRING>,
  person_name__kana_fold STRING, company_name__nfkc_strip_legal_form_kana_fold STRING,
  given_name__kana_fold STRING,
  person_name__kana_fold_long_vowel STRING, person_name__kana_fold_one_byte STRING,
  person_name__kana_fold_long_vowel_last3 STRING, person_name__kana_fold_letters_lo INT64,
  person_name__kana_fold_letters_hi INT64, customer STRING, batch INT64
) CLUSTER BY id;  -- On BigQuery, a lookup by ID then reads only the blocks that hold those IDs.;

CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.placeholders (field STRING, value STRING, n INT64, batch INT64);

CREATE OR REPLACE TEMP TABLE this_batch AS SELECT COALESCE(MAX(batch) + 1, 0) AS batch FROM `aig-sonpo-data-x.cif_dm_masked_data`.records;


-- 1. This section sets aside the rows that can't be resolved. A row is set aside if it has no ID, if its ID is already
--    in the run, or if another row gives its ID with different fields. An ID that is empty or whitespace alone, as
--    Python counts whitespace, is no ID. Rows are compared as mapped: two rows of an ID that differ only in columns
--    the mapping doesn't read are one record. A record has a row for each item of its lists (mapping.sql), so two of
--    an ID's rows differ if they give one item differently, or a different number of items. Since an ID already in
--    the run is set aside, a batch given twice adds no record the second time. Every row of an ID with different
--    fields is set aside, because the run can't tell which row is right.
--    flagged holds each ID set aside, with its reason. A missing ID is CHR(31), which read_value removes from a value.
CREATE OR REPLACE TEMP TABLE flagged AS
WITH mapped_once AS (SELECT DISTINCT * FROM mapped),  -- each record once
twice AS (SELECT id FROM mapped_once WHERE id IS NOT NULL GROUP BY id, item HAVING COUNT(*) > 1)
SELECT DISTINCT COALESCE(id, CHR(31)) AS id,
  CASE WHEN id IS NULL OR `aig-sonpo-data-x.cif_dm_masked_data`.blank(id) THEN 'no ID'
       WHEN id IN (SELECT id FROM `aig-sonpo-data-x.cif_dm_masked_data`.records) THEN 'already in the run'
       ELSE 'the same ID with different content' END AS reason
FROM mapped_once
WHERE id IS NULL OR `aig-sonpo-data-x.cif_dm_masked_data`.blank(id) OR id IN (SELECT id FROM `aig-sonpo-data-x.cif_dm_masked_data`.records) OR id IN (SELECT id FROM twice);
SET v_condition_1 = (EXISTS(SELECT 1 FROM flagged));
IF v_condition_1 THEN

-- set_aside holds the rows set aside as the input gives them, rows identical in every column once. It reads input
-- whole, so it reads it only if a row is set aside: BigQuery bills a scan of a table whole whatever a join keeps,
-- and nothing for a table made WHERE FALSE.
CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.set_aside AS
SELECT given_row.*, flagged.reason
FROM `aig-sonpo-data-x.cif_dm_masked_data`.input_records AS given_row JOIN flagged ON COALESCE(`aig-sonpo-data-x.cif_dm_masked_data`.read_value(given_row.`CONT_ID`, TRUE, v_nulls), CHR(31)) = flagged.id
WHERE TRUE QUALIFY ROW_NUMBER() OVER (PARTITION BY `aig-sonpo-data-x.cif_dm_masked_data`.row_hash(given_row)) = 1;
END IF;
IF NOT v_condition_1 THEN

CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.set_aside AS
SELECT given_row.*, CAST(NULL AS STRING) AS reason FROM `aig-sonpo-data-x.cif_dm_masked_data`.input_records AS given_row WHERE FALSE;
END IF;


-- 2. Each field is standardized by its chain of steps, in order. A value that its chain leaves empty is missing.
--    nfkc applies Unicode NFKC normalization.
--    katakana writes hiragana as katakana (v_hiragana to v_katakana).
--    strip_spaces removes every space, of any width.
--    strip_separators removes what people write between digits, as in 03-1234-5678 or (03) 1234-5678. These are
--    spaces, hyphens, dashes, minus signs, the long-vowel mark ー, slashes, dots, parentheses and 〒.
--    dated removes a time of day after a date, so 1990-01-02 00:00:00 reads as 1990-01-02 (birth_date).
--    padded writes a one-digit part between separators with a leading zero, so 1990/1/2 reads as 1990/01/02, and
--    1990/1/12 and 1990/11/2 stay apart once the separators go (birth_date).
--    strip_legal_form removes a legal form (v_legal_regex).
--    kana_fold writes voiced kana as unvoiced, small kana as large, and ー as ウ (v_kana_fold_from to v_kana_fold_to).

CREATE OR REPLACE TEMP TABLE standardized AS
WITH admitted AS (  -- Each item of a record that isn't set aside is admitted once.
  SELECT DISTINCT m.*
  FROM mapped AS m
  WHERE m.id IS NOT NULL
    AND NOT `aig-sonpo-data-x.cif_dm_masked_data`.blank(m.id)
    AND m.id NOT IN (SELECT id FROM flagged)
)
SELECT
  id, item,
  NULLIF(REGEXP_REPLACE(TRANSLATE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(full_name), v_hiragana, v_katakana), r'[\s\x{3000}]+', ''), '') AS full_name,
  NULLIF(REGEXP_REPLACE(TRANSLATE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(person_name), v_hiragana, v_katakana), r'[\s\x{3000}]+', ''), '') AS person_name,
  NULLIF(REGEXP_REPLACE(TRANSLATE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(given_name), v_hiragana, v_katakana), r'[\s\x{3000}]+', ''), '') AS given_name,
  NULLIF(REGEXP_REPLACE(TRANSLATE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(company_name), v_hiragana, v_katakana), r'[\s\x{3000}]+', ''), '') AS company_name,
  NULLIF(TRANSLATE(REGEXP_REPLACE(TRANSLATE(REGEXP_REPLACE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(any_name), r'[\s\x{3000}]+', ''), v_hiragana, v_katakana),
                                  v_legal_regex, ''), v_kana_fold_from, v_kana_fold_to), '') AS any_name,
  NULLIF(address, '') AS address,
  NULLIF(address_code, '') AS address_code,
  NULLIF(REGEXP_REPLACE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(postal_code), r'[\s\x{3000}\-\x{2010}-\x{2015}\x{2212}\x{30fc}/.()〒]', ''), '') AS postal_code,
  NULLIF(prefecture, '') AS prefecture,
  NULLIF(town_code, '') AS town_code,
  NULLIF(city, '') AS city,
  NULLIF(REGEXP_REPLACE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(phone), r'[\s\x{3000}\-\x{2010}-\x{2015}\x{2212}\x{30fc}/.()〒]', ''), '') AS phone,
  NULLIF(REGEXP_REPLACE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(customer_id), r'[\s\x{3000}\-\x{2010}-\x{2015}\x{2212}\x{30fc}/.()〒]', ''), '') AS customer_id,
  -- dated, then padded: twice, as one pass leaves a part whose separator before it the last match took
  NULLIF(REGEXP_REPLACE(REGEXP_REPLACE(REGEXP_REPLACE(REGEXP_REPLACE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(birth_date), r'[ T][0-9]{1,2}:[0-9]{2}.*$', ''),
                                                      r'([^0-9])([0-9])([^0-9]|$)', r'\10\2\3'),
                                       r'([^0-9])([0-9])([^0-9]|$)', r'\10\2\3'),
                        r'[\s\x{3000}\-\x{2010}-\x{2015}\x{2212}\x{30fc}/.()〒]', ''), '') AS birth_date
FROM admitted;


-- record_values holds each value of the fields that a record can hold several of, once per record, however many of its
-- items give it. place is its first item, and tells the order of a record's values.
CREATE OR REPLACE TEMP TABLE record_values AS
SELECT id, f.field, f.value, MIN(item) AS place
FROM standardized, UNNEST([
  STRUCT('phone' AS field, phone AS value), STRUCT('customer_id', customer_id), STRUCT('address_code', address_code),
  STRUCT('address', address), STRUCT('postal_code', postal_code), STRUCT('prefecture', prefecture)
]) AS f
WHERE f.value IS NOT NULL
GROUP BY id, f.field, f.value;


-- 3. A name counts once, even if it is in two fields. If a person field and the company field hold the same name
--    as the company comparison reads it, without a legal form (v_legal_regex) once kana_fold is applied, or one of the
--    two begins the other (a column cut short), the name is one piece of evidence. So it is when one column is mapped
--    to both, or when an organization's record holds its name in the person columns with its legal form and in
--    its own column without. It is kept in the company field if that holds a written legal form, and in the
--    person fields otherwise, there the longer of the two (the company's if neither is), where person_name weighs it
--    by how many records hold it. batch_records holds each record of the batch once, from its first item, with each
--    name in its one field, its customer (its first customer ID, or its own ID if it has none) and its batch.
CREATE OR REPLACE TEMP TABLE batch_records AS
WITH read_as AS (
  SELECT *,
    NULLIF(TRANSLATE(REGEXP_REPLACE(full_name, v_legal_regex, ''), v_kana_fold_from, v_kana_fold_to), '') AS f,
    NULLIF(TRANSLATE(REGEXP_REPLACE(person_name, v_legal_regex, ''), v_kana_fold_from, v_kana_fold_to), '') AS p,
    NULLIF(TRANSLATE(REGEXP_REPLACE(company_name, v_legal_regex, ''), v_kana_fold_from, v_kana_fold_to), '') AS c
  FROM standardized WHERE item = 0
),
same AS (
  SELECT *,
    COALESCE(REGEXP_CONTAINS(company_name, v_legal_regex), FALSE) AS written,
    COALESCE(STARTS_WITH(f, c) OR STARTS_WITH(c, f), FALSE) AS same_full,
    COALESCE(STARTS_WITH(p, c) OR STARTS_WITH(c, p), FALSE) AS same_person
  FROM read_as
)
SELECT
  id, given_name, any_name, town_code, city, birth_date,
  IF(same_full AND written, NULL, full_name) AS full_name,
  IF(same_person AND written, NULL, IF(same_person AND LENGTH(c) >= LENGTH(p), company_name, person_name))
    AS person_name,
  IF((same_full OR same_person) AND NOT written, NULL, company_name) AS company_name,
  COALESCE('c' || first_customer_id, 'r' || id) AS customer, (SELECT batch FROM this_batch) AS batch
FROM same LEFT JOIN (SELECT id, MIN_BY(value, place) AS first_customer_id FROM record_values
                     WHERE field = 'customer_id' GROUP BY id) USING (id);


-- 4. A placeholder is a value held by so many records that it can't be one entity's, so it is no evidence. Every
--    placeholder is read as missing.
--    For person_name, company_name, address_code, address, phone and birth_date, a value is crowded if it reaches
--    the field's bar and at least v_crowd customers hold it. The bar is v_placeholder_min records, or v_spread times the
--    field's records per value if that is more. A crowded value is a placeholder if its own pairs outnumber the pairs
--    that all the field's uncrowded values make together. With n a value's records, C(n, 2) = n(n − 1)/2 its pairs,
--    and records / values the field's filled records over its distinct values:
--      placeholder ⇔ n ≥ max(v_placeholder_min, ⌈v_spread · records / values⌉) ∧ customers ≥ v_crowd
--                    ∧ C(n, 2) > Σ C(m, 2) over the field's uncrowded values, m each one's records
--    A customer ID is a placeholder if it reaches its field's bar, n ≥ max(…) alone. Its customers and pairs aren't
--    tested.
--    Blanking one field's placeholder changes no other field's record counts. A person_name placeholder also blanks
--    full_name, given_name and any_name, but those fields aren't counted. A record's customer is its customer ID as
--    read, or its own ID if it has none, and records keeps it (customer), so a customer ID blanked later counts as it
--    did. Every field's placeholders are then found at once, and section 5 blanks them as it writes the records.
--    The run's placeholders stay, and each keeps the batch that brought it and n, the records that hold it, this
--    batch's added. An update counts as a
--    build of the same records would: the run's records are stored with its placeholders blanked, so each run
--    placeholder counts by its n, in its field's records per value and pairs, and as crowded if it reaches the bar.
--    (Its customers only grow, so it holds as many as it did when found.) So a batch given twice changes nothing.
--    A run placeholder stays one even where a build of the run's records would no longer find it. With v_lookup, no
--    placeholder is found and no count changes.
--    A record counts once for each different value it holds of a field, so a dummy phone counts wherever a list holds
--    it.
CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.placeholders AS
-- counted holds each value of the run's records and the batch's, with its record's customer ('c' and 'r' keep a
-- customer ID and a record ID apart). The run's records were written with the run's placeholders already blanked; the
-- batch's are as read. Each step below names the one before it once or twice, as BigQuery computes a WITH again where
-- it is named.
WITH counted AS (
  SELECT f.field, f.value, customer
  FROM (SELECT person_name, company_name, birth_date, customer FROM `aig-sonpo-data-x.cif_dm_masked_data`.records WHERE NOT v_lookup
        UNION ALL SELECT person_name, company_name, birth_date, customer FROM batch_records),
    UNNEST([STRUCT('person_name' AS field, person_name AS value), STRUCT('company_name', company_name),
            STRUCT('birth_date', birth_date)]) AS f
  UNION ALL
  SELECT f.field, value, customer
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.records,
    UNNEST([STRUCT('phone' AS field, phones AS items), STRUCT('customer_id', customer_ids),
            STRUCT('address_code', address_codes), STRUCT('address', addresses)]) AS f, UNNEST(f.items) AS value
  WHERE NOT v_lookup
  UNION ALL
  SELECT v.field, v.value, batch_records.customer FROM record_values AS v JOIN batch_records USING (id)
  WHERE v.field IN ('phone', 'customer_id', 'address_code', 'address')
),
value_counts AS (  -- Each field's values, with their records (n) and customers.
  SELECT field, value, COUNT(*) AS n, COUNT(DISTINCT customer) AS customers
  FROM counted WHERE value IS NOT NULL GROUP BY field, value
),
-- valued holds every value and every run placeholder (held), n its records now: a run placeholder's before this
-- batch, and the batch's.
valued AS (
  SELECT COALESCE(v.field, k.field) AS field, COALESCE(v.value, k.value) AS value,
         IF(k.field IS NULL, v.n, k.n + IF(v_lookup, 0, COALESCE(v.n, 0))) AS n, v.customers,
         k.field IS NOT NULL AS held, k.batch
  FROM value_counts AS v FULL JOIN `aig-sonpo-data-x.cif_dm_masked_data`.placeholders AS k ON k.field = v.field AND k.value = v.value
),
-- Each field gets its bar (at_least), from its records per value, and the number of pairs that all its values make
-- together (all_pairs). A value held by n records makes n(n-1)/2 pairs.
field_bars AS (
  SELECT field, GREATEST(v_placeholder_min, CAST(CEIL(v_spread * SUM(n) / GREATEST(COUNT(*), 1)) AS INT64)) AS at_least,
         SUM(`aig-sonpo-data-x.cif_dm_masked_data`.pairs_of(n)) AS all_pairs
  FROM valued GROUP BY field
),
-- A value is crowded if it reaches the bar and enough customers hold it; a customer ID, or a run placeholder, needs
-- only the bar.
flagged AS (
  SELECT v.field, v.value, v.n, v.held, v.batch, b.all_pairs,
         v.n >= b.at_least AND (v.field = 'customer_id' OR v.held OR v.customers >= v_crowd) AS crowded
  FROM valued AS v JOIN field_bars AS b USING (field)
),
crowded_pairs AS (SELECT field, SUM(`aig-sonpo-data-x.cif_dm_masked_data`.pairs_of(n)) AS pairs FROM flagged WHERE crowded GROUP BY field)
-- Every run placeholder stays. A crowded value is a new placeholder if its own pairs outnumber those of all the
-- field's values that aren't crowded.
SELECT f.field, f.value, f.n, IF(f.held, f.batch, (SELECT batch FROM this_batch)) AS batch
FROM flagged AS f LEFT JOIN crowded_pairs AS p USING (field)
WHERE f.held
   OR (NOT v_lookup AND f.crowded AND (f.field = 'customer_id' OR `aig-sonpo-data-x.cif_dm_masked_data`.pairs_of(f.n) > f.all_pairs - p.pairs));

INSERT INTO `aig-sonpo-data-x.cif_dm_masked_data`.records
-- kept_values holds each record's values, less every placeholder. lists gathers them again, each field's as one list in
-- its order. It adds the copies of an address and the first three characters that the keys read, each once per record.
WITH kept_values AS (
  SELECT v.id, v.field, v.value, v.place
  FROM record_values AS v LEFT JOIN `aig-sonpo-data-x.cif_dm_masked_data`.placeholders AS p ON p.field = v.field AND p.value = v.value
  WHERE p.value IS NULL
),
address_copies AS (
  SELECT id, place,
    NULLIF(REGEXP_REPLACE(REPLACE(REGEXP_REPLACE(`aig-sonpo-data-x.cif_dm_masked_data`.trimmed(
      REGEXP_REPLACE(REGEXP_REPLACE(REGEXP_REPLACE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(value), r'(\d+)丁目', r'\1-'), r'(\d+)番地?', r'\1-'), r'(\d+)号', r'\1')),
      r'^(.*?[0-9][^ ]*) .*$', r'\1'), ' ', ''), v_prefecture_regex, ''), '') AS value
  FROM kept_values WHERE field = 'address'
),
lists AS (
  SELECT id,
    ARRAY_AGG(IF(field = 'phone', value, NULL) IGNORE NULLS ORDER BY place) AS phones,
    ARRAY_AGG(IF(field = 'customer_id', value, NULL) IGNORE NULLS ORDER BY place) AS customer_ids,
    ARRAY_AGG(IF(field = 'address_code', value, NULL) IGNORE NULLS ORDER BY place) AS address_codes,
    ARRAY_AGG(IF(field = 'address', value, NULL) IGNORE NULLS ORDER BY place) AS addresses,
    ARRAY_AGG(IF(field = 'postal_code', value, NULL) IGNORE NULLS ORDER BY place) AS postal_codes,
    ARRAY_AGG(IF(field = 'prefecture', value, NULL) IGNORE NULLS ORDER BY place) AS prefectures,
    ARRAY_AGG(IF(field = 'address__address', value, NULL) IGNORE NULLS ORDER BY place) AS addresses__address,
    ARRAY_AGG(IF(field = 'address__address_first3', value, NULL) IGNORE NULLS ORDER BY place)
      AS addresses__address_first3
  FROM (
    SELECT id, field, value, place FROM kept_values
    UNION ALL SELECT id, 'address__address', value, MIN(place) FROM address_copies GROUP BY id, value
    UNION ALL SELECT id, 'address__address_first3', SUBSTR(value, 1, 3), MIN(place) FROM address_copies
              GROUP BY id, SUBSTR(value, 1, 3)
  )
  GROUP BY id
),
-- marked holds the batch's records and the run's records made again, with their fields but not yet their copies:
-- person_placeholder is TRUE if a record's person_name is a placeholder, and company_placeholder if its
-- company_name is.
marked AS (
  SELECT *,
    person_name IN (SELECT value FROM `aig-sonpo-data-x.cif_dm_masked_data`.placeholders WHERE field = 'person_name') AS person_placeholder,
    company_name IN (SELECT value FROM `aig-sonpo-data-x.cif_dm_masked_data`.placeholders WHERE field = 'company_name') AS company_placeholder
  FROM batch_records
),
-- Every placeholder is read as missing. A person_name placeholder also blanks full_name, given_name and any_name,
-- since those fields come from the same columns. A company_name placeholder blanks any_name only where the record
-- has no person_name, as any_name is the person's name where there is one (mapping.sql).
blanked AS (
  SELECT * EXCEPT (person_placeholder, company_placeholder) REPLACE (
    IF(person_placeholder, NULL, full_name) AS full_name,
    IF(person_placeholder, NULL, given_name) AS given_name,
    IF(person_placeholder OR (company_placeholder AND person_name IS NULL), NULL, any_name) AS any_name,
    IF(person_placeholder, NULL, person_name) AS person_name,
    IF(company_placeholder, NULL, company_name) AS company_name,
    IF(birth_date IN (SELECT value FROM `aig-sonpo-data-x.cif_dm_masked_data`.placeholders WHERE field = 'birth_date'), NULL, birth_date) AS birth_date)
  FROM marked
),
copies AS (
  SELECT
    *,
    NULLIF(TRANSLATE(person_name, v_kana_fold_from, v_kana_fold_to), '') AS person_name__kana_fold,
    NULLIF(TRANSLATE(REGEXP_REPLACE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(company_name), v_legal_regex, ''), v_kana_fold_from, v_kana_fold_to), '')
      AS company_name__nfkc_strip_legal_form_kana_fold,
    NULLIF(TRANSLATE(given_name, v_kana_fold_from, v_kana_fold_to), '') AS given_name__kana_fold
  FROM blanked
),
readings AS (
  SELECT
    *,
    NULLIF(REGEXP_REPLACE(REGEXP_REPLACE(person_name__kana_fold, r'([オコソトノホモヨロ])[ウオ]', r'\1ウ'),
                          r'([エケセテネヘメレ])[イエ]', r'\1イ'), '') AS person_name__kana_fold_long_vowel,
    -- one_byte is the copy that the letters below and near_name read. It is NULL unless the name is katakana alone.
    -- Each katakana becomes a one-byte character of its own (v_one_byte), so DuckDB's own distance, which counts bytes,
    -- compares it character by character. BigQuery's JavaScript functions give the copy the same distance.
    IF(REGEXP_CONTAINS(person_name__kana_fold, r'^[\x{30a0}-\x{30ff}]+$'), TRANSLATE(person_name__kana_fold, v_katakana_block, v_one_byte), NULL)
      AS person_name__kana_fold_one_byte
  FROM copies
),
lettered AS (
  -- letters is the set of katakana a name holds, as two bit masks over its one-byte copy's codes. lo covers codes
  -- 1–63, and hi covers codes 64–96. One pass over the name makes both. name_jw_most (functions.sql) bounds the
  -- Jaro–Winkler of two names with them.
  SELECT *, (SELECT STRUCT(COALESCE(BIT_OR(IF(UNICODE(c) < 64, CAST(1 AS INT64) << (UNICODE(c) - 1), 0)), 0) AS lo,
                           COALESCE(BIT_OR(IF(UNICODE(c) >= 64, CAST(1 AS INT64) << (UNICODE(c) - 64), 0)), 0) AS hi)
             FROM UNNEST(SPLIT(person_name__kana_fold_one_byte, '')) AS c) AS letters
  FROM readings
)
-- A field of several values has its first beside the list, for people to read.
SELECT
  id, given_name, any_name, `aig-sonpo-data-x.cif_dm_masked_data`.first_item(addresses) AS address, `aig-sonpo-data-x.cif_dm_masked_data`.first_item(address_codes) AS address_code,
  `aig-sonpo-data-x.cif_dm_masked_data`.first_item(postal_codes) AS postal_code, `aig-sonpo-data-x.cif_dm_masked_data`.first_item(prefectures) AS prefecture, town_code, city,
  `aig-sonpo-data-x.cif_dm_masked_data`.first_item(phones) AS phone, `aig-sonpo-data-x.cif_dm_masked_data`.first_item(customer_ids) AS customer_id, birth_date,
  full_name, person_name, company_name,
  COALESCE(phones, ARRAY<STRING>[]) AS phones, COALESCE(customer_ids, ARRAY<STRING>[]) AS customer_ids,
  COALESCE(address_codes, ARRAY<STRING>[]) AS address_codes, COALESCE(addresses, ARRAY<STRING>[]) AS addresses,
  COALESCE(postal_codes, ARRAY<STRING>[]) AS postal_codes, COALESCE(prefectures, ARRAY<STRING>[]) AS prefectures,
  COALESCE(addresses__address, ARRAY<STRING>[]) AS addresses__address,
  COALESCE(addresses__address_first3, ARRAY<STRING>[]) AS addresses__address_first3,
  person_name__kana_fold, company_name__nfkc_strip_legal_form_kana_fold,
  given_name__kana_fold, person_name__kana_fold_long_vowel,
  person_name__kana_fold_one_byte,
  NULLIF(SUBSTR(person_name__kana_fold_long_vowel, -3), '') AS person_name__kana_fold_long_vowel_last3,
  IF(person_name__kana_fold_one_byte IS NULL, NULL, letters.lo) AS person_name__kana_fold_letters_lo,
  IF(person_name__kana_fold_one_byte IS NULL, NULL, letters.hi) AS person_name__kana_fold_letters_hi,
  customer, batch
FROM lettered LEFT JOIN lists USING (id);
-- Stage 2 (fit) learns the model that weighs a pair, Fellegi–Sunter as Splink 5.0 fits it. It learns from counts made
-- on a sample of a fixed size, so its cost doesn't grow with the file. λ comes from the file's pairs equal on a name
-- and a birth date, or a name and a phone, beyond chance; m from EM's pairs; and u from pairs counted exactly or
-- sampled. u is counted again on the file to be scored, because the scores use the file's u. The sample and the file
-- are the two scopes. fit_model (fit_model.py, a Python function on both engines) learns the model from the
-- counts. Every count is an exact integer. The comparisons are functions.sql's. O(n + P_em·K) on the sample of n
-- records, P_em the pairs EM learns from, and O(N + max_pairs·K) for λ and u on the file of N.
--
-- A build runs this stage; an update doesn't, and scores with the model the build left. A build given a model
-- (v_refit false: scripts/benchmark.py's, fitted on another file) draws no sample and runs no EM, and measures that
-- model's u on its records.
--
-- v_refit acts on the data, not by skipping a statement (no statement here has a `-- when:` line). With v_refit false,
-- fit_sample is empty, so the sample's counts and EM's pairs are empty too, and fit_model keeps the model given.
--
-- Reads: records.
-- Values: v_fit_records, v_seed, v_fit_u_max_pairs, v_u_max_pairs and v_settings come from config.toml [fit]. v_fit_records
-- is the sample's size, in records. v_seed seeds the hash that draws u's sampled pairs. v_fit_u_max_pairs and
-- v_u_max_pairs are about how many pairs u samples on the sample and on the file. v_settings is all of [fit] as JSON,
-- for fit_model.
-- v_refit is false for a build given a model, which learns none. v_given_fit is that model, or an empty text.
-- Writes:
--   compared     a view of the columns that the fit and the scores read of a record
--   model        each level's m and u as fitted on the sample, its file_m and file_u on the file, and its bits,
--                log2(file_m / file_u), which a score adds
--   fit          λ (probability), the sample's size, the file's size, prior_bits (the prior in bits at the file's
--                size), the notes the report reads, and fitted (fit_model's whole answer)
-- Every other result is the stage's own, read by no later stage. A temporary table holds what later statements read
-- or name more than once, as BigQuery may make a WITH again each time it is named. Any other result is a WITH, or a
-- temporary table that the deploy makes one (procedures.py's folded_in).


-- 1. compared holds the columns that the comparisons, λ and EM's keys read. Only these columns
--    are read, so only these are billed. The sample takes groups whole, in the order of their hash, until it holds
--    v_fit_records records, and cuts the last group by its records' hash. A record's group is its postal area, else
--    (no postal code) its folded name, else its company's. So a household's records stay together, and a person's
--    where postal codes are rare, but in that last group, and a smaller sample is part of a bigger one.
CREATE OR REPLACE VIEW `aig-sonpo-data-x.cif_dm_masked_data`.compared AS
SELECT
  id, person_name, full_name, given_name__kana_fold, person_name__kana_fold, person_name__kana_fold_long_vowel,
  person_name__kana_fold_one_byte, person_name__kana_fold_letters_lo, person_name__kana_fold_letters_hi,
  company_name, company_name__nfkc_strip_legal_form_kana_fold, address_codes, addresses__address, postal_codes, phones,
  customer_ids, birth_date
FROM `aig-sonpo-data-x.cif_dm_masked_data`.records;

-- A build given a model (v_refit false) learns none, so its sample is empty.
CREATE OR REPLACE TEMP TABLE fit_sample AS
SELECT compared.* FROM `aig-sonpo-data-x.cif_dm_masked_data`.compared
JOIN (SELECT id FROM `aig-sonpo-data-x.cif_dm_masked_data`.records WHERE v_refit
      ORDER BY `aig-sonpo-data-x.cif_dm_masked_data`.er_hash(COALESCE(SUBSTR(postal_code, 1, 3), person_name__kana_fold,
                                company_name__nfkc_strip_legal_form_kana_fold)), `aig-sonpo-data-x.cif_dm_masked_data`.er_hash(id)
      LIMIT 125000)
  USING (id);

-- 2c. u_one_edit counts the one-edit level ('one digit off') that follows equality for phone, cif and birth. It counts
--     by keys made from each distinct value (u_values), never pair by pair. A key's values are held by n records each.
--     - changed: two values of one length that differ by one substitution share exactly one key, the value without its
--       i-th character, together with i. The key makes ((Σn)² − Σn²) / 2 pairs of records whose values differ.
--     - swapped: for cif and birth, Damerau–Levenshtein also counts two swapped neighbours as one edit. Two such
--       values share exactly one key, the value with its i-th and (i+1)-th characters put in order, together with i. It
--       makes as many pairs as a changed key.
--     - shorter: a value one character longer than another is one deletion away from it. So the longer value's key is
--       itself less one character, and the shorter value's key is itself (whole). The key makes the longer values'
--       records times the shorter value's. Phone's Hamming distance pads the shorter value at its end, so a phone
--       loses only its last character. Deleting any character of a run of equal characters gives the same value, so a
--       run is deleted from once. A value is deleted from only if some value is one character shorter (longer_by_one).
--     A record that holds two such values itself is no pair, so own_pairs takes those records away.
CREATE OR REPLACE TEMP TABLE u_values AS
WITH u_records AS (SELECT 'sample' AS scope, * FROM fit_sample UNION ALL SELECT 'file', * FROM `aig-sonpo-data-x.cif_dm_masked_data`.compared)
SELECT scope, f.comparison, x, COUNT(*) AS n, LENGTH(x) AS len
FROM u_records, UNNEST([STRUCT('phone' AS comparison, phones AS items), STRUCT('cif', customer_ids),
                        STRUCT('birth', [birth_date])]) AS f, UNNEST(f.items) AS x
WHERE x IS NOT NULL GROUP BY scope, f.comparison, x;

-- u_counts holds the three counts together: a row per count, of its kind.
CREATE OR REPLACE TEMP TABLE u_counts AS
WITH
u_one_edit AS (
WITH changed AS (
  SELECT scope, comparison, SUM(DIV(s * s - ss, 2)) AS pairs
  FROM (SELECT scope, comparison, SUM(n) AS s, SUM(n * n) AS ss FROM u_values, UNNEST(GENERATE_ARRAY(1, len)) AS i
        GROUP BY scope, comparison, len, i, SUBSTR(x, 1, i - 1) || SUBSTR(x, i + 1))
  GROUP BY scope, comparison
),
swapped AS (
  SELECT scope, comparison, SUM(DIV(s * s - ss, 2)) AS pairs
  FROM (SELECT scope, comparison, SUM(n) AS s, SUM(n * n) AS ss FROM u_values, UNNEST(GENERATE_ARRAY(1, len)) AS i
        WHERE comparison IN ('cif', 'birth') AND i < len AND SUBSTR(x, i, 1) <> SUBSTR(x, i + 1, 1)
        GROUP BY scope, comparison, len, i,
                 SUBSTR(x, 1, i - 1) || LEAST(SUBSTR(x, i, 1), SUBSTR(x, i + 1, 1))
                 || GREATEST(SUBSTR(x, i, 1), SUBSTR(x, i + 1, 1)) || SUBSTR(x, i + 2))
  GROUP BY scope, comparison
),
longer_by_one AS (SELECT DISTINCT scope, comparison, len + 1 AS len FROM u_values),
shorter AS (
  SELECT scope, comparison, SUM(n * whole_n) AS pairs
  FROM (
    SELECT scope, comparison, SUM(IF(whole, 0, n)) AS n, SUM(IF(whole, n, 0)) AS whole_n
    FROM (
      SELECT scope, comparison, SUBSTR(x, 1, i - 1) || SUBSTR(x, i + 1) AS key, n, FALSE AS whole
      FROM (SELECT v.* FROM u_values AS v JOIN longer_by_one USING (scope, comparison, len)),
        UNNEST(GENERATE_ARRAY(1, len)) AS i
      WHERE IF(comparison = 'phone', i = len, i = 1 OR SUBSTR(x, i - 1, 1) <> SUBSTR(x, i, 1))
      UNION ALL
      SELECT scope, comparison, x, n, TRUE FROM u_values
    )
    GROUP BY scope, comparison, key
  )
  GROUP BY scope, comparison
),
own_pairs AS (  -- two such values in one record
  SELECT scope, f.comparison, COUNT(*) AS pairs
  FROM (SELECT 'sample' AS scope, * FROM fit_sample UNION ALL SELECT 'file', * FROM `aig-sonpo-data-x.cif_dm_masked_data`.compared),
    UNNEST([STRUCT('phone' AS comparison, phones AS items), STRUCT('cif', customer_ids)]) AS f,
    UNNEST(f.items) AS a, UNNEST(f.items) AS b
  WHERE a < b AND CASE WHEN NOT `aig-sonpo-data-x.cif_dm_masked_data`.may_be_one_edit(a, b) THEN FALSE
                       WHEN f.comparison = 'phone' THEN `aig-sonpo-data-x.cif_dm_masked_data`.cl_hamming_cut(a, b, 1) <= 1
                       ELSE `aig-sonpo-data-x.cif_dm_masked_data`.cl_damerau_levenshtein_cut(a, b, 1) <= 1 END
  GROUP BY scope, f.comparison
)
SELECT v.scope, v.comparison,
       COALESCE(c.pairs, 0) + COALESCE(sw.pairs, 0) + COALESCE(sh.pairs, 0) - COALESCE(w.pairs, 0) AS pairs
FROM (SELECT DISTINCT scope, comparison FROM u_values) AS v
LEFT JOIN changed AS c USING (scope, comparison) LEFT JOIN swapped AS sw USING (scope, comparison)
LEFT JOIN shorter AS sh USING (scope, comparison) LEFT JOIN own_pairs AS w USING (scope, comparison)
),
-- 2b. u_counted counts each comparison's equality levels, up to its first fuzzy level. The pairs equal on a column,
--     both filled, number Σ n(n−1)/2, with n the number of records that hold each value (equal_on, sums). A level that
--     follows others counts only the pairs equal on it and on no level before it (terms: sign adds or takes away a
--     sum). A name's fold is made from the name, and its reading from the fold. So the pairs equal on the name are
--     among those equal on the fold, and these among those equal on the reading. Address's 'same address' level counts
--     the pairs equal on the address code or on the address, so it takes away those equal on both.
--     A record counts at each value it holds, so a pair that shares several values of a field is counted several
--     times. Both of its records then hold several. counted_again joins those records alone, and takes the extra
--     counts away. A pair that shares c codes and a addresses is counted c + a - c·a times, and any other field's c
--     times.
--     shortcut: a value that v_oversized of those records or more hold is left out of counted_again, so its pairs may
--     stay counted twice.
u_counted AS (
WITH u_records AS (SELECT 'sample' AS scope, * FROM fit_sample UNION ALL SELECT 'file', * FROM `aig-sonpo-data-x.cif_dm_masked_data`.compared),
held AS (  -- each value that a record holds
  SELECT scope, 'name' AS equal_on, person_name AS value FROM u_records
  UNION ALL SELECT scope, 'fold', person_name__kana_fold FROM u_records
  UNION ALL SELECT scope, 'reading', person_name__kana_fold_long_vowel FROM u_records
  UNION ALL SELECT scope, 'company', company_name__nfkc_strip_legal_form_kana_fold FROM u_records
  UNION ALL SELECT scope, 'birth', birth_date FROM u_records
  UNION ALL SELECT scope, 'code', code FROM u_records, UNNEST(address_codes) AS code
  UNION ALL SELECT scope, 'address', address FROM u_records, UNNEST(addresses__address) AS address
  UNION ALL SELECT scope, 'code and address', code || CHR(31) || address
            FROM u_records, UNNEST(address_codes) AS code, UNNEST(addresses__address) AS address
  UNION ALL SELECT scope, 'phone', phone FROM u_records, UNNEST(phones) AS phone
  UNION ALL SELECT scope, 'cif', cif FROM u_records, UNNEST(customer_ids) AS cif
),
sums AS (
  SELECT scope, equal_on, SUM(`aig-sonpo-data-x.cif_dm_masked_data`.pairs_of(n)) AS pairs
  FROM (SELECT scope, equal_on, value, COUNT(*) AS n FROM held WHERE value IS NOT NULL GROUP BY scope, equal_on, value)
  GROUP BY scope, equal_on
),
terms AS (
  SELECT * FROM UNNEST([
    STRUCT('name' AS comparison, 'exact' AS label, 'name' AS equal_on, 1 AS sign),
    STRUCT('name', 'fold exact', 'fold', 1), STRUCT('name', 'fold exact', 'name', -1),
    STRUCT('name', 'same reading', 'reading', 1), STRUCT('name', 'same reading', 'fold', -1),
    STRUCT('company', 'exact', 'company', 1),
    STRUCT('address', 'same address', 'code', 1), STRUCT('address', 'same address', 'address', 1),
    STRUCT('address', 'same address', 'code and address', -1),
    STRUCT('phone', 'exact', 'phone', 1), STRUCT('cif', 'exact', 'cif', 1), STRUCT('birth', 'exact', 'birth', 1)
  ])
),
several AS (  -- the values of the records that hold several
  SELECT scope, f.comparison, f.label, f.equal_on, value, id
  FROM u_records, UNNEST([
    STRUCT('address' AS comparison, 'same address' AS label, 'code' AS equal_on, address_codes AS items,
           ARRAY_LENGTH(address_codes) > 1 OR ARRAY_LENGTH(addresses__address) > 1 AS several),
    STRUCT('address', 'same address', 'address', addresses__address,
           ARRAY_LENGTH(address_codes) > 1 OR ARRAY_LENGTH(addresses__address) > 1),
    STRUCT('phone', 'exact', 'phone', phones, ARRAY_LENGTH(phones) > 1),
    STRUCT('cif', 'exact', 'cif', customer_ids, ARRAY_LENGTH(customer_ids) > 1)
  ]) AS f, UNNEST(f.items) AS value
  WHERE f.several
  QUALIFY COUNT(*) OVER (PARTITION BY scope, f.comparison, f.equal_on, value) < v_oversized
),
counted_again AS (
  SELECT scope, comparison, label, SUM(first_kind + second_kind - first_kind * second_kind - 1) AS pairs
  FROM (
    SELECT a.scope, a.comparison, a.label, SUM(IF(a.equal_on = 'address', 0, 1)) AS first_kind,
           SUM(IF(a.equal_on = 'address', 1, 0)) AS second_kind
    FROM several AS a JOIN several AS b
      ON b.scope = a.scope AND b.comparison = a.comparison AND b.equal_on = a.equal_on AND b.value = a.value
         AND a.id < b.id
    GROUP BY a.scope, a.comparison, a.label, a.id, b.id
  )
  GROUP BY scope, comparison, label
)
SELECT scope, comparison, label, SUM(pairs) AS pairs
FROM (SELECT scope, comparison, label, sign * pairs AS pairs FROM sums JOIN terms USING (equal_on)
      UNION ALL SELECT scope, comparison, label, -pairs FROM counted_again)
GROUP BY scope, comparison, label
),
-- 2. u is how often two different entities land in a level. It is counted on the sample, which the model is
--    learned with, and on the file, which the scores use. The two differ because in a bigger file, a field whose
--    values grow with the file agrees by chance less often. A comparison's equality levels before its first fuzzy
--    level are counted exactly, from how many records hold each value, never pair by pair. So is the one-edit level
--    that follows equality for phone, cif and birth. A sample of pairs would miss an agreement rarer than one pair
--    in a billion. The other levels' u comes from a random sample of about max_pairs pairs, drawn as Splink draws it.
--    Each count reads u_records, the two scopes' records, as a WITH of its own: it costs what a view would, and a
--    view can't read the temporary fit_sample.


-- 2a. u_outside counts each comparison's pairs outside its missing level, and each u is a share of these pairs. A pair
--     is missing if each of the comparison's columns is empty on at least one side. A record's mask has a bit for each
--     of the comparison's columns it fills, so two records make a missing pair if their masks share no bit. u_outside
--     is every pair less the missing ones.
u_outside AS (
WITH u_records AS (SELECT 'sample' AS scope, * FROM fit_sample UNION ALL SELECT 'file', * FROM `aig-sonpo-data-x.cif_dm_masked_data`.compared),
masks AS (
  SELECT scope, f.comparison, f.mask, COUNT(*) AS n
  FROM u_records, UNNEST([
    STRUCT('name' AS comparison, IF(person_name IS NULL, 0, 1) AS mask),
    STRUCT('company', IF(company_name__nfkc_strip_legal_form_kana_fold IS NULL, 0, 1)),
    STRUCT('address', IF(ARRAY_LENGTH(address_codes) = 0, 0, 1) + IF(ARRAY_LENGTH(addresses__address) = 0, 0, 2)
                      + IF(ARRAY_LENGTH(postal_codes) = 0, 0, 4)),
    STRUCT('phone', IF(ARRAY_LENGTH(phones) = 0, 0, 1)),
    STRUCT('cif', IF(ARRAY_LENGTH(customer_ids) = 0, 0, 1)),
    STRUCT('birth', IF(birth_date IS NULL, 0, 1))
  ]) AS f
  GROUP BY scope, f.comparison, f.mask
),
missing AS (
  SELECT a.scope, a.comparison, SUM(IF(a.mask = b.mask, `aig-sonpo-data-x.cif_dm_masked_data`.pairs_of(a.n), a.n * b.n)) AS pairs
  FROM masks AS a JOIN masks AS b
    ON a.scope = b.scope AND a.comparison = b.comparison AND a.mask <= b.mask AND (a.mask & b.mask) = 0
  GROUP BY a.scope, a.comparison
)
SELECT c.scope, c.comparison, c.pairs - COALESCE(missing.pairs, 0) AS pairs
FROM (SELECT scope, comparison, `aig-sonpo-data-x.cif_dm_masked_data`.pairs_of(SUM(n)) AS pairs FROM masks GROUP BY scope, comparison) AS c
LEFT JOIN missing USING (scope, comparison)
)
SELECT 'outside' AS kind, scope, comparison, CAST(NULL AS STRING) AS label, pairs FROM u_outside
UNION ALL SELECT 'counted', scope, comparison, label, pairs FROM u_counted
UNION ALL SELECT 'one_edit', scope, comparison, 'one digit off', pairs FROM u_one_edit;

-- Each scope draws the share k / n of its n records, as Splink does, and all its records if the share is 1 or more.
-- A record is drawn if its hash, read in billionths (MOD 1,000,000,000), falls under the share, so a share is drawn
-- to the nearest billionth, and at least one billionth.
CREATE OR REPLACE TEMP TABLE u_drawn AS
WITH u_records AS (SELECT 'sample' AS scope, * FROM fit_sample UNION ALL SELECT 'file', * FROM `aig-sonpo-data-x.cif_dm_masked_data`.compared),
shares AS (
  SELECT 'sample' AS scope, `aig-sonpo-data-x.cif_dm_masked_data`.records_for_pairs(v_fit_u_max_pairs) / GREATEST((SELECT COUNT(*) FROM fit_sample), 1) AS share
  UNION ALL
  SELECT 'file', `aig-sonpo-data-x.cif_dm_masked_data`.records_for_pairs(v_u_max_pairs) / GREATEST((SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.records), 1)
)
SELECT u_records.* FROM u_records JOIN shares USING (scope)
WHERE share >= 1 OR MOD(`aig-sonpo-data-x.cif_dm_masked_data`.er_hash(id || '_' || v_seed), 1000000000) < GREATEST(1, ROUND(share * 1000000000));

-- 3. fit_model learns the model. It takes counts, settings (v_settings) and v_given_fit (the model that a build was
--    given, which fit_model keeps, or an empty text), and returns the model as one JSON text. counts is one JSON text
--    of:
--      levels    the levels (a WITH below)            outside, counted, one_edit   u_counts' rows of that kind (2a-2c)
--      prior     λ's counts (fit_prior, below)        sampled                      u_sampled (2d)
--      patterns  EM's patterns (em_patterns, below)   filled                       u_filled (below)
--    What only fit_model reads is a WITH of this statement, each read once. The answer holds each level's m and u
--    as fitted on the sample, its file_m and file_u on the file, and its bits from those, which the scores add. fit
--    keeps the answer whole (fitted), and model gives each level a row. BigQuery may call a function again wherever its
--    answer is named, but it computes an aggregate once. So fit takes its columns from an aggregate of the one answer.
CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.fit AS
WITH
-- u_sampled counts the sampled pairs at each level (gamma). A comparison that is sampled has a row at level -1 with no
-- pairs, whatever its pairs reach, so that fit_model knows that it was. Each pattern of levels is counted as the pairs
-- are made, so no pair is stored, and one pass over the pairs serves every comparison.
-- drawn_pairs groups the pairs' IDs before they are compared, so that the comparisons are spread over many workers.
-- u_drawn holds a few thousand records, so BigQuery would otherwise make and compare all its pairs on one worker.
u_sampled AS (
WITH sampled AS (  -- the comparisons sampled in each scope
  SELECT o.scope, o.comparison
  FROM (SELECT * FROM u_counts WHERE kind = 'outside') AS o
  LEFT JOIN (SELECT scope, comparison, LOGICAL_AND(pairs > 0) AS each_held, SUM(pairs) AS pairs,
                    LOGICAL_OR(kind = 'one_edit') AS one_edit
             FROM u_counts WHERE kind <> 'outside' GROUP BY scope, comparison) AS c USING (scope, comparison)
  WHERE NOT COALESCE(o.comparison IN ('phone', 'cif', 'birth') AND c.each_held AND c.one_edit AND c.pairs < o.pairs,
                     FALSE)
),
asked AS (  -- phone, cif and birth are sampled only at times
  SELECT scope, LOGICAL_OR(comparison = 'phone') AS phone, LOGICAL_OR(comparison = 'cif') AS cif,
         LOGICAL_OR(comparison = 'birth') AS birth
  FROM sampled GROUP BY scope
),
drawn_pairs AS (
  SELECT x.scope, x.id AS l, y.id AS r
  FROM u_drawn AS x JOIN u_drawn AS y ON x.scope = y.scope AND x.id < y.id
  GROUP BY x.scope, x.id, y.id
),
paired AS (  -- a pair keeps its two records whole, and name_score runs once a pair for name_level
  SELECT p.scope, x, y, `aig-sonpo-data-x.cif_dm_masked_data`.name_score(x, y) AS s_name
  FROM drawn_pairs AS p JOIN u_drawn AS x ON x.scope = p.scope AND x.id = p.l
  JOIN u_drawn AS y ON y.scope = p.scope AND y.id = p.r
),
patterns AS (
  SELECT scope, name, company, address, phone, cif, birth, COUNT(*) AS pairs
  FROM (  -- a subquery, so that the GROUP BY's phone, cif and birth name the levels, not asked's columns of those names
    SELECT
      p.scope, `aig-sonpo-data-x.cif_dm_masked_data`.name_level(p.x, p.y, p.s_name) AS name, `aig-sonpo-data-x.cif_dm_masked_data`.gamma_company(p.x, p.y) AS company,
      `aig-sonpo-data-x.cif_dm_masked_data`.gamma_address(p.x, p.y) AS address, IF(asked.phone, `aig-sonpo-data-x.cif_dm_masked_data`.gamma_phone(p.x, p.y), NULL) AS phone,
      IF(asked.cif, `aig-sonpo-data-x.cif_dm_masked_data`.gamma_cif(p.x, p.y), NULL) AS cif, IF(asked.birth, `aig-sonpo-data-x.cif_dm_masked_data`.gamma_birth(p.x, p.y), NULL) AS birth
    FROM paired AS p JOIN asked ON asked.scope = p.scope
  )
  GROUP BY scope, name, company, address, phone, cif, birth
)
SELECT scope, f.comparison, f.gamma, SUM(pairs) AS pairs
FROM patterns, UNNEST([STRUCT('name' AS comparison, name AS gamma), STRUCT('company', company),
                       STRUCT('address', address), STRUCT('phone', phone), STRUCT('cif', cif),
                       STRUCT('birth', birth)]) AS f
WHERE f.gamma >= 0 GROUP BY scope, f.comparison, f.gamma
UNION ALL SELECT scope, comparison, -1, 0 FROM sampled
),
-- levels lists each comparison's levels, numbered as functions.sql's section 2 numbers them, with what the fit
-- reads of a level. agreement is exact (an equality alone), fuzzy (a distance or a similarity) or else.
-- position is the comparison's place in the model.
levels AS (
  SELECT * FROM UNNEST([
    STRUCT(1 AS position, 'name' AS comparison, 6 AS gamma, 'exact' AS label, 'exact' AS agreement),
    STRUCT(1, 'name', 5, 'fold exact', 'exact'),
    STRUCT(1, 'name', 4, 'same reading', 'exact'),
    STRUCT(1, 'name', 3, 'fold JW high', 'fuzzy'),
    STRUCT(1, 'name', 2, 'given name', 'exact'),
    STRUCT(1, 'name', 1, 'fold JW low', 'fuzzy'),
    STRUCT(1, 'name', 0, 'else', 'else'),
    STRUCT(2, 'company', 2, 'exact', 'exact'),
    STRUCT(2, 'company', 1, 'JW low', 'fuzzy'),
    STRUCT(2, 'company', 0, 'else', 'else'),
    STRUCT(3, 'address', 3, 'same address', 'exact'),
    STRUCT(3, 'address', 2, 'address close', 'fuzzy'),
    STRUCT(3, 'address', 1, 'same postal', 'exact'),
    STRUCT(3, 'address', 0, 'else', 'else'),
    STRUCT(4, 'phone', 2, 'exact', 'exact'),
    STRUCT(4, 'phone', 1, 'one digit off', 'fuzzy'),
    STRUCT(4, 'phone', 0, 'else', 'else'),
    STRUCT(5, 'cif', 2, 'exact', 'exact'),
    STRUCT(5, 'cif', 1, 'one digit off', 'fuzzy'),
    STRUCT(5, 'cif', 0, 'else', 'else'),
    STRUCT(6, 'birth', 2, 'exact', 'exact'),
    STRUCT(6, 'birth', 1, 'one digit off', 'fuzzy'),
    STRUCT(6, 'birth', 0, 'else', 'else')
  ])
),
-- λ is how likely two random records are one entity. fit_model estimates it from anchors, counted on the file whole:
-- the person's name with the birth date, and with the phone. For each, the pairs equal on both (…_pairs), among the
-- pairs of the records that fill both (…_anchored). Two different people rarely share both, so the pairs beyond what
-- chance gives (each level's u) are matches, and λ is those matches over the share m of matches that agree on both.
-- No constant measured on other data enters it: a file whose customer IDs join more or fewer of its matches gives
-- the same λ. A build given a model (v_refit false) learns none, so it counts nothing.
-- phone_anchors holds each name and phone of a record. A pair that shares a name and several phones counts once: both
-- its records hold several phones, so the pairs among those alone tell how often it was counted.
phone_anchors AS (
  SELECT person_name, phone, id, ARRAY_LENGTH(phones) > 1 AS several
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.compared, UNNEST(phones) AS phone WHERE v_refit AND person_name IS NOT NULL
),
fit_prior AS (
  SELECT
    (SELECT COUNT(*) FROM fit_sample) AS records,
    (SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.compared WHERE v_refit) AS file_records,
    (SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.compared WHERE v_refit AND person_name IS NOT NULL AND birth_date IS NOT NULL)
      AS birth_anchored,
    (SELECT COALESCE(SUM(`aig-sonpo-data-x.cif_dm_masked_data`.pairs_of(n)), 0) FROM (SELECT COUNT(*) AS n FROM `aig-sonpo-data-x.cif_dm_masked_data`.compared
       WHERE v_refit AND person_name IS NOT NULL AND birth_date IS NOT NULL GROUP BY person_name, birth_date))
      AS birth_pairs,
    (SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.compared WHERE v_refit AND person_name IS NOT NULL AND ARRAY_LENGTH(phones) > 0)
      AS phone_anchored,
    (SELECT COALESCE(SUM(`aig-sonpo-data-x.cif_dm_masked_data`.pairs_of(n)), 0) FROM (SELECT COUNT(*) AS n FROM phone_anchors GROUP BY person_name, phone))
    - (SELECT COALESCE(SUM(shared - 1), 0)
       FROM (SELECT COUNT(*) AS shared
             FROM phone_anchors AS a JOIN phone_anchors AS b
               ON b.person_name = a.person_name AND b.phone = a.phone AND a.id < b.id
             WHERE a.several AND b.several GROUP BY a.id, b.id)) AS phone_pairs
),
-- EM learns in sessions, one for each field it pairs records by ([fit] em_sessions): the sample's pairs that share
-- a phone, an address, a birth date or a name, and those that share two of the name, the phone and the birth date.
-- People of one home share a phone and an address too, so EM takes some of them for matches, and learns that matches
-- often differ in their names. Hardly two people share two of those three, so these pairs are sure.
-- Each pattern of levels is stored once, with its count of pairs. A session can't learn the comparisons that its field
-- chose the pairs by, as every pair agrees on them, so those are NULL in its session. em_values leaves out a value that
-- v_oversized sampled records or more hold, as a key's block of that size is no one entity's. So a session learns from
-- fewer than v_fit_records · v_oversized / 2 pairs, however common a name or a birth date is.
em_values AS (
  SELECT f.session, value, x.id
  FROM fit_sample AS x,
    UNNEST([STRUCT('phone' AS session, x.phones AS items), STRUCT('address', x.addresses__address),
            STRUCT('birth', [x.birth_date]), STRUCT('name', [x.person_name]),
            STRUCT('name_birth', [x.person_name || CHR(31) || x.birth_date]),
            STRUCT('name_phone', ARRAY(SELECT x.person_name || CHR(31) || p FROM UNNEST(x.phones) AS p)),
            STRUCT('phone_birth', ARRAY(SELECT p || CHR(31) || x.birth_date FROM UNNEST(x.phones) AS p))
           ]) AS f, UNNEST(f.items) AS value
  WHERE value IS NOT NULL
  QUALIFY COUNT(*) OVER (PARTITION BY f.session, value) < v_oversized
),
em_pairs AS (  -- a pair keeps its two records whole; name_score runs once a pair, and not where the name chose it
  SELECT p.session, x, y, IF(p.session LIKE '%name%', NULL, `aig-sonpo-data-x.cif_dm_masked_data`.name_score(x, y)) AS s_name
  FROM (SELECT DISTINCT a.session, a.id AS l, b.id AS r  -- a pair that shares several values is in a session once
        FROM em_values AS a JOIN em_values AS b ON a.session = b.session AND a.value = b.value AND a.id < b.id) AS p
  JOIN fit_sample AS x ON x.id = p.l JOIN fit_sample AS y ON y.id = p.r
),
em_patterns AS (
  SELECT session, name, company, address, phone, cif, birth, COUNT(*) AS pairs
  FROM (
    SELECT session, IF(session LIKE '%name%', CAST(NULL AS INT64), `aig-sonpo-data-x.cif_dm_masked_data`.name_level(x, y, s_name)) AS name,
           `aig-sonpo-data-x.cif_dm_masked_data`.gamma_company(x, y) AS company,
           IF(session = 'address', CAST(NULL AS INT64), `aig-sonpo-data-x.cif_dm_masked_data`.gamma_address(x, y)) AS address,
           IF(session LIKE '%phone%', CAST(NULL AS INT64), `aig-sonpo-data-x.cif_dm_masked_data`.gamma_phone(x, y)) AS phone, `aig-sonpo-data-x.cif_dm_masked_data`.gamma_cif(x, y) AS cif,
           IF(session LIKE '%birth%', CAST(NULL AS INT64), `aig-sonpo-data-x.cif_dm_masked_data`.gamma_birth(x, y)) AS birth
    FROM em_pairs
  )
  GROUP BY session, name, company, address, phone, cif, birth
),
-- u_filled counts each scope's records, and for each comparison the records that fill its column. For address it
-- takes the most filled of its three columns. From these, fit_model estimates how many sampled pairs fill each
-- comparison, and that number bounds the u of a level that no sampled pair reached.
u_records AS (SELECT 'sample' AS scope, * FROM fit_sample UNION ALL SELECT 'file', * FROM `aig-sonpo-data-x.cif_dm_masked_data`.compared),
u_filled AS (
  SELECT
    scope, COUNT(*) AS records, COUNT(person_name) AS name,
    COUNT(company_name__nfkc_strip_legal_form_kana_fold) AS company,
    GREATEST(COUNT(CASE WHEN ARRAY_LENGTH(address_codes) > 0 THEN 1 END),
             COUNT(CASE WHEN ARRAY_LENGTH(addresses__address) > 0 THEN 1 END),
             COUNT(CASE WHEN ARRAY_LENGTH(postal_codes) > 0 THEN 1 END)) AS address,
    COUNT(CASE WHEN ARRAY_LENGTH(phones) > 0 THEN 1 END) AS phone,
    COUNT(CASE WHEN ARRAY_LENGTH(customer_ids) > 0 THEN 1 END) AS cif, COUNT(birth_date) AS birth
  FROM u_records GROUP BY scope
),
learned AS (
  SELECT `aig-sonpo-data-x.cif_dm_masked_data`.fit_model(TO_JSON_STRING(STRUCT(
    (SELECT ARRAY_AGG(t) FROM levels AS t) AS levels, (SELECT ARRAY_AGG(t) FROM fit_prior AS t) AS prior,
    (SELECT ARRAY_AGG(t) FROM em_patterns AS t) AS patterns,
    (SELECT ARRAY_AGG(t) FROM u_counts AS t WHERE kind = 'outside') AS outside,
    (SELECT ARRAY_AGG(t) FROM u_counts AS t WHERE kind = 'counted') AS counted,
    (SELECT ARRAY_AGG(t) FROM u_counts AS t WHERE kind = 'one_edit') AS one_edit,
    (SELECT ARRAY_AGG(t) FROM u_sampled AS t) AS sampled, (SELECT ARRAY_AGG(t) FROM u_filled AS t) AS filled
  )), v_settings, v_given_fit) AS answer
)
SELECT CAST(JSON_VALUE(fitted, '$.probability') AS FLOAT64) AS probability,
       CAST(JSON_VALUE(fitted, '$.fit_records') AS INT64) AS fit_records,
       CAST(JSON_VALUE(fitted, '$.records') AS INT64) AS records,
       CAST(JSON_VALUE(fitted, '$.prior_bits') AS FLOAT64) AS prior_bits, JSON_QUERY(fitted, '$.notes') AS notes, fitted
FROM (SELECT ANY_VALUE(answer) AS fitted FROM learned);

CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.model AS
SELECT
  CAST(JSON_VALUE(lv, '$.position') AS INT64) AS position, JSON_VALUE(lv, '$.comparison') AS comparison,
  CAST(JSON_VALUE(lv, '$.gamma') AS INT64) AS gamma, JSON_VALUE(lv, '$.label') AS label,
  JSON_VALUE(lv, '$.agreement') AS agreement,
  CAST(JSON_VALUE(lv, '$.m') AS FLOAT64) AS m, CAST(JSON_VALUE(lv, '$.u') AS FLOAT64) AS u,
  CAST(JSON_VALUE(lv, '$.file_m') AS FLOAT64) AS file_m, CAST(JSON_VALUE(lv, '$.file_u') AS FLOAT64) AS file_u,
  CAST(JSON_VALUE(lv, '$.bits') AS FLOAT64) AS bits
FROM `aig-sonpo-data-x.cif_dm_masked_data`.fit, UNNEST(JSON_QUERY_ARRAY(fitted, '$.levels')) AS lv;

-- rule_keys is the index: every record's rule keys. A record made again gets its new keys in place of its old ones.

CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.rule_keys CLUSTER BY key AS
WITH
-- made_rule_keys makes the batch's rule keys (in a lookup, every record's, as its index starts empty). A record has a
-- key for each of its phones, addresses and customer IDs, and for each two of them that a rule joins. CHR(31) joins a
-- key's fields: no field holds it (functions.sql's read_value), so two lists of values never make the same key.
made_rule_keys AS (
WITH keyed AS (SELECT * FROM `aig-sonpo-data-x.cif_dm_masked_data`.records WHERE v_lookup OR TRUE)
SELECT rules.i, key, id FROM (
  SELECT 'X1_CIF_FULL_NAME' AS rule, cif || CHR(31) || full_name AS key, id
    FROM keyed, UNNEST(customer_ids) AS cif
  UNION ALL SELECT 'X2_CIF_COMPANY_NAME', cif || CHR(31) || company_name, id
    FROM keyed, UNNEST(customer_ids) AS cif
  UNION ALL SELECT 'X3_CIF_PHONE', cif || CHR(31) || p, id
    FROM keyed, UNNEST(customer_ids) AS cif, UNNEST(phones) AS p
  UNION ALL SELECT 'X4_FULL_NAME_ADDRCD_PHONE', full_name || CHR(31) || code || CHR(31) || p, id
    FROM keyed, UNNEST(address_codes) AS code, UNNEST(phones) AS p
  UNION ALL SELECT 'X5_COMPANY_NAME_ADDRCD_PHONE', company_name || CHR(31) || code || CHR(31) || p, id
    FROM keyed, UNNEST(address_codes) AS code, UNNEST(phones) AS p
  UNION ALL SELECT 'F1_NAME~_ADDRCD_PHONE', code || CHR(31) || p, id
    FROM keyed, UNNEST(address_codes) AS code, UNNEST(phones) AS p
  UNION ALL SELECT 'F2_NAME~_ADDRESS~_PHONE', p || CHR(31) || start, id
    FROM keyed, UNNEST(phones) AS p, UNNEST(addresses__address_first3) AS start
  UNION ALL SELECT 'F3_NAME~_CIF', cif, id
    FROM keyed, UNNEST(customer_ids) AS cif
  UNION ALL SELECT 'F4_NAME_ADDRCD_PHONE~', person_name || CHR(31) || code, id
    FROM keyed, UNNEST(address_codes) AS code
  UNION ALL SELECT 'F5_COMPANY~_PHONE_POSTAL', p || CHR(31) || postal, id
    FROM keyed, UNNEST(phones) AS p, UNNEST(postal_codes) AS postal
  UNION ALL SELECT 'F6_COMPANY~_ADDRCD_PHONE', code || CHR(31) || p, id
    FROM keyed, UNNEST(address_codes) AS code, UNNEST(phones) AS p
  UNION ALL SELECT 'X6_GIVEN_ADDRCD_PHONE', given_name || CHR(31) || code || CHR(31) || p, id
    FROM keyed, UNNEST(address_codes) AS code, UNNEST(phones) AS p
) JOIN (SELECT rule, i FROM UNNEST(`aig-sonpo-data-x.cif_dm_masked_data`.rule_names()) AS rule WITH OFFSET AS i) AS rules USING (rule)
WHERE key IS NOT NULL
)
SELECT i, key, id FROM made_rule_keys;

-- rule_blocks holds every record of each rule key the batch holds, and n, how many records hold the key. In a build,
-- every record is the batch's.
CREATE OR REPLACE TEMP TABLE rule_blocks AS
SELECT i, key, id, TRUE AS in_batch, COUNT(*) OVER (PARTITION BY i, key) AS n FROM `aig-sonpo-data-x.cif_dm_masked_data`.rule_keys;


-- ==================== 2. The points ====================
-- A pair's points are its log2 odds of being one person: the prior, plus each comparison's bits at the pair's level,
-- added in the model's order, so that the sum is Splink's to the last bit.
-- The same name (level 6) weighs by how rare it is. Two records share a name that n of the run's named records hold
-- by chance (n − 1)/(named − 1) of the time. That is the name's own u, in place of the level's, so its bits are
-- name_most − log2(n − 1), where name_most is what a name that only two records hold is worth. Averaged over the
-- records, the names' u is the level's.

-- name_counts holds how many of the run's records hold each name. A lookup reads the run's.
-- shortcut: counted again in each job, a scan of every name; keep it by batch should an update's bytes call for it. A
-- pair keeps the points its name's count gave when it was scored.
CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.name_counts CLUSTER BY person_name AS
SELECT person_name, COUNT(*) AS n FROM `aig-sonpo-data-x.cif_dm_masked_data`.records WHERE person_name IS NOT NULL GROUP BY person_name;

-- level_bits holds, in one row, the prior and an array of bits for each comparison: the bits of level γ are at
-- OFFSET(γ + 1), so a missing side (level -1) is at OFFSET(0) and weighs 0. fit.sql's model has every level from 0 up.
CREATE OR REPLACE TEMP TABLE level_bits AS
WITH size AS (SELECT COUNT(*) + v_outside AS run_records, (SELECT SUM(n) FROM `aig-sonpo-data-x.cif_dm_masked_data`.name_counts) AS named FROM `aig-sonpo-data-x.cif_dm_masked_data`.records),
rate AS (  -- λ is a per-pair rate, so it is rescaled to the run's size, as fit_model.py's fitted() does, and held a hair
           -- under 1, so that its log-odds stay finite (fit_model.py's LAMBDA_CAP)
  SELECT LEAST(f.probability * (f.fit_records - 1) / GREATEST(size.run_records - 1, 1),
               1 - CAST(0.000000001 AS FLOAT64)) AS rate
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.fit AS f, size
),
prior AS (  -- the prior is fit's own if the run has as many records as when fit ran, else the rescaled λ's bits
  SELECT IF(f.records = size.run_records, f.prior_bits, LOG(rate.rate / (1 - rate.rate), 2)) AS prior_bits
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.fit AS f, size, rate
)
SELECT
  (SELECT prior_bits FROM prior) AS prior_bits,
  ARRAY_CONCAT([CAST(0 AS FLOAT64)], ARRAY(SELECT bits FROM `aig-sonpo-data-x.cif_dm_masked_data`.model WHERE comparison = 'name' ORDER BY gamma)) AS name,
  ARRAY_CONCAT([CAST(0 AS FLOAT64)], ARRAY(SELECT bits FROM `aig-sonpo-data-x.cif_dm_masked_data`.model WHERE comparison = 'company' ORDER BY gamma)) AS company,
  ARRAY_CONCAT([CAST(0 AS FLOAT64)], ARRAY(SELECT bits FROM `aig-sonpo-data-x.cif_dm_masked_data`.model WHERE comparison = 'address' ORDER BY gamma)) AS address,
  ARRAY_CONCAT([CAST(0 AS FLOAT64)], ARRAY(SELECT bits FROM `aig-sonpo-data-x.cif_dm_masked_data`.model WHERE comparison = 'phone' ORDER BY gamma)) AS phone,
  ARRAY_CONCAT([CAST(0 AS FLOAT64)], ARRAY(SELECT bits FROM `aig-sonpo-data-x.cif_dm_masked_data`.model WHERE comparison = 'cif' ORDER BY gamma)) AS cif,
  ARRAY_CONCAT([CAST(0 AS FLOAT64)], ARRAY(SELECT bits FROM `aig-sonpo-data-x.cif_dm_masked_data`.model WHERE comparison = 'birth' ORDER BY gamma)) AS birth,
  (SELECT m.bits + LOG(m.file_u * GREATEST(size.named - 1, 1), 2) FROM `aig-sonpo-data-x.cif_dm_masked_data`.model AS m, size
   WHERE m.comparison = 'name' AND m.gamma = 6) AS name_most;


-- ==================== 3. The keys ====================
-- A generator makes a key from one or more fields, and the records that share the key form a block. Every pair of a
-- block is worth a look, so together the generators must reach every pair that could score v_keep_from.

-- planned_keys holds the generators whose keys the index holds. lists is TRUE for those that the build's key plan keeps
-- (step 4): every later job lists pairs by them. The others are there for a lookup, which may be asked for a name, a
-- company, a birth date or a phone alone. A build makes every generator's keys first: until its plan, this holds none.
CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.planned_keys (g INT64, lists BOOL);

-- made_keys makes the keys of the batch's records (in a lookup, of every record) from their parts, a value each. A
-- record has a part for each of its phones, addresses and customer IDs, so two records that share any of them share a
-- key. The parts:
--   name, name_first, name_last   the name's reading, and its first and its last letter. The letters and the given name
--                 are made only for a record that holds more than a name, as they make keys with another field alone.
--   rare_name     a name that few enough records hold for it to reach v_keep_from with nothing else. A record's name can
--                 only become commoner, so an index made when it was rare misses no pair.
--   …_typo        the value whole, and the value with each character left out in turn, so that two values one typo
--                 apart share one. In a run of equal characters any gives the same value, so only the first is made.
--   …_if_address  the field of a record that holds an address, a code or a postal code
-- A customer ID makes parts only if the model gives its agreement some weight. IDs handed out in sequence share their
-- …_typo values by chance, as many as their neighbours make.
-- same is the number of keys that two records with the same values share, on one of those keys, and NULL on the others:
-- the key plan counts such a pair once.
-- shortcut: two values of one record that are one typo apart share a key, so that record stands in their block twice,
-- and n counts it twice; make the keys DISTINCT if many records hold such values.
CREATE OR REPLACE TEMP TABLE made_keys AS
WITH keyed AS (
  SELECT r.*, nc.n AS held, w,
         ARRAY_LENGTH(r.address_codes) + ARRAY_LENGTH(r.addresses__address) + ARRAY_LENGTH(r.postal_codes) > 0
           AS has_address,
         EXISTS (SELECT 1 FROM UNNEST(w.cif) AS weight WHERE weight > 0) AS cif_weighs
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.records AS r LEFT JOIN `aig-sonpo-data-x.cif_dm_masked_data`.name_counts AS nc ON nc.person_name = r.person_name CROSS JOIN level_bits AS w
  WHERE v_lookup OR TRUE
),
typed AS (  -- the values that …_typo parts are made of
  SELECT id, 'birth_typo' AS part, birth_date AS x FROM keyed WHERE birth_date IS NOT NULL
  UNION ALL SELECT id, 'phone_typo', p FROM keyed, UNNEST(phones) AS p
  UNION ALL SELECT id, 'name_typo', person_name__kana_fold FROM keyed WHERE has_address AND person_name IS NOT NULL
  UNION ALL SELECT id, 'cif_typo', cif FROM keyed, UNNEST(customer_ids) AS cif WHERE cif_weighs
),
typos AS (
  SELECT id, part, i > LENGTH(x) AS whole, SUBSTR(x, 1, i - 1) || SUBSTR(x, i + 1) AS v, ARRAY_LENGTH(cuts) AS made
  FROM (SELECT id, part, x,  -- cuts: the places whose character is left out, and one past the end for the whole value
               ARRAY(SELECT i FROM UNNEST(GENERATE_ARRAY(1, LENGTH(x) + 1)) AS i
                     WHERE i = 1 OR i > LENGTH(x) OR SUBSTR(x, i - 1, 1) <> SUBSTR(x, i, 1)) AS cuts
        FROM typed),
    UNNEST(cuts) AS i
),
parts AS (
  SELECT id, p.part, p.v, 1 AS same
  FROM (SELECT *, has_address OR birth_date IS NOT NULL OR ARRAY_LENGTH(phones) > 0 AS has_more FROM keyed) AS k,
    UNNEST([
      STRUCT('name' AS part, k.person_name__kana_fold_long_vowel AS v),
      STRUCT('rare_name', IF(NOT v_lookup AND k.w.prior_bits + `aig-sonpo-data-x.cif_dm_masked_data`.name_bits(6, k.held, k.w) >= v_keep_from,
                             k.person_name, NULL)),
      STRUCT('name_first', IF(k.has_more, SUBSTR(k.person_name__kana_fold_long_vowel, 1, 1), NULL)),
      STRUCT('name_last', IF(k.has_more, SUBSTR(k.person_name__kana_fold_long_vowel, -1), NULL)),
      STRUCT('given', IF(k.has_more, k.given_name__kana_fold, NULL)),
      STRUCT('company', k.company_name__nfkc_strip_legal_form_kana_fold),
      STRUCT('birth', k.birth_date),
      STRUCT('name_if_address', IF(k.has_address, k.person_name__kana_fold_long_vowel, NULL)),
      STRUCT('given_if_address', IF(k.has_address, k.given_name__kana_fold, NULL)),
      STRUCT('company_if_address', IF(k.has_address, k.company_name__nfkc_strip_legal_form_kana_fold, NULL)),
      STRUCT('birth_if_address', IF(k.has_address, k.birth_date, NULL))
    ]) AS p
  WHERE p.v IS NOT NULL
  UNION ALL SELECT id, 'phone', v, 1 FROM keyed, UNNEST(phones) AS v
  UNION ALL SELECT id, 'postal', v, 1 FROM keyed, UNNEST(postal_codes) AS v
  UNION ALL SELECT id, 'address_code', v, 1 FROM keyed, UNNEST(address_codes) AS v
  UNION ALL SELECT id, 'address', v, 1 FROM keyed, UNNEST(addresses__address) AS v
  UNION ALL SELECT id, 'address_start', v, 1 FROM keyed, UNNEST(addresses__address_first3) AS v
  UNION ALL SELECT id, 'cif', v, 1 FROM keyed, UNNEST(customer_ids) AS v WHERE cif_weighs
  UNION ALL SELECT id, part, v, IF(whole, made, NULL) FROM typos
),
made AS (  -- the generators that this job makes the keys of
  SELECT k.g, k.parts[OFFSET(0)] AS part, k.parts[SAFE_OFFSET(1)] AS other FROM UNNEST(`aig-sonpo-data-x.cif_dm_masked_data`.key_generators()) AS k
  WHERE k.g IN (SELECT g FROM `aig-sonpo-data-x.cif_dm_masked_data`.planned_keys) OR NOT EXISTS (SELECT 1 FROM `aig-sonpo-data-x.cif_dm_masked_data`.planned_keys)
)
-- A key is kept as key_hash of its text, an INT64, because every join and GROUP BY below moves the keys, and an INT64
-- is smaller than most texts. Two texts with the same hash put their two blocks together. That block lists more pairs
-- for the model to score, and if it reaches v_oversized records, the gate treats it as it treats any such block.
SELECT made.g, `aig-sonpo-data-x.cif_dm_masked_data`.key_hash(a.v) AS key, a.id, a.same
FROM made JOIN parts AS a ON a.part = made.part WHERE made.other IS NULL
UNION ALL
SELECT made.g, `aig-sonpo-data-x.cif_dm_masked_data`.key_hash(a.v || CHR(31) || b.v), a.id, a.same * b.same
FROM made JOIN parts AS a ON a.part = made.part JOIN parts AS b ON b.part = made.other AND b.id = a.id;

CREATE OR REPLACE TEMP TABLE key_blocks AS
SELECT g, key, id, TRUE AS in_batch, n, IF(same > 1, (alike - 1) * (same - 1), 0) AS again
FROM (SELECT g, key, id, same, COUNT(*) OVER (PARTITION BY g, key) AS n,
             COUNT(same) OVER (PARTITION BY g, key) AS alike FROM made_keys)
WHERE n > 1;

-- key_plan holds the plan, plan_keys' answer (a build's alone), and kept, the generators that list pairs in this job. A
-- generator's cost counts each pair from both ends. Both columns come from
-- an aggregate of the one answer, so that plan_keys runs once (fit.sql, section 3). plan_keys gets its rows in a fixed
-- order, as BigQuery gives them in any, and the plan lists patterns of equal points in the order it met them.
CREATE OR REPLACE TEMP TABLE key_plan AS
WITH costs AS (SELECT g, SUM(n - 1 - again) AS cost, MAX(n) >= v_oversized AS gated FROM key_blocks GROUP BY g),
held AS (  -- the fields that a record holds, by comparison, and how many records hold just those
  SELECT name, company, address, phone, cif, birth, COUNT(*) AS n
  FROM (SELECT person_name IS NOT NULL AS name, company_name__nfkc_strip_legal_form_kana_fold IS NOT NULL AS company,
               ARRAY_LENGTH(address_codes) + ARRAY_LENGTH(addresses__address) + ARRAY_LENGTH(postal_codes) > 0
                 AS address,
               ARRAY_LENGTH(phones) > 0 AS phone, ARRAY_LENGTH(customer_ids) > 0 AS cif, birth_date IS NOT NULL AS birth
        FROM `aig-sonpo-data-x.cif_dm_masked_data`.records)
  GROUP BY name, company, address, phone, cif, birth
),
planned AS (
  SELECT `aig-sonpo-data-x.cif_dm_masked_data`.plan_keys(TO_JSON_STRING(STRUCT(
    (SELECT ARRAY_AGG(STRUCT(comparison, gamma, label,  -- the same name at its most, as two records hold it
                              IF(comparison = 'name' AND gamma = 6, (SELECT name_most FROM level_bits), bits) AS bits)
                      ORDER BY position DESC, gamma) FROM `aig-sonpo-data-x.cif_dm_masked_data`.model) AS model,
    (SELECT prior_bits FROM level_bits) AS prior_bits, v_keep_from AS floor,
    (SELECT ARRAY_AGG(STRUCT(gen.g AS g, gen.name AS name, gen.parts AS parts, COALESCE(costs.cost, 0) AS cost,
                             COALESCE(costs.gated, FALSE) AS gated)
                      ORDER BY gen.g)
     FROM UNNEST(`aig-sonpo-data-x.cif_dm_masked_data`.key_generators()) AS gen LEFT JOIN costs ON costs.g = gen.g) AS generators,
    (SELECT ARRAY_AGG(t) FROM held AS t) AS held,
    (SELECT ARRAY_AGG(t) FROM UNNEST(`aig-sonpo-data-x.cif_dm_masked_data`.level_atoms()) AS t) AS levels
  ))) AS answer
)
SELECT plan, ARRAY(SELECT CAST(JSON_VALUE(k, '$.g') AS INT64) FROM UNNEST(JSON_QUERY_ARRAY(plan, '$.kept')) AS k) AS kept
FROM (SELECT ANY_VALUE(answer) AS plan FROM planned);

-- The generators that a build's plan keeps become the run's, with those that a lookup of one field needs, and only now
-- does the build write their keys to the index.
CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.planned_keys AS
SELECT gen.g, gen.g IN UNNEST(p.kept) AS lists FROM key_plan AS p, UNNEST(`aig-sonpo-data-x.cif_dm_masked_data`.key_generators()) AS gen
WHERE gen.g IN UNNEST(p.kept) OR gen.name IN ('name', 'company', 'birth', 'phone');

-- every_key is the index: every record's keys. An update writes its batch's here. The build does once it has its plan
-- (step 4).

CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.every_key CLUSTER BY key AS
SELECT g, key, id FROM made_keys WHERE g IN (SELECT g FROM `aig-sonpo-data-x.cif_dm_masked_data`.planned_keys);

-- big_blocks holds the blocks of v_oversized records or more, for steps 5 and 6, and lists says whether their generator
-- lists pairs in this job. It is a table of its own because BigQuery bills a scan of key_blocks whole, whatever its
-- WHERE keeps.
CREATE OR REPLACE TEMP TABLE big_blocks AS
SELECT b.*, b.g IN UNNEST((SELECT kept FROM key_plan)) AS lists
FROM key_blocks AS b WHERE b.n >= v_oversized AND b.g IN (SELECT g FROM `aig-sonpo-data-x.cif_dm_masked_data`.planned_keys);

-- listed holds every pair of the smaller blocks that the batch is in. mask has a bit for each generator that lists it.
-- The generators that the plan leaves out go before the join: DuckDB would otherwise make their pairs too, which can be
-- most of all, and drop them after it.
CREATE OR REPLACE TEMP TABLE listed AS
SELECT LEAST(a.id, b.id) AS l, GREATEST(a.id, b.id) AS r, BIT_OR(CAST(1 AS INT64) << a.g) AS mask
FROM (SELECT g, key, id FROM key_blocks
      WHERE in_batch AND n < v_oversized AND g IN (SELECT g FROM key_plan, UNNEST(kept) AS g)) AS a
JOIN key_blocks AS b ON a.g = b.g AND a.key = b.key AND a.id <> b.id AND (NOT b.in_batch OR a.id < b.id)
GROUP BY l, r;


-- ==================== 5. The gate ====================
-- A placeholder makes no key (records.sql blanks it), so a block of v_oversized records or more is a common value: a
-- big family's name, or a dummy phone that too few customers hold to be blanked. Few of its pairs are matches, and
-- they grow with the square of its size. So the gate scores a sample first, and lists the block only if a sampled pair
-- has v_search_floor points or more.
--   - The sample pairs the block's first v_oversized batch records by hash with its first v_oversized records, less the
--     pairs already listed. Only a twins' head is sampled.
--   - shortcut: a block of more than v_largest_listed records is never listed, and a pair that only it holds is lost.
--     The keys that join its field to another find the pairs that could score. The report counts these blocks.
-- gated gives each big block its verdict: listed, or why not. It also names the block's head, and holds the mask of its
-- generator and its twins' (NULL where the block lists no pairs).
CREATE OR REPLACE TEMP TABLE gated AS
WITH
-- twins finds the big blocks of two generators that hold the same records, such as a name's and its reading's. The
-- first generator's is the head: it alone is sampled and lists the pairs, with every twin's bit in mask.
-- shortcut: two blocks are taken as the same if their sizes, least and greatest IDs and XORed ID hashes are equal; two
-- others would be so 2^-60 of the time. Smaller twins aren't looked for: their pairs are listed twice and kept once.
prints AS (
  SELECT g, key, n, BIT_XOR(`aig-sonpo-data-x.cif_dm_masked_data`.er_hash(id)) AS print, MIN(id) AS lo, MAX(id) AS hi
  FROM big_blocks WHERE lists GROUP BY g, key, n
),
twins AS (  -- the head is the first generator's least key; its other blocks of the same records head themselves
  SELECT p.g, p.key, s.mask, p.first_g AS head_g, IF(p.g = p.first_g, p.key, p.first_key) AS head_key
  FROM (SELECT g, key, n, print, lo, hi,
               FIRST_VALUE(g) OVER (PARTITION BY n, print, lo, hi ORDER BY g, key) AS first_g,
               FIRST_VALUE(key) OVER (PARTITION BY n, print, lo, hi ORDER BY g, key) AS first_key
        FROM prints) AS p
  JOIN (SELECT n, print, lo, hi, BIT_OR(CAST(1 AS INT64) << g) AS mask FROM prints GROUP BY n, print, lo, hi) AS s
    ON s.n = p.n AND s.print = p.print AND s.lo = p.lo AND s.hi = p.hi
),
ranked AS (  -- nth_in_block is a record's place in its block by hash, and nth_in_batch its place among the batch's
  SELECT k.g, k.key, k.id, k.in_batch,
         ROW_NUMBER() OVER (PARTITION BY k.g, k.key ORDER BY `aig-sonpo-data-x.cif_dm_masked_data`.er_hash(k.id)) AS nth_in_block,
         IF(k.in_batch, ROW_NUMBER() OVER (PARTITION BY k.g, k.key, k.in_batch ORDER BY `aig-sonpo-data-x.cif_dm_masked_data`.er_hash(k.id)), NULL)
           AS nth_in_batch
  FROM big_blocks AS k JOIN twins AS t ON t.g = k.g AND t.key = k.key
  WHERE k.n <= v_largest_listed AND t.head_g = k.g AND t.head_key = k.key  -- a twin leaves its sample to its head
),
gate_pairs AS (
  SELECT DISTINCT a.g, a.key, LEAST(a.id, b.id) AS l, GREATEST(a.id, b.id) AS r
  FROM ranked AS a JOIN ranked AS b ON a.g = b.g AND a.key = b.key AND a.id <> b.id
  WHERE a.nth_in_batch <= v_oversized AND b.nth_in_block <= v_oversized
    AND NOT EXISTS (SELECT 1 FROM listed AS seen WHERE seen.l = LEAST(a.id, b.id) AND seen.r = GREATEST(a.id, b.id))
),
-- name_score is an argument of name_level, not a part of it, so that it runs once a pair on BigQuery (seen there, not
-- documented).
gate_scored AS (
  SELECT p.l, p.r,
         `aig-sonpo-data-x.cif_dm_masked_data`.points_of(`aig-sonpo-data-x.cif_dm_masked_data`.name_level(x, y, `aig-sonpo-data-x.cif_dm_masked_data`.name_score(x, y)), nc.n, `aig-sonpo-data-x.cif_dm_masked_data`.gamma_company(x, y), `aig-sonpo-data-x.cif_dm_masked_data`.gamma_address(x, y),
                   `aig-sonpo-data-x.cif_dm_masked_data`.gamma_phone(x, y), `aig-sonpo-data-x.cif_dm_masked_data`.gamma_cif(x, y), `aig-sonpo-data-x.cif_dm_masked_data`.gamma_birth(x, y), w) AS points
  FROM (SELECT DISTINCT l, r FROM gate_pairs) AS p JOIN `aig-sonpo-data-x.cif_dm_masked_data`.compared AS x ON x.id = p.l JOIN `aig-sonpo-data-x.cif_dm_masked_data`.compared AS y ON y.id = p.r
  LEFT JOIN `aig-sonpo-data-x.cif_dm_masked_data`.name_counts AS nc ON nc.person_name = x.person_name CROSS JOIN level_bits AS w
),
stats AS (
  SELECT p.g, p.key, COUNT(*) AS sampled, MAX(s.points) AS best,
         COUNT(CASE WHEN s.points >= v_search_floor THEN 1 END) AS hits
  FROM gate_pairs AS p JOIN gate_scored AS s USING (l, r) GROUP BY p.g, p.key
)
SELECT z.g, z.key, z.n AS records, `aig-sonpo-data-x.cif_dm_masked_data`.pairs_of(z.n) AS pairs,
       COALESCE(s.sampled, 0) AS sampled, s.best, COALESCE(s.hits, 0) AS hits,
       CASE WHEN NOT z.lists THEN 'skipped: a cheaper key lists its pairs'
            WHEN z.n > v_largest_listed THEN 'skipped: too big to list whole'
            WHEN COALESCE(s.hits, 0) > 0 THEN 'listed'
            WHEN COALESCE(s.sampled, 0) = 0 THEN 'skipped: other keys list its sampled pairs'
            ELSE 'skipped: no sampled pair reaches the floor' END AS verdict,
       t.head_g, t.head_key, t.mask
FROM (SELECT DISTINCT g, key, n, lists FROM big_blocks) AS z
LEFT JOIN twins AS t ON t.g = z.g AND t.key = z.key
LEFT JOIN stats AS s ON s.g = t.head_g AND s.key = t.head_key;


-- ==================== 6. The candidates ====================
-- cands holds each pair once: step 4's, and every pair of a big block that the gate lists, from its head. generators
-- names those
-- that listed it, in order, joined by +.
CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.cands AS
WITH listed_or_gated AS (
  SELECT l, r, mask FROM listed
  UNION ALL
  SELECT LEAST(a.id, b.id), GREATEST(a.id, b.id), z.mask
  FROM big_blocks AS a  -- a gated block is a big one
  JOIN big_blocks AS b ON a.g = b.g AND a.key = b.key AND a.id <> b.id AND (NOT b.in_batch OR a.id < b.id)
  JOIN gated AS z ON z.g = a.g AND z.key = a.key
  WHERE a.in_batch AND z.verdict = 'listed' AND z.head_g = a.g AND z.head_key = a.key
),
pairs AS (SELECT l, r, BIT_OR(mask) AS mask FROM listed_or_gated GROUP BY l, r),
generator_names AS (  -- each mask becomes the generators' names, in their order, joined by +
  -- A join, not a subquery: BigQuery runs no subquery that reads a table by its outer row's mask (no equality).
  SELECT m.mask, STRING_AGG(gen.name, '+' ORDER BY gen.g) AS generators
  FROM (SELECT DISTINCT mask FROM pairs) AS m
  JOIN UNNEST(`aig-sonpo-data-x.cif_dm_masked_data`.key_generators()) AS gen ON (m.mask >> gen.g) & 1 = 1
  GROUP BY m.mask
)
SELECT pairs.l, pairs.r, generator_names.generators FROM pairs JOIN generator_names USING (mask);


-- ==================== 7. The scores ====================
-- batch_scored gives each pair its levels and points, and keeps it if it has v_keep_from points or a rule. Its pairs
-- are the candidates and the rules' pairs, each once, with the first rule that finds it (batch_pairs). The fuzzy rules'
-- tests are here. named is true if a name was compared, a person's or a company's.
CREATE OR REPLACE TEMP TABLE batch_scored AS
WITH rule_hits AS (
  SELECT a.i AS rule_rank, a.rule, LEAST(a.id, b.id) AS l, GREATEST(a.id, b.id) AS r
  FROM (SELECT b.*, `aig-sonpo-data-x.cif_dm_masked_data`.rule_names()[SAFE_OFFSET(b.i)] AS rule FROM rule_blocks AS b) AS a
  JOIN rule_blocks AS b ON a.i = b.i AND a.key = b.key AND a.id <> b.id AND (NOT b.in_batch OR a.id < b.id)
  -- A function given a row reads all of its columns, so x and y are rows of compared, which holds only the columns
  -- the comparisons read.
  JOIN `aig-sonpo-data-x.cif_dm_masked_data`.compared AS x ON x.id = a.id JOIN `aig-sonpo-data-x.cif_dm_masked_data`.compared AS y ON y.id = b.id
  WHERE a.in_batch AND a.n < v_oversized
    AND CASE a.rule  -- These are the fuzzy rules' tests. The exact rules (X1-X6) test their keys alone.
          WHEN 'F1_NAME~_ADDRCD_PHONE' THEN `aig-sonpo-data-x.cif_dm_masked_data`.near_name(x, y)
          WHEN 'F2_NAME~_ADDRESS~_PHONE' THEN `aig-sonpo-data-x.cif_dm_masked_data`.near_name(x, y) AND `aig-sonpo-data-x.cif_dm_masked_data`.near_address(x, y)
          WHEN 'F3_NAME~_CIF' THEN `aig-sonpo-data-x.cif_dm_masked_data`.near_name(x, y)
          WHEN 'F4_NAME_ADDRCD_PHONE~' THEN `aig-sonpo-data-x.cif_dm_masked_data`.near_phone(x, y)
          WHEN 'F5_COMPANY~_PHONE_POSTAL' THEN `aig-sonpo-data-x.cif_dm_masked_data`.near_company(x, y)
          WHEN 'F6_COMPANY~_ADDRCD_PHONE' THEN `aig-sonpo-data-x.cif_dm_masked_data`.near_company(x, y)
          ELSE TRUE END
),
rule_pairs AS (  -- each pair a rule finds, with the first rule in order that finds it (the least rule_rank)
  SELECT l, r, MIN_BY(rule, rule_rank) AS rule FROM rule_hits GROUP BY l, r
),
batch_pairs AS (SELECT l, r, c.generators, p.rule FROM `aig-sonpo-data-x.cif_dm_masked_data`.cands AS c FULL JOIN rule_pairs AS p USING (l, r)),
names_scored AS (  -- names_scored computes the names' Jaro–Winkler (s_name) once a pair
  SELECT p.l, p.r, p.generators, p.rule, x, y, `aig-sonpo-data-x.cif_dm_masked_data`.name_score(x, y) AS s_name, nc.n AS name_held
  FROM batch_pairs AS p JOIN `aig-sonpo-data-x.cif_dm_masked_data`.compared AS x ON x.id = p.l JOIN `aig-sonpo-data-x.cif_dm_masked_data`.compared AS y ON y.id = p.r
  LEFT JOIN `aig-sonpo-data-x.cif_dm_masked_data`.name_counts AS nc ON nc.person_name = x.person_name
),
levelled AS (
  SELECT l, r, generators, rule, name_held, `aig-sonpo-data-x.cif_dm_masked_data`.name_level(x, y, s_name) AS gamma_name,
         `aig-sonpo-data-x.cif_dm_masked_data`.gamma_company(x, y) AS gamma_company,
         `aig-sonpo-data-x.cif_dm_masked_data`.gamma_address(x, y) AS gamma_address, `aig-sonpo-data-x.cif_dm_masked_data`.gamma_phone(x, y) AS gamma_phone, `aig-sonpo-data-x.cif_dm_masked_data`.gamma_cif(x, y) AS gamma_cif,
         `aig-sonpo-data-x.cif_dm_masked_data`.gamma_birth(x, y) AS gamma_birth
  FROM names_scored
),
weighed AS (
  SELECT lv.*,
         `aig-sonpo-data-x.cif_dm_masked_data`.points_of(gamma_name, name_held, gamma_company, gamma_address, gamma_phone, gamma_cif, gamma_birth,
                   w) AS points
  FROM levelled AS lv CROSS JOIN level_bits AS w
)
SELECT
  l AS id_l, r AS id_r, points,
  `aig-sonpo-data-x.cif_dm_masked_data`.probability_of(points) AS match_probability,
  generators, rule, (gamma_name >= 0 OR gamma_company >= 0) AS named,
  gamma_name, gamma_company, gamma_address, gamma_phone, gamma_cif, gamma_birth
FROM weighed
WHERE points >= v_keep_from OR rule IS NOT NULL;

-- scored holds every batch's pairs. A pair is scored in the batch that brings its later record. It is scored again,
-- in place of what was there, in a job that makes one of its records again.

CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.scored AS
SELECT * FROM batch_scored;
-- The decide job stores people's decisions on pairs and makes the entities again from them. The decisions come in
-- given, a match table that people filled in. They are stored with the run's earlier decisions, and each pair's latest
-- decision is its standing. The entities are the connected components of the pairs whose latest decision is match
-- (section 3), and each is named by its smallest ID. So a later no_match on a pair parts what only that pair joined.
-- Nothing merges by itself, so a record that no decision joins is an entity alone. A build and an update run this file
-- without v_given, to make their entities from the decisions the run holds: they skip sections 1 and 2, which read
-- given. O(R·D + N) for D decisions and R passes of section 3.
--
-- Reads: given, the job's table of id_l, id_r, decision and why (with v_given alone), records, and decisions if the
-- run has any.
-- Values: given, TRUE if the job was given decisions. A blank value is one that blank() finds (functions.sql): spaces
-- alone, of any width.
-- Writes: decisions (each decision that changed its pair's standing, with its round, and each pair's latest flagged)
-- and gold (each record's entity, and what joined it). A round is one call of this job.

CREATE TABLE IF NOT EXISTS `aig-sonpo-data-x.cif_dm_masked_data`.decisions (id_l STRING, id_r STRING, decision STRING, why STRING, round INT64, latest BOOL);


-- 3. Each record is its own entity until the pairs whose latest decision is match join it to others. Only pairs of
--    this run's records join, because a decision kept from an earlier run may name records the run no longer holds.
--    resolved_by is review if people's decisions put the record with another record.

-- joined holds each record of those pairs once, with the records it is paired with (neighbours). It starts as its own
-- entity. moved says that the last pass changed it.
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

-- In each pass, a record takes the smallest entity among its own and its neighbours'. It then takes the entity that
-- the record of that ID held, which shortens a long chain. The passes stop when no entity moves, and each record then
-- holds its component's smallest ID. Every pass is a join and a GROUP BY, which BigQuery spreads over its slots. The
-- passes are at most one more than the longest of the shortest paths between two records of one entity, in pairs.
CREATE OR REPLACE TEMP TABLE joined AS
WITH pairs AS (SELECT id, other FROM joined, UNNEST(neighbours) AS other),
nearest AS (  -- the smallest entity among a record's neighbours
  SELECT p.id, MIN(n.entity) AS entity FROM pairs AS p JOIN joined AS n ON p.other = n.id GROUP BY p.id
),
hooked AS (
  SELECT o.id, o.neighbours, o.entity AS was, LEAST(o.entity, m.entity) AS entity
  FROM joined AS o JOIN nearest AS m ON o.id = m.id
)
SELECT h.id, LEAST(h.entity, j.entity) AS entity, LEAST(h.entity, j.entity) < h.was AS moved, h.neighbours
FROM hooked AS h JOIN joined AS j ON h.entity = j.id;
END WHILE;

CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.gold CLUSTER BY id AS  -- a lookup reads gold by its records' IDs
WITH placed AS (
  SELECT rec.id, COALESCE(j.entity, rec.id) AS entity FROM `aig-sonpo-data-x.cif_dm_masked_data`.records AS rec LEFT JOIN joined AS j USING (id)
)
SELECT id, entity, IF(COUNT(*) OVER (PARTITION BY entity) > 1, 'review', NULL) AS resolved_by FROM placed;
-- This file computes report.txt's numbers, which tell what the run holds and how its latest batch went. No number
-- holds a record's value. reporting.py sets them out as report.txt. O(N·F) for the fields' fill, and O(C) over the
-- batch's pairs.
--
-- Reads: records, this_batch, set_aside, gold, decisions, cands, batch_scored (score.sql), key_blocks, planned_keys and
-- gated. reporting.report_text reads placeholders, model, fit and key_plan (score.sql) itself.
-- Values:
--   v_looks      as JSON, the regular expression that each field's values look like (config.toml [report.looks],
--               and for company_name the legal forms)
--   v_edges      the points at which each score band starts
--   v_floor      the review floor, in points
--   v_keep_from  the points from which the run keeps a pair ([score] keep_from)
--   v_oversized  how many records make a block oversized
--   v_sample_records, v_patterns_shown   the records FIELDS samples, and the patterns each band shows (config.toml
--               [report])
-- Writes report, one row that reporting.report_text reads, here or after a BigQuery procedure: counts, one struct, and
-- the lists fields, scores, patterns, generators and entities, each of a struct per row. They are one statement, as
-- BigQuery computes the parts of a statement side by side, and waits over a second before each statement.


CREATE OR REPLACE TEMP TABLE report AS
WITH
-- counts holds one row of counts about the run, its latest batch, its entities, its oversized blocks, and each field's
-- filled records.
counts AS (
SELECT
  (SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.records) AS records,
  (SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.records WHERE batch = (SELECT batch FROM this_batch)) AS added,
  (SELECT batch FROM this_batch) AS batch,
  (SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.set_aside) AS set_aside,
  (SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.cands) AS candidates,
  (SELECT COUNT(*) FROM batch_scored) AS scored,
  (SELECT COUNT(*) FROM batch_scored WHERE rule IS NOT NULL) AS ruled,
  (SELECT COUNT(DISTINCT entity) FROM `aig-sonpo-data-x.cif_dm_masked_data`.gold) AS entities,
  (SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.gold WHERE resolved_by = 'review') AS by_people,
  (SELECT MAX(n) FROM (SELECT COUNT(*) AS n FROM `aig-sonpo-data-x.cif_dm_masked_data`.gold GROUP BY entity)) AS largest,
  (SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.decisions WHERE latest) AS decided,
  (SELECT COUNT(*) FROM gated WHERE verdict = 'listed') AS oversized_listed,
  (SELECT COUNT(*) FROM gated WHERE verdict <> 'listed') AS oversized_skipped,
  COUNT(full_name) AS full_name, COUNT(person_name) AS person_name, COUNT(given_name) AS given_name,
  COUNT(company_name) AS company_name, COUNT(any_name) AS any_name, COUNT(address) AS address,
  COUNT(address_code) AS address_code, COUNT(postal_code) AS postal_code, COUNT(prefecture) AS prefecture,
  COUNT(town_code) AS town_code, COUNT(city) AS city, COUNT(phone) AS phone, COUNT(customer_id) AS customer_id,
  COUNT(birth_date) AS birth_date
FROM `aig-sonpo-data-x.cif_dm_masked_data`.records
),

-- fields describes each field on a sample of v_sample_records records, chosen by hash so that the sample is the
-- same whatever the rows' order. It gives the share of a field's filled values that match its look, a regex
-- (looks_right), the share that its most common value holds (top_value), the share with no letter or digit
-- (no_letters), and the values' mean and longest length.
sample AS (SELECT * FROM `aig-sonpo-data-x.cif_dm_masked_data`.records ORDER BY `aig-sonpo-data-x.cif_dm_masked_data`.er_hash(id) LIMIT 10000),
sampled_values AS (  -- each sampled record's value (v) of each field, with the field's look
  SELECT f.field, f.v, f.look FROM sample, UNNEST([
    STRUCT('full_name' AS field, full_name AS v, JSON_VALUE(v_looks, '$.full_name') AS look),
    STRUCT('person_name', person_name, JSON_VALUE(v_looks, '$.person_name')),
    STRUCT('given_name', given_name, JSON_VALUE(v_looks, '$.given_name')),
    STRUCT('company_name', company_name, JSON_VALUE(v_looks, '$.company_name')),
    STRUCT('any_name', any_name, JSON_VALUE(v_looks, '$.any_name')),
    STRUCT('address', address, JSON_VALUE(v_looks, '$.address')),
    STRUCT('address_code', address_code, JSON_VALUE(v_looks, '$.address_code')),
    STRUCT('postal_code', postal_code, JSON_VALUE(v_looks, '$.postal_code')),
    STRUCT('prefecture', prefecture, JSON_VALUE(v_looks, '$.prefecture')),
    STRUCT('town_code', town_code, JSON_VALUE(v_looks, '$.town_code')),
    STRUCT('city', city, JSON_VALUE(v_looks, '$.city')),
    STRUCT('phone', phone, JSON_VALUE(v_looks, '$.phone')),
    STRUCT('customer_id', customer_id, JSON_VALUE(v_looks, '$.customer_id')),
    STRUCT('birth_date', birth_date, JSON_VALUE(v_looks, '$.birth_date'))
  ]) AS f
),
top AS (
  SELECT field, MAX(n) / SUM(n) AS top_value
  FROM (SELECT field, v, COUNT(*) AS n FROM sampled_values WHERE v IS NOT NULL GROUP BY field, v)
  GROUP BY field
),
fields AS (
SELECT
  field, AVG(CAST(REGEXP_CONTAINS(v, look) AS INT64)) AS looks_right,
  ANY_VALUE(top.top_value) AS top_value, AVG(CAST(NOT REGEXP_CONTAINS(v, r'[\pL\pN]') AS INT64)) AS no_letters,
  AVG(LENGTH(v)) AS length, MAX(LENGTH(v)) AS longest
FROM sampled_values LEFT JOIN top USING (field)
GROUP BY field
),

-- scores counts the batch's pairs by band. A pair scored at v_keep_from points or more is in band k if k of v_edges are
-- at or below its points. Band -1 counts the rest of the batch's pairs, which scored below v_keep_from. The batch's
-- pairs are its candidates, and the rules' pairs that no generator listed.
scores AS (
SELECT band, COUNT(*) AS pairs
FROM (SELECT ARRAY_LENGTH(ARRAY(SELECT e FROM UNNEST(v_edges) AS e WHERE e <= points)) AS band
      FROM batch_scored WHERE points >= v_keep_from)
GROUP BY band
UNION ALL
SELECT -1, (SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.cands)
           + (SELECT COUNT(CASE WHEN generators IS NULL THEN 1 END) - COUNT(CASE WHEN points >= v_keep_from THEN 1 END)
              FROM batch_scored)
),

-- patterns splits the batch's pairs at v_keep_from points or more into two bands, below the review floor
-- (v_floor) and from it up. For each band it keeps the v_patterns_shown most common patterns of levels, each with its
-- pairs and their mean points. It also gives the band's total pairs and how many patterns the band holds (patterns).
levels_counted AS (
  SELECT points >= v_floor AS up, gamma_name, gamma_company, gamma_address, gamma_phone, gamma_cif, gamma_birth,
         COUNT(*) AS n, AVG(points) AS mean_points
  FROM batch_scored WHERE points >= v_keep_from
  GROUP BY up, gamma_name, gamma_company, gamma_address, gamma_phone, gamma_cif, gamma_birth
),
patterns AS (
SELECT * FROM (
  SELECT *, SUM(n) OVER (PARTITION BY up) AS total, COUNT(*) OVER (PARTITION BY up) AS patterns,
         ROW_NUMBER() OVER (PARTITION BY up ORDER BY n DESC, mean_points DESC, gamma_name, gamma_company,
                                                     gamma_address, gamma_phone, gamma_cif, gamma_birth) AS nth
  FROM levels_counted
) WHERE nth <= v_patterns_shown
),

-- generators describes each generator that the run uses. pairs counts the candidates its keys listed, each
-- pair once, even if a deletion generator listed the pair through several of its deletions. largest is the size of
-- its largest block that holds a batch record, and oversized counts its blocks of v_oversized records or more.
listing AS (SELECT name, COUNT(*) AS pairs FROM `aig-sonpo-data-x.cif_dm_masked_data`.cands, UNNEST(SPLIT(generators, '+')) AS name GROUP BY name),
blocks AS (
  SELECT g, MAX(n) AS largest, COUNT(DISTINCT CASE WHEN n >= v_oversized THEN key END) AS oversized
  FROM key_blocks WHERE g IN (SELECT g FROM `aig-sonpo-data-x.cif_dm_masked_data`.planned_keys) GROUP BY g
),
generators AS (
SELECT gen.g, gen.name, COALESCE(ls.pairs, 0) AS pairs, COALESCE(b.largest, 0) AS largest,
       COALESCE(b.oversized, 0) AS oversized
FROM UNNEST(`aig-sonpo-data-x.cif_dm_masked_data`.key_generators()) AS gen LEFT JOIN listing AS ls ON ls.name = gen.name LEFT JOIN blocks AS b ON b.g = gen.g
WHERE gen.g IN (SELECT g FROM `aig-sonpo-data-x.cif_dm_masked_data`.planned_keys) OR (SELECT batch FROM this_batch) = 0
),

-- entities counts the entities of each size.
entities AS (SELECT n AS size, COUNT(*) AS entities FROM (SELECT COUNT(*) AS n FROM `aig-sonpo-data-x.cif_dm_masked_data`.gold GROUP BY entity) GROUP BY n)
SELECT
  (SELECT t FROM counts AS t) AS counts, (SELECT ARRAY_AGG(t) FROM fields AS t) AS fields,
  (SELECT ARRAY_AGG(t) FROM scores AS t) AS scores, (SELECT ARRAY_AGG(t) FROM patterns AS t) AS patterns,
  (SELECT ARRAY_AGG(t) FROM generators AS t) AS generators, (SELECT ARRAY_AGG(t) FROM entities AS t) AS entities;
CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.method AS SELECT '09062191a0b61388a1c23f3bf6a33f7186d35341f34a5185009f4a4ca72b934d' AS fingerprint;
ELSE
SELECT IF((SELECT fingerprint FROM `aig-sonpo-data-x.cif_dm_masked_data`.method) IS DISTINCT FROM '09062191a0b61388a1c23f3bf6a33f7186d35341f34a5185009f4a4ca72b934d', ERROR('the method, its values or the mapping changed since the run was built: this code would read its tables, and score its batches, otherwise; build the run again'), 0);
-- This file maps the input's columns to the fields that records.sql reads. Its columns have the names that the source
-- tables give them, and a column that a file lacks is read as missing. It reads two inputs alike:
-- - a wide file, whose related tables' columns are lists (config.toml's [input] lists). A person's name columns may
--   hold an organization's name too, which also has columns of its own;
-- - the generated data, which scripts/generate.py writes. Its columns are plain, and a plain value of a list column is
--   read as a list of that one item.
-- A deployment may keep its own mapping, in the same form, in Secret Manager.
--
-- Every column is read through read_value (functions.sql). It reads damaged values and null tokens (v_nulls, from
-- config.toml's [input] nulls) as missing, takes the first filled item of a list written as text, and removes control
-- characters. If its second argument is TRUE, for a column of numbers, it also reads 12345.0 as 12345 and a number cut
-- short in E notation as missing.
-- A column that isn't text is cast to text first. A float column of codes, for example, is cast as CAST(CAST(x AS
-- INT64) AS STRING). A list column (config.toml's [input] lists: an array) holds one item for each of the record's
-- rows in the related table, so item n of each address column is one address. An item is taken by SAFE_OFFSET, which
-- counts from 0. A bare list[1] is refused, as BigQuery reads it as OFFSET(1), the second item.
-- Each field takes the first of its sources, in order, whose columns are all filled. A source of two columns joins
-- them, as a family name and a given name.
-- config.toml's [input] columns lists every column read here, and its id the column a record's ID is read from, as
-- read_value(<id>, TRUE, v_nulls): records.sql reads it so to find the rows it sets aside.

-- mapped holds one row for each item of a record's lists: row `item`, counted from 0, holds item `item` of each list,
-- and every other column whole. items is the record's number of rows, its longest list's length, or 1 if every list
-- is empty. records.sql gathers a record's rows again.
CREATE OR REPLACE TEMP TABLE mapped AS
WITH measured AS (
  SELECT *,
    GREATEST(
      1,
      COALESCE(ARRAY_LENGTH(STD_ADDRESS), 0),
      COALESCE(ARRAY_LENGTH(ORIGINAL_ADDRESS), 0),
      COALESCE(ARRAY_LENGTH(SOURCE_ADDR_CD), 0),
      COALESCE(ARRAY_LENGTH(POST_CD), 0),
      COALESCE(ARRAY_LENGTH(POST_CD_KANA), 0),
      COALESCE(ARRAY_LENGTH(ADDRESS_ONE), 0),
      COALESCE(ARRAY_LENGTH(ADDR_CD), 0),
      COALESCE(ARRAY_LENGTH(ADDRESS_TWO), 0),
      COALESCE(ARRAY_LENGTH(PHONE_NUM), 0),
      COALESCE(ARRAY_LENGTH(PHONE_NUM_4), 0),
      COALESCE(ARRAY_LENGTH(CIF_ID), 0)
    ) AS items,
    EXISTS (SELECT 1 FROM UNNEST(PHONE_NUM) AS p WHERE `aig-sonpo-data-x.cif_dm_masked_data`.read_value(CAST(p AS STRING), TRUE, v_nulls) IS NOT NULL)
      AS holds_number
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.input_records
),
itemized AS (
  SELECT * REPLACE (
    CAST(STD_ADDRESS[SAFE_OFFSET(item)] AS STRING) AS STD_ADDRESS,
    CAST(ORIGINAL_ADDRESS[SAFE_OFFSET(item)] AS STRING) AS ORIGINAL_ADDRESS,
    CAST(SOURCE_ADDR_CD[SAFE_OFFSET(item)] AS STRING) AS SOURCE_ADDR_CD,
    CAST(POST_CD[SAFE_OFFSET(item)] AS STRING) AS POST_CD,
    CAST(POST_CD_KANA[SAFE_OFFSET(item)] AS STRING) AS POST_CD_KANA,
    CAST(ADDRESS_ONE[SAFE_OFFSET(item)] AS STRING) AS ADDRESS_ONE,
    CAST(ADDR_CD[SAFE_OFFSET(item)] AS STRING) AS ADDR_CD,
    CAST(ADDRESS_TWO[SAFE_OFFSET(item)] AS STRING) AS ADDRESS_TWO,
    CAST(PHONE_NUM[SAFE_OFFSET(item)] AS STRING) AS PHONE_NUM,
    CAST(PHONE_NUM_4[SAFE_OFFSET(item)] AS STRING) AS PHONE_NUM_4,
    CAST(CIF_ID[SAFE_OFFSET(item)] AS STRING) AS CIF_ID
  )
  FROM measured, UNNEST(GENERATE_ARRAY(0, items - 1)) AS item
),
source AS (
  SELECT
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(CONT_ID, TRUE, v_nulls) AS id, item, items, holds_number,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(FULL_NAME_KANA, FALSE, v_nulls) AS FULL_NAME_KANA,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(O_PERSON_NAME_KANA, FALSE, v_nulls) AS O_PERSON_NAME_KANA,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(LAST_NAME_KANA, FALSE, v_nulls) AS LAST_NAME_KANA,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(GIVEN_NAME_KANA, FALSE, v_nulls) AS GIVEN_NAME_KANA,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(NYS_CNV_P_NAME_KANA, FALSE, v_nulls) AS NYS_CNV_P_NAME_KANA,  -- a person's (P)
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(NYS_CNV_O_NAME_KANA, FALSE, v_nulls) AS NYS_CNV_O_NAME_KANA,  -- an organization's (O)
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(ORG_NAME_KANA, FALSE, v_nulls) AS ORG_NAME_KANA,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(STD_ADDRESS, FALSE, v_nulls) AS STD_ADDRESS,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(ORIGINAL_ADDRESS, FALSE, v_nulls) AS ORIGINAL_ADDRESS,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(SOURCE_ADDR_CD, TRUE, v_nulls) AS SOURCE_ADDR_CD,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(POST_CD, TRUE, v_nulls) AS POST_CD,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(POST_CD_KANA, TRUE, v_nulls) AS POST_CD_KANA,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(ADDRESS_ONE, FALSE, v_nulls) AS ADDRESS_ONE,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(ADDR_CD, TRUE, v_nulls) AS ADDR_CD,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(ADDRESS_TWO, FALSE, v_nulls) AS ADDRESS_TWO,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(PHONE_NUM, TRUE, v_nulls) AS PHONE_NUM,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(PHONE_NUM_4, TRUE, v_nulls) AS PHONE_NUM_4,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(CIF_ID, TRUE, v_nulls) AS CIF_ID,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(BIRTH_DT, TRUE, v_nulls) AS BIRTH_DT,
    `aig-sonpo-data-x.cif_dm_masked_data`.read_value(BIRTH_DATE, TRUE, v_nulls) AS BIRTH_DATE,  -- the generated data's
    TRIM(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(`aig-sonpo-data-x.cif_dm_masked_data`.read_value(PERSON_ORG_CODE, TRUE, v_nulls))) AS PERSON_ORG_CODE  -- ２ and 2 alike
  FROM itemized
)
-- The record's code says whose it is: 1 a person's, 2 an organization's.
-- - A person's record holds no company name. A name in its organization columns is the person's own, written another
--   way, or someone else's, as an employer's: it is read as the person's name only where no person column holds one.
-- - An organization's record holds no person name: its name, whichever column holds it, is the company's.
-- - A record with neither code is read by its columns alone: a name held only by the column of a person's converted
--   name is the person's or the company's, and records.sql keeps it in the company field if it holds a written legal
--   form. Where a person's columns are filled, it is their name again, written its own way, and is not read as a
--   company's.
SELECT
  id, item, items,
  IF(PERSON_ORG_CODE = '2', NULL, FULL_NAME_KANA) AS full_name,
  CASE PERSON_ORG_CODE
    WHEN '2' THEN NULL
    WHEN '1' THEN COALESCE(FULL_NAME_KANA, O_PERSON_NAME_KANA, LAST_NAME_KANA || GIVEN_NAME_KANA, NYS_CNV_P_NAME_KANA,
                           NYS_CNV_O_NAME_KANA, ORG_NAME_KANA)
    ELSE COALESCE(FULL_NAME_KANA, O_PERSON_NAME_KANA, LAST_NAME_KANA || GIVEN_NAME_KANA, NYS_CNV_P_NAME_KANA)
  END AS person_name,
  IF(PERSON_ORG_CODE = '2', NULL, GIVEN_NAME_KANA) AS given_name,
  CASE PERSON_ORG_CODE
    WHEN '1' THEN NULL
    WHEN '2' THEN COALESCE(NYS_CNV_O_NAME_KANA, ORG_NAME_KANA, FULL_NAME_KANA, NYS_CNV_P_NAME_KANA, O_PERSON_NAME_KANA)
    ELSE COALESCE(IF(COALESCE(FULL_NAME_KANA, O_PERSON_NAME_KANA, LAST_NAME_KANA || GIVEN_NAME_KANA) IS NULL,
                     NYS_CNV_P_NAME_KANA, NULL), NYS_CNV_O_NAME_KANA, ORG_NAME_KANA)
  END AS company_name,
  COALESCE(FULL_NAME_KANA, O_PERSON_NAME_KANA, LAST_NAME_KANA || GIVEN_NAME_KANA, NYS_CNV_P_NAME_KANA,
           NYS_CNV_O_NAME_KANA, ORG_NAME_KANA) AS any_name,
  COALESCE(STD_ADDRESS, ORIGINAL_ADDRESS) AS address,
  SOURCE_ADDR_CD AS address_code,
  COALESCE(POST_CD, POST_CD_KANA) AS postal_code,
  ADDRESS_ONE AS prefecture,
  ADDR_CD AS town_code,
  ADDRESS_TWO AS city,
  -- the whole number. The last four digits stand in only for a record without one, as many customers share them.
  COALESCE(PHONE_NUM, IF(holds_number, NULL, PHONE_NUM_4)) AS phone,
  CIF_ID AS customer_id,
  COALESCE(BIRTH_DT, BIRTH_DATE) AS birth_date
FROM source;
-- This is stage 1, records. It adds a batch of input records to the run's records. It sets aside the rows it can't
-- resolve, standardizes each field, keeps each name in one field and reads placeholders as missing. Then it writes
-- each record with the copies of its fields that the keys and comparisons read. A build is a run's first batch.
-- It costs O(Δ·L) for a batch of Δ records whose values are L characters long, plus O(N) to count placeholders over
-- all N of the run's records.
--
-- A statement that follows a `-- when: <condition>` line runs only if the condition holds: a local run checks it,
-- and the deployed procedure wraps the statement in IF … END IF.
--
-- Reads:
--   mapped, the batch as mapping.sql maps it, and input, the batch as given, only if a row is set aside;
--   the run's records and placeholders, which are empty before the run's first batch.
-- Values: config.toml's [records], and the regexes that method.py builds from its lists (legal_regex,
--   prefecture_regex); v_nulls, as mapping.sql reads it. In set_aside, given_row's column stands for config.toml's
--   [input] id, which method.py writes in its place. With v_lookup, the batch holds the records asked about
--   (lookup.py). They are prepared as the run's own records are, but none of their values becomes a placeholder,
--   and every table is written as a temporary table.
-- Writes:
--   set_aside, the batch's rows that are set aside, each with its reason;
--   placeholders, the run's placeholders and the new ones this batch brings;
--   records, one row per record with its fields, its copies, its customer and its batch;
--   for the job's later stages, this_batch (this batch's number) and batch_records (the records this job writes).


-- 0. The run's records and placeholders start empty. This batch's number is one more than the last batch's, or 0 for
--    the run's first.
CREATE TABLE IF NOT EXISTS `aig-sonpo-data-x.cif_dm_masked_data`.records (
  id STRING, given_name STRING, any_name STRING, address STRING, address_code STRING, postal_code STRING,
  prefecture STRING, town_code STRING, city STRING, phone STRING, customer_id STRING, birth_date STRING,
  full_name STRING, person_name STRING, company_name STRING,
  phones ARRAY<STRING>, customer_ids ARRAY<STRING>, address_codes ARRAY<STRING>, addresses ARRAY<STRING>,
  postal_codes ARRAY<STRING>, prefectures ARRAY<STRING>, addresses__address ARRAY<STRING>,
  addresses__address_first3 ARRAY<STRING>,
  person_name__kana_fold STRING, company_name__nfkc_strip_legal_form_kana_fold STRING,
  given_name__kana_fold STRING,
  person_name__kana_fold_long_vowel STRING, person_name__kana_fold_one_byte STRING,
  person_name__kana_fold_long_vowel_last3 STRING, person_name__kana_fold_letters_lo INT64,
  person_name__kana_fold_letters_hi INT64, customer STRING, batch INT64
) CLUSTER BY id;  -- On BigQuery, a lookup by ID then reads only the blocks that hold those IDs.;

CREATE TABLE IF NOT EXISTS `aig-sonpo-data-x.cif_dm_masked_data`.placeholders (field STRING, value STRING, n INT64, batch INT64);

CREATE OR REPLACE TEMP TABLE this_batch AS SELECT COALESCE(MAX(batch) + 1, 0) AS batch FROM `aig-sonpo-data-x.cif_dm_masked_data`.records;


-- 1. This section sets aside the rows that can't be resolved. A row is set aside if it has no ID, if its ID is already
--    in the run, or if another row gives its ID with different fields. An ID that is empty or whitespace alone, as
--    Python counts whitespace, is no ID. Rows are compared as mapped: two rows of an ID that differ only in columns
--    the mapping doesn't read are one record. A record has a row for each item of its lists (mapping.sql), so two of
--    an ID's rows differ if they give one item differently, or a different number of items. Since an ID already in
--    the run is set aside, a batch given twice adds no record the second time. Every row of an ID with different
--    fields is set aside, because the run can't tell which row is right.
--    flagged holds each ID set aside, with its reason. A missing ID is CHR(31), which read_value removes from a value.
CREATE OR REPLACE TEMP TABLE flagged AS
WITH mapped_once AS (SELECT DISTINCT * FROM mapped),  -- each record once
twice AS (SELECT id FROM mapped_once WHERE id IS NOT NULL GROUP BY id, item HAVING COUNT(*) > 1)
SELECT DISTINCT COALESCE(id, CHR(31)) AS id,
  CASE WHEN id IS NULL OR `aig-sonpo-data-x.cif_dm_masked_data`.blank(id) THEN 'no ID'
       WHEN id IN (SELECT id FROM `aig-sonpo-data-x.cif_dm_masked_data`.records) THEN 'already in the run'
       ELSE 'the same ID with different content' END AS reason
FROM mapped_once
WHERE id IS NULL OR `aig-sonpo-data-x.cif_dm_masked_data`.blank(id) OR id IN (SELECT id FROM `aig-sonpo-data-x.cif_dm_masked_data`.records) OR id IN (SELECT id FROM twice);
SET v_condition_1 = (EXISTS(SELECT 1 FROM flagged));
IF v_condition_1 THEN

-- set_aside holds the rows set aside as the input gives them, rows identical in every column once. It reads input
-- whole, so it reads it only if a row is set aside: BigQuery bills a scan of a table whole whatever a join keeps,
-- and nothing for a table made WHERE FALSE.
CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.set_aside AS
SELECT given_row.*, flagged.reason
FROM `aig-sonpo-data-x.cif_dm_masked_data`.input_records AS given_row JOIN flagged ON COALESCE(`aig-sonpo-data-x.cif_dm_masked_data`.read_value(given_row.`CONT_ID`, TRUE, v_nulls), CHR(31)) = flagged.id
WHERE TRUE QUALIFY ROW_NUMBER() OVER (PARTITION BY `aig-sonpo-data-x.cif_dm_masked_data`.row_hash(given_row)) = 1;
END IF;
IF NOT v_condition_1 THEN

CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.set_aside AS
SELECT given_row.*, CAST(NULL AS STRING) AS reason FROM `aig-sonpo-data-x.cif_dm_masked_data`.input_records AS given_row WHERE FALSE;
END IF;


-- 2. Each field is standardized by its chain of steps, in order. A value that its chain leaves empty is missing.
--    nfkc applies Unicode NFKC normalization.
--    katakana writes hiragana as katakana (v_hiragana to v_katakana).
--    strip_spaces removes every space, of any width.
--    strip_separators removes what people write between digits, as in 03-1234-5678 or (03) 1234-5678. These are
--    spaces, hyphens, dashes, minus signs, the long-vowel mark ー, slashes, dots, parentheses and 〒.
--    dated removes a time of day after a date, so 1990-01-02 00:00:00 reads as 1990-01-02 (birth_date).
--    padded writes a one-digit part between separators with a leading zero, so 1990/1/2 reads as 1990/01/02, and
--    1990/1/12 and 1990/11/2 stay apart once the separators go (birth_date).
--    strip_legal_form removes a legal form (v_legal_regex).
--    kana_fold writes voiced kana as unvoiced, small kana as large, and ー as ウ (v_kana_fold_from to v_kana_fold_to).

CREATE OR REPLACE TEMP TABLE standardized AS
WITH admitted AS (  -- Each item of a record that isn't set aside is admitted once.
  SELECT DISTINCT m.*
  FROM mapped AS m
  WHERE m.id IS NOT NULL
    AND NOT `aig-sonpo-data-x.cif_dm_masked_data`.blank(m.id)
    AND m.id NOT IN (SELECT id FROM flagged)
)
SELECT
  id, item,
  NULLIF(REGEXP_REPLACE(TRANSLATE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(full_name), v_hiragana, v_katakana), r'[\s\x{3000}]+', ''), '') AS full_name,
  NULLIF(REGEXP_REPLACE(TRANSLATE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(person_name), v_hiragana, v_katakana), r'[\s\x{3000}]+', ''), '') AS person_name,
  NULLIF(REGEXP_REPLACE(TRANSLATE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(given_name), v_hiragana, v_katakana), r'[\s\x{3000}]+', ''), '') AS given_name,
  NULLIF(REGEXP_REPLACE(TRANSLATE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(company_name), v_hiragana, v_katakana), r'[\s\x{3000}]+', ''), '') AS company_name,
  NULLIF(TRANSLATE(REGEXP_REPLACE(TRANSLATE(REGEXP_REPLACE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(any_name), r'[\s\x{3000}]+', ''), v_hiragana, v_katakana),
                                  v_legal_regex, ''), v_kana_fold_from, v_kana_fold_to), '') AS any_name,
  NULLIF(address, '') AS address,
  NULLIF(address_code, '') AS address_code,
  NULLIF(REGEXP_REPLACE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(postal_code), r'[\s\x{3000}\-\x{2010}-\x{2015}\x{2212}\x{30fc}/.()〒]', ''), '') AS postal_code,
  NULLIF(prefecture, '') AS prefecture,
  NULLIF(town_code, '') AS town_code,
  NULLIF(city, '') AS city,
  NULLIF(REGEXP_REPLACE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(phone), r'[\s\x{3000}\-\x{2010}-\x{2015}\x{2212}\x{30fc}/.()〒]', ''), '') AS phone,
  NULLIF(REGEXP_REPLACE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(customer_id), r'[\s\x{3000}\-\x{2010}-\x{2015}\x{2212}\x{30fc}/.()〒]', ''), '') AS customer_id,
  -- dated, then padded: twice, as one pass leaves a part whose separator before it the last match took
  NULLIF(REGEXP_REPLACE(REGEXP_REPLACE(REGEXP_REPLACE(REGEXP_REPLACE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(birth_date), r'[ T][0-9]{1,2}:[0-9]{2}.*$', ''),
                                                      r'([^0-9])([0-9])([^0-9]|$)', r'\10\2\3'),
                                       r'([^0-9])([0-9])([^0-9]|$)', r'\10\2\3'),
                        r'[\s\x{3000}\-\x{2010}-\x{2015}\x{2212}\x{30fc}/.()〒]', ''), '') AS birth_date
FROM admitted;


-- record_values holds each value of the fields that a record can hold several of, once per record, however many of its
-- items give it. place is its first item, and tells the order of a record's values.
CREATE OR REPLACE TEMP TABLE record_values AS
SELECT id, f.field, f.value, MIN(item) AS place
FROM standardized, UNNEST([
  STRUCT('phone' AS field, phone AS value), STRUCT('customer_id', customer_id), STRUCT('address_code', address_code),
  STRUCT('address', address), STRUCT('postal_code', postal_code), STRUCT('prefecture', prefecture)
]) AS f
WHERE f.value IS NOT NULL
GROUP BY id, f.field, f.value;


-- 3. A name counts once, even if it is in two fields. If a person field and the company field hold the same name
--    as the company comparison reads it, without a legal form (v_legal_regex) once kana_fold is applied, or one of the
--    two begins the other (a column cut short), the name is one piece of evidence. So it is when one column is mapped
--    to both, or when an organization's record holds its name in the person columns with its legal form and in
--    its own column without. It is kept in the company field if that holds a written legal form, and in the
--    person fields otherwise, there the longer of the two (the company's if neither is), where person_name weighs it
--    by how many records hold it. batch_records holds each record of the batch once, from its first item, with each
--    name in its one field, its customer (its first customer ID, or its own ID if it has none) and its batch.
CREATE OR REPLACE TEMP TABLE batch_records AS
WITH read_as AS (
  SELECT *,
    NULLIF(TRANSLATE(REGEXP_REPLACE(full_name, v_legal_regex, ''), v_kana_fold_from, v_kana_fold_to), '') AS f,
    NULLIF(TRANSLATE(REGEXP_REPLACE(person_name, v_legal_regex, ''), v_kana_fold_from, v_kana_fold_to), '') AS p,
    NULLIF(TRANSLATE(REGEXP_REPLACE(company_name, v_legal_regex, ''), v_kana_fold_from, v_kana_fold_to), '') AS c
  FROM standardized WHERE item = 0
),
same AS (
  SELECT *,
    COALESCE(REGEXP_CONTAINS(company_name, v_legal_regex), FALSE) AS written,
    COALESCE(STARTS_WITH(f, c) OR STARTS_WITH(c, f), FALSE) AS same_full,
    COALESCE(STARTS_WITH(p, c) OR STARTS_WITH(c, p), FALSE) AS same_person
  FROM read_as
)
SELECT
  id, given_name, any_name, town_code, city, birth_date,
  IF(same_full AND written, NULL, full_name) AS full_name,
  IF(same_person AND written, NULL, IF(same_person AND LENGTH(c) >= LENGTH(p), company_name, person_name))
    AS person_name,
  IF((same_full OR same_person) AND NOT written, NULL, company_name) AS company_name,
  COALESCE('c' || first_customer_id, 'r' || id) AS customer, (SELECT batch FROM this_batch) AS batch
FROM same LEFT JOIN (SELECT id, MIN_BY(value, place) AS first_customer_id FROM record_values
                     WHERE field = 'customer_id' GROUP BY id) USING (id);


-- 4. A placeholder is a value held by so many records that it can't be one entity's, so it is no evidence. Every
--    placeholder is read as missing.
--    For person_name, company_name, address_code, address, phone and birth_date, a value is crowded if it reaches
--    the field's bar and at least v_crowd customers hold it. The bar is v_placeholder_min records, or v_spread times the
--    field's records per value if that is more. A crowded value is a placeholder if its own pairs outnumber the pairs
--    that all the field's uncrowded values make together. With n a value's records, C(n, 2) = n(n − 1)/2 its pairs,
--    and records / values the field's filled records over its distinct values:
--      placeholder ⇔ n ≥ max(v_placeholder_min, ⌈v_spread · records / values⌉) ∧ customers ≥ v_crowd
--                    ∧ C(n, 2) > Σ C(m, 2) over the field's uncrowded values, m each one's records
--    A customer ID is a placeholder if it reaches its field's bar, n ≥ max(…) alone. Its customers and pairs aren't
--    tested.
--    Blanking one field's placeholder changes no other field's record counts. A person_name placeholder also blanks
--    full_name, given_name and any_name, but those fields aren't counted. A record's customer is its customer ID as
--    read, or its own ID if it has none, and records keeps it (customer), so a customer ID blanked later counts as it
--    did. Every field's placeholders are then found at once, and section 5 blanks them as it writes the records.
--    The run's placeholders stay, and each keeps the batch that brought it and n, the records that hold it, this
--    batch's added. An update counts as a
--    build of the same records would: the run's records are stored with its placeholders blanked, so each run
--    placeholder counts by its n, in its field's records per value and pairs, and as crowded if it reaches the bar.
--    (Its customers only grow, so it holds as many as it did when found.) So a batch given twice changes nothing.
--    A run placeholder stays one even where a build of the run's records would no longer find it. With v_lookup, no
--    placeholder is found and no count changes.
--    A record counts once for each different value it holds of a field, so a dummy phone counts wherever a list holds
--    it.
CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.placeholders AS
-- counted holds each value of the run's records and the batch's, with its record's customer ('c' and 'r' keep a
-- customer ID and a record ID apart). The run's records were written with the run's placeholders already blanked; the
-- batch's are as read. Each step below names the one before it once or twice, as BigQuery computes a WITH again where
-- it is named.
WITH counted AS (
  SELECT f.field, f.value, customer
  FROM (SELECT person_name, company_name, birth_date, customer FROM `aig-sonpo-data-x.cif_dm_masked_data`.records WHERE NOT v_lookup
        UNION ALL SELECT person_name, company_name, birth_date, customer FROM batch_records),
    UNNEST([STRUCT('person_name' AS field, person_name AS value), STRUCT('company_name', company_name),
            STRUCT('birth_date', birth_date)]) AS f
  UNION ALL
  SELECT f.field, value, customer
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.records,
    UNNEST([STRUCT('phone' AS field, phones AS items), STRUCT('customer_id', customer_ids),
            STRUCT('address_code', address_codes), STRUCT('address', addresses)]) AS f, UNNEST(f.items) AS value
  WHERE NOT v_lookup
  UNION ALL
  SELECT v.field, v.value, batch_records.customer FROM record_values AS v JOIN batch_records USING (id)
  WHERE v.field IN ('phone', 'customer_id', 'address_code', 'address')
),
value_counts AS (  -- Each field's values, with their records (n) and customers.
  SELECT field, value, COUNT(*) AS n, COUNT(DISTINCT customer) AS customers
  FROM counted WHERE value IS NOT NULL GROUP BY field, value
),
-- valued holds every value and every run placeholder (held), n its records now: a run placeholder's before this
-- batch, and the batch's.
valued AS (
  SELECT COALESCE(v.field, k.field) AS field, COALESCE(v.value, k.value) AS value,
         IF(k.field IS NULL, v.n, k.n + IF(v_lookup, 0, COALESCE(v.n, 0))) AS n, v.customers,
         k.field IS NOT NULL AS held, k.batch
  FROM value_counts AS v FULL JOIN `aig-sonpo-data-x.cif_dm_masked_data`.placeholders AS k ON k.field = v.field AND k.value = v.value
),
-- Each field gets its bar (at_least), from its records per value, and the number of pairs that all its values make
-- together (all_pairs). A value held by n records makes n(n-1)/2 pairs.
field_bars AS (
  SELECT field, GREATEST(v_placeholder_min, CAST(CEIL(v_spread * SUM(n) / GREATEST(COUNT(*), 1)) AS INT64)) AS at_least,
         SUM(`aig-sonpo-data-x.cif_dm_masked_data`.pairs_of(n)) AS all_pairs
  FROM valued GROUP BY field
),
-- A value is crowded if it reaches the bar and enough customers hold it; a customer ID, or a run placeholder, needs
-- only the bar.
flagged AS (
  SELECT v.field, v.value, v.n, v.held, v.batch, b.all_pairs,
         v.n >= b.at_least AND (v.field = 'customer_id' OR v.held OR v.customers >= v_crowd) AS crowded
  FROM valued AS v JOIN field_bars AS b USING (field)
),
crowded_pairs AS (SELECT field, SUM(`aig-sonpo-data-x.cif_dm_masked_data`.pairs_of(n)) AS pairs FROM flagged WHERE crowded GROUP BY field)
-- Every run placeholder stays. A crowded value is a new placeholder if its own pairs outnumber those of all the
-- field's values that aren't crowded.
SELECT f.field, f.value, f.n, IF(f.held, f.batch, (SELECT batch FROM this_batch)) AS batch
FROM flagged AS f LEFT JOIN crowded_pairs AS p USING (field)
WHERE f.held
   OR (NOT v_lookup AND f.crowded AND (f.field = 'customer_id' OR `aig-sonpo-data-x.cif_dm_masked_data`.pairs_of(f.n) > f.all_pairs - p.pairs));

-- 5. The records are written with the copies of their fields that the keys and comparisons read. Each copy is a chain
--    of steps from a field, and is named field__steps, as person_name__kana_fold is. The batch's records are
--    written, and so is every run's record that holds a placeholder this batch found. That record is made again with
--    the placeholder read as missing, and so are its copies. It joins the batch's in batch_records and record_values,
--    where its own batch, an earlier one, tells it from them. A run's first batch finds no record to make again.
--    These are the steps section 2 doesn't list:
--    address applies NFKC, writes 丁目, 番 or 番地 after a number as a dash, and drops 号 after a number. It then
--    keeps the address up to the first space after the street number, which drops the building and room. Last, it
--    removes every space and cuts the address's own prefecture off its start. So 東京都千代田区丸の内1丁目2番3号
--    ABCビル5F becomes 千代田区丸の内1-2-3.
--    first3 and last3 keep a value's first or last three characters, and initial keeps its first character.
--    long_vowel writes a long vowel one way, so サトウ, サトオ and サトー read alike (kana_fold has made ー into ウ).

INSERT INTO batch_records (id, given_name, any_name, town_code, city, birth_date, full_name, person_name, company_name,
                           customer, batch)
WITH found AS (SELECT field, value FROM `aig-sonpo-data-x.cif_dm_masked_data`.placeholders WHERE batch = (SELECT batch FROM this_batch))
SELECT id, given_name, any_name, town_code, city, birth_date, full_name, person_name, company_name, customer, batch
FROM `aig-sonpo-data-x.cif_dm_masked_data`.records
WHERE person_name IN (SELECT value FROM found WHERE field = 'person_name')
   OR company_name IN (SELECT value FROM found WHERE field = 'company_name')
   OR birth_date IN (SELECT value FROM found WHERE field = 'birth_date')
   OR id IN (
     SELECT v.id
     FROM (SELECT id, f.field, value
           FROM `aig-sonpo-data-x.cif_dm_masked_data`.records,
             UNNEST([STRUCT('phone' AS field, phones AS items), STRUCT('customer_id', customer_ids),
                     STRUCT('address_code', address_codes), STRUCT('address', addresses)]) AS f,
             UNNEST(f.items) AS value) AS v
     JOIN found ON found.field = v.field AND found.value = v.value
   );
SET v_condition_2 = (EXISTS(SELECT 1 FROM batch_records WHERE batch < (SELECT batch FROM this_batch)));
IF v_condition_2 THEN

INSERT INTO record_values (id, field, value, place)
SELECT id, f.field, value, place
FROM `aig-sonpo-data-x.cif_dm_masked_data`.records,
  UNNEST([STRUCT('phone' AS field, phones AS items), STRUCT('customer_id', customer_ids),
          STRUCT('address_code', address_codes), STRUCT('address', addresses),
          STRUCT('postal_code', postal_codes), STRUCT('prefecture', prefectures)]) AS f,
  UNNEST(f.items) AS value WITH OFFSET AS place
WHERE id IN (SELECT id FROM batch_records);
END IF;
IF v_condition_2 THEN

-- The records made again leave the table here, and the INSERT below writes them anew.
DELETE FROM `aig-sonpo-data-x.cif_dm_masked_data`.records WHERE id IN (SELECT id FROM batch_records);
END IF;

INSERT INTO `aig-sonpo-data-x.cif_dm_masked_data`.records
-- kept_values holds each record's values, less every placeholder. lists gathers them again, each field's as one list in
-- its order. It adds the copies of an address and the first three characters that the keys read, each once per record.
WITH kept_values AS (
  SELECT v.id, v.field, v.value, v.place
  FROM record_values AS v LEFT JOIN `aig-sonpo-data-x.cif_dm_masked_data`.placeholders AS p ON p.field = v.field AND p.value = v.value
  WHERE p.value IS NULL
),
address_copies AS (
  SELECT id, place,
    NULLIF(REGEXP_REPLACE(REPLACE(REGEXP_REPLACE(`aig-sonpo-data-x.cif_dm_masked_data`.trimmed(
      REGEXP_REPLACE(REGEXP_REPLACE(REGEXP_REPLACE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(value), r'(\d+)丁目', r'\1-'), r'(\d+)番地?', r'\1-'), r'(\d+)号', r'\1')),
      r'^(.*?[0-9][^ ]*) .*$', r'\1'), ' ', ''), v_prefecture_regex, ''), '') AS value
  FROM kept_values WHERE field = 'address'
),
lists AS (
  SELECT id,
    ARRAY_AGG(IF(field = 'phone', value, NULL) IGNORE NULLS ORDER BY place) AS phones,
    ARRAY_AGG(IF(field = 'customer_id', value, NULL) IGNORE NULLS ORDER BY place) AS customer_ids,
    ARRAY_AGG(IF(field = 'address_code', value, NULL) IGNORE NULLS ORDER BY place) AS address_codes,
    ARRAY_AGG(IF(field = 'address', value, NULL) IGNORE NULLS ORDER BY place) AS addresses,
    ARRAY_AGG(IF(field = 'postal_code', value, NULL) IGNORE NULLS ORDER BY place) AS postal_codes,
    ARRAY_AGG(IF(field = 'prefecture', value, NULL) IGNORE NULLS ORDER BY place) AS prefectures,
    ARRAY_AGG(IF(field = 'address__address', value, NULL) IGNORE NULLS ORDER BY place) AS addresses__address,
    ARRAY_AGG(IF(field = 'address__address_first3', value, NULL) IGNORE NULLS ORDER BY place)
      AS addresses__address_first3
  FROM (
    SELECT id, field, value, place FROM kept_values
    UNION ALL SELECT id, 'address__address', value, MIN(place) FROM address_copies GROUP BY id, value
    UNION ALL SELECT id, 'address__address_first3', SUBSTR(value, 1, 3), MIN(place) FROM address_copies
              GROUP BY id, SUBSTR(value, 1, 3)
  )
  GROUP BY id
),
-- marked holds the batch's records and the run's records made again, with their fields but not yet their copies:
-- person_placeholder is TRUE if a record's person_name is a placeholder, and company_placeholder if its
-- company_name is.
marked AS (
  SELECT *,
    person_name IN (SELECT value FROM `aig-sonpo-data-x.cif_dm_masked_data`.placeholders WHERE field = 'person_name') AS person_placeholder,
    company_name IN (SELECT value FROM `aig-sonpo-data-x.cif_dm_masked_data`.placeholders WHERE field = 'company_name') AS company_placeholder
  FROM batch_records
),
-- Every placeholder is read as missing. A person_name placeholder also blanks full_name, given_name and any_name,
-- since those fields come from the same columns. A company_name placeholder blanks any_name only where the record
-- has no person_name, as any_name is the person's name where there is one (mapping.sql).
blanked AS (
  SELECT * EXCEPT (person_placeholder, company_placeholder) REPLACE (
    IF(person_placeholder, NULL, full_name) AS full_name,
    IF(person_placeholder, NULL, given_name) AS given_name,
    IF(person_placeholder OR (company_placeholder AND person_name IS NULL), NULL, any_name) AS any_name,
    IF(person_placeholder, NULL, person_name) AS person_name,
    IF(company_placeholder, NULL, company_name) AS company_name,
    IF(birth_date IN (SELECT value FROM `aig-sonpo-data-x.cif_dm_masked_data`.placeholders WHERE field = 'birth_date'), NULL, birth_date) AS birth_date)
  FROM marked
),
copies AS (
  SELECT
    *,
    NULLIF(TRANSLATE(person_name, v_kana_fold_from, v_kana_fold_to), '') AS person_name__kana_fold,
    NULLIF(TRANSLATE(REGEXP_REPLACE(`aig-sonpo-data-x.cif_dm_masked_data`.nfkc(company_name), v_legal_regex, ''), v_kana_fold_from, v_kana_fold_to), '')
      AS company_name__nfkc_strip_legal_form_kana_fold,
    NULLIF(TRANSLATE(given_name, v_kana_fold_from, v_kana_fold_to), '') AS given_name__kana_fold
  FROM blanked
),
readings AS (
  SELECT
    *,
    NULLIF(REGEXP_REPLACE(REGEXP_REPLACE(person_name__kana_fold, r'([オコソトノホモヨロ])[ウオ]', r'\1ウ'),
                          r'([エケセテネヘメレ])[イエ]', r'\1イ'), '') AS person_name__kana_fold_long_vowel,
    -- one_byte is the copy that the letters below and near_name read. It is NULL unless the name is katakana alone.
    -- Each katakana becomes a one-byte character of its own (v_one_byte), so DuckDB's own distance, which counts bytes,
    -- compares it character by character. BigQuery's JavaScript functions give the copy the same distance.
    IF(REGEXP_CONTAINS(person_name__kana_fold, r'^[\x{30a0}-\x{30ff}]+$'), TRANSLATE(person_name__kana_fold, v_katakana_block, v_one_byte), NULL)
      AS person_name__kana_fold_one_byte
  FROM copies
),
lettered AS (
  -- letters is the set of katakana a name holds, as two bit masks over its one-byte copy's codes. lo covers codes
  -- 1–63, and hi covers codes 64–96. One pass over the name makes both. name_jw_most (functions.sql) bounds the
  -- Jaro–Winkler of two names with them.
  SELECT *, (SELECT STRUCT(COALESCE(BIT_OR(IF(UNICODE(c) < 64, CAST(1 AS INT64) << (UNICODE(c) - 1), 0)), 0) AS lo,
                           COALESCE(BIT_OR(IF(UNICODE(c) >= 64, CAST(1 AS INT64) << (UNICODE(c) - 64), 0)), 0) AS hi)
             FROM UNNEST(SPLIT(person_name__kana_fold_one_byte, '')) AS c) AS letters
  FROM readings
)
-- A field of several values has its first beside the list, for people to read.
SELECT
  id, given_name, any_name, `aig-sonpo-data-x.cif_dm_masked_data`.first_item(addresses) AS address, `aig-sonpo-data-x.cif_dm_masked_data`.first_item(address_codes) AS address_code,
  `aig-sonpo-data-x.cif_dm_masked_data`.first_item(postal_codes) AS postal_code, `aig-sonpo-data-x.cif_dm_masked_data`.first_item(prefectures) AS prefecture, town_code, city,
  `aig-sonpo-data-x.cif_dm_masked_data`.first_item(phones) AS phone, `aig-sonpo-data-x.cif_dm_masked_data`.first_item(customer_ids) AS customer_id, birth_date,
  full_name, person_name, company_name,
  COALESCE(phones, ARRAY<STRING>[]) AS phones, COALESCE(customer_ids, ARRAY<STRING>[]) AS customer_ids,
  COALESCE(address_codes, ARRAY<STRING>[]) AS address_codes, COALESCE(addresses, ARRAY<STRING>[]) AS addresses,
  COALESCE(postal_codes, ARRAY<STRING>[]) AS postal_codes, COALESCE(prefectures, ARRAY<STRING>[]) AS prefectures,
  COALESCE(addresses__address, ARRAY<STRING>[]) AS addresses__address,
  COALESCE(addresses__address_first3, ARRAY<STRING>[]) AS addresses__address_first3,
  person_name__kana_fold, company_name__nfkc_strip_legal_form_kana_fold,
  given_name__kana_fold, person_name__kana_fold_long_vowel,
  person_name__kana_fold_one_byte,
  NULLIF(SUBSTR(person_name__kana_fold_long_vowel, -3), '') AS person_name__kana_fold_long_vowel_last3,
  IF(person_name__kana_fold_one_byte IS NULL, NULL, letters.lo) AS person_name__kana_fold_letters_lo,
  IF(person_name__kana_fold_one_byte IS NULL, NULL, letters.hi) AS person_name__kana_fold_letters_hi,
  customer, batch
FROM lettered LEFT JOIN lists USING (id);

-- made_rule_keys makes the batch's rule keys (in a lookup, every record's, as its index starts empty). A record has a
-- key for each of its phones, addresses and customer IDs, and for each two of them that a rule joins. CHR(31) joins a
-- key's fields: no field holds it (functions.sql's read_value), so two lists of values never make the same key.
CREATE OR REPLACE TEMP TABLE made_rule_keys AS
WITH keyed AS (SELECT * FROM `aig-sonpo-data-x.cif_dm_masked_data`.records WHERE v_lookup OR id IN (SELECT id FROM batch_records))
SELECT rules.i, key, id FROM (
  SELECT 'X1_CIF_FULL_NAME' AS rule, cif || CHR(31) || full_name AS key, id
    FROM keyed, UNNEST(customer_ids) AS cif
  UNION ALL SELECT 'X2_CIF_COMPANY_NAME', cif || CHR(31) || company_name, id
    FROM keyed, UNNEST(customer_ids) AS cif
  UNION ALL SELECT 'X3_CIF_PHONE', cif || CHR(31) || p, id
    FROM keyed, UNNEST(customer_ids) AS cif, UNNEST(phones) AS p
  UNION ALL SELECT 'X4_FULL_NAME_ADDRCD_PHONE', full_name || CHR(31) || code || CHR(31) || p, id
    FROM keyed, UNNEST(address_codes) AS code, UNNEST(phones) AS p
  UNION ALL SELECT 'X5_COMPANY_NAME_ADDRCD_PHONE', company_name || CHR(31) || code || CHR(31) || p, id
    FROM keyed, UNNEST(address_codes) AS code, UNNEST(phones) AS p
  UNION ALL SELECT 'F1_NAME~_ADDRCD_PHONE', code || CHR(31) || p, id
    FROM keyed, UNNEST(address_codes) AS code, UNNEST(phones) AS p
  UNION ALL SELECT 'F2_NAME~_ADDRESS~_PHONE', p || CHR(31) || start, id
    FROM keyed, UNNEST(phones) AS p, UNNEST(addresses__address_first3) AS start
  UNION ALL SELECT 'F3_NAME~_CIF', cif, id
    FROM keyed, UNNEST(customer_ids) AS cif
  UNION ALL SELECT 'F4_NAME_ADDRCD_PHONE~', person_name || CHR(31) || code, id
    FROM keyed, UNNEST(address_codes) AS code
  UNION ALL SELECT 'F5_COMPANY~_PHONE_POSTAL', p || CHR(31) || postal, id
    FROM keyed, UNNEST(phones) AS p, UNNEST(postal_codes) AS postal
  UNION ALL SELECT 'F6_COMPANY~_ADDRCD_PHONE', code || CHR(31) || p, id
    FROM keyed, UNNEST(address_codes) AS code, UNNEST(phones) AS p
  UNION ALL SELECT 'X6_GIVEN_ADDRCD_PHONE', given_name || CHR(31) || code || CHR(31) || p, id
    FROM keyed, UNNEST(address_codes) AS code, UNNEST(phones) AS p
) JOIN (SELECT rule, i FROM UNNEST(`aig-sonpo-data-x.cif_dm_masked_data`.rule_names()) AS rule WITH OFFSET AS i) AS rules USING (rule)
WHERE key IS NOT NULL;

-- rule_keys is the index: every record's rule keys. A record made again gets its new keys in place of its old ones.
CREATE TABLE IF NOT EXISTS `aig-sonpo-data-x.cif_dm_masked_data`.rule_keys CLUSTER BY key AS SELECT i, key, id FROM made_rule_keys WHERE FALSE;
IF v_condition_2 THEN

DELETE FROM `aig-sonpo-data-x.cif_dm_masked_data`.rule_keys WHERE id IN (SELECT id FROM batch_records);
END IF;

INSERT INTO `aig-sonpo-data-x.cif_dm_masked_data`.rule_keys SELECT i, key, id FROM made_rule_keys;

CREATE OR REPLACE TEMP TABLE rule_blocks AS
SELECT i, key, id, id IN (SELECT id FROM batch_records) AS in_batch, COUNT(*) OVER (PARTITION BY i, key) AS n
FROM `aig-sonpo-data-x.cif_dm_masked_data`.rule_keys
JOIN (SELECT DISTINCT i, key FROM made_rule_keys WHERE id IN (SELECT id FROM batch_records)) USING (i, key);


-- ==================== 2. The points ====================
-- A pair's points are its log2 odds of being one person: the prior, plus each comparison's bits at the pair's level,
-- added in the model's order, so that the sum is Splink's to the last bit.
-- The same name (level 6) weighs by how rare it is. Two records share a name that n of the run's named records hold
-- by chance (n − 1)/(named − 1) of the time. That is the name's own u, in place of the level's, so its bits are
-- name_most − log2(n − 1), where name_most is what a name that only two records hold is worth. Averaged over the
-- records, the names' u is the level's.

-- name_counts holds how many of the run's records hold each name. A lookup reads the run's.
-- shortcut: counted again in each job, a scan of every name; keep it by batch should an update's bytes call for it. A
-- pair keeps the points its name's count gave when it was scored.
CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.name_counts CLUSTER BY person_name AS
SELECT person_name, COUNT(*) AS n FROM `aig-sonpo-data-x.cif_dm_masked_data`.records WHERE person_name IS NOT NULL GROUP BY person_name;

-- level_bits holds, in one row, the prior and an array of bits for each comparison: the bits of level γ are at
-- OFFSET(γ + 1), so a missing side (level -1) is at OFFSET(0) and weighs 0. fit.sql's model has every level from 0 up.
CREATE OR REPLACE TEMP TABLE level_bits AS
WITH size AS (SELECT COUNT(*) + v_outside AS run_records, (SELECT SUM(n) FROM `aig-sonpo-data-x.cif_dm_masked_data`.name_counts) AS named FROM `aig-sonpo-data-x.cif_dm_masked_data`.records),
rate AS (  -- λ is a per-pair rate, so it is rescaled to the run's size, as fit_model.py's fitted() does, and held a hair
           -- under 1, so that its log-odds stay finite (fit_model.py's LAMBDA_CAP)
  SELECT LEAST(f.probability * (f.fit_records - 1) / GREATEST(size.run_records - 1, 1),
               1 - CAST(0.000000001 AS FLOAT64)) AS rate
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.fit AS f, size
),
prior AS (  -- the prior is fit's own if the run has as many records as when fit ran, else the rescaled λ's bits
  SELECT IF(f.records = size.run_records, f.prior_bits, LOG(rate.rate / (1 - rate.rate), 2)) AS prior_bits
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.fit AS f, size, rate
)
SELECT
  (SELECT prior_bits FROM prior) AS prior_bits,
  ARRAY_CONCAT([CAST(0 AS FLOAT64)], ARRAY(SELECT bits FROM `aig-sonpo-data-x.cif_dm_masked_data`.model WHERE comparison = 'name' ORDER BY gamma)) AS name,
  ARRAY_CONCAT([CAST(0 AS FLOAT64)], ARRAY(SELECT bits FROM `aig-sonpo-data-x.cif_dm_masked_data`.model WHERE comparison = 'company' ORDER BY gamma)) AS company,
  ARRAY_CONCAT([CAST(0 AS FLOAT64)], ARRAY(SELECT bits FROM `aig-sonpo-data-x.cif_dm_masked_data`.model WHERE comparison = 'address' ORDER BY gamma)) AS address,
  ARRAY_CONCAT([CAST(0 AS FLOAT64)], ARRAY(SELECT bits FROM `aig-sonpo-data-x.cif_dm_masked_data`.model WHERE comparison = 'phone' ORDER BY gamma)) AS phone,
  ARRAY_CONCAT([CAST(0 AS FLOAT64)], ARRAY(SELECT bits FROM `aig-sonpo-data-x.cif_dm_masked_data`.model WHERE comparison = 'cif' ORDER BY gamma)) AS cif,
  ARRAY_CONCAT([CAST(0 AS FLOAT64)], ARRAY(SELECT bits FROM `aig-sonpo-data-x.cif_dm_masked_data`.model WHERE comparison = 'birth' ORDER BY gamma)) AS birth,
  (SELECT m.bits + LOG(m.file_u * GREATEST(size.named - 1, 1), 2) FROM `aig-sonpo-data-x.cif_dm_masked_data`.model AS m, size
   WHERE m.comparison = 'name' AND m.gamma = 6) AS name_most;

-- made_keys makes the keys of the batch's records (in a lookup, of every record) from their parts, a value each. A
-- record has a part for each of its phones, addresses and customer IDs, so two records that share any of them share a
-- key. The parts:
--   name, name_first, name_last   the name's reading, and its first and its last letter. The letters and the given name
--                 are made only for a record that holds more than a name, as they make keys with another field alone.
--   rare_name     a name that few enough records hold for it to reach v_keep_from with nothing else. A record's name can
--                 only become commoner, so an index made when it was rare misses no pair.
--   …_typo        the value whole, and the value with each character left out in turn, so that two values one typo
--                 apart share one. In a run of equal characters any gives the same value, so only the first is made.
--   …_if_address  the field of a record that holds an address, a code or a postal code
-- A customer ID makes parts only if the model gives its agreement some weight. IDs handed out in sequence share their
-- …_typo values by chance, as many as their neighbours make.
-- same is the number of keys that two records with the same values share, on one of those keys, and NULL on the others:
-- the key plan counts such a pair once.
-- shortcut: two values of one record that are one typo apart share a key, so that record stands in their block twice,
-- and n counts it twice; make the keys DISTINCT if many records hold such values.
CREATE OR REPLACE TEMP TABLE made_keys AS
WITH keyed AS (
  SELECT r.*, nc.n AS held, w,
         ARRAY_LENGTH(r.address_codes) + ARRAY_LENGTH(r.addresses__address) + ARRAY_LENGTH(r.postal_codes) > 0
           AS has_address,
         EXISTS (SELECT 1 FROM UNNEST(w.cif) AS weight WHERE weight > 0) AS cif_weighs
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.records AS r LEFT JOIN `aig-sonpo-data-x.cif_dm_masked_data`.name_counts AS nc ON nc.person_name = r.person_name CROSS JOIN level_bits AS w
  WHERE v_lookup OR id IN (SELECT id FROM batch_records)
),
typed AS (  -- the values that …_typo parts are made of
  SELECT id, 'birth_typo' AS part, birth_date AS x FROM keyed WHERE birth_date IS NOT NULL
  UNION ALL SELECT id, 'phone_typo', p FROM keyed, UNNEST(phones) AS p
  UNION ALL SELECT id, 'name_typo', person_name__kana_fold FROM keyed WHERE has_address AND person_name IS NOT NULL
  UNION ALL SELECT id, 'cif_typo', cif FROM keyed, UNNEST(customer_ids) AS cif WHERE cif_weighs
),
typos AS (
  SELECT id, part, i > LENGTH(x) AS whole, SUBSTR(x, 1, i - 1) || SUBSTR(x, i + 1) AS v, ARRAY_LENGTH(cuts) AS made
  FROM (SELECT id, part, x,  -- cuts: the places whose character is left out, and one past the end for the whole value
               ARRAY(SELECT i FROM UNNEST(GENERATE_ARRAY(1, LENGTH(x) + 1)) AS i
                     WHERE i = 1 OR i > LENGTH(x) OR SUBSTR(x, i - 1, 1) <> SUBSTR(x, i, 1)) AS cuts
        FROM typed),
    UNNEST(cuts) AS i
),
parts AS (
  SELECT id, p.part, p.v, 1 AS same
  FROM (SELECT *, has_address OR birth_date IS NOT NULL OR ARRAY_LENGTH(phones) > 0 AS has_more FROM keyed) AS k,
    UNNEST([
      STRUCT('name' AS part, k.person_name__kana_fold_long_vowel AS v),
      STRUCT('rare_name', IF(NOT v_lookup AND k.w.prior_bits + `aig-sonpo-data-x.cif_dm_masked_data`.name_bits(6, k.held, k.w) >= v_keep_from,
                             k.person_name, NULL)),
      STRUCT('name_first', IF(k.has_more, SUBSTR(k.person_name__kana_fold_long_vowel, 1, 1), NULL)),
      STRUCT('name_last', IF(k.has_more, SUBSTR(k.person_name__kana_fold_long_vowel, -1), NULL)),
      STRUCT('given', IF(k.has_more, k.given_name__kana_fold, NULL)),
      STRUCT('company', k.company_name__nfkc_strip_legal_form_kana_fold),
      STRUCT('birth', k.birth_date),
      STRUCT('name_if_address', IF(k.has_address, k.person_name__kana_fold_long_vowel, NULL)),
      STRUCT('given_if_address', IF(k.has_address, k.given_name__kana_fold, NULL)),
      STRUCT('company_if_address', IF(k.has_address, k.company_name__nfkc_strip_legal_form_kana_fold, NULL)),
      STRUCT('birth_if_address', IF(k.has_address, k.birth_date, NULL))
    ]) AS p
  WHERE p.v IS NOT NULL
  UNION ALL SELECT id, 'phone', v, 1 FROM keyed, UNNEST(phones) AS v
  UNION ALL SELECT id, 'postal', v, 1 FROM keyed, UNNEST(postal_codes) AS v
  UNION ALL SELECT id, 'address_code', v, 1 FROM keyed, UNNEST(address_codes) AS v
  UNION ALL SELECT id, 'address', v, 1 FROM keyed, UNNEST(addresses__address) AS v
  UNION ALL SELECT id, 'address_start', v, 1 FROM keyed, UNNEST(addresses__address_first3) AS v
  UNION ALL SELECT id, 'cif', v, 1 FROM keyed, UNNEST(customer_ids) AS v WHERE cif_weighs
  UNION ALL SELECT id, part, v, IF(whole, made, NULL) FROM typos
),
made AS (  -- the generators that this job makes the keys of
  SELECT k.g, k.parts[OFFSET(0)] AS part, k.parts[SAFE_OFFSET(1)] AS other FROM UNNEST(`aig-sonpo-data-x.cif_dm_masked_data`.key_generators()) AS k
  WHERE k.g IN (SELECT g FROM `aig-sonpo-data-x.cif_dm_masked_data`.planned_keys) OR NOT EXISTS (SELECT 1 FROM `aig-sonpo-data-x.cif_dm_masked_data`.planned_keys)
)
-- A key is kept as key_hash of its text, an INT64, because every join and GROUP BY below moves the keys, and an INT64
-- is smaller than most texts. Two texts with the same hash put their two blocks together. That block lists more pairs
-- for the model to score, and if it reaches v_oversized records, the gate treats it as it treats any such block.
SELECT made.g, `aig-sonpo-data-x.cif_dm_masked_data`.key_hash(a.v) AS key, a.id, a.same
FROM made JOIN parts AS a ON a.part = made.part WHERE made.other IS NULL
UNION ALL
SELECT made.g, `aig-sonpo-data-x.cif_dm_masked_data`.key_hash(a.v || CHR(31) || b.v), a.id, a.same * b.same
FROM made JOIN parts AS a ON a.part = made.part JOIN parts AS b ON b.part = made.other AND b.id = a.id;

-- every_key is the index: every record's keys. An update writes its batch's here. The build does once it has its plan
-- (step 4).
CREATE TABLE IF NOT EXISTS `aig-sonpo-data-x.cif_dm_masked_data`.every_key CLUSTER BY key AS SELECT g, key, id FROM made_keys WHERE FALSE;
IF v_condition_2 THEN

DELETE FROM `aig-sonpo-data-x.cif_dm_masked_data`.every_key WHERE id IN (SELECT id FROM batch_records);
END IF;

INSERT INTO `aig-sonpo-data-x.cif_dm_masked_data`.every_key SELECT g, key, id FROM made_keys;

-- block_size gives the whole size of a block that a lookup read only a part of. In an update it is empty.
CREATE TEMP TABLE IF NOT EXISTS block_size (g INT64, key INT64, n INT64);

-- key_blocks holds every record of each block that the batch is in, and n, the block's size in the run. A block of one
-- makes no pair, so it is left out, but a lookup keeps its own record's. In a build, every record is the batch's, and
-- the index is still empty: its blocks are those of the keys made, every generator's. again, which only a build's
-- plan needs, is how many of the record's pairs in the block it would count again, as they share the generator's other
-- keys too.
CREATE OR REPLACE TEMP TABLE key_blocks AS
WITH touched AS (  -- held: the block's records in records, all of them but in a lookup
  SELECT e.g, e.key, e.id, COUNT(*) OVER (PARTITION BY e.g, e.key) AS held
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.every_key AS e
  JOIN (SELECT DISTINCT g, key FROM made_keys WHERE id IN (SELECT id FROM batch_records)) USING (g, key)
  WHERE v_lookup OR e.g IN (SELECT g FROM `aig-sonpo-data-x.cif_dm_masked_data`.planned_keys WHERE lists)
)
SELECT t.g, t.key, t.id, t.id IN (SELECT id FROM batch_records) AS in_batch, COALESCE(u.n, t.held) AS n, 0 AS again
FROM touched AS t LEFT JOIN block_size AS u USING (g, key)
WHERE (t.held > 1 OR v_lookup)
  AND (COALESCE(u.n, t.held) > 1 OR t.id IN (SELECT id FROM batch_records));

CREATE OR REPLACE TEMP TABLE key_plan AS
SELECT CAST(NULL AS STRING) AS plan, ARRAY_AGG(g) AS kept FROM `aig-sonpo-data-x.cif_dm_masked_data`.planned_keys WHERE lists OR v_lookup;

-- big_blocks holds the blocks of v_oversized records or more, for steps 5 and 6, and lists says whether their generator
-- lists pairs in this job. It is a table of its own because BigQuery bills a scan of key_blocks whole, whatever its
-- WHERE keeps.
CREATE OR REPLACE TEMP TABLE big_blocks AS
SELECT b.*, b.g IN UNNEST((SELECT kept FROM key_plan)) AS lists
FROM key_blocks AS b WHERE b.n >= v_oversized AND b.g IN (SELECT g FROM `aig-sonpo-data-x.cif_dm_masked_data`.planned_keys);

-- listed holds every pair of the smaller blocks that the batch is in. mask has a bit for each generator that lists it.
-- The generators that the plan leaves out go before the join: DuckDB would otherwise make their pairs too, which can be
-- most of all, and drop them after it.
CREATE OR REPLACE TEMP TABLE listed AS
SELECT LEAST(a.id, b.id) AS l, GREATEST(a.id, b.id) AS r, BIT_OR(CAST(1 AS INT64) << a.g) AS mask
FROM (SELECT g, key, id FROM key_blocks
      WHERE in_batch AND n < v_oversized AND g IN (SELECT g FROM key_plan, UNNEST(kept) AS g)) AS a
JOIN key_blocks AS b ON a.g = b.g AND a.key = b.key AND a.id <> b.id AND (NOT b.in_batch OR a.id < b.id)
GROUP BY l, r;


-- ==================== 5. The gate ====================
-- A placeholder makes no key (records.sql blanks it), so a block of v_oversized records or more is a common value: a
-- big family's name, or a dummy phone that too few customers hold to be blanked. Few of its pairs are matches, and
-- they grow with the square of its size. So the gate scores a sample first, and lists the block only if a sampled pair
-- has v_search_floor points or more.
--   - The sample pairs the block's first v_oversized batch records by hash with its first v_oversized records, less the
--     pairs already listed. Only a twins' head is sampled.
--   - shortcut: a block of more than v_largest_listed records is never listed, and a pair that only it holds is lost.
--     The keys that join its field to another find the pairs that could score. The report counts these blocks.
-- gated gives each big block its verdict: listed, or why not. It also names the block's head, and holds the mask of its
-- generator and its twins' (NULL where the block lists no pairs).
CREATE OR REPLACE TEMP TABLE gated AS
WITH
-- twins finds the big blocks of two generators that hold the same records, such as a name's and its reading's. The
-- first generator's is the head: it alone is sampled and lists the pairs, with every twin's bit in mask.
-- shortcut: two blocks are taken as the same if their sizes, least and greatest IDs and XORed ID hashes are equal; two
-- others would be so 2^-60 of the time. Smaller twins aren't looked for: their pairs are listed twice and kept once.
prints AS (
  SELECT g, key, n, BIT_XOR(`aig-sonpo-data-x.cif_dm_masked_data`.er_hash(id)) AS print, MIN(id) AS lo, MAX(id) AS hi
  FROM big_blocks WHERE lists GROUP BY g, key, n
),
twins AS (  -- the head is the first generator's least key; its other blocks of the same records head themselves
  SELECT p.g, p.key, s.mask, p.first_g AS head_g, IF(p.g = p.first_g, p.key, p.first_key) AS head_key
  FROM (SELECT g, key, n, print, lo, hi,
               FIRST_VALUE(g) OVER (PARTITION BY n, print, lo, hi ORDER BY g, key) AS first_g,
               FIRST_VALUE(key) OVER (PARTITION BY n, print, lo, hi ORDER BY g, key) AS first_key
        FROM prints) AS p
  JOIN (SELECT n, print, lo, hi, BIT_OR(CAST(1 AS INT64) << g) AS mask FROM prints GROUP BY n, print, lo, hi) AS s
    ON s.n = p.n AND s.print = p.print AND s.lo = p.lo AND s.hi = p.hi
),
ranked AS (  -- nth_in_block is a record's place in its block by hash, and nth_in_batch its place among the batch's
  SELECT k.g, k.key, k.id, k.in_batch,
         ROW_NUMBER() OVER (PARTITION BY k.g, k.key ORDER BY `aig-sonpo-data-x.cif_dm_masked_data`.er_hash(k.id)) AS nth_in_block,
         IF(k.in_batch, ROW_NUMBER() OVER (PARTITION BY k.g, k.key, k.in_batch ORDER BY `aig-sonpo-data-x.cif_dm_masked_data`.er_hash(k.id)), NULL)
           AS nth_in_batch
  FROM big_blocks AS k JOIN twins AS t ON t.g = k.g AND t.key = k.key
  WHERE k.n <= v_largest_listed AND t.head_g = k.g AND t.head_key = k.key  -- a twin leaves its sample to its head
),
gate_pairs AS (
  SELECT DISTINCT a.g, a.key, LEAST(a.id, b.id) AS l, GREATEST(a.id, b.id) AS r
  FROM ranked AS a JOIN ranked AS b ON a.g = b.g AND a.key = b.key AND a.id <> b.id
  WHERE a.nth_in_batch <= v_oversized AND b.nth_in_block <= v_oversized
    AND NOT EXISTS (SELECT 1 FROM listed AS seen WHERE seen.l = LEAST(a.id, b.id) AND seen.r = GREATEST(a.id, b.id))
),
-- name_score is an argument of name_level, not a part of it, so that it runs once a pair on BigQuery (seen there, not
-- documented).
gate_scored AS (
  SELECT p.l, p.r,
         `aig-sonpo-data-x.cif_dm_masked_data`.points_of(`aig-sonpo-data-x.cif_dm_masked_data`.name_level(x, y, `aig-sonpo-data-x.cif_dm_masked_data`.name_score(x, y)), nc.n, `aig-sonpo-data-x.cif_dm_masked_data`.gamma_company(x, y), `aig-sonpo-data-x.cif_dm_masked_data`.gamma_address(x, y),
                   `aig-sonpo-data-x.cif_dm_masked_data`.gamma_phone(x, y), `aig-sonpo-data-x.cif_dm_masked_data`.gamma_cif(x, y), `aig-sonpo-data-x.cif_dm_masked_data`.gamma_birth(x, y), w) AS points
  FROM (SELECT DISTINCT l, r FROM gate_pairs) AS p JOIN `aig-sonpo-data-x.cif_dm_masked_data`.compared AS x ON x.id = p.l JOIN `aig-sonpo-data-x.cif_dm_masked_data`.compared AS y ON y.id = p.r
  LEFT JOIN `aig-sonpo-data-x.cif_dm_masked_data`.name_counts AS nc ON nc.person_name = x.person_name CROSS JOIN level_bits AS w
),
stats AS (
  SELECT p.g, p.key, COUNT(*) AS sampled, MAX(s.points) AS best,
         COUNT(CASE WHEN s.points >= v_search_floor THEN 1 END) AS hits
  FROM gate_pairs AS p JOIN gate_scored AS s USING (l, r) GROUP BY p.g, p.key
)
SELECT z.g, z.key, z.n AS records, `aig-sonpo-data-x.cif_dm_masked_data`.pairs_of(z.n) AS pairs,
       COALESCE(s.sampled, 0) AS sampled, s.best, COALESCE(s.hits, 0) AS hits,
       CASE WHEN NOT z.lists THEN 'skipped: a cheaper key lists its pairs'
            WHEN z.n > v_largest_listed THEN 'skipped: too big to list whole'
            WHEN COALESCE(s.hits, 0) > 0 THEN 'listed'
            WHEN COALESCE(s.sampled, 0) = 0 THEN 'skipped: other keys list its sampled pairs'
            ELSE 'skipped: no sampled pair reaches the floor' END AS verdict,
       t.head_g, t.head_key, t.mask
FROM (SELECT DISTINCT g, key, n, lists FROM big_blocks) AS z
LEFT JOIN twins AS t ON t.g = z.g AND t.key = z.key
LEFT JOIN stats AS s ON s.g = t.head_g AND s.key = t.head_key;


-- ==================== 6. The candidates ====================
-- cands holds each pair once: step 4's, and every pair of a big block that the gate lists, from its head. generators
-- names those
-- that listed it, in order, joined by +.
CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.cands AS
WITH listed_or_gated AS (
  SELECT l, r, mask FROM listed
  UNION ALL
  SELECT LEAST(a.id, b.id), GREATEST(a.id, b.id), z.mask
  FROM big_blocks AS a  -- a gated block is a big one
  JOIN big_blocks AS b ON a.g = b.g AND a.key = b.key AND a.id <> b.id AND (NOT b.in_batch OR a.id < b.id)
  JOIN gated AS z ON z.g = a.g AND z.key = a.key
  WHERE a.in_batch AND z.verdict = 'listed' AND z.head_g = a.g AND z.head_key = a.key
),
pairs AS (SELECT l, r, BIT_OR(mask) AS mask FROM listed_or_gated GROUP BY l, r),
generator_names AS (  -- each mask becomes the generators' names, in their order, joined by +
  -- A join, not a subquery: BigQuery runs no subquery that reads a table by its outer row's mask (no equality).
  SELECT m.mask, STRING_AGG(gen.name, '+' ORDER BY gen.g) AS generators
  FROM (SELECT DISTINCT mask FROM pairs) AS m
  JOIN UNNEST(`aig-sonpo-data-x.cif_dm_masked_data`.key_generators()) AS gen ON (m.mask >> gen.g) & 1 = 1
  GROUP BY m.mask
)
SELECT pairs.l, pairs.r, generator_names.generators FROM pairs JOIN generator_names USING (mask);


-- ==================== 7. The scores ====================
-- batch_scored gives each pair its levels and points, and keeps it if it has v_keep_from points or a rule. Its pairs
-- are the candidates and the rules' pairs, each once, with the first rule that finds it (batch_pairs). The fuzzy rules'
-- tests are here. named is true if a name was compared, a person's or a company's.
CREATE OR REPLACE TEMP TABLE batch_scored AS
WITH rule_hits AS (
  SELECT a.i AS rule_rank, a.rule, LEAST(a.id, b.id) AS l, GREATEST(a.id, b.id) AS r
  FROM (SELECT b.*, `aig-sonpo-data-x.cif_dm_masked_data`.rule_names()[SAFE_OFFSET(b.i)] AS rule FROM rule_blocks AS b) AS a
  JOIN rule_blocks AS b ON a.i = b.i AND a.key = b.key AND a.id <> b.id AND (NOT b.in_batch OR a.id < b.id)
  -- A function given a row reads all of its columns, so x and y are rows of compared, which holds only the columns
  -- the comparisons read.
  JOIN `aig-sonpo-data-x.cif_dm_masked_data`.compared AS x ON x.id = a.id JOIN `aig-sonpo-data-x.cif_dm_masked_data`.compared AS y ON y.id = b.id
  WHERE a.in_batch AND a.n < v_oversized
    AND CASE a.rule  -- These are the fuzzy rules' tests. The exact rules (X1-X6) test their keys alone.
          WHEN 'F1_NAME~_ADDRCD_PHONE' THEN `aig-sonpo-data-x.cif_dm_masked_data`.near_name(x, y)
          WHEN 'F2_NAME~_ADDRESS~_PHONE' THEN `aig-sonpo-data-x.cif_dm_masked_data`.near_name(x, y) AND `aig-sonpo-data-x.cif_dm_masked_data`.near_address(x, y)
          WHEN 'F3_NAME~_CIF' THEN `aig-sonpo-data-x.cif_dm_masked_data`.near_name(x, y)
          WHEN 'F4_NAME_ADDRCD_PHONE~' THEN `aig-sonpo-data-x.cif_dm_masked_data`.near_phone(x, y)
          WHEN 'F5_COMPANY~_PHONE_POSTAL' THEN `aig-sonpo-data-x.cif_dm_masked_data`.near_company(x, y)
          WHEN 'F6_COMPANY~_ADDRCD_PHONE' THEN `aig-sonpo-data-x.cif_dm_masked_data`.near_company(x, y)
          ELSE TRUE END
),
rule_pairs AS (  -- each pair a rule finds, with the first rule in order that finds it (the least rule_rank)
  SELECT l, r, MIN_BY(rule, rule_rank) AS rule FROM rule_hits GROUP BY l, r
),
batch_pairs AS (SELECT l, r, c.generators, p.rule FROM `aig-sonpo-data-x.cif_dm_masked_data`.cands AS c FULL JOIN rule_pairs AS p USING (l, r)),
names_scored AS (  -- names_scored computes the names' Jaro–Winkler (s_name) once a pair
  SELECT p.l, p.r, p.generators, p.rule, x, y, `aig-sonpo-data-x.cif_dm_masked_data`.name_score(x, y) AS s_name, nc.n AS name_held
  FROM batch_pairs AS p JOIN `aig-sonpo-data-x.cif_dm_masked_data`.compared AS x ON x.id = p.l JOIN `aig-sonpo-data-x.cif_dm_masked_data`.compared AS y ON y.id = p.r
  LEFT JOIN `aig-sonpo-data-x.cif_dm_masked_data`.name_counts AS nc ON nc.person_name = x.person_name
),
levelled AS (
  SELECT l, r, generators, rule, name_held, `aig-sonpo-data-x.cif_dm_masked_data`.name_level(x, y, s_name) AS gamma_name,
         `aig-sonpo-data-x.cif_dm_masked_data`.gamma_company(x, y) AS gamma_company,
         `aig-sonpo-data-x.cif_dm_masked_data`.gamma_address(x, y) AS gamma_address, `aig-sonpo-data-x.cif_dm_masked_data`.gamma_phone(x, y) AS gamma_phone, `aig-sonpo-data-x.cif_dm_masked_data`.gamma_cif(x, y) AS gamma_cif,
         `aig-sonpo-data-x.cif_dm_masked_data`.gamma_birth(x, y) AS gamma_birth
  FROM names_scored
),
weighed AS (
  SELECT lv.*,
         `aig-sonpo-data-x.cif_dm_masked_data`.points_of(gamma_name, name_held, gamma_company, gamma_address, gamma_phone, gamma_cif, gamma_birth,
                   w) AS points
  FROM levelled AS lv CROSS JOIN level_bits AS w
)
SELECT
  l AS id_l, r AS id_r, points,
  `aig-sonpo-data-x.cif_dm_masked_data`.probability_of(points) AS match_probability,
  generators, rule, (gamma_name >= 0 OR gamma_company >= 0) AS named,
  gamma_name, gamma_company, gamma_address, gamma_phone, gamma_cif, gamma_birth
FROM weighed
WHERE points >= v_keep_from OR rule IS NOT NULL;

-- scored holds every batch's pairs. A pair is scored in the batch that brings its later record. It is scored again,
-- in place of what was there, in a job that makes one of its records again.
CREATE TABLE IF NOT EXISTS `aig-sonpo-data-x.cif_dm_masked_data`.scored AS SELECT * FROM batch_scored WHERE FALSE;
IF v_condition_2 THEN

DELETE FROM `aig-sonpo-data-x.cif_dm_masked_data`.scored
WHERE id_l IN (SELECT id FROM batch_records) OR id_r IN (SELECT id FROM batch_records);
END IF;

INSERT INTO `aig-sonpo-data-x.cif_dm_masked_data`.scored SELECT * FROM batch_scored;
-- The decide job stores people's decisions on pairs and makes the entities again from them. The decisions come in
-- given, a match table that people filled in. They are stored with the run's earlier decisions, and each pair's latest
-- decision is its standing. The entities are the connected components of the pairs whose latest decision is match
-- (section 3), and each is named by its smallest ID. So a later no_match on a pair parts what only that pair joined.
-- Nothing merges by itself, so a record that no decision joins is an entity alone. A build and an update run this file
-- without v_given, to make their entities from the decisions the run holds: they skip sections 1 and 2, which read
-- given. O(R·D + N) for D decisions and R passes of section 3.
--
-- Reads: given, the job's table of id_l, id_r, decision and why (with v_given alone), records, and decisions if the
-- run has any.
-- Values: given, TRUE if the job was given decisions. A blank value is one that blank() finds (functions.sql): spaces
-- alone, of any width.
-- Writes: decisions (each decision that changed its pair's standing, with its round, and each pair's latest flagged)
-- and gold (each record's entity, and what joined it). A round is one call of this job.

CREATE TABLE IF NOT EXISTS `aig-sonpo-data-x.cif_dm_masked_data`.decisions (id_l STRING, id_r STRING, decision STRING, why STRING, round INT64, latest BOOL);


-- 3. Each record is its own entity until the pairs whose latest decision is match join it to others. Only pairs of
--    this run's records join, because a decision kept from an earlier run may name records the run no longer holds.
--    resolved_by is review if people's decisions put the record with another record.

-- joined holds each record of those pairs once, with the records it is paired with (neighbours). It starts as its own
-- entity. moved says that the last pass changed it.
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

-- In each pass, a record takes the smallest entity among its own and its neighbours'. It then takes the entity that
-- the record of that ID held, which shortens a long chain. The passes stop when no entity moves, and each record then
-- holds its component's smallest ID. Every pass is a join and a GROUP BY, which BigQuery spreads over its slots. The
-- passes are at most one more than the longest of the shortest paths between two records of one entity, in pairs.
CREATE OR REPLACE TEMP TABLE joined AS
WITH pairs AS (SELECT id, other FROM joined, UNNEST(neighbours) AS other),
nearest AS (  -- the smallest entity among a record's neighbours
  SELECT p.id, MIN(n.entity) AS entity FROM pairs AS p JOIN joined AS n ON p.other = n.id GROUP BY p.id
),
hooked AS (
  SELECT o.id, o.neighbours, o.entity AS was, LEAST(o.entity, m.entity) AS entity
  FROM joined AS o JOIN nearest AS m ON o.id = m.id
)
SELECT h.id, LEAST(h.entity, j.entity) AS entity, LEAST(h.entity, j.entity) < h.was AS moved, h.neighbours
FROM hooked AS h JOIN joined AS j ON h.entity = j.id;
END WHILE;

CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.gold CLUSTER BY id AS  -- a lookup reads gold by its records' IDs
WITH placed AS (
  SELECT rec.id, COALESCE(j.entity, rec.id) AS entity FROM `aig-sonpo-data-x.cif_dm_masked_data`.records AS rec LEFT JOIN joined AS j USING (id)
)
SELECT id, entity, IF(COUNT(*) OVER (PARTITION BY entity) > 1, 'review', NULL) AS resolved_by FROM placed;
-- This file computes report.txt's numbers, which tell what the run holds and how its latest batch went. No number
-- holds a record's value. reporting.py sets them out as report.txt. O(N·F) for the fields' fill, and O(C) over the
-- batch's pairs.
--
-- Reads: records, this_batch, set_aside, gold, decisions, cands, batch_scored (score.sql), key_blocks, planned_keys and
-- gated. reporting.report_text reads placeholders, model, fit and key_plan (score.sql) itself.
-- Values:
--   v_looks      as JSON, the regular expression that each field's values look like (config.toml [report.looks],
--               and for company_name the legal forms)
--   v_edges      the points at which each score band starts
--   v_floor      the review floor, in points
--   v_keep_from  the points from which the run keeps a pair ([score] keep_from)
--   v_oversized  how many records make a block oversized
--   v_sample_records, v_patterns_shown   the records FIELDS samples, and the patterns each band shows (config.toml
--               [report])
-- Writes report, one row that reporting.report_text reads, here or after a BigQuery procedure: counts, one struct, and
-- the lists fields, scores, patterns, generators and entities, each of a struct per row. They are one statement, as
-- BigQuery computes the parts of a statement side by side, and waits over a second before each statement.


CREATE OR REPLACE TEMP TABLE report AS
WITH
-- counts holds one row of counts about the run, its latest batch, its entities, its oversized blocks, and each field's
-- filled records.
counts AS (
SELECT
  (SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.records) AS records,
  (SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.records WHERE batch = (SELECT batch FROM this_batch)) AS added,
  (SELECT batch FROM this_batch) AS batch,
  (SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.set_aside) AS set_aside,
  (SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.cands) AS candidates,
  (SELECT COUNT(*) FROM batch_scored) AS scored,
  (SELECT COUNT(*) FROM batch_scored WHERE rule IS NOT NULL) AS ruled,
  (SELECT COUNT(DISTINCT entity) FROM `aig-sonpo-data-x.cif_dm_masked_data`.gold) AS entities,
  (SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.gold WHERE resolved_by = 'review') AS by_people,
  (SELECT MAX(n) FROM (SELECT COUNT(*) AS n FROM `aig-sonpo-data-x.cif_dm_masked_data`.gold GROUP BY entity)) AS largest,
  (SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.decisions WHERE latest) AS decided,
  (SELECT COUNT(*) FROM gated WHERE verdict = 'listed') AS oversized_listed,
  (SELECT COUNT(*) FROM gated WHERE verdict <> 'listed') AS oversized_skipped,
  COUNT(full_name) AS full_name, COUNT(person_name) AS person_name, COUNT(given_name) AS given_name,
  COUNT(company_name) AS company_name, COUNT(any_name) AS any_name, COUNT(address) AS address,
  COUNT(address_code) AS address_code, COUNT(postal_code) AS postal_code, COUNT(prefecture) AS prefecture,
  COUNT(town_code) AS town_code, COUNT(city) AS city, COUNT(phone) AS phone, COUNT(customer_id) AS customer_id,
  COUNT(birth_date) AS birth_date
FROM `aig-sonpo-data-x.cif_dm_masked_data`.records
),

-- fields describes each field on a sample of v_sample_records records, chosen by hash so that the sample is the
-- same whatever the rows' order. It gives the share of a field's filled values that match its look, a regex
-- (looks_right), the share that its most common value holds (top_value), the share with no letter or digit
-- (no_letters), and the values' mean and longest length.
sample AS (SELECT * FROM `aig-sonpo-data-x.cif_dm_masked_data`.records ORDER BY `aig-sonpo-data-x.cif_dm_masked_data`.er_hash(id) LIMIT 10000),
sampled_values AS (  -- each sampled record's value (v) of each field, with the field's look
  SELECT f.field, f.v, f.look FROM sample, UNNEST([
    STRUCT('full_name' AS field, full_name AS v, JSON_VALUE(v_looks, '$.full_name') AS look),
    STRUCT('person_name', person_name, JSON_VALUE(v_looks, '$.person_name')),
    STRUCT('given_name', given_name, JSON_VALUE(v_looks, '$.given_name')),
    STRUCT('company_name', company_name, JSON_VALUE(v_looks, '$.company_name')),
    STRUCT('any_name', any_name, JSON_VALUE(v_looks, '$.any_name')),
    STRUCT('address', address, JSON_VALUE(v_looks, '$.address')),
    STRUCT('address_code', address_code, JSON_VALUE(v_looks, '$.address_code')),
    STRUCT('postal_code', postal_code, JSON_VALUE(v_looks, '$.postal_code')),
    STRUCT('prefecture', prefecture, JSON_VALUE(v_looks, '$.prefecture')),
    STRUCT('town_code', town_code, JSON_VALUE(v_looks, '$.town_code')),
    STRUCT('city', city, JSON_VALUE(v_looks, '$.city')),
    STRUCT('phone', phone, JSON_VALUE(v_looks, '$.phone')),
    STRUCT('customer_id', customer_id, JSON_VALUE(v_looks, '$.customer_id')),
    STRUCT('birth_date', birth_date, JSON_VALUE(v_looks, '$.birth_date'))
  ]) AS f
),
top AS (
  SELECT field, MAX(n) / SUM(n) AS top_value
  FROM (SELECT field, v, COUNT(*) AS n FROM sampled_values WHERE v IS NOT NULL GROUP BY field, v)
  GROUP BY field
),
fields AS (
SELECT
  field, AVG(CAST(REGEXP_CONTAINS(v, look) AS INT64)) AS looks_right,
  ANY_VALUE(top.top_value) AS top_value, AVG(CAST(NOT REGEXP_CONTAINS(v, r'[\pL\pN]') AS INT64)) AS no_letters,
  AVG(LENGTH(v)) AS length, MAX(LENGTH(v)) AS longest
FROM sampled_values LEFT JOIN top USING (field)
GROUP BY field
),

-- scores counts the batch's pairs by band. A pair scored at v_keep_from points or more is in band k if k of v_edges are
-- at or below its points. Band -1 counts the rest of the batch's pairs, which scored below v_keep_from. The batch's
-- pairs are its candidates, and the rules' pairs that no generator listed.
scores AS (
SELECT band, COUNT(*) AS pairs
FROM (SELECT ARRAY_LENGTH(ARRAY(SELECT e FROM UNNEST(v_edges) AS e WHERE e <= points)) AS band
      FROM batch_scored WHERE points >= v_keep_from)
GROUP BY band
UNION ALL
SELECT -1, (SELECT COUNT(*) FROM `aig-sonpo-data-x.cif_dm_masked_data`.cands)
           + (SELECT COUNT(CASE WHEN generators IS NULL THEN 1 END) - COUNT(CASE WHEN points >= v_keep_from THEN 1 END)
              FROM batch_scored)
),

-- patterns splits the batch's pairs at v_keep_from points or more into two bands, below the review floor
-- (v_floor) and from it up. For each band it keeps the v_patterns_shown most common patterns of levels, each with its
-- pairs and their mean points. It also gives the band's total pairs and how many patterns the band holds (patterns).
levels_counted AS (
  SELECT points >= v_floor AS up, gamma_name, gamma_company, gamma_address, gamma_phone, gamma_cif, gamma_birth,
         COUNT(*) AS n, AVG(points) AS mean_points
  FROM batch_scored WHERE points >= v_keep_from
  GROUP BY up, gamma_name, gamma_company, gamma_address, gamma_phone, gamma_cif, gamma_birth
),
patterns AS (
SELECT * FROM (
  SELECT *, SUM(n) OVER (PARTITION BY up) AS total, COUNT(*) OVER (PARTITION BY up) AS patterns,
         ROW_NUMBER() OVER (PARTITION BY up ORDER BY n DESC, mean_points DESC, gamma_name, gamma_company,
                                                     gamma_address, gamma_phone, gamma_cif, gamma_birth) AS nth
  FROM levels_counted
) WHERE nth <= v_patterns_shown
),

-- generators describes each generator that the run uses. pairs counts the candidates its keys listed, each
-- pair once, even if a deletion generator listed the pair through several of its deletions. largest is the size of
-- its largest block that holds a batch record, and oversized counts its blocks of v_oversized records or more.
listing AS (SELECT name, COUNT(*) AS pairs FROM `aig-sonpo-data-x.cif_dm_masked_data`.cands, UNNEST(SPLIT(generators, '+')) AS name GROUP BY name),
blocks AS (
  SELECT g, MAX(n) AS largest, COUNT(DISTINCT CASE WHEN n >= v_oversized THEN key END) AS oversized
  FROM key_blocks WHERE g IN (SELECT g FROM `aig-sonpo-data-x.cif_dm_masked_data`.planned_keys) GROUP BY g
),
generators AS (
SELECT gen.g, gen.name, COALESCE(ls.pairs, 0) AS pairs, COALESCE(b.largest, 0) AS largest,
       COALESCE(b.oversized, 0) AS oversized
FROM UNNEST(`aig-sonpo-data-x.cif_dm_masked_data`.key_generators()) AS gen LEFT JOIN listing AS ls ON ls.name = gen.name LEFT JOIN blocks AS b ON b.g = gen.g
WHERE gen.g IN (SELECT g FROM `aig-sonpo-data-x.cif_dm_masked_data`.planned_keys) OR (SELECT batch FROM this_batch) = 0
),

-- entities counts the entities of each size.
entities AS (SELECT n AS size, COUNT(*) AS entities FROM (SELECT COUNT(*) AS n FROM `aig-sonpo-data-x.cif_dm_masked_data`.gold GROUP BY entity) GROUP BY n)
SELECT
  (SELECT t FROM counts AS t) AS counts, (SELECT ARRAY_AGG(t) FROM fields AS t) AS fields,
  (SELECT ARRAY_AGG(t) FROM scores AS t) AS scores, (SELECT ARRAY_AGG(t) FROM patterns AS t) AS patterns,
  (SELECT ARRAY_AGG(t) FROM generators AS t) AS generators, (SELECT ARRAY_AGG(t) FROM entities AS t) AS entities;
END IF;
END;

CREATE OR REPLACE PROCEDURE `aig-sonpo-data-x.cif_dm_masked_data`.decide() OPTIONS (strict_mode = FALSE)
BEGIN
DECLARE v_given BOOL DEFAULT TRUE;
SELECT IF((SELECT fingerprint FROM `aig-sonpo-data-x.cif_dm_masked_data`.method) IS DISTINCT FROM '09062191a0b61388a1c23f3bf6a33f7186d35341f34a5185009f4a4ca72b934d', ERROR('the method, its values or the mapping changed since the run was built: this code would read its tables, and score its batches, otherwise; build the run again'), 0);
-- The decide job stores people's decisions on pairs and makes the entities again from them. The decisions come in
-- given, a match table that people filled in. They are stored with the run's earlier decisions, and each pair's latest
-- decision is its standing. The entities are the connected components of the pairs whose latest decision is match
-- (section 3), and each is named by its smallest ID. So a later no_match on a pair parts what only that pair joined.
-- Nothing merges by itself, so a record that no decision joins is an entity alone. A build and an update run this file
-- without v_given, to make their entities from the decisions the run holds: they skip sections 1 and 2, which read
-- given. O(R·D + N) for D decisions and R passes of section 3.
--
-- Reads: given, the job's table of id_l, id_r, decision and why (with v_given alone), records, and decisions if the
-- run has any.
-- Values: given, TRUE if the job was given decisions. A blank value is one that blank() finds (functions.sql): spaces
-- alone, of any width.
-- Writes: decisions (each decision that changed its pair's standing, with its round, and each pair's latest flagged)
-- and gold (each record's entity, and what joined it). A round is one call of this job.

CREATE TABLE IF NOT EXISTS `aig-sonpo-data-x.cif_dm_masked_data`.decisions (id_l STRING, id_r STRING, decision STRING, why STRING, round INT64, latest BOOL);

-- 1. given_text reads what people said, each value as text. A blank value (spaces of any width) is missing, and the
--    decision is put in lower case. An ID that lost its leading zeros (151 for 0000000151) then names no
--    record, and the check below refuses it. said holds each decided pair once, with the lower ID first and one
--    why. A row without a decision is skipped.
CREATE OR REPLACE TEMP TABLE given_text AS
SELECT IF(`aig-sonpo-data-x.cif_dm_masked_data`.blank(l), NULL, l) AS id_l, IF(`aig-sonpo-data-x.cif_dm_masked_data`.blank(r), NULL, r) AS id_r,
       NULLIF(LOWER(`aig-sonpo-data-x.cif_dm_masked_data`.trimmed(d)), '') AS decision, NULLIF(`aig-sonpo-data-x.cif_dm_masked_data`.trimmed(why), '') AS why
FROM (SELECT CAST(id_l AS STRING) AS l, CAST(id_r AS STRING) AS r, CAST(decision AS STRING) AS d,
             CAST(why AS STRING) AS why
      FROM `aig-sonpo-data-x.cif_dm_masked_data`.given);

CREATE OR REPLACE TEMP TABLE said AS
SELECT id_l, id_r, decision, MIN(why) AS why
FROM (SELECT LEAST(id_l, id_r) AS id_l, GREATEST(id_l, id_r) AS id_r, decision, why
      FROM given_text WHERE decision IS NOT NULL)
GROUP BY id_l, id_r, decision;

-- The check refuses the table and says what to do, for the first of these it finds, in this order: a decided row
-- without both IDs, a table with rows but no decision, a decision other than match or no_match, a pair decided both
-- ways, and an ID that names no record of the run. They are one statement, as BigQuery spends about a second on each.
SELECT CASE
  WHEN lacking > 0 THEN ERROR(CONCAT('given: ', CAST(lacking AS STRING), ' decided rows lack an ID; fill in both IDs of each decided row, or clear its decision'))
  WHEN given_rows > 0 AND decided = 0 THEN ERROR('given: no row has a decision; write match or no_match in the decision column')
  WHEN other_decisions IS NOT NULL THEN ERROR(CONCAT('given: a decision is match or no_match, not ', other_decisions,
                                                     '; correct those rows, or leave them empty'))
  WHEN both_ways > 0 THEN ERROR(CONCAT('given: ', CAST(both_ways AS STRING), ' pairs decided both ways, as ', both_l, ' and ', both_r,
                                       '; keep one decision per pair'))
  WHEN unknown > 0 THEN ERROR(CONCAT('given: ', CAST(unknown AS STRING), ' IDs name no record of the run, as ', unknown_id,
                                     '; give each ID as the run wrote it, with its leading zeros: 0000000151, not 151'))
  ELSE 0 END
FROM (SELECT COUNT(CASE WHEN decision IS NOT NULL AND (id_l IS NULL OR id_r IS NULL) THEN 1 END) AS lacking,
             COUNT(*) AS given_rows, COUNT(decision) AS decided FROM given_text),
     (SELECT STRING_AGG(DISTINCT decision, ', ') AS other_decisions FROM said WHERE decision NOT IN ('match', 'no_match')),
     (SELECT COUNT(*) AS both_ways, MIN(id_l) AS both_l, MIN(id_r) AS both_r
      FROM (SELECT id_l, id_r FROM said GROUP BY id_l, id_r HAVING COUNT(*) > 1)),
     (SELECT COUNT(*) AS unknown, MIN(id) AS unknown_id
      FROM (SELECT id_l AS id FROM said UNION DISTINCT SELECT id_r FROM said) WHERE id NOT IN (SELECT id FROM `aig-sonpo-data-x.cif_dm_masked_data`.records));


-- 2. decisions keeps the run's decisions and adds each new one that changes its pair's latest decision, so a table
--    given twice adds nothing. The new ones get the next round's number. Each pair's last decision is flagged latest.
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


-- 3. Each record is its own entity until the pairs whose latest decision is match join it to others. Only pairs of
--    this run's records join, because a decision kept from an earlier run may name records the run no longer holds.
--    resolved_by is review if people's decisions put the record with another record.

-- joined holds each record of those pairs once, with the records it is paired with (neighbours). It starts as its own
-- entity. moved says that the last pass changed it.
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

-- In each pass, a record takes the smallest entity among its own and its neighbours'. It then takes the entity that
-- the record of that ID held, which shortens a long chain. The passes stop when no entity moves, and each record then
-- holds its component's smallest ID. Every pass is a join and a GROUP BY, which BigQuery spreads over its slots. The
-- passes are at most one more than the longest of the shortest paths between two records of one entity, in pairs.
CREATE OR REPLACE TEMP TABLE joined AS
WITH pairs AS (SELECT id, other FROM joined, UNNEST(neighbours) AS other),
nearest AS (  -- the smallest entity among a record's neighbours
  SELECT p.id, MIN(n.entity) AS entity FROM pairs AS p JOIN joined AS n ON p.other = n.id GROUP BY p.id
),
hooked AS (
  SELECT o.id, o.neighbours, o.entity AS was, LEAST(o.entity, m.entity) AS entity
  FROM joined AS o JOIN nearest AS m ON o.id = m.id
)
SELECT h.id, LEAST(h.entity, j.entity) AS entity, LEAST(h.entity, j.entity) < h.was AS moved, h.neighbours
FROM hooked AS h JOIN joined AS j ON h.entity = j.id;
END WHILE;

CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.gold CLUSTER BY id AS  -- a lookup reads gold by its records' IDs
WITH placed AS (
  SELECT rec.id, COALESCE(j.entity, rec.id) AS entity FROM `aig-sonpo-data-x.cif_dm_masked_data`.records AS rec LEFT JOIN joined AS j USING (id)
)
SELECT id, entity, IF(COUNT(*) OVER (PARTITION BY entity) > 1, 'review', NULL) AS resolved_by FROM placed;
END;

CREATE OR REPLACE PROCEDURE `aig-sonpo-data-x.cif_dm_masked_data`.match(v_threshold FLOAT64) OPTIONS (strict_mode = FALSE)
BEGIN
SELECT IF((SELECT fingerprint FROM `aig-sonpo-data-x.cif_dm_masked_data`.method) IS DISTINCT FROM '09062191a0b61388a1c23f3bf6a33f7186d35341f34a5185009f4a4ca72b934d', ERROR('the method, its values or the mapping changed since the run was built: this code would read its tables, and score its batches, otherwise; build the run again'), 0);

-- shown gives each comparison's levels as people read them, each with its label and its bits rounded to two places.
-- A missing side is level -1, labelled missing, with 0 bits. lookup.sql's shown uses the same labels.
CREATE OR REPLACE TEMP TABLE shown AS
SELECT comparison, gamma, label, ROUND(bits, 2) AS bits FROM `aig-sonpo-data-x.cif_dm_masked_data`.model
UNION ALL SELECT DISTINCT comparison, -1, 'missing', CAST(0 AS FLOAT64) FROM `aig-sonpo-data-x.cif_dm_masked_data`.model;

-- pair_records holds each record's entity, and only the columns the table shows and household reads, because a row
-- passed to a function is billed whole.
CREATE OR REPLACE TABLE `aig-sonpo-data-x.cif_dm_masked_data`.matched AS
WITH pair_records AS (
  SELECT id, person_name, given_name, company_name, address_codes, addresses, postal_codes, phones, customer_ids,
         birth_date, addresses__address, given_name__kana_fold, person_name__kana_fold_long_vowel_last3, entity
  FROM `aig-sonpo-data-x.cif_dm_masked_data`.records JOIN `aig-sonpo-data-x.cif_dm_masked_data`.gold USING (id)
)
SELECT
  CAST(NULL AS STRING) AS decision, CAST(NULL AS STRING) AS why,
  s.id_l, s.id_r, s.points, s.match_probability, s.rule, s.named,
  `aig-sonpo-data-x.cif_dm_masked_data`.household(x, y) AS household, s.generators,
  x.person_name AS person_name_l, y.person_name AS person_name_r,
  x.given_name AS given_name_l, y.given_name AS given_name_r,
  x.company_name AS company_name_l, y.company_name AS company_name_r,
  `aig-sonpo-data-x.cif_dm_masked_data`.shown_list(x.address_codes) AS address_code_l, `aig-sonpo-data-x.cif_dm_masked_data`.shown_list(y.address_codes) AS address_code_r,
  `aig-sonpo-data-x.cif_dm_masked_data`.shown_list(x.addresses) AS address_l, `aig-sonpo-data-x.cif_dm_masked_data`.shown_list(y.addresses) AS address_r,
  `aig-sonpo-data-x.cif_dm_masked_data`.shown_list(x.postal_codes) AS postal_code_l, `aig-sonpo-data-x.cif_dm_masked_data`.shown_list(y.postal_codes) AS postal_code_r,
  `aig-sonpo-data-x.cif_dm_masked_data`.shown_list(x.phones) AS phone_l, `aig-sonpo-data-x.cif_dm_masked_data`.shown_list(y.phones) AS phone_r,
  `aig-sonpo-data-x.cif_dm_masked_data`.shown_list(x.customer_ids) AS customer_id_l, `aig-sonpo-data-x.cif_dm_masked_data`.shown_list(y.customer_ids) AS customer_id_r,
  x.birth_date AS birth_date_l, y.birth_date AS birth_date_r,
  nm.label AS name, nm.bits AS name_bits, c.label AS company, c.bits AS company_bits,
  -- the weaker of a phone and an address that count once (functions.sql's home_bits) is shown with 0 bits
  a.label AS address,
  a.bits - IF(a.bits < p.bits, `aig-sonpo-data-x.cif_dm_masked_data`.home_bits(s.gamma_name, s.gamma_company, a.bits, p.bits), 0) AS address_bits,
  p.label AS phone,
  p.bits - IF(a.bits < p.bits, 0, `aig-sonpo-data-x.cif_dm_masked_data`.home_bits(s.gamma_name, s.gamma_company, a.bits, p.bits)) AS phone_bits,
  i.label AS cif, i.bits AS cif_bits, b.label AS birth, b.bits AS birth_bits
FROM `aig-sonpo-data-x.cif_dm_masked_data`.scored AS s
JOIN pair_records AS x ON x.id = s.id_l JOIN pair_records AS y ON y.id = s.id_r
JOIN shown AS nm ON nm.comparison = 'name' AND nm.gamma = s.gamma_name
JOIN shown AS c ON c.comparison = 'company' AND c.gamma = s.gamma_company
JOIN shown AS a ON a.comparison = 'address' AND a.gamma = s.gamma_address
JOIN shown AS p ON p.comparison = 'phone' AND p.gamma = s.gamma_phone
JOIN shown AS i ON i.comparison = 'cif' AND i.gamma = s.gamma_cif
JOIN shown AS b ON b.comparison = 'birth' AND b.gamma = s.gamma_birth
WHERE s.points >= v_threshold
  AND x.entity <> y.entity
  AND NOT EXISTS (SELECT 1 FROM `aig-sonpo-data-x.cif_dm_masked_data`.decisions AS d
                  WHERE d.id_l = s.id_l AND d.id_r = s.id_r AND d.latest AND d.decision = 'no_match');
END;
