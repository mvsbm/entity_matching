"""The jobs, as a machine runs them locally, on DuckDB. On BigQuery, the same SQL runs as the dataset's procedures
(deploy/).

    python -m nayose build records.parquet --out runs/main          a run's first batch: records, model, scores
    python -m nayose update batch.parquet --out runs/main           a batch added to the run
    python -m nayose match --out runs/main --threshold -3           the pairs at keep_from (-3) or more, for people
    python -m nayose match --out runs/main --threshold -3 --sample N    N of them, spread over the bands of points
    python -m nayose decide decided.parquet --out runs/main         people's decisions applied (a match table filled in)
    python -m nayose lookup --out runs/main --record 1234           a stored record looked up, as if it were new
    python -m nayose lookup --out runs/main FULL_NAME_KANA=ヤマダタロウ PHONE_NUM_4=1234
    python -m nayose lookup --out runs/main --file people.parquet  each record of a file looked up

A run is a folder: run.duckdb (its tables), report.txt and matched/. A job that writes takes the folder's lock, works on
a copy of run.duckdb, and puts the copy in place whole when it is done. So a run is never half written, and readers
never wait: a match works on a copy of its own, and a lookup reads the run itself, read-only (on Windows, a copy).

Each job prints one JSON object on stdout, and each stage, as it ends, one JSON line on stderr. In a terminal, a build
and an update also keep a progress line on stderr: how much is done, the time so far and the time left, and the
statement running (Progress). Exit codes: 0; 2 for a
mistake people fix, where the JSON says what is wrong and the fix; 75 when another job is writing the run, to try
again later. The method is sql/, its values config.toml, and the input's columns mapping.sql.
"""

import argparse
import contextlib
import functools
import glob
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import typing
from collections.abc import Callable, Iterator
from pathlib import Path

import duckdb
import pyarrow.parquet as pq

import nayose
import nayose.lookup
from nayose import method, reporting
from nayose.engines import DuckDB, sql_text
from nayose.method import InputError

RUN = "run.duckdb"
SOURCES = "sources.json"  # the files that the run was built from and updated with
RENAME_WAIT = 60.0  # shortcut: seconds a finished job waits to replace the run; more if a reader holds it open longer
Result = dict[str, typing.Any]  # what a job prints, as JSON


class Busy(InputError):
    """Another job is writing the run. It is no mistake, so the job exits 75, to be tried again."""


class NothingNew(Exception):
    """The batch holds nothing new: the run stays as it was, and the job says so (`result`)."""

    def __init__(self, result: Result) -> None:
        self.result = result


# The progress line's first guess at each statement's weight, before a job has run in its folder: its seconds in a
# build of a 1.27M-record file, and the report's (any other statement OTHER: the rest of the 180 took
# 0.7 s together). The job's own seconds, kept in the folder's timings.json, replace them the next time.
PROFILE = {
    "report": 7.19,
    "score.sql: batch_scored": 3.17,
    "records.sql: records #2": 2.15,
    "records.sql: standardized": 1.77,
    "score.sql: made_keys": 1.74,
    "score.sql: every_key #2": 1.59,
    "fit.sql: u_one_edit": 1.43,
    "score.sql: cands": 1.36,
    "score.sql: listed": 1.29,
    "fit.sql: u_patterns": 1.21,
    "mapping.sql: mapped": 1.12,
    "score.sql: key_blocks": 1.11,
    "score.sql: batch_pairs": 0.72,
    "score.sql: key_costs": 0.56,
    "records.sql: sided": 0.43,
    "score.sql: gated": 0.37,
    "fit.sql: u_counted": 0.36,
    "fit.sql: learned": 0.34,
    "records.sql: placeholders #2": 0.3,
    "score.sql: rule_keys #2": 0.24,
    "score.sql: scored #2": 0.2,
    "score.sql: gate_pairs": 0.2,
    "score.sql: made_rule_keys": 0.19,
    "fit.sql: fit_sample": 0.18,
    "decide.sql: gold": 0.15,
    "records.sql: flagged": 0.13,
    "score.sql: key_plan": 0.13,
    "fit.sql: u_drawn": 0.12,
}
OTHER = 0.005
DRAWING = threading.Lock()  # the progress line and the lines written above it take turns on stderr


