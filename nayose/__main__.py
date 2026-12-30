"""The jobs, as a machine runs them locally, on DuckDB. On BigQuery, the same SQL runs as the dataset's procedures
(deploy/).

    python -m nayose build records.parquet --out runs/main          a run's first batch: records, model, scores
    python -m nayose update batch.parquet --out runs/main           a batch added to the run
    python -m nayose match --out runs/main --threshold 6            the pairs at 6 points or more, for people
    python -m nayose match --out runs/main --threshold 6 --sample N     N of them, spread over the bands of points
    python -m nayose decide decided.parquet --out runs/main         people's decisions applied (a match table filled in)
    python -m nayose lookup --out runs/main --record 1234           a stored record looked up, as if it were new
    python -m nayose lookup --out runs/main FULL_NAME_KANA=ヤマダタロウ PHONE_NUM_4=1234
    python -m nayose lookup --out runs/main --file people.parquet  each record of a file looked up

A run is a folder (run_folder.py): run.duckdb, report.txt and matched/.

Each job prints one JSON object on stdout, and each stage, as it ends, one JSON line on stderr. In a terminal, a build
and an update also keep a progress line on stderr: how much is done, the time so far and the time left, and the
statement running (progress.py). Exit codes: 0; 2 for a mistake people fix, where the JSON says what is wrong and the
fix; 75 when another job is writing the run, to try again later. Which jobs a run takes is in run.py's ALLOWED.
"""

import argparse
import functools
import json
import sys
import time
import typing
from collections.abc import Callable
from pathlib import Path
from typing import cast

import duckdb
import pyarrow.parquet as pq

from nayose import lookup as finding, method, reporting
from nayose.engines import DuckDB, sql_text
from nayose.method import InputError
from nayose.progress import Progress, say
from nayose.run import Run
from nayose.run_folder import Busy, RunFolder, files

Result = dict[str, typing.Any]  # what a job prints, as JSON


class NothingNew(Exception):
    """The batch holds nothing new: the run stays as it was, and the job says so (`result`)."""

    def __init__(self, result: Result) -> None:
        self.result = result


def timed(steps: dict[str, float], name: str, do: Callable[..., None], *args: object) -> None:
    """Run a stage, keep its seconds in `steps`, and say them on stderr."""
    t = time.perf_counter()
    do(*args)
    steps[name] = round(time.perf_counter() - t, 2)
    say(json.dumps(dict(severity="INFO", stage=name, seconds=steps[name])))


def build(a: argparse.Namespace) -> Result:
    """Run the build job: make a run from its first batch, keeping people's decisions where it replaces one."""
    folder, given = RunFolder(a.out), files(a.given)
    steps: dict[str, float] = {}
    job = "build over it" if a.overwrite and folder.run.is_file() else "build"
    with folder.writing(job, limits(a)) as run, Progress(folder.timings, "build", run):
        folder.move_decisions(cast(DuckDB, run.engine))
        run.build(given, timed=functools.partial(timed, steps))
        n = run.engine.value("SELECT COUNT(*) FROM records")
        report(run, folder, steps, "build")
        folder.keep_sources(given, [])
    return dict(records=n, seconds=round(sum(steps.values()), 1), steps=steps)


def update(a: argparse.Namespace) -> Result:
    """Run the update job: add a batch to the run. A batch with no new record raises NothingNew, or InputError."""
    folder, given = RunFolder(a.out), files(a.given)
    steps: dict[str, float] = {}
    with folder.writing("update", limits(a)) as run, Progress(folder.timings, "update", run):
        engine = run.engine
        before = engine.value("SELECT COUNT(*) FROM records")
        timed(steps, "records", run.read, given)
        added = engine.value("SELECT COUNT(*) FROM records") - before
        if not added:
            aside = engine.rows("SELECT reason, COUNT(*) FROM set_aside GROUP BY reason ORDER BY reason")
            if any(reason != "already in the run" for reason, _ in aside):
                raise InputError(
                    f"{a.given}: no new record to add ({', '.join(f'{n:,} {r}' for r, n in aside)})",
                    fix="give the records set aside IDs, one per record",
                )
            raise NothingNew(dict(records=before, added=0, seconds=round(sum(steps.values()), 1), steps=steps))
        timed(steps, "pairs", run.pair)
        timed(steps, "entities", run.link)
        report(run, folder, steps, "update")
        if known := folder.sources():  # else the page asks for the files, as the batch's alone would hide the others
            folder.keep_sources(given, known)
    return dict(records=before + added, added=added, seconds=round(sum(steps.values()), 1), steps=steps)


