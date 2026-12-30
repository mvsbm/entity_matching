"""The folder of a run on a PC: the one place that opens, copies and replaces the run.

A run is a folder: run.duckdb (its tables), report.txt and matched/. A job that writes takes the folder's lock, works on
a copy of run.duckdb, and puts the copy in place whole when it is done. So a run is never half written, and readers
never wait: a match works on a copy of its own, and a lookup reads the run itself, read-only (on Windows, a copy).

The folder's state says which jobs it takes (run.py's ALLOWED).
"""

import contextlib
import glob
import json
import shutil
import sys
import tempfile
import time
import typing
from collections.abc import Iterator
from pathlib import Path

import duckdb

from nayose.engines import DuckDB, sql_text
from nayose.method import InputError
from nayose.run import ALLOWED, Run

RENAME_WAIT = 60.0  # shortcut: seconds a finished job waits to replace the run; more if a reader holds it open longer


class Busy(InputError):
    """Another job is at work. It is no mistake, so the job exits 75, to be tried again."""


class RunFolder:
    """A run's folder. Each file in it has one name, here."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.run = path / "run.duckdb"
        self.report = path / "report.txt"
        self.timings = path / "timings.json"  # the seconds that each statement took the last time
        self.origin = path / "sources.json"  # the files that the run's records came from, the first one first

    def allow(self, job: str) -> None:
        """Raise InputError where a folder without a run, or with one, refuses the job. Whether the run is outdated
        shows once it is open (Run.allow)."""
        held = self.run.is_file()
        if job in ALLOWED["ready" if held else "none"]:
            return
        build = f"python -m nayose build FILE --out {self.path}"
        if held:
            raise InputError(
                f"{self.path} already holds a run",
                fix=f"choose another folder, or replace the run: {build} --overwrite",
            )
        raise InputError(f"no run at {self.path}", fix=f"check the path, or build one: {build}")

    # ---------- the run, open for a job ----------

    @contextlib.contextmanager
    def writing(self, job: str, compute: dict[str, str] | None = None) -> Iterator[Run]:
        """Give the run to a job that writes, on a copy that is put in place whole when the job is done.

        The job holds the folder's lock, which the system releases when the process ends, even if it dies. A build gets
        a new, empty run in place of the copy.
        """
        self.allow(job)
        self.path.mkdir(parents=True, exist_ok=True)
        with (self.path / ".lock").open("w") as lock:
            if not locked(lock):
                raise Busy(
                    f"another job is writing the run in {self.path}",
                    fix="wait for it to finish: a run takes one writer at a time",
                )
            new, builds = self.path / f"{self.run.name}.new", job.startswith("build")
            new.unlink(missing_ok=True)
            Path(f"{new}.wal").unlink(missing_ok=True)  # a killed writer's log, which DuckDB would replay on the copy
            if not builds:
                shutil.copyfile(self.run, new)
            run = Run(DuckDB(new, compute))
            try:
                if not builds:
                    run.allow(job)
                yield run
                run.engine.close()  # before the rename: Windows can't replace an open file
            except BaseException:  # a job that failed, or was stopped
                run.engine.close()  # a second close does nothing
                new.unlink(missing_ok=True)
                raise
            put_in_place(new, self.run)

    @contextlib.contextmanager
    def reading(self, job: str) -> Iterator[Run]:
        """Give the run to a job that reads: a match on a copy of its own, as its statements write, a lookup in place.

        A lookup's statements write temporary tables alone, so it reads the run itself, read-only: a writer's rename
        leaves a file that is open as it was. Windows can't do that, so a lookup there works on a copy too.
        """
        self.allow(job)
        in_place = job == "lookup" and sys.platform != "win32"
        folder = contextlib.nullcontext(str(self.path)) if in_place else tempfile.TemporaryDirectory(prefix="nayose-")
        with folder as holder:
            if not in_place:
                shutil.copyfile(self.run, Path(holder) / self.run.name)
            run = Run(DuckDB(Path(holder) / self.run.name, read_only=in_place))
            try:
                run.allow(job)
                yield run
            finally:
                run.engine.close()

    # ---------- what stays when a build replaces the run ----------

    def sources(self) -> list[str]:
        """Return the files that the run's records came from, or none where the run doesn't say, as an earlier
        version's."""
        with contextlib.suppress(OSError, ValueError):
            return [str(file) for file in json.loads(self.origin.read_text(encoding="utf-8"))]
        return []

    def keep_sources(self, given: list[Path], before: list[str]) -> None:
        """Write down the files that the run's records came from: those `before`, then the ones `given`."""
        kept = list(dict.fromkeys([*before, *(str(file.resolve()) for file in given)]))
        self.origin.write_text(json.dumps(kept, ensure_ascii=False), encoding="utf-8")

    def move_decisions(self, engine: DuckDB) -> None:
        """Copy people's decisions from the run in the folder, if it holds any, to the run that replaces it (`engine`).

        A run built before the column round was named holds it as batch: the new run names it round.
        """
        if not self.run.is_file():
            return
        kept = self.path / "decisions.parquet"
        con = duckdb.connect(str(self.run), read_only=True)
        try:
            named = "SELECT column_name FROM information_schema.columns WHERE table_name = 'decisions'"
            columns = {column for (column,) in con.execute(named).fetchall()}
            if not columns:
                return
            round_ = "batch AS round" if "batch" in columns else "round"
            con.execute(
                f"COPY (SELECT id_l, id_r, decision, why, {round_}, latest FROM decisions) "
                f"TO {sql_text(str(kept))} (FORMAT parquet)"
            )
        finally:
            con.close()
        engine.con.execute(f"CREATE TABLE decisions AS SELECT * FROM read_parquet({sql_text(str(kept))})")
        kept.unlink()


# ---------- files ----------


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


def put_in_place(new: Path, old: Path) -> None:
    """Replace a file with a job's finished copy of it.

    Windows refuses to replace a file while a program has it open, so the rename is tried again for RENAME_WAIT
    seconds. After that the copy stays beside the file, because it holds the whole job's work, and InputError says how
    to put it in place.
    """
    until = time.monotonic() + RENAME_WAIT
    while True:
        try:
            new.replace(old)
            return
        except PermissionError as e:
            if time.monotonic() >= until:
                raise InputError(
                    f"the job is done, but its result can't replace {old}: {e.strerror}",
                    fix=f"close every program that has {old.name} open, and rename {new.name} to {old.name} before the "
                    "next job",
                ) from e
            time.sleep(0.1)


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