def estimate(
    weights: dict[str, float], done: set[str], running: str | None, running_for: float, elapsed: float, percent: float
) -> tuple[float, float | None, bool]:
    """Return the share of a job done; its seconds left, None while too little is done to know its pace; and whether
    the running statement is past its own estimate by 3 s or more, DuckDB saying nothing of it (its seconds left then
    0).
    `weights` holds each statement's expected seconds by its key (OTHER if it lacks one), `done` the keys of those
    done, and `running` the one running for `running_for` seconds of the job's `elapsed`, `percent` of it done as
    DuckDB says (-1: it can't). The pace is the time the done ones took, the job's own work between statements in it,
    over their weight: on a machine twice as slow as the weights', the time left doubles.
    """
    total = sum(weights.values()) + sum(OTHER for key in done if key not in weights)
    behind = sum(weights.get(key, OTHER) for key in done)
    now = weights.get(running, OTHER) if running else 0.0
    if behind < 0.02 * total or elapsed <= running_for:
        return min((behind + now * max(percent, 0.0) / 100) / total, 1.0), None, False
    pace = (elapsed - running_for) / behind
    expected = pace * now  # the running statement's seconds
    share, now_left = min(running_for / expected, 0.95) if expected else 0.0, max(expected - running_for, 0.0)
    if percent > 0:  # DuckDB's own
        share = percent / 100
    if percent >= 5:  # enough of it to tell the statement's pace
        now_left = running_for * (1 - share) / share
    left = pace * max(total - behind - now, 0.0) + now_left
    over = percent < 5 and running_for > expected + 3
    return min((behind + now * share) / total, 1.0), left, over


def clock(seconds: float) -> str:
    """Return `seconds` as h:mm:ss, or m:ss under an hour."""
    m, s = divmod(int(seconds), 60)
    return f"{m // 60}:{m % 60:02d}:{s:02d}" if m >= 60 else f"{m}:{s:02d}"


def width() -> int:
    """Return the columns of the console stderr writes to (its own: stdout may go to a file), else COLUMNS or 80 (a
    console that says 0 too), but one: a line as wide as a Windows console wraps."""
    columns = 0
    with contextlib.suppress(OSError, ValueError):
        columns = os.get_terminal_size(sys.stderr.fileno()).columns
    return (columns or shutil.get_terminal_size().columns) - 1


def say(line: str) -> None:
    """Write a line on stderr, over the progress line if one is drawn: the next draw puts it back below."""
    with DRAWING:
        if sys.stderr.isatty():
            sys.stderr.write("\r" + " " * width() + "\r")
        print(line, file=sys.stderr, flush=True)


