"""A person's work on a run of a PC: the job that works, the list of pairs, and the answers that wait. gui.py serves it
to the page in the browser.

- A job is a command of __main__.py in a process of its own, one at a time. So the run's lock, the copy that a job works
  on and the refusals with their fixes stay in one place, and a job that crashes takes nothing else down.
- A read opens the run for its own statements and closes it again, so that a job can replace the file on Windows.
- People's answers wait in answers.parquet, in the form the decide job reads, until they apply them. It is written at
  each answer, so a restart loses none, and applying it twice changes nothing (entities.sql).
- A record's policies are read from the file that the record came from, when the page shows them (policies.py).
- What the page may do while a job works is in ALLOWED (docs/domain.md draws it).
- The list of pairs is matched/review.parquet, which the match job writes. The files that people fill in by hand,
  matched/points-<threshold>.parquet, stay as they are.
"""

import contextlib
import json
import subprocess
import sys
import threading
import time
import typing
from collections import deque
from collections.abc import Callable, Iterator
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from nayose import lookup, method, policies, reporting
from nayose.engines import DuckDB, dicts
from nayose.method import InputError
from nayose.run import Run, check_threshold
from nayose.run_folder import Busy, RunFolder, files, put_in_place

ANSWERS, LISTED, SAVED = Path("answers.parquet"), Path("matched", "review.parquet"), Path("entities.parquet")
SHOWN = 100  # shortcut: pairs or entities a page of a list holds; more if people ask to scroll further at once
TAIL = 12  # shortcut: lines of a job that failed without saying why, for the page; more if a traceback needs them
CONFLICTS = 20  # shortcut: pairs called no_match in one entity that the page names; more once people work through them
ANSWER = ("id_l", "id_r", "decision", "why", "name_l", "name_r")  # an answer's columns; decide reads the first four
WORKS = {
    "build": "building",
    "update": "building",
    "match": "listing",
    "decide": "applying",
}  # the page's state, by its job
ALLOWED = {  # what each state of the page takes: one job at a time, and no answer while the answers are applied
    "idle": {"build", "update", "match", "decide", "answer", "read the pairs"},
    "building": {"answer", "read the pairs"},
    "listing": {"answer"},
    "applying": set[str](),
}
# The system's own window to choose a file, in a process of its own: tkinter must have a process's main thread
CHOOSE = """
import tkinter, tkinter.filedialog
root = tkinter.Tk()
root.withdraw()
root.attributes("-topmost", True)
print(tkinter.filedialog.askopenfilename(title="Choose the records", filetypes=[("Parquet", "*.parquet")]))
"""

Json = dict[str, typing.Any]


class Job:
    """Commands of __main__.py that run one after another, each in a process of its own, until one fails.

    `stages` holds the stages finished so far. `result` is None while the job runs, then what the first command printed,
    or an error with its fix. `done(command, said)` is told each command that ended well, before `result` is set.
    The job is over in every case: a page that waits for it must not wait for ever.
    """

    def __init__(self, steps: list[list[str]], done: Callable[[str, Json], None]) -> None:
        self.name, self.steps, self.done = steps[0][0], steps, done
        self.began = time.monotonic()
        self.seconds: float | None = None
        self.stages: list[Json] = []
        self.result: Json | None = None
        self.process: subprocess.Popen[str] | None = None
        self.stopped, self.starts = False, threading.Lock()  # held while a command starts, so that a stop misses none
        self.thread = threading.Thread(target=self.follow, daemon=True)
        self.thread.start()

    def follow(self) -> None:
        """Run the commands to the end of the job, and keep what it came to."""
        said: list[Json] = []
        try:
            for words in self.steps:
                code, answer = self.run(words)
                if code:
                    said = [answer]
                    break
                self.done(words[0], answer)
                said.append(answer)
        except Exception as e:  # a bug, a file that another program holds, or no memory for one more process
            fix = "Load the page again. If it stays, report this message."
            said = [dict(error=f"{type(e).__name__}: {e}", fix=fix)]
        self.seconds = time.monotonic() - self.began
        self.result = said[0]

    def run(self, words: list[str]) -> tuple[int, Json]:
        """Run one command, and return its exit code and the JSON it printed, or its last lines if it printed none."""
        command = [sys.executable, "-m", "nayose", *words]
        with self.starts:
            if self.stopped:
                return 1, dict(error="the job was stopped", fix="The run is as it was.")
            self.process = subprocess.Popen(
                command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace"
            )
        answer, other = None, deque[str](maxlen=TAIL)
        for line in typing.cast(typing.IO[str], self.process.stdout):
            event = as_json(line)
            if event is None:
                other.append(line.rstrip())
            elif "stage" in event:
                self.stages.append(event)
            else:
                answer = event
        code = self.process.wait()
        if answer is None:
            why = other[-1] if other else f"exit code {code}"
            answer = dict(error=f"the {words[0]} job stopped: {why}", fix="The run is as it was.", lines=list(other))
        return code, answer

    def stop(self) -> None:
        """Stop the command that works, and start none after it."""
        with self.starts:
            self.stopped = True
            if self.process:
                self.process.terminate()
                self.process.wait()

    def state(self) -> Json:
        """Return the job as the page shows it."""
        seconds = time.monotonic() - self.began if self.seconds is None else self.seconds
        return dict(name=self.name, seconds=round(seconds, 1), stages=self.stages, result=self.result)


