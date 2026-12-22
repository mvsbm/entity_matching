"""Find the customer records that are one person or one company: BigQuery SQL, run by a little Python.

Where to start. The method is the SQL, and each file opens with what it does, reads and writes. Read them in this order:

    mapping.sql          the input's columns, read as the fields below
    sql/functions.sql    the functions the others call: a value cleaned, two records compared
    sql/records.sql      stage 1: every record cleaned, with the copies of its fields that keys and comparisons read
    sql/fit.sql          stage 2: how much each agreement is worth, learned without labels (fit_model.py)
    sql/score.sql        stage 3: the pairs worth comparing (the keys chosen: plan_keys.py), and each one's points
    sql/decide.sql       people's decisions, and the entities they make
    sql/report.sql       the run's numbers, as counts alone
    sql/match.sql        the pairs, for people to decide
    config.toml          every number and list the SQL reads as @name

A run is a set of tables: a BigQuery dataset, or a DuckDB file.
    On BigQuery, procedures.py makes these files three procedures (build, decide, match): data/console/deploy.sql.
    On a PC and in the tests, DuckDB runs the same files, translated by engines.py, as __main__.py's commands. For
    BigQuery alone, skip engines.py's translation, __main__.py and lookup.py (one record looked up).
    On a PC, gui.py serves a page in the browser (gui.html), which starts the same commands.
This file holds the jobs (build, update, decide, match), their stages, and how a stage is run (stage). Each module
imports only those below it: gui.py, then the commands (__main__.py, deploy/), then lookup.py and reporting.py, this
file, procedures.py, engines.py, and method.py, which reads the SQL and config.toml.

The words the code uses, with the usual name in brackets:
    record, entity       one customer's row; the person or company that records belong to (cluster)
    batch                the records one job adds: a build's is number 0
    placeholder          a value too many records hold to say anything, such as a dummy phone; it is read as missing
    key, block           a value two records must share to be compared; the records that share it (blocking key, block)
    generator            one way to make keys, such as phone and postal area (blocking rule)
    rule                 a key so exact that its pairs are kept whatever their points (deterministic rule)
    comparison, level    one field compared; how well it agreed, as gamma: the highest is equal, 0 is not, -1 missing
    m, u, λ              how often a level comes up in true matches, in other pairs; how likely a random pair matches
    bits, points         what a level adds, log2(m / u); a pair's sum, with the prior's (match weight)
    oversized, gate      a block of many records; the test of a sample that says whether to list its pairs
    atoms                what two records surely share if they share a key, or reach a level: how plan_keys.py tells
                         that one generator's pairs are all another's
    twins, head          oversized blocks of the same records; the one of them that lists their pairs
    mask                 the generators that listed a pair, a bit each
"""

import math
import re
import time
from collections.abc import Callable
from typing import Any

from nayose import method
from nayose.engines import Engine, Files
from nayose.method import InputError, Values, values_of
from nayose.procedures import fingerprint

NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")  # a column name config.toml may give
TIMES: dict[str, float] = {}  # each statement's seconds, by '<file>: <table it makes>': an entry a statement of the
# stage files, whatever the jobs; a build starts it again (reporting.report_slowest)
# the CLI's progress line, if any (__main__.Progress): told a statement's label, then its seconds
ON_STATEMENT: Callable[..., None] | None = None
# The temporary tables of a build's stages that nothing reads past the statement of that stage naming them last: stage()
# drops each there, as DuckDB holds it in memory, or spills it to disk, until the job ends. It lists the largest of
# them. A lookup's are kept: it reads made_keys (lookup.py).
SPENT = {
    "records": ("standardized", "sided"),
    "fit": ("u_values", "fit_sample"),
    "score": ("made_rule_keys", "made_keys", "gate_pairs"),
}

# ---------- the jobs ----------