class Progress:
    """A build's or an update's progress line on stderr, if stderr is a terminal, drawn again twice a second: how much
    is done, the time so far and the time left (estimate), and the statement running and its time. A statement, keyed
    by its label and, from its second time in the job on, how many times the label ran (CREATE TABLE IF NOT EXISTS
    records, then INSERT INTO records), weighs the seconds it took the last time the job ran in the folder
    (timings.json), else PROFILE's; DuckDB says how far a running one is, where it can. The report is one statement:
    the statements it runs aren't told. A job that ends writes its statements' seconds to timings.json, for the
    next."""

    def __init__(self, out: Path, job: str, engine: DuckDB) -> None:
        self.path, self.job, self.engine = out / "timings.json", job, engine
        try:
            self.kept = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.kept = {}
        self.kept = self.kept if isinstance(self.kept, dict) else {}  # damaged: the next job writes it anew
        first = {k: v for k, v in PROFILE.items() if job == "build" or not k.startswith("fit.sql")}  # an update: no fit
        self.weights = self.kept.get(job) or first
        self.done: dict[str, float] = {}
        self.times: dict[str, int] = {}
        self.running: tuple[str, float] | None = None
        self.began = time.perf_counter()
        self.lock, self.stop, self.shown = threading.Lock(), threading.Event(), sys.stderr.isatty()

    def __enter__(self) -> "Progress":
        nayose.ON_STATEMENT = self.told
        if self.shown:  # DuckDB then counts a statement's progress, and doesn't draw its own bar
            self.engine.con.execute("SET enable_progress_bar = true; SET enable_progress_bar_print = false")
            threading.Thread(target=self.draw, daemon=True).start()
        return self

    def __exit__(self, kind: type[BaseException] | None, *_: object) -> None:
        nayose.ON_STATEMENT = None
        self.stop.set()
        with DRAWING:
            if self.shown:
                sys.stderr.write("\r" + " " * width() + "\r")
        if kind is None:
            self.kept[self.job] = {label: round(seconds, 3) for label, seconds in self.done.items()}
            with contextlib.suppress(OSError):  # a file another program holds (Windows): the job is done all the same
                self.path.write_text(json.dumps(self.kept, ensure_ascii=False, indent=1), encoding="utf-8")

    def told(self, label: str, seconds: float | None = None) -> None:
        """Take a statement's start (no `seconds`) or its end (ON_STATEMENT, report)."""
        with self.lock:
            if self.running and self.running[0] == "report" and label != "report":
                return  # one of the report's own
            if seconds is None:
                n = self.times[label] = self.times.get(label, 0) + 1
                self.running = (label if n == 1 else f"{label} #{n}", time.perf_counter())
            elif self.running:
                self.done[self.running[0]], self.running = seconds, None

    def draw(self) -> None:
        """Draw the line twice a second, until the job ends."""
        while not self.stop.wait(0.5):
            text, columns = self.line(), width()
            with DRAWING:
                if not self.stop.is_set():
                    sys.stderr.write("\r" + text[:columns].ljust(columns))
                    sys.stderr.flush()

    def line(self) -> str:
        """Return the line as it stands now, in ASCII, which any console's code page holds."""
        with self.lock:
            done, (key, since) = set(self.done), self.running or (None, 0.0)
        percent = -1.0
        if key and key != "report":  # the report is many statements: DuckDB's share is one's
            with contextlib.suppress(Exception):  # the statement may end as it is asked
                percent = self.engine.con.query_progress()
        now = time.perf_counter()
        running_for, elapsed = now - since if key else 0.0, now - self.began
        share, left, over = estimate(self.weights, done, key, running_for, elapsed, percent)
        if left is None:
            tail = "working out the time left"
        elif not over:
            tail = f"about {clock(left)} left"
        else:
            tail = "this step is past its estimate" + (f", then about {clock(left)}" if left >= 1 else "")
        running = f" | now: {key} ({clock(running_for)})" if key else ""
        return f"[{'#' * round(share * 20):-<20}] {share:4.0%}  {clock(elapsed)} so far | {tail}{running}"


def files(given: str) -> list[Path]:
    """Return the Parquet files `given` names, in order: a file, a folder of them, or a quoted glob."""
    path = Path(given)
    if path.is_dir():
        found = sorted(path.glob("*.parquet"))
    else:
        found = [path] if path.is_file() else sorted(map(Path, glob.glob(given)))  # noqa: PTH207 (takes an absolute one)
    if not found:
        raise InputError(
            f"{given}: no Parquet file there", fix="give a Parquet file, a folder of them, or a quoted glob"
        )
    return found


@contextlib.contextmanager
def writing(out: Path, make: bool = False, compute: dict[str, str] | None = None) -> Iterator[DuckDB]:
    """Give the run in `out` to write, on a copy that is put in place whole when the job is done.

    The job holds the folder's lock, which the system releases when the process ends, even if it dies. With `make`,
    the copy is a new, empty run.
    """
    if not make and not (out / RUN).is_file():
        raise InputError(
            f"no run at {out}", fix=f"check the path, or build one: python -m nayose build FILE --out {out}"
        )
    out.mkdir(parents=True, exist_ok=True)
    with (out / ".lock").open("w") as lock:
        if not locked(lock):
            raise Busy(
                f"another job is writing the run in {out}",
                fix="wait for it to finish: a run takes one writer at a time",
            )
        new = out / f"{RUN}.new"
        new.unlink(missing_ok=True)
        Path(f"{new}.wal").unlink(missing_ok=True)  # a killed writer's log, which DuckDB would replay on the copy
        if not make:
            shutil.copyfile(out / RUN, new)
        engine = DuckDB(new, compute)
        try:
            yield engine
            engine.close()  # before the rename: Windows can't replace an open file
        except BaseException:  # a job that failed, or was stopped
            engine.close()  # a second close does nothing
            new.unlink(missing_ok=True)
            raise
        put_in_place(new, out / RUN)


