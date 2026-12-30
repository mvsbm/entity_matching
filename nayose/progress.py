"""The line that a build and an update keep in a terminal: the share done, the time left and the statement running."""

import contextlib
import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import cast

from nayose.engines import DuckDB
from nayose.run import Run

# The line's first guess at the seconds of the heaviest statements, before a job has run in its folder (any other:
# OTHER). The job's own seconds, kept in the folder's timings.json, replace them the next time.
PROFILE = {
    "report": 3.55,
    "model.sql: u_sampled": 2.9,
    "pairs.sql: made_keys": 1.27,
    "model.sql: u_one_typo": 0.99,
    "records.sql: records #2": 0.9,
    "model.sql: fit": 0.68,
    "pairs.sql: batch_pairs": 0.68,
    "mapping.sql: mapped": 0.65,
    "model.sql: u_counted": 0.65,
    "records.sql: standardized": 0.48,
    "pairs.sql: gated": 0.23,
    "records.sql: facts": 0.21,
    "records.sql: dummy_values #2": 0.2,
    "pairs.sql: key_plan": 0.14,
}
OTHER = 0.003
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

    def __init__(self, timings: Path, job: str, run: Run) -> None:
        self.path, self.job, self.run = timings, job, run
        self.con = cast(DuckDB, run.engine).con
        try:
            self.kept = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.kept = {}
        self.kept = self.kept if isinstance(self.kept, dict) else {}  # damaged: the next job writes it anew
        first = {
            k: v for k, v in PROFILE.items() if job == "build" or not k.startswith("model.sql")
        }  # an update: no fit
        self.weights = self.kept.get(job) or first
        self.done: dict[str, float] = {}
        self.times: dict[str, int] = {}
        self.running: tuple[str, float] | None = None
        self.began = time.perf_counter()
        self.lock, self.stop, self.shown = threading.Lock(), threading.Event(), sys.stderr.isatty()

    def __enter__(self) -> "Progress":
        self.run.told = self.told
        if self.shown:  # DuckDB then counts a statement's progress, and doesn't draw its own bar
            self.con.execute("SET enable_progress_bar = true; SET enable_progress_bar_print = false")
            threading.Thread(target=self.draw, daemon=True).start()
        return self

    def __exit__(self, kind: type[BaseException] | None, *_: object) -> None:
        self.run.told = lambda label, seconds=None: None
        self.stop.set()
        with DRAWING:
            if self.shown:
                sys.stderr.write("\r" + " " * width() + "\r")
        if kind is None:
            self.kept[self.job] = {label: round(seconds, 3) for label, seconds in self.done.items()}
            with contextlib.suppress(OSError):  # a file another program holds (Windows): the job is done all the same
                self.path.write_text(json.dumps(self.kept, ensure_ascii=False, indent=1), encoding="utf-8")

    def told(self, label: str, seconds: float | None = None) -> None:
        """Take a statement's start (no `seconds`) or its end (Run.told, report)."""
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
                percent = self.con.query_progress()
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