class Session:
    """A person's work on one run folder. gui.py holds `lock` while it reads the run or changes what is below."""

    def __init__(self, out: Path, compute: list[str]) -> None:
        self.out, self.folder, self.compute = out, RunFolder(out), compute
        self.lock = threading.RLock()
        self.job: Job | None = None
        self.listed: Json | None = None  # the list of pairs: its threshold, its sample, its pairs, the run it is of
        self.known: tuple[int | None, Json | None] | None = None  # when the run was replaced last, and its numbers
        self.answers = {(x["id_l"], x["id_r"]): x for x in self.kept()}  # bounded: a row per pair a person answered

    # ---------- how things stand ----------

    @property
    def run_state(self) -> str:
        """Return the state of the run: none, ready, or outdated where another version built it."""
        if self.stamp() is None:
            return "none"
        return "ready" if self.numbers() else "outdated"

    @property
    def list_state(self) -> str:
        """Return the state of the list of pairs: none, ready, or stale where the run has changed since."""
        if self.listed is None:
            return "none"
        return "ready" if self.listed["run"] == self.stamp() else "stale"

    def numbers(self) -> Json | None:
        """Return the run in numbers, or None where another version built it. They are read again only where the run has
        changed."""
        stamp = self.stamp()
        if self.known is None or self.known[0] != stamp:
            with self.opened(job=None) as engine:
                self.known = stamp, numbers_of(engine) if Run(engine).state == "ready" else None
        return self.known[1]

    def report(self) -> str:
        """Return report.txt, or nothing where the run has none."""
        page = self.folder.report
        return page.read_text(encoding="utf-8") if page.is_file() else ""

    def last_times(self) -> dict[str, float]:
        """Return how many seconds each job took the last time (timings.json)."""
        with contextlib.suppress(OSError, ValueError, AttributeError):
            kept = json.loads(self.folder.timings.read_text(encoding="utf-8"))
            return {job: round(sum(seconds.values()), 1) for job, seconds in kept.items()}
        return {}

    # ---------- the file to load ----------

    def choose(self) -> str:
        """Open the system's window to choose a file, and return its path, or "" if none was chosen."""
        chosen = subprocess.run(
            [sys.executable, "-X", "utf8", "-c", CHOOSE], capture_output=True, encoding="utf-8", check=False
        )
        if chosen.returncode:
            raise InputError("this Python can't open a window to choose a file", fix="type the file's path instead")
        return chosen.stdout.strip()

    def check(self, path: str) -> Json:
        """Return what a file or a folder of files holds, before any job reads it: see file_checked."""
        given = unquoted(path)
        if not given:
            raise InputError("no file is chosen", fix="choose a Parquet file, or type its path")
        try:
            return file_checked(files(given))
        except (duckdb.Error, pa.ArrowException, OSError) as e:
            raise InputError(f"{given} can't be read: {str(e).splitlines()[0]}", fix="give a Parquet file") from e

    # ---------- the jobs ----------

    def build(self, path: str) -> None:
        """Start a build from a file. It replaces the run, if there is one."""
        again = ["--overwrite"] if self.folder.run.is_file() else []
        self.start([["build", unquoted(path), "--out", str(self.out), *again, *self.limits()]])

    def update(self, path: str) -> None:
        """Start an update that adds the records of a file."""
        self.start([["update", unquoted(path), "--out", str(self.out), *self.limits()]])

    def limits(self) -> list[str]:
        """Return DuckDB's limits, as a build and an update are given them."""
        return ["--compute", *self.compute] if self.compute else []

    def match(self, threshold: float, sample: int) -> None:
        """Start the match job that lists the open pairs from a threshold up, or a sample of them."""
        check_threshold(threshold)
        self.start([self.match_words(threshold, sample)])

    def match_words(self, threshold: float, sample: int) -> list[str]:
        """Return the match command that writes the list of pairs."""
        into = str(self.out / LISTED)
        return ["match", "--out", str(self.out), f"--threshold={threshold}", f"--sample={sample}", "--into", into]

    def decide(self) -> None:
        """Start the decide job on the answers that wait, then list the pairs again as they were listed."""
        if not self.answers:
            raise InputError("no answer waits", fix="answer a pair first")
        steps = [["decide", str(self.out / ANSWERS), "--out", str(self.out)]]
        if self.listed:
            steps.append(self.match_words(self.listed["threshold"], self.listed["sample"]))
        self.start(steps)

    def start(self, steps: list[list[str]]) -> None:
        """Start a job, where the page's state allows it."""
        self.allow(steps[0][0])
        self.job = Job(steps, self.done)

    def stop(self) -> None:
        """Stop a job that works. The run stays as it was."""
        if self.job and self.place != "idle":
            self.job.stop()

    @property
    def place(self) -> str:
        """Return the state of the page: idle, unless a job works."""
        return WORKS[self.job.name] if self.job and self.job.result is None else "idle"

    def allow(self, event: str) -> None:
        """Raise what is wrong, with the fix, where the page's state refuses an event."""
        if event in ALLOWED[self.place]:
            return
        if event == "read the pairs":
            raise Busy("the pairs are being listed", fix="wait until that ends")
        if event == "answer":
            raise Busy("your answers are being applied", fix="wait until that ends")
        raise Busy("a job is running", fix="wait until it ends")

    def done(self, command: str, said: Json) -> None:
        """Keep what a command that ended well changes here: the answers applied are gone, and the list is new."""
        with self.lock:
            if command == "decide":
                self.answers = {}
                (self.out / ANSWERS).unlink(missing_ok=True)
            elif command == "match":
                sample = next(int(w.split("=")[1]) for w in self.job_words("match") if w.startswith("--sample="))
                self.listed = dict(threshold=said["threshold"], sample=sample, pairs=said["pairs"], run=self.stamp())

    def job_words(self, command: str) -> list[str]:
        """Return the words of the running job's command."""
        return next(words for words in typing.cast(Job, self.job).steps if words[0] == command)

    # ---------- the pairs and the answers ----------

    def pairs(self, start: int = 0, record: str = "") -> Json:
        """Return a page of the pairs of the list, or of one record's, from the `start`th on, and how many there are."""
        listed, values = self.list_of(record)
        with duckdb.connect() as con:
            total = con.execute(f"SELECT COUNT(*) FROM {listed}", values).fetchall()[0][0]
            page = f"SELECT * EXCLUDE (file_row_number) FROM {listed} ORDER BY place LIMIT {SHOWN} OFFSET $start"
            return dict(total=total, pairs=dicts(con, page, values | dict(start=start)))

    def pair(self, place: int, record: str = "") -> Json:
        """Return the pair at a place of the list, 1 the first, with the places before and after it in the list, or
        among one record's pairs."""
        (listed, values), (whole, every) = self.list_of(record), self.list_of()
        with duckdb.connect() as con:
            page = f"SELECT * EXCLUDE (file_row_number) FROM {whole} AND place = $place"
            found = dicts(con, page, every | dict(place=place))
            if not found:
                raise InputError(f"there is no pair {place}", fix="choose one of the list")
            beside = "MAX(IF(place < $place, place, NULL)) AS before, MIN(IF(place > $place, place, NULL)) AS after"
            return found[0] | dicts(con, f"SELECT {beside} FROM {listed}", values | dict(place=place))[0]

    def list_of(self, record: str = "") -> tuple[str, Json]:
        """Return the list of pairs as SQL, each with its place, or one record's part of it, and the SQL's values."""
        self.allow("read the pairs")
        if self.listed is None:
            raise InputError("no pairs are listed yet", fix="say from how many points to list them")
        only = "(id_l = $record OR id_r = $record)" if record else "$record = ''"
        listed = "(SELECT file_row_number + 1 AS place, * FROM read_parquet($file, file_row_number = true))"
        return f"{listed} WHERE {only}", dict(file=str(self.out / LISTED), record=record)

    def policies(self, records: list[str]) -> Json:
        """Return some records' policies, by record (policies.of_records)."""
        given = self.folder.sources()
        if not given:
            raise InputError("the run doesn't say which file its records came from", fix="choose that file")
        return policies.of_records(given, records)

    def source(self, path: str) -> int:
        """Take the file that a person gives as the one that the run's records came from, and return how many it is."""
        given = files(unquoted(path))
        try:
            policies.of_records([str(file) for file in given], [])  # refuses a file without policies
        except (pa.ArrowException, OSError) as e:
            raise InputError(f"{path} can't be read: {str(e).splitlines()[0]}", fix="give a Parquet file") from e
        self.folder.keep_sources(given, [])
        return len(given)

    def answer(self, asked: Json) -> None:
        """Keep a person's answer on a pair, or drop it where the decision is empty."""
        self.allow("answer")
        given = {k: str(asked[k]) if asked.get(k) else None for k in ANSWER}
        if not given["id_l"] or not given["id_r"]:
            raise InputError("an answer names two records", fix="answer again")
        left, right = sorted((given["id_l"], given["id_r"]))
        if left != given["id_l"]:
            given |= dict(id_l=left, id_r=right, name_l=given["name_r"], name_r=given["name_l"])
        answers = {pair: x for pair, x in self.answers.items() if pair != (left, right)}
        if given["decision"]:
            answers[left, right] = given
        self.keep(answers)
        self.answers = answers  # once they are written: an answer that the page shows is never lost

    def keep(self, answers: dict[tuple[str, str], Json]) -> None:
        """Write the answers beside the run, whole: under another name first, then in place."""
        new = self.out / f"{ANSWERS}.new"
        rows = list(answers.values())
        pq.write_table(pa.table({k: pa.array([x[k] for x in rows], pa.string()) for k in ANSWER}), new)
        put_in_place(new, self.out / ANSWERS)

    def kept(self) -> list[Json]:
        """Return the answers that an earlier start kept."""
        file = self.out / ANSWERS
        return pq.read_table(file).to_pylist() if file.is_file() else []

    # ---------- a record, and the entities ----------

    def look_up(self, record: str, values: dict[str, str], at_least: float) -> list[Json]:
        """Return the entities that a stored record, or the values typed in, would join (lookup.py)."""
        typed = {k: v.strip() for k, v in values.items() if v.strip()}
        if not record and not typed:
            raise InputError("nothing to look up", fix="type a value, or a record's ID")
        with self.opened() as engine:
            found = lookup.lookup(Run(engine), record or None, None if record else typed, at_least=at_least)
        return typing.cast(list[Json], json.loads(json.dumps(found["entities"], default=str)))

    def entity(self, record: str) -> Json:
        """Return the entity of a record: its records, and people's latest decisions on them."""
        with self.opened() as engine:
            of = engine.rows("SELECT entity FROM entities WHERE id = @id", {"id": record})
            if not of:
                raise InputError(f"{record}: no record of the run has that ID", fix="give an ID that the run holds")
            return entity_of(engine, of[0][0])

    def entities(self, start: int = 0) -> Json:
        """Return a page of the entities of two records or more, the largest first, and how many there are."""
        with self.opened() as engine:
            sized = "(SELECT entity, COUNT(*) AS n FROM entities GROUP BY entity HAVING COUNT(*) > 1)"
            entities = dicts(
                engine.con,
                "SELECT s.entity, s.n, COALESCE(r.person_name, r.company_name) AS name, r.addresses[1] AS address, "
                "r.phones[1] AS phone "
                f"FROM {sized} AS s JOIN records AS r ON r.id = s.entity ORDER BY s.n DESC, s.entity "
                f"LIMIT {SHOWN} OFFSET {start}",
            )
            return dict(total=engine.value(f"SELECT COUNT(*) FROM {sized}"), entities=entities)

    def save(self) -> int:
        """Write each record's entity to a file beside the run, and return how many records it holds."""
        into, new = self.out / SAVED, self.out / f"{SAVED}.new"
        with self.opened() as engine:
            copied = "COPY (SELECT id, entity FROM entities ORDER BY entity, id) TO $file (FORMAT parquet)"
            records = int(engine.con.execute(copied, dict(file=str(new))).fetchall()[0][0])
        put_in_place(new, into)
        return records

    # ---------- the run ----------

    @contextlib.contextmanager
    def opened(self, job: str | None = "lookup") -> Iterator[DuckDB]:
        """Give the run to read, open for these statements alone, so that a job can replace it on Windows.

        A run that refuses the `job` is refused here too (Run.allow): the tables of another version's run may have
        other names."""
        if self.stamp() is None:
            raise InputError("there is no run yet", fix="load your data and build one")
        engine = DuckDB(self.folder.run, read_only=True)
        try:
            if job:
                Run(engine).allow(job)
            yield engine
        finally:
            engine.close()

    def stamp(self) -> int | None:
        """Return when the run was last replaced, or None where there is none."""
        with contextlib.suppress(FileNotFoundError):
            return (self.folder.run).stat().st_mtime_ns
        return None