def put_in_place(new: Path, run: Path) -> None:
    """Replace the run with a job's finished copy of it.

    Windows refuses to replace a file while a program has it open, so the rename is tried again for RENAME_WAIT
    seconds. After that the copy stays beside the run, because it holds the whole job's work, and InputError says how
    to put it in place.
    """
    until = time.monotonic() + RENAME_WAIT
    while True:
        try:
            new.replace(run)
            return
        except PermissionError as e:
            if time.monotonic() >= until:
                raise InputError(
                    f"the job is done, but its result can't replace {run}: {e.strerror}",
                    fix=f"close every program that has {run.name} open, and rename {new.name} to {run.name} before the "
                    "next job",
                ) from e
            time.sleep(0.1)


@contextlib.contextmanager
def reading(out: Path, copy: bool = True) -> Iterator[DuckDB]:
    """Give the run in `out` to read: on a copy of its own (a match's statements write), or in place with `copy` False.

    A lookup's statements write temporary tables alone, so it reads the run itself, read-only: a writer's rename
    leaves a file that is open as it was. Windows can't do that, so a lookup there works on a copy too.
    """
    if not (out / RUN).is_file():
        raise InputError(
            f"no run at {out}", fix=f"check the path, or build one: python -m nayose build FILE --out {out}"
        )
    in_place = not copy and sys.platform != "win32"
    with contextlib.nullcontext(str(out)) if in_place else tempfile.TemporaryDirectory(prefix="nayose-") as folder:
        if not in_place:
            shutil.copyfile(out / RUN, Path(folder) / RUN)
        engine = DuckDB(Path(folder) / RUN, read_only=in_place)
        try:
            yield engine
        finally:
            engine.close()


def sources(out: Path) -> list[str]:
    """Return the files that the run in `out` was built from and updated with, or none where the run doesn't say."""
    with contextlib.suppress(OSError, ValueError):
        return [str(f) for f in json.loads((out / SOURCES).read_text(encoding="utf-8"))]
    return []


def keep_sources(out: Path, files: list[str]) -> None:
    """Keep the names of the run's files beside it, each once. The GUI reads whole lists there, as a run holds none."""
    with contextlib.suppress(OSError):  # a file another program holds (Windows): the job is done all the same
        (out / SOURCES).write_text(json.dumps(list(dict.fromkeys(files)), ensure_ascii=False), encoding="utf-8")


def locked(f: typing.IO[str]) -> bool:
    """Take an exclusive lock on the open file `f` until it closes, and return whether it was free.

    The lock is flock on POSIX, and a byte's lock on Windows.
    """
    try:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def timed(steps: dict[str, float], name: str, do: Callable[..., None], *args: object) -> None:
    """Run a stage, keep its seconds in `steps`, and say them on stderr."""
    t = time.perf_counter()
    do(*args)
    steps[name] = round(time.perf_counter() - t, 2)
    say(json.dumps(dict(severity="INFO", stage=name, seconds=steps[name])))


