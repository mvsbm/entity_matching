"""A run: the root of everything that nayose makes. Its records, model, pairs, decisions and entities change through it
alone, by its jobs.

A job is a sequence of stages, and a stage is a file of sql/. The jobs run a stage statement by statement on an engine
(engines.py). On BigQuery, the same stages run as procedures instead (procedures.py).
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

COLUMN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")  # a column name config.toml may give
# What each state of a run allows (docs/domain.md draws it). A run is outdated if the definitions, the SQL or the
# numbers have changed since its build: its scores would mean something else than new ones, so it takes a build alone.
ALLOWED = {
    "none": {"build"},
    "ready": {"build over it", "update", "decide", "match", "lookup"},
    "outdated": {"build over it"},
}
# The temporary tables of a stage that nothing reads past the statement of that stage naming them last: stage() drops
# each there, as DuckDB holds it in memory, or spills it to disk, until the job ends. A lookup's are kept: it reads
# them.
SPENT = {
    "records": ("standardized", "facts"),
    "model": ("fit_sample", "u_drawn"),
    "pairs": ("made_keys", "batch_records"),
}


def check_threshold(threshold: float) -> None:
    """Raise InputError for a threshold that is no finite number, or below [pairs] keep_from: the run keeps no pair
    below it."""
    if not math.isfinite(threshold):
        raise InputError(f"threshold {threshold:g} is no number of points", fix="give a finite number, for example 8")
    keep_from = float(method.config()["pairs"]["keep_from"])
    if threshold < keep_from:
        raise InputError(
            f"threshold {threshold:g}: the run keeps the pairs from {keep_from:g} points up only",
            fix=f"give a threshold of {keep_from:g} or more, "
            "or lower [pairs] keep_from in config.toml and build the run again",
        )


def build_again(job: str) -> str:
    """Return the fix of an outdated run, which refuses the `job`."""
    return f"build the run again, or {job.replace('lookup', 'look up')} with the code that built it"


class Run:
    """A run on an engine. `told` hears each statement's label as it starts, and its seconds as it ends."""

    def __init__(self, engine: Engine, told: Callable[..., None] = lambda label, seconds=None: None) -> None:
        self.engine, self.told = engine, told
        self.times: dict[str, float] = {}  # bounded: the seconds of each statement of the stage files, by its label

    @property
    def state(self) -> str:
        """Return ready, or outdated where another method built the run: its fingerprint says so."""
        try:
            built_by = self.engine.value("SELECT fingerprint FROM method")
        except self.engine.MISSING:  # no method table: a run this build didn't make
            built_by = None
        return "ready" if built_by == fingerprint() else "outdated"

    def allow(self, job: str) -> None:
        """Raise InputError where the run's state refuses the job."""
        if job not in ALLOWED[self.state]:
            raise InputError(method.CHANGED, fix=build_again(job))

    # ---------- the jobs ----------

    def build(
        self,
        files: Files,
        model: str | None = None,
        timed: Callable[..., None] = lambda name, do, *arguments: do(*arguments),
    ) -> None:
        """Make the run from its first batch, on an empty engine: its records, its model, its pairs and its entities.

        With `model`, a model learned elsewhere (what fit_model returned), the model is kept, and only its u is counted
        on these records. The entities are those people's decisions make: none yet, or those kept from the run before.
        Each stage is run by `timed(name, stage, *arguments)`."""
        timed("records", self.read, files)
        timed("model", self.learn, model)
        timed("pairs", self.pair)
        timed("entities", self.link)
        self.engine.run(method.METHOD, {"fingerprint": fingerprint()})

    def update(self, files: Files) -> None:
        """Add a batch. Its records are made, their pairs are scored with the model that the build left, and the
        entities are made again."""
        self.allow("update")
        self.read(files)
        self.pair()
        self.link()

    def decide(self, files: Files) -> None:
        """Store people's decisions, then make the entities from them.

        `files` are Parquet: a table of open pairs filled in, or any file with id_l, id_r and decision (and why).
        """
        self.engine.read_parquet("new_decisions", files, ["why"])
        if lack := sorted(
            {"id_l", "id_r", "decision"} - {n.casefold() for n, _ in self.engine.columns("new_decisions")}
        ):
            raise InputError(
                f"the decisions lack the columns {lack}",
                fix="give back a table of open pairs with decision filled in, or a file with id_l, id_r and decision",
            )
        self.link(given=True)

    def match(self, threshold: float) -> None:
        """List the open pairs from `threshold` points up (check_threshold)."""
        check_threshold(threshold)
        self.stage("definitions")
        self.stage("review", threshold=float(threshold))

    # ---------- the stages ----------

    def read(self, files: Files) -> None:
        """Run stage 1: load the input files as the table input, with every column that the mapping reads and a file
        lacks as missing, then make the records."""
        inputs, report = method.config()["input"], method.config()["report"]
        if bad := [x for x in inputs["columns"] if not COLUMN.match(x)]:
            raise ValueError(f"config.toml [input] columns: {bad} are no plain column names")
        method.check_mapping(method.mapping())  # refused before the job writes anything
        self.engine.read_parquet("input", files, inputs["columns"], inputs["lists"])
        for name in ("definitions", "mapping", "records"):
            self.stage(name, **values_of(name))
        if self.engine.name == "duckdb":
            # DuckDB's input is a view of the files: the rows the report samples are kept as a table, which a lookup of
            # the same engine replaces
            sample = int(report["sample_records"])
            self.engine.run(f"CREATE OR REPLACE TEMP TABLE input_head AS SELECT * FROM input LIMIT {sample}")
            self.engine.run("DROP VIEW input")
            self.engine.run("ALTER TABLE input_head RENAME TO input")
            self.engine.run(f"DROP TABLE {method.MAPPED}")  # read by records.sql alone

    def learn(self, model: str | None = None) -> None:
        """Run stage 2: learn what each level is worth, or count the u of a `model` learned elsewhere."""
        self.stage("definitions")
        self.stage("model", **(values_of("model", refit=model is None) | {"given_fit": model or ""}))

    def pair(self) -> None:
        """Run stage 3: find the batch's pairs worth comparing, and give each its points."""
        self.stage("definitions")
        self.stage("pairs", **values_of("pairs"))

    def link(self, given: bool = False) -> None:
        """Make the entities from the decisions the run holds, and first store those of new_decisions, if `given`."""
        self.stage("definitions")
        self.stage("entities", given=given)

    def stage(self, name: str, until: str | None = None, **values: Any) -> None:
        """Run the statements of sql/<name>.sql, or of the mapping, in order.

        Each statement is given the values it names as @name, and only those: BigQuery refuses a parameter a statement
        doesn't read. A statement whose leading comments say `-- when: <condition>` runs only where the condition holds,
        and one with `-- while: <condition>` runs again for as long as it holds. With `until`, the stage stops after the
        statement that makes that table. On DuckDB, each of the stage's SPENT tables is dropped after its last use.
        """
        sqls = method.stage_statements(name)
        spent = SPENT.get(name, ()) if self.engine.name == "duckdb" else ()
        code = [method.NOT_CODE.sub("", sql) for sql in sqls]
        last = {table: max(i for i, text in enumerate(code) if re.search(rf"\b{table}\b", text)) for table in spent}
        for i, sql in enumerate(sqls):
            self.statement(sql, values, f"{name}.sql")
            for table in (t for t in spent if last[t] == i):
                self.engine.run(f"DROP TABLE IF EXISTS {table}")
            if until is not None and method.table_made(sql) == until:
                return

    def statement(self, sql: str, values: Values, file: str) -> None:
        """Run one statement of `file` with the values it names, unless its condition is false (stage)."""
        condition = method.when(sql)
        asked = set(method.PARAMETER.findall(condition or ""))
        parameters = set(method.PARAMETER.findall(method.NOT_CODE.sub("", sql)))
        if missing := (parameters | asked) - set(values):
            raise ValueError(f"{file} names @{', @'.join(sorted(missing))}, which no value gives")

        def holds() -> bool:
            return not condition or bool(self.engine.value(f"SELECT {condition}", {k: values[k] for k in asked}))

        if not holds():
            return
        label = f"{file}: {method.table_made(sql) or '(no table)'}"
        self.told(label)
        started = time.perf_counter()
        self.engine.run(sql, {k: values[k] for k in parameters})
        while method.repeats(sql) and holds():
            self.engine.run(sql, {k: values[k] for k in parameters})
        seconds = time.perf_counter() - started
        self.times[label] = self.times.get(label, 0.0) + seconds
        self.told(label, seconds)