def decide(a: argparse.Namespace) -> Result:
    """Run the decide job: store people's decisions, and make the entities again."""
    t, folder = time.perf_counter(), RunFolder(a.out)
    with folder.writing("decide") as run:
        engine = cast(DuckDB, run.engine)
        before = engine.value("SELECT COUNT(*) FROM decisions")
        run.decide(files(a.given))
        stored, matches, entities = engine.rows(
            "SELECT (SELECT COUNT(*) FROM decisions), COUNT(CASE WHEN latest AND decision = 'match' THEN 1 END), "
            "(SELECT COUNT(DISTINCT entity) FROM entities) FROM decisions"
        )[0]
        if folder.report.is_file():  # its last section, REVIEWED, made again with these decisions
            kept = folder.report.read_text(encoding="utf-8").partition("REVIEWED  (")[0]
            folder.report.write_text(kept + "\n".join(reporting.report_reviewed(engine)) + "\n", encoding="utf-8")
    seconds = round(time.perf_counter() - t, 2)
    return dict(decisions=stored - before, matches=matches, entities=entities, seconds=seconds)


def match(a: argparse.Namespace) -> Result:
    """Run the match job: write the pairs at a threshold to a Parquet table for people."""
    t = time.perf_counter()
    into = a.into or a.out / "matched" / f"points-{a.threshold:g}.parquet"
    into.parent.mkdir(parents=True, exist_ok=True)
    with RunFolder(a.out).reading("match") as run:
        run.match(a.threshold)
        con = cast(DuckDB, run.engine).con
        band = reporting.band_sql(method.values_of("report")["edges"])  # a sample: as many pairs a band, by hash
        bands = con.execute(f"SELECT COUNT(DISTINCT {band}) FROM open_pairs").fetchall()[0][0]
        spread = (
            (
                f"QUALIFY ROW_NUMBER() OVER (PARTITION BY {band} ORDER BY hash(id_l, id_r)) "
                f"<= {max(1, a.sample // max(bands, 1))}"
            )
            if a.sample
            else ""
        )
        pairs = con.execute(
            f"COPY (SELECT * FROM open_pairs {spread} ORDER BY points DESC, id_l, id_r) "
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
    with RunFolder(a.out).reading("lookup") as run:
        find = functools.partial(finding.lookup, run, at_least=a.at_least, most=a.most)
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
                    evidence=e["evidence"],
                )
                for e in entities
            ]
            out += rows or [
                dict(asked=rec.get(id_column), entity=None, record=None, points=None, rule=None, evidence=None)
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


def report(run: Run, folder: RunFolder, steps: dict[str, float], job: str) -> None:
    """Write report.txt beside the run: what it holds and how it was made. A progress line counts it a statement."""
    started = time.perf_counter()
    run.told("report")
    run.stage("report", **method.values_of("report"))
    folder.report.write_text(reporting.report_text(run, steps, job), encoding="utf-8")
    run.told("report", time.perf_counter() - started)


def parser() -> argparse.ArgumentParser:
    """Return the command line's parser: one subcommand a job, each with its own arguments."""
    p = argparse.ArgumentParser(
        prog="python -m nayose", description="Entity resolution jobs: build, update, match, decide, lookup."
    )
    commands = p.add_subparsers(dest="job", required=True)

    def job(name: str, about: str, given: str | None, nargs: str | None = None) -> argparse.ArgumentParser:
        """Add a job's subcommand: its help (`about`), its positional argument's (`given`, if any), and --out."""
        j = commands.add_parser(name, help=about, description=about)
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