def build(a: argparse.Namespace) -> Result:
    """Run the build job: make a run from its first batch, keeping people's decisions where it replaces one."""
    out, given = a.out, files(a.given)
    steps: dict[str, float] = {}
    if (out / RUN).is_file() and not a.overwrite:
        raise InputError(
            f"{out} already holds a run",
            fix=f"choose another folder, or replace the run: python -m nayose build {a.given} --out {out} --overwrite",
        )
    with writing(out, make=True, compute=limits(a)) as engine, Progress(out, "build", engine):
        if (out / RUN).is_file() and (decisions_file := saved_decisions(out)):  # they stay with the run replacing it
            engine.con.execute(f"CREATE TABLE decisions AS SELECT * FROM read_parquet({sql_text(decisions_file)})")
            Path(decisions_file).unlink()
        nayose.build(engine, given, timed=functools.partial(timed, steps))
        n = engine.value("SELECT COUNT(*) FROM records")
        report(engine, out, steps, "build")
    keep_sources(out, [str(f.resolve()) for f in given])
    return dict(records=n, seconds=round(sum(steps.values()), 1), steps=steps)


def saved_decisions(out: Path) -> str | None:
    """Write the run's decisions to a Parquet file beside it, for the run that replaces it, and return its path.

    A run built before the column round was named holds it as batch: the file names it round.
    """
    con = duckdb.connect(str(out / RUN), read_only=True)
    try:
        columns = {
            c
            for (c,) in con.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_name = 'decisions'"
            ).fetchall()
        }
        if not columns:
            return None
        path = out / "decisions.parquet"
        round_ = "batch AS round" if "batch" in columns else "round"
        con.execute(
            f"COPY (SELECT id_l, id_r, decision, why, {round_}, latest FROM decisions) "
            f"TO {sql_text(str(path))} (FORMAT parquet)"
        )
        return str(path)
    finally:
        con.close()


def update(a: argparse.Namespace) -> Result:
    """Run the update job: add a batch to the run. A batch with no new record raises NothingNew, or InputError."""
    out, given = a.out, files(a.given)
    steps: dict[str, float] = {}
    with writing(out, compute=limits(a)) as engine, Progress(out, "update", engine):
        nayose.unchanged(engine, nayose.build_again("update", out))
        before = engine.value("SELECT COUNT(*) FROM records")
        timed(steps, "records", nayose.records, engine, given)
        added = engine.value("SELECT COUNT(*) FROM records") - before
        if not added:
            aside = engine.rows("SELECT reason, COUNT(*) FROM set_aside GROUP BY reason ORDER BY reason")
            if any(reason != "already in the run" for reason, _ in aside):
                raise InputError(
                    f"{a.given}: no new record to add ({', '.join(f'{n:,} {r}' for r, n in aside)})",
                    fix="give the records set aside IDs, one per record",
                )
            raise NothingNew(dict(records=before, added=0, seconds=round(sum(steps.values()), 1), steps=steps))
        timed(steps, "score", nayose.score, engine)
        timed(steps, "decide", nayose.decide, engine, [])
        report(engine, out, steps, "update")
    if known := sources(out):  # a run that doesn't name its first file can't name this one as all of them
        keep_sources(out, [*known, *(str(f.resolve()) for f in given)])
    return dict(records=before + added, added=added, seconds=round(sum(steps.values()), 1), steps=steps)


def decide(a: argparse.Namespace) -> Result:
    """Run the decide job: store people's decisions, and make the entities again."""
    t = time.perf_counter()
    with writing(a.out) as engine:
        nayose.unchanged(engine, nayose.build_again("decide", a.out))
        before = engine.value("SELECT COUNT(*) FROM decisions")
        nayose.decide(engine, files(a.given))
        stored, matches, entities = engine.rows(
            "SELECT (SELECT COUNT(*) FROM decisions), COUNT(CASE WHEN latest AND decision = 'match' THEN 1 END), "
            "(SELECT COUNT(DISTINCT entity) FROM gold) FROM decisions"
        )[0]
        page = a.out / "report.txt"
        if page.is_file():  # its last section, REVIEWED, made again with these decisions
            kept = page.read_text(encoding="utf-8").partition("REVIEWED  (")[0]
            page.write_text(kept + "\n".join(reporting.report_reviewed(engine)) + "\n", encoding="utf-8")
    seconds = round(time.perf_counter() - t, 2)
    return dict(decisions=stored - before, matches=matches, entities=entities, seconds=seconds)