# ---------- what is read ----------


def numbers_of(engine: DuckDB) -> Json:
    """Return a run in numbers: its counts, the kept pairs by points, and the entities by size. `conflicts` holds pairs
    that people called no_match and that matches with other records still join."""
    edges = method.values_of("report")["edges"]
    bands = dict(
        engine.con.execute(
            f"SELECT {reporting.band_sql(edges)} AS band, COUNT(*) FROM scored_pairs GROUP BY band"
        ).fetchall()
    )
    conflicts = dicts(
        engine.con,
        "SELECT d.id_l, d.id_r, x.entity, COALESCE(r.person_name, r.company_name) AS name FROM decisions AS d "
        "JOIN entities AS x ON x.id = d.id_l JOIN entities AS y ON y.id = d.id_r JOIN records AS r ON r.id = d.id_l "
        f"WHERE d.latest AND d.decision = 'no_match' AND x.entity = y.entity ORDER BY d.id_l, d.id_r LIMIT {CONFLICTS}",
    )
    sizes = engine.rows(
        "SELECT n, COUNT(*) FROM (SELECT COUNT(*) AS n FROM entities GROUP BY entity) GROUP BY n ORDER BY n"
    )
    return dict(
        records=sum(n * entities for n, entities in sizes),
        entities=sum(entities for _, entities in sizes),
        sizes=sizes,
        scores=[[reporting.band_label(edges, band), bands[band]] for band in sorted(bands, reverse=True)],
        conflicts=conflicts,
    )