def build(
    engine: Engine,
    files: Files,
    model: str | None = None,
    timed: Callable[..., None] = lambda name, do, *arguments: do(*arguments),
) -> None:
    """Make a run from its first batch on `engine`, an empty run: its records, its model, its scores and its entities.

    With `model`, a model fitted elsewhere (what fit returned), the model is kept and only its u measured on these
    records. The entities are those people's decisions make: none yet, or those the run kept from before. Each stage
    is run by `timed(name, stage, *arguments)`, which the CLI gives to time each. O(N·L + n + S·K + ΣP + C·K·L²): P a
    block's pairs, C the candidates, L a value's length.
    """
    TIMES.clear()
    timed("records", records, engine, files)
    timed("fit", fit, engine, model)
    timed("score", score, engine)
    timed("decide", decide, engine, [])
    engine.run(method.METHOD, {"fingerprint": fingerprint()})


def update(engine: Engine, files: Files) -> None:
    """Add a batch to the run on `engine`.

    The batch's records are made (one already in the run is set aside), the pairs touching the batch, or a record made
    again, are scored with the model the build left, and the entities are made again. O(Δ·(L + b) + C_Δ·K·L²), plus
    O(N) scans of the run's records and keys.
    """
    unchanged(engine, build_again("update", "RUN"))
    records(engine, files)
    score(engine)
    decide(engine, [])


def decide(engine: Engine, files: Files) -> None:
    """Run the decide job on `engine`, after score: store people's decisions, then make the entities (decide.sql).

    `files` are Parquet: a match table filled in, or any file with id_l, id_r and decision (and why, kept where given).
    They become the table given. With no files (a build's last step), the entities come from the decisions the run
    holds. O(D + N).
    """
    if files:
        engine.read_parquet("given", files, ["why"])
        if lack := sorted({"id_l", "id_r", "decision"} - {n.casefold() for n, _ in engine.columns("given")}):
            raise InputError(
                f"the decisions lack the columns {lack}",
                fix="give back a match table with decision filled in, or a file with id_l, id_r and decision",
            )
    stage(engine, "functions")
    stage(engine, "decide", **values_of("decide", given=bool(files)))


def match(engine: Engine, threshold: float) -> None:
    """Run the match job on `engine`, after decide: match.sql at `threshold` points (check_threshold). O(C + P·F)."""
    check_threshold(threshold)
    stage(engine, "functions")
    stage(engine, "match", threshold=float(threshold))


def check_threshold(threshold: float) -> None:
    """Raise InputError for a threshold that is no finite number, or below [score] keep_from: the run keeps no pair
    below it."""
    if not math.isfinite(threshold):
        raise InputError(f"threshold {threshold:g} is no number of points", fix="give a finite number, for example 8")
    keep_from = float(method.config()["score"]["keep_from"])
    if threshold < keep_from:
        raise InputError(
            f"threshold {threshold:g}: the run keeps the pairs from {keep_from:g} points up only",
            fix=f"give a threshold of {keep_from:g} or more, "
            "or lower [score] keep_from in config.toml and build the run again",
        )


def unchanged(engine: Engine, fix: str) -> None:
    """Raise InputError (CHANGED, then `fix`) unless the run was built by this method: its fingerprint."""
    try:
        stored = engine.value("SELECT fingerprint FROM method")
    except engine.MISSING:  # no method table: a run this build didn't make
        stored = None
    if stored != fingerprint():
        raise InputError(method.CHANGED, fix=fix)


def build_again(job: str, out: object = None) -> str:
    """Return the fix where the method changed since the build (CHANGED): build again, or run `job` with its code.

    Where the run's folder `out` is given, the fix gives the build's command too.
    """
    command = "" if out is None else f" (python -m nayose build FILE --out {out} --overwrite)"
    return f"build the run again with them{command}, or {job} with the code the build ran"


# ---------- a build's stages ----------