def match(a: argparse.Namespace) -> Result:
    """Run the match job: write the pairs at a threshold to a Parquet table for people."""
    t = time.perf_counter()
    into = a.into or a.out / "matched" / f"points-{a.threshold:g}.parquet"
    into.parent.mkdir(parents=True, exist_ok=True)
    with reading(a.out) as engine:
        nayose.unchanged(engine, nayose.build_again("match", a.out))
        nayose.match(engine, a.threshold)
        band = reporting.band_sql(method.values_of("report")["edges"])  # a sample: as many pairs a band, by hash
        bands = engine.con.execute(f"SELECT COUNT(DISTINCT {band}) FROM matched").fetchall()[0][0]
        spread = (
            (
                f"QUALIFY ROW_NUMBER() OVER (PARTITION BY {band} ORDER BY hash(id_l, id_r)) "
                f"<= {max(1, a.sample // max(bands, 1))}"
            )
            if a.sample
            else ""
        )
        pairs = engine.con.execute(
            f"COPY (SELECT * FROM matched {spread} ORDER BY points DESC, id_l, id_r) "
            f"TO {sql_text(str(into))} (FORMAT parquet)"
        ).fetchall()[0][0]
    return dict(pairs=pairs, threshold=a.threshold, into=str(into), seconds=round(time.perf_counter() - t, 2))


def lookup(a: argparse.Namespace) -> Result:
    """Run the lookup job: one record by its ID or its COLUMN=VALUE words, or each record of a file by its values."""
    values = dict(typed(x) for x in a.given)
    if sum(map(bool, (values, a.record, a.file))) != 1:
        raise InputError(
            "give one of: a record's COLUMN=VALUE words, --record ID, --file FILE",
            fix="for example: python -m nayose lookup --out runs/main --record 1234",
        )
    with reading(a.out, copy=False) as engine:
        find = functools.partial(nayose.lookup.lookup, engine, at_least=a.at_least, most=a.most)
        if not a.file:
            return find(record=a.record, values=values or None)
        inputs = method.config()["input"]
        id_column, columns, out = inputs["id"], set(inputs["columns"]), []
        for rec in pq.read_table(files(a.file)[0]).to_pylist():
            asked = {k: str(v) for k, v in rec.items() if k in columns and k != id_column and v is not None}
            entities = find(values=asked)["entities"] if asked else []
            rows = [
                dict(
                    asked=rec.get(id_column),
                    entity=e["entity"],
                    record=e["record"],
                    points=e["points"],
                    rule=e["rule"],
                    generators=e["generators"],
                )
                for e in entities
            ]
            out += rows or [
                dict(asked=rec.get(id_column), entity=None, record=None, points=None, rule=None, generators=[])
            ]
        return dict(records=out)


def limits(a: argparse.Namespace) -> dict[str, str]:
    """Return DuckDB's limits for this run, from --compute KEY=VALUE."""
    if bad := [kv for kv in a.compute if "=" not in kv]:
        raise InputError(
            f"--compute {' '.join(bad)}: each limit is KEY=VALUE",
            fix="for example --compute memory_limit=8GB threads=4",
        )
    return dict(kv.split("=", 1) for kv in a.compute)


def typed(item: str) -> tuple[str, str]:
    """Return a COLUMN=VALUE word as (column, value), by the input's column names."""
    column, sep, value = item.partition("=")
    if not sep or not column:
        raise InputError(
            f"{item}: write COLUMN=VALUE",
            fix='for example FULL_NAME_KANA="ヤマダ タロウ" PHONE_NUM_4=1234, by the input\'s column names',
        )
    return column, value


def report(engine: DuckDB, out: Path, steps: dict[str, float], job: str) -> None:
    """Write report.txt beside the run: what it holds and how it was made. A progress line counts it a statement."""
    tell, started = nayose.ON_STATEMENT or (lambda *_: None), time.perf_counter()
    tell("report")
    nayose.stage(engine, "report", **method.values_of("report"))
    (out / "report.txt").write_text(reporting.report_text(engine, steps, job), encoding="utf-8")
    tell("report", time.perf_counter() - started)