def entity_of(engine: DuckDB, entity: str) -> Json:
    """Return an entity's records as standardized, and people's latest decisions on any of them."""
    of = "(SELECT id FROM entities WHERE entity = $entity)"
    records = dicts(
        engine.con,
        "SELECT id, person_name, company_name, array_to_string(addresses, ' | ') AS address, "
        "array_to_string(postal_codes, ' | ') AS postal_code, array_to_string(phones, ' | ') AS phone, "
        "array_to_string(customer_numbers, ' | ') AS customer_number, birth_date "
        f"FROM records WHERE id IN {of} ORDER BY id",
        dict(entity=entity),
    )
    decisions = dicts(
        engine.con,
        "SELECT id_l, id_r, decision, why FROM decisions "
        f"WHERE latest AND (id_l IN {of} OR id_r IN {of}) ORDER BY id_l, id_r",
        dict(entity=entity),
    )
    return dict(entity=entity, records=records, decisions=decisions)


def file_checked(given: list[Path]) -> Json:
    """Return what Parquet files hold: their records and columns, and each field's fill and an example.

    The fields are read by the mapping, as a build would read them, from the first rows alone ([report]
    sample_records), so the check of a large file takes no longer than a small one's. O(F) for F files, plus the rows.
    """
    inputs, most = method.config()["input"], int(method.config()["report"]["sample_records"])
    held = list(dict.fromkeys(name for f in given for name in pq.read_schema(f).names))
    fields_read = ["id", *method.config()["report"]["looks"]]
    engine = DuckDB()
    try:
        engine.read_parquet("input", given, inputs["columns"], inputs["lists"])
        engine.con.execute(f"CREATE TEMP TABLE first_rows AS SELECT * FROM input LIMIT {most}")
        engine.con.execute("DROP VIEW input")
        engine.con.execute("ALTER TABLE first_rows RENAME TO input")
        for name in ("definitions", "mapping"):
            Run(engine).stage(name, **method.values_of(name))
        # a record has a row for each item of its lists: a field is filled where any of them fills it
        counts = ", ".join(f"COUNT(DISTINCT IF({f} IS NULL, NULL, id)), ANY_VALUE({f})" for f in fields_read)
        rows, ids, *fields = engine.con.execute(
            f"SELECT COUNT(IF(item = 0, 1, NULL)), COUNT(IF(item = 0, id, NULL)), {counts} FROM {method.MAPPED}"
        ).fetchall()[0]
    finally:
        engine.close()
    return dict(
        records=sum(pq.read_metadata(f).num_rows for f in given),
        unread=[c for c in held if c not in {*inputs["columns"], *policies.columns_read()}],
        rows=rows,
        repeated=ids - fields[0],  # the first field is the ID
        fields={f: dict(filled=n, example=x) for f, n, x in zip(fields_read, fields[::2], fields[1::2], strict=True)},
    )


def as_json(line: str) -> Json | None:
    """Return the JSON object a line holds, or None where it holds none."""
    with contextlib.suppress(ValueError):
        event = json.loads(line)
        return event if isinstance(event, dict) else None
    return None


def unquoted(path: str) -> str:
    """Return a path without the quotes that Explorer puts round it when it is copied there."""
    return path.strip().strip('"')