def records(engine: Engine, files: Files) -> None:
    """Run stage 1 on `engine`: load the input files, then run mapping.sql and records.sql.

    The files become the table input (on DuckDB a view of them, read in place), with every column mapping.sql reads
    that a file lacks, as missing. O(Δ·L), plus O(N) for the placeholders.
    """
    c = method.config()
    if bad := [x for x in c["input"]["columns"] if not NAME.match(x)]:
        raise ValueError(f"config.toml [input] columns: {bad} are no plain column names")
    method.check_mapping(method.mapping())  # refused before the job writes anything
    engine.read_parquet("input", files, c["input"]["columns"], c["input"]["lists"])
    stage(engine, "functions")
    stage(engine, "mapping", **values_of("mapping"))
    stage(engine, "records", **values_of("records"))
    if engine.name == "duckdb":
        # DuckDB's input is a view of the files: the rows the report samples (unmapped) are kept as a table, which a
        # lookup of the same engine replaces
        sample = int(c["report"]["sample_records"])
        engine.run(f"CREATE OR REPLACE TEMP TABLE input_head AS SELECT * FROM input LIMIT {sample}")
        engine.run("DROP VIEW input")
        engine.run("ALTER TABLE input_head RENAME TO input")
        engine.run(f"DROP TABLE {method.MAPPED}")  # read by records.sql alone


def fit(engine: Engine, model: str | None = None) -> None:
    """Run stage 2 on `engine`, after records: fit.sql, with config.toml's [fit].

    With `model`, a model fitted elsewhere (what a fit returned), the table fit is made to hold it, and fit.sql keeps
    it and measures only its u on the records. O(n + S·K) on the sample of n records, S sampled pairs and K
    comparisons, and O(N + S·K) on the file.
    """
    if model is not None:
        engine.run(method.GIVEN_FIT, {"fitted": model})
    stage(engine, "functions")
    stage(engine, "fit", **values_of("fit", refit=model is None))


def score(engine: Engine) -> None:
    """Run stage 3 on `engine`, after fit: score.sql, with config.toml's [score].

    O(Δ·b + C·K·L²), plus O(Δ·L) for the keys and a scan of the key index.
    """
    stage(engine, "functions")
    stage(engine, "score", **values_of("score"))


# ---------- running a stage ----------


def stage(engine: Engine, name: str, until: str | None = None, **values: Any) -> None:
    """Run the stage `name` on `engine`: the statements of sql/<name>.sql, or of the mapping, in order.

    Each statement is given the values it names as @name, and only those: BigQuery refuses a parameter a statement
    doesn't read. A statement whose leading comments say `-- when: <condition>` runs only where the condition holds,
    and one with `-- while: <condition>` runs again for as long as it holds; in a deployed procedure, the condition
    becomes an IF or a WHILE (procedures.py). With `until`, the stage stops after the
    statement that makes that table, whether or not it ran. On a DuckDB build, each of the stage's SPENT tables is
    dropped after the statement that names it last.
    """
    sqls = method.stage_statements(name)
    spent = SPENT.get(name, ()) if engine.name == "duckdb" else ()
    code = [method.NOT_CODE.sub("", sql) for sql in sqls]
    last = {table: max(i for i, text in enumerate(code) if re.search(rf"\b{table}\b", text)) for table in spent}
    for i, sql in enumerate(sqls):
        run_statement(engine, sql, values, f"{name}.sql")
        for table in (t for t in spent if last[t] == i):
            engine.run(f"DROP TABLE IF EXISTS {table}")
        if until is not None and method.table_made(sql) == until:
            return


def run_statement(engine: Engine, sql: str, values: Values, file: str) -> None:
    """Run one statement of `file` with the values it names, unless its `-- when:` condition is false (stage). A
    statement with a `-- while:` condition runs again for as long as the condition holds."""
    condition = method.when(sql)
    asked = set(method.PARAMETER.findall(condition or ""))
    parameters = set(method.PARAMETER.findall(method.NOT_CODE.sub("", sql)))
    if missing := (parameters | asked) - set(values):
        raise ValueError(f"{file} names @{', @'.join(sorted(missing))}, which no value gives")

    def holds() -> bool:
        return not condition or bool(engine.value(f"SELECT {condition}", {k: values[k] for k in asked}))

    if not holds():
        return
    label = f"{file}: {method.table_made(sql) or '(no table)'}"
    if ON_STATEMENT:
        ON_STATEMENT(label)
    started = time.perf_counter()
    engine.run(sql, {k: values[k] for k in parameters})
    while method.repeats(sql) and holds():
        engine.run(sql, {k: values[k] for k in parameters})
    seconds = time.perf_counter() - started
    TIMES[label] = TIMES.get(label, 0.0) + seconds
    if ON_STATEMENT:
        ON_STATEMENT(label, seconds)