def parser() -> argparse.ArgumentParser:
    """Return the command line's parser: one subcommand a job, each with its own arguments."""
    p = argparse.ArgumentParser(
        prog="python -m nayose", description="Entity resolution jobs: build, update, match, decide, lookup."
    )
    jobs = p.add_subparsers(dest="job", required=True)

    def job(name: str, about: str, given: str | None, nargs: str | None = None) -> argparse.ArgumentParser:
        """Add a job's subcommand: its help (`about`), its positional argument's (`given`, if any), and --out."""
        j = jobs.add_parser(name, help=about, description=about)
        if given:
            j.add_argument("given", nargs=nargs, help=given)
        j.add_argument("--out", required=True, type=Path, help="the run's folder")
        return j

    build = job("build", "a run's first batch", "the records: a Parquet file, a folder of them or a quoted glob")
    update = job("update", "a batch added to the run", "the batch, as build reads records")
    for writer in (build, update):
        writer.add_argument(
            "--compute",
            nargs="*",
            default=[],
            metavar="KEY=VALUE",
            help="DuckDB's limits for this run: memory_limit=8GB threads=4",
        )
    build.add_argument(
        "--overwrite", action="store_true", help="replace the run the folder holds, keeping people's decisions"
    )
    match = job("match", "the pairs at a threshold, as a table for people", None)
    match.add_argument("--threshold", type=float, required=True, help="the fewest points a pair in the table has")
    match.add_argument("--into", type=Path, help="the table's file (default: <out>/matched/points-<threshold>.parquet)")
    match.add_argument(
        "--sample",
        type=int,
        default=0,
        help="at most this many pairs, as many from each band of points, for people to decide: "
        "report.txt's REVIEWED then measures each band",
    )
    job(
        "decide",
        "people's decisions applied to the run",
        "Parquet: id_l, id_r, decision, as a match table holds them filled in",
    )
    lookup = job(
        "lookup", "records looked up in the run", "COLUMN=VALUE of one record, by the input's column names", nargs="*"
    )
    lookup.add_argument("--record", help="a stored record's ID, looked up as if it were new")
    lookup.add_argument("--file", help="a file of records, each looked up by its values")
    lookup.add_argument(
        "--at-least", type=float, help="the fewest points an entity shown has (default: config.toml [lookup] at_least)"
    )
    lookup.add_argument("--most", type=int, help="the most entities shown (default: config.toml [lookup] most)")
    return p


def main(argv: list[str] | None = None) -> int:
    """Run the job the command line names, print its JSON, and return its exit code."""
    utf8_output()
    a = parser().parse_args(argv)
    try:
        result = dict(build=build, update=update, match=match, decide=decide, lookup=lookup)[a.job](a)
    except NothingNew as e:
        result = e.result
    except InputError as e:
        print(
            json.dumps(
                dict(severity="WARNING" if isinstance(e, Busy) else "ERROR", error=str(e), fix=e.fix),
                ensure_ascii=False,
            )
        )
        return 75 if isinstance(e, Busy) else 2
    except duckdb.InvalidInputException as e:
        error, fix = refusal(e)
        print(json.dumps(dict(severity="ERROR", error=error, fix=fix), ensure_ascii=False))
        return 2
    print(json.dumps({"severity": "INFO", **result}, ensure_ascii=False, default=str))
    return 0


def utf8_output() -> None:
    """Write stdout and stderr in UTF-8 wherever they go: on Windows, a pipe or a file takes the code page."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure") and stream.encoding.replace("-", "").lower() != "utf8":
            stream.reconfigure(encoding="utf-8", errors="replace")


def refusal(e: duckdb.InvalidInputException) -> tuple[str, str]:
    """Return what is wrong and its fix, from a refusal the SQL raised (ERROR(...)) or fit_model.py's (a ValueError).

    Its words are "<what is wrong>; <the fix>"; without a "; ", each is the whole of them.
    """
    raised = str(e)
    message = raised.split("ValueError: ", 1)[-1] if "ValueError: " in raised else raised.split("Error: ", 1)[-1]
    return message.split("; ", 1)[0], message.split("; ", 1)[-1]


if __name__ == "__main__":
    sys.exit(main())
