"""The GUI of a run on a PC: a page in the browser, served to this machine alone.

    python -m nayose.gui --out runs/main
    python -m nayose.gui --out runs/main --compute memory_limit=8GB     DuckDB's limits for the builds and updates

The page is gui.html. This file serves it and answers its calls (CALLS): each takes a JSON object and gives one back.

- A job is a command of __main__.py in a process of its own, one at a time. So the run's lock, the copy that a job works
  on and the refusals with their fixes stay in one place, and a job that crashes takes nothing else down.
- A read opens the run for its own statements and closes it again, so that a job can replace the file on Windows.
- People's answers wait in answers.parquet, in the form the decide job reads, until they apply them. It is written at
  each answer, so a restart loses none, and applying it twice changes nothing (decide.sql).
- The list of pairs is matched/review.parquet, which the match job writes. The files that people fill in by hand,
  matched/points-<threshold>.parquet, stay as they are.
- A run keeps one address and one customer ID of a record, and two phones. The page shows every value a record holds:
  it reads them from the run's own files, which sources.json names.

Only this machine can use the page: the server listens on 127.0.0.1, and each request needs the token of the link it
prints and a Host of this machine, so no other user and no web page elsewhere can call it.
"""

import argparse
import contextlib
import json
import math
import secrets
import subprocess
import sys
import threading
import time
import typing
import webbrowser
from collections import deque
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

import nayose
import nayose.__main__ as commands
import nayose.lookup
from nayose import method, reporting
from nayose.engines import DuckDB
from nayose.method import InputError

PAGE = Path(__file__).with_name("gui.html")
ANSWERS, LISTED, SAVED = Path("answers.parquet"), Path("matched", "review.parquet"), Path("entities.parquet")
SHOWN = 100  # shortcut: pairs or entities a page of a list holds; more if people ask to scroll further at once
TAIL = 12  # shortcut: lines of a job that failed without saying why, for the page; more if a traceback needs them
LARGEST_CALL = 1_000_000  # shortcut: bytes of a call; more once a call carries more than one answer or one path
CONFLICTS = 20  # shortcut: pairs called no_match in one entity that the page names; more once people work through them
ANSWER = ("id_l", "id_r", "decision", "why", "name_l", "name_r")  # an answer's columns; decide reads the first four
FIELDS = (  # a file's fields, as the check of a file shows them
    "id",
    *(f for f in reporting.FIELDS if f not in ("full_name", "any_name")),
    "other_phone",
)
# the fields that a record can hold several values of
SEVERAL = ("address", "address_code", "postal_code", "phone", "customer_id")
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
    """

    def __init__(self, steps: list[list[str]], done: Callable[[str, Json], None]) -> None:
        self.name, self.steps, self.done = steps[0][0], steps, done
        self.began = time.monotonic()
        self.seconds: float | None = None
        self.stages: list[Json] = []
        self.result: Json | None = None
        self.process: subprocess.Popen[str] | None = None
        self.thread = threading.Thread(target=self.follow, daemon=True)
        self.thread.start()

    def follow(self) -> None:
        """Run the commands to the end of the job, and keep what it came to."""
        said: list[Json] = []
        for words in self.steps:
            code, answer = self.run(words)
            if code:
                said = [answer]
                break
            self.done(words[0], answer)
            said.append(answer)
        self.seconds = time.monotonic() - self.began
        self.result = said[0]

    def run(self, words: list[str]) -> tuple[int, Json]:
        """Run one command, and return its exit code and the JSON it printed, or its last lines if it printed none."""
        command = [sys.executable, "-m", "nayose", *words]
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

    def state(self) -> Json:
        """Return the job as the page shows it."""
        seconds = time.monotonic() - self.began if self.seconds is None else self.seconds
        return dict(name=self.name, seconds=round(seconds, 1), stages=self.stages, result=self.result)


class Gui(ThreadingHTTPServer):
    """The server of one run folder: the page's calls, the job that runs, and the answers that wait."""

    daemon_threads = True

    def __init__(self, out: Path, compute: list[str]) -> None:
        super().__init__(("127.0.0.1", 0), Handler)
        self.out, self.compute = out, compute
        self.token = secrets.token_urlsafe(24)
        self.link = f"http://127.0.0.1:{self.server_port}/?token={self.token}"
        self.lock = threading.RLock()  # one call at a time reads the run or changes what is below
        self.job: Job | None = None
        self.listed: Json | None = None  # the list of pairs: its threshold, its sample, its pairs, the run it is of
        self.known: tuple[int, Json] | None = None  # the run's summary, and the run it is of
        self.answers = {(x["id_l"], x["id_r"]): x for x in self.kept()}  # bounded: a row per pair a person answered

    # ---------- what the page shows ----------

    def state(self, _: Json) -> Json:
        """Return all that every page shows: the run in short, the job, the list of pairs and the answers."""
        config, sources = method.config(), commands.sources(self.out)
        return dict(
            folder=str(self.out),
            run=self.summary(),
            job=self.job.state() if self.job else None,
            last=self.last_times(),
            listed=self.listed and dict(self.listed, stale=self.listed["run"] != self.stamp()),
            answers=list(self.answers.values()),
            sources=dict(files=sources, missing=[f for f in sources if not Path(f).is_file()]),
            keep_from=config["score"]["keep_from"],
            at_least=config["lookup"]["at_least"],
            columns=[c for c in config["input"]["columns"] if c != config["input"]["id"]],
        )

    def summary(self) -> Json | None:
        """Return the run in short, read again only where the run has changed, or None where there is none."""
        stamp = self.stamp()
        if stamp is None:
            return None
        if self.known is None or self.known[0] != stamp:
            with self.opened() as engine:
                self.known = stamp, summary_of(engine)
        return self.known[1]

    def report(self, _: Json) -> Json:
        """Return report.txt, or nothing where the run has none."""
        page = self.out / "report.txt"
        return dict(text=page.read_text(encoding="utf-8") if page.is_file() else "")

    def last_times(self) -> Json:
        """Return how many seconds each job took the last time (timings.json)."""
        with contextlib.suppress(OSError, ValueError, AttributeError):
            kept = json.loads((self.out / "timings.json").read_text(encoding="utf-8"))
            return {job: round(sum(seconds.values()), 1) for job, seconds in kept.items()}
        return {}

    # ---------- the file to load ----------

    def choose(self, _: Json) -> Json:
        """Open the system's window to choose a file, and return its path, or "" if none was chosen."""
        chosen = subprocess.run(
            [sys.executable, "-X", "utf8", "-c", CHOOSE], capture_output=True, encoding="utf-8", check=False
        )
        if chosen.returncode:
            raise InputError("this Python can't open a window to choose a file", fix="type the file's path instead")
        return dict(path=chosen.stdout.strip())

    def check(self, asked: Json) -> Json:
        """Return what a file or a folder of files holds, before any job reads it: see file_checked."""
        given = str(asked.get("path") or "").strip().strip('"')  # as Explorer copies a path
        if not given:
            raise InputError("no file is chosen", fix="choose a Parquet file, or type its path")
        try:
            return dict(path=given, **file_checked(commands.files(given)))
        except (duckdb.Error, pa.ArrowException, OSError) as e:
            raise InputError(f"{given} can't be read: {str(e).splitlines()[0]}", fix="give a Parquet file") from e

    # ---------- the jobs ----------

    def build(self, asked: Json) -> Json:
        """Start a build from a file, or an update with it, or a build that replaces the run."""
        job, how = asked["job"], ["--compute", *self.compute] if self.compute else []
        if job not in ("build", "update"):
            raise InputError(f"{job}: no such job", fix="build or update")
        again = ["--overwrite"] if asked.get("again") else []
        return self.start([[job, str(asked["path"]), "--out", str(self.out), *again, *how]])

    def list_pairs(self, asked: Json) -> Json:
        """Start the match job that lists the open pairs from a threshold up, or a sample of them."""
        threshold, sample = (
            as_number(asked.get("threshold"), "points"),
            int(as_number(asked.get("sample") or 0, "pairs")),
        )
        nayose.check_threshold(threshold)
        return self.start([self.match_words(threshold, sample)])

    def match_words(self, threshold: float, sample: int) -> list[str]:
        """Return the match command that writes the list of pairs."""
        into = str(self.out / LISTED)
        return ["match", "--out", str(self.out), f"--threshold={threshold}", f"--sample={sample}", "--into", into]

    def apply(self, _: Json) -> Json:
        """Start the decide job on the answers that wait, then list the pairs again as they were listed."""
        if not self.answers:
            raise InputError("no answer waits", fix="answer a pair first")
        steps = [["decide", str(self.out / ANSWERS), "--out", str(self.out)]]
        if self.listed:
            steps.append(self.match_words(self.listed["threshold"], self.listed["sample"]))
        return self.start(steps)

    def start(self, steps: list[list[str]]) -> Json:
        """Start a job, unless one runs."""
        if self.runs():
            raise commands.Busy("a job is running", fix="wait until it ends")
        self.job = Job(steps, self.done)
        return self.job.state()

    def runs(self, *names: str) -> bool:
        """Return whether a job runs: one of `names`, if any are given."""
        return bool(self.job and self.job.result is None and (not names or self.job.name in names))

    def done(self, command: str, said: Json) -> None:
        """Keep what a command that ended well changes here: the answers applied are gone, and the list is new."""
        with self.lock:
            if command == "decide":
                self.answers.clear()
                (self.out / ANSWERS).unlink(missing_ok=True)
            elif command == "match":
                sample = next(int(w.split("=")[1]) for w in self.job_words("match") if w.startswith("--sample="))
                self.listed = dict(threshold=said["threshold"], sample=sample, pairs=said["pairs"], run=self.stamp())

    def job_words(self, command: str) -> list[str]:
        """Return the words of the running job's command."""
        return next(words for words in typing.cast(Job, self.job).steps if words[0] == command)

    # ---------- the pairs and the answers ----------

    def pairs(self, asked: Json) -> Json:
        """Return a page of the list of pairs, from a place on, or the pairs of one record."""
        if self.listed is None or self.runs("match", "decide"):
            raise InputError("no pairs are listed yet", fix="say from how many points to list them")
        record = str(asked.get("record") or "").strip()
        only = "WHERE id_l = $record OR id_r = $record" if record else "WHERE $record = ''"
        listed = f"(SELECT file_row_number + 1 AS place, * FROM read_parquet($file, file_row_number = true)) {only}"
        values = dict(file=str(self.out / LISTED), record=record)
        with duckdb.connect() as con:
            total = con.execute(f"SELECT COUNT(*) FROM {listed}", values).fetchall()[0][0]
            page = f"SELECT * EXCLUDE (file_row_number) FROM {listed} ORDER BY place LIMIT {SHOWN} OFFSET $start"
            return dict(total=total, shown=SHOWN, pairs=dicts(con, page, values | dict(start=start_of(asked))))

    def answer(self, asked: Json) -> Json:
        """Keep a person's answer on a pair, or drop it where the decision is empty."""
        if self.runs("decide"):
            raise commands.Busy("your answers are being applied", fix="wait until that ends")
        given = {k: str(asked[k]) if asked.get(k) else None for k in ANSWER}
        if not given["id_l"] or not given["id_r"] or given["decision"] not in ("match", "no_match", None):
            raise InputError("an answer names two records, and is match, no_match or empty", fix="answer again")
        left, right = sorted((given["id_l"], given["id_r"]))
        if left != given["id_l"]:
            given |= dict(id_l=left, id_r=right, name_l=given["name_r"], name_r=given["name_l"])
        if given["decision"]:
            self.answers[left, right] = given
        else:
            self.answers.pop((left, right), None)
        self.keep()
        return dict(answers=len(self.answers))

    def keep(self) -> None:
        """Write the answers beside the run, whole: under another name first, then in place."""
        new = self.out / f"{ANSWERS}.new"
        rows = list(self.answers.values())
        pq.write_table(pa.table({k: pa.array([x[k] for x in rows], pa.string()) for k in ANSWER}), new)
        new.replace(self.out / ANSWERS)

    def kept(self) -> list[Json]:
        """Return the answers that an earlier start kept."""
        file = self.out / ANSWERS
        return pq.read_table(file).to_pylist() if file.is_file() else []

    # ---------- every value of a record ----------

    def source(self, asked: Json) -> Json:
        """Take the file or folder that the run was built from, where the run doesn't say or the file has moved."""
        given = str(asked.get("path") or "").strip().strip('"')
        files = [f.resolve() for f in commands.files(given)]
        with self.opened() as engine:
            some = [x for (x,) in engine.rows(f"SELECT id FROM records ORDER BY batch, id LIMIT {SHOWN}")]
        if not self.read(files, some):
            raise InputError(f"{given} holds none of the run's records", fix="choose the file the run was built from")
        commands.keep_sources(self.out, [str(f) for f in files])
        return dict(files=[str(f) for f in files])

    def values(self, asked: Json) -> Json:
        """Return every value that records hold of the fields SEVERAL, by record: see every_value."""
        there = [Path(f) for f in commands.sources(self.out) if Path(f).is_file()]
        ids = [str(x) for x in asked.get("ids") or []][: 2 * SHOWN]
        return dict(values=self.read(there, ids) if there and ids else {})

    def read(self, files: list[Path], ids: list[str]) -> dict[str, dict[str, list[str]]]:
        """Return every_value of these records, without the run's dummy values."""
        with self.opened() as engine:
            dummies = {(field, value) for field, value in engine.rows("SELECT field, value FROM placeholders")}
        try:
            return every_value(files, ids, dummies)
        except (duckdb.Error, pa.ArrowException, OSError) as e:
            why = str(e).splitlines()[0]
            raise InputError(f"the run's file can't be read: {why}", fix="choose the file again") from e

    # ---------- a record, and the entities ----------

    def look_up(self, asked: Json) -> Json:
        """Return the lookup job's answer: the entities that a stored record, or the values typed in, would join."""
        record = str(asked.get("record") or "").strip() or None
        values = {k: v.strip() for k, v in (asked.get("values") or {}).items() if v.strip()}
        at_least = as_number(asked.get("at_least"), "points")
        if not record and not values:
            raise InputError("nothing to look up", fix="type a value, or a record's ID")
        with self.opened() as engine:
            found = nayose.lookup.lookup(engine, record, None if record else values, at_least=at_least)
        return typing.cast(Json, json.loads(json.dumps(found, default=str)))

    def entity(self, asked: Json) -> Json:
        """Return the entity of a record: its records, and people's latest decisions on them."""
        with self.opened() as engine:
            record = str(asked["record"]).strip()
            of = engine.rows("SELECT entity FROM gold WHERE id = @id", {"id": record})
            if not of:
                raise InputError(f"{record}: no record of the run has that ID", fix="give an ID that the run holds")
            return entity_of(engine, of[0][0])

    def entities(self, asked: Json) -> Json:
        """Return a page of the entities of two records or more, the largest first."""
        with self.opened() as engine:
            sized = "(SELECT entity, COUNT(*) AS n FROM gold WHERE resolved_by = 'review' GROUP BY entity)"
            entities = dicts(
                engine.con,
                f"SELECT s.entity, s.n, COALESCE(r.person_name, r.company_name) AS name, r.address, r.phone "
                f"FROM {sized} AS s JOIN records AS r ON r.id = s.entity ORDER BY s.n DESC, s.entity "
                f"LIMIT {SHOWN} OFFSET {start_of(asked)}",
            )
            return dict(total=engine.value(f"SELECT COUNT(*) FROM {sized}"), shown=SHOWN, entities=entities)

    def save(self, _: Json) -> Json:
        """Write each record's entity to a file beside the run, and return its path and its records."""
        into, new = self.out / SAVED, self.out / f"{SAVED}.new"
        with self.opened() as engine:
            copied = "COPY (SELECT id, entity FROM gold ORDER BY entity, id) TO $file (FORMAT parquet)"
            records = engine.con.execute(copied, dict(file=str(new))).fetchall()[0][0]
        commands.put_in_place(new, into)
        return dict(path=str(into), records=records)

    # ---------- the run ----------

    @contextlib.contextmanager
    def opened(self) -> Iterator[DuckDB]:
        """Give the run to read, open for these statements alone, so that a job can replace it on Windows."""
        if self.stamp() is None:
            raise InputError("there is no run yet", fix="load your data and build one")
        engine = DuckDB(self.out / commands.RUN, read_only=True)
        try:
            yield engine
        finally:
            engine.close()

    def stamp(self) -> int | None:
        """Return when the run was last replaced, or None where there is none."""
        with contextlib.suppress(FileNotFoundError):
            return (self.out / commands.RUN).stat().st_mtime_ns
        return None


# what the page may call, by the path under /api/
CALLS: dict[str, Callable[[Gui, Json], Json]] = {
    "state": Gui.state,
    "report": Gui.report,
    "choose": Gui.choose,
    "check": Gui.check,
    "build": Gui.build,
    "list": Gui.list_pairs,
    "apply": Gui.apply,
    "pairs": Gui.pairs,
    "answer": Gui.answer,
    "source": Gui.source,
    "values": Gui.values,
    "lookup": Gui.look_up,
    "entity": Gui.entity,
    "entities": Gui.entities,
    "save": Gui.save,
}
FREE = ("choose", "check")  # calls that read no run and may take long: the others don't wait for them


class Handler(BaseHTTPRequestHandler):
    """The page, and its calls."""

    server: Gui

    def do_GET(self) -> None:
        """Send the page to whoever has the link."""
        if urlparse(self.path).path != "/":
            self.send(404, b"no such page", "text/plain")
        elif self.allowed(parse_qs(urlparse(self.path).query).get("token", [""])[0]):
            self.send(200, PAGE.read_bytes(), "text/html")
        else:
            self.send(403, b"This link is from another start of the GUI. Open the link it printed last.", "text/plain")

    def do_POST(self) -> None:
        """Answer a call: 200 with what it gives, 400 with what is wrong and the fix, or 403."""
        size = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(min(size, LARGEST_CALL))
        name = urlparse(self.path).path.removeprefix("/api/")
        if not self.allowed(self.headers.get("X-Token") or ""):
            self.answer(403, dict(error="this page is from another start of the GUI", fix="open the link printed last"))
        elif name not in CALLS or size > LARGEST_CALL:
            self.answer(404, dict(error=f"no call {name}", fix="load the page again"))
        else:
            self.answer(*called(self.server, name, body))

    def allowed(self, token: str) -> bool:
        """Return whether a request comes from this machine, with the token of the link."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return host in ("127.0.0.1", "localhost") and secrets.compare_digest(token.encode(), self.server.token.encode())

    def answer(self, status: int, given: Json) -> None:
        """Send a JSON object."""
        self.send(status, json.dumps(given, ensure_ascii=False, default=str).encode(), "application/json")

    def send(self, status: int, body: bytes, kind: str) -> None:
        """Send an answer that nothing stores, and that can load nothing from elsewhere."""
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        own = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'"
        self.send_header("Content-Security-Policy", own)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        """Write nothing: the terminal shows the link alone."""


def called(gui: Gui, name: str, body: bytes) -> tuple[int, Json]:
    """Return a call's status and its answer: what the call gives, or what is wrong and the fix."""
    try:
        with contextlib.nullcontext() if name in FREE else gui.lock:
            return 200, CALLS[name](gui, json.loads(body or b"{}"))
    except InputError as e:
        return 400, dict(error=str(e), fix=e.fix)
    except Exception as e:  # a bug, or a file gone bad: said on the page, which would otherwise wait for ever
        return 500, dict(error=f"{type(e).__name__}: {e}", fix="Load the page again. If it stays, report this message.")


# ---------- what is read ----------


def summary_of(engine: DuckDB) -> Json:
    """Return a run in short: its counts, the kept pairs by points, the entities by size, and whether another method
    built it. `conflicts` holds pairs that people called no_match and that matches with other records still join."""
    edges = method.values_of("report")["edges"]
    bands = dict(
        engine.con.execute(f"SELECT {reporting.band_sql(edges)} AS band, COUNT(*) FROM scored GROUP BY band").fetchall()
    )
    conflicts = dicts(
        engine.con,
        "SELECT d.id_l, d.id_r, x.entity, COALESCE(r.person_name, r.company_name) AS name FROM decisions AS d "
        "JOIN gold AS x ON x.id = d.id_l JOIN gold AS y ON y.id = d.id_r JOIN records AS r ON r.id = d.id_l "
        f"WHERE d.latest AND d.decision = 'no_match' AND x.entity = y.entity ORDER BY d.id_l, d.id_r LIMIT {CONFLICTS}",
    )
    sizes = engine.rows(
        "SELECT n, COUNT(*) FROM (SELECT COUNT(*) AS n FROM gold GROUP BY entity) GROUP BY n ORDER BY n"
    )
    changed = ""
    try:
        nayose.unchanged(engine, "build the run again")
    except InputError as e:
        changed = str(e)
    return dict(
        records=sum(n * entities for n, entities in sizes),
        entities=sum(entities for _, entities in sizes),
        sizes=sizes,
        scores=[[reporting.band_label(edges, band), bands[band]] for band in sorted(bands, reverse=True)],
        conflicts=conflicts,
        changed=changed,
    )


def entity_of(engine: DuckDB, entity: str) -> Json:
    """Return an entity's records as standardized, and people's latest decisions on any of them."""
    of = "(SELECT id FROM gold WHERE entity = $entity)"
    records = dicts(
        engine.con,
        "SELECT id, person_name, company_name, address, postal_code, phone, customer_id, birth_date "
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


def every_value(files: list[Path], ids: list[str], dummies: set[tuple[str, str]]) -> dict[str, dict[str, list[str]]]:
    """Return the different values that each record holds in the fields SEVERAL, in the order of its lists.

    A build reads the first item of each list. Here each item becomes a record of its own, so the mapping and
    records.sql read and standardize it as they would the first. A dummy value of the run is left out. O(N) to find the
    records in the files, plus their items.
    """
    inputs, engine = method.config()["input"], DuckDB()
    key, lists = inputs["id"], inputs["lists"]
    try:
        engine.read_parquet("given", files, inputs["columns"], inputs["lists"])
        named = f"CAST({key} AS VARCHAR)"
        engine.con.execute(
            f"CREATE TEMP TABLE held AS SELECT {', '.join(inputs['columns'])} FROM given "
            f"WHERE {named} IN (SELECT UNNEST($ids))",
            dict(ids=ids),
        )
        longest = ", ".join(f"COALESCE(LEN({c}), 0)" for c in lists)
        item = ", ".join(f"[{c}[i]] AS {c}" for c in lists)
        numbered = f"{named} || '#' || LPAD(CAST(i AS VARCHAR), 6, '0') AS {key}"
        engine.con.execute(
            f"CREATE TEMP TABLE input AS SELECT * REPLACE ({numbered}, {item}) "
            f"FROM held, range(1, GREATEST(1, {longest}) + 1) AS r(i)"
        )
        nayose.stage(engine, "functions")
        nayose.stage(engine, "mapping", **method.values_of("mapping"))
        nayose.stage(engine, "records", **method.values_of("records"))
        rows = engine.rows(f"SELECT id, {', '.join(SEVERAL)} FROM records ORDER BY id")
    finally:
        engine.close()
    held: dict[str, dict[str, list[str]]] = {}
    for item_id, *fields in rows:
        of = held.setdefault(item_id.rpartition("#")[0], {field: [] for field in SEVERAL})
        for field, value in zip(SEVERAL, fields, strict=True):
            if value and value not in of[field] and (field, value) not in dummies:
                of[field].append(value)
    return held


def file_checked(given: list[Path]) -> Json:
    """Return what Parquet files hold: their records and columns, and each field's fill and an example.

    The fields are read by the mapping, as a build would read them, from the first rows alone ([report]
    sample_records), so the check of a large file takes no longer than a small one's. O(F) for F files, plus the rows.
    """
    inputs, most = method.config()["input"], int(method.config()["report"]["sample_records"])
    held = list(dict.fromkeys(name for f in given for name in pq.read_schema(f).names))
    engine = DuckDB()
    try:
        engine.read_parquet("input", given, inputs["columns"], inputs["lists"])
        engine.con.execute(f"CREATE TEMP TABLE first_rows AS SELECT * FROM input LIMIT {most}")
        engine.con.execute("DROP VIEW input")
        engine.con.execute("ALTER TABLE first_rows RENAME TO input")
        nayose.stage(engine, "functions")
        nayose.stage(engine, "mapping", **method.values_of("mapping"))
        counts = ", ".join(f"COUNT({f}), ANY_VALUE({f})" for f in FIELDS)
        rows, repeated, *fields = engine.con.execute(
            f"SELECT COUNT(*), COUNT(id) - COUNT(DISTINCT id), {counts} FROM {method.MAPPED}"
        ).fetchall()[0]
    finally:
        engine.close()
    return dict(
        records=sum(pq.read_metadata(f).num_rows for f in given),
        columns=held,
        unread=[c for c in held if c not in inputs["columns"]],
        rows=rows,
        repeated=repeated,
        fields={f: dict(filled=n, example=x) for f, n, x in zip(FIELDS, fields[::2], fields[1::2], strict=True)},
    )


def dicts(con: duckdb.DuckDBPyConnection, sql: str, values: Json | None = None) -> list[Json]:
    """Return a query's rows, each by its columns' names, read at once: a connection holds one result at a time."""
    found = con.execute(sql, values or {})
    names = [column[0] for column in found.description or []]
    return [dict(zip(names, row, strict=True)) for row in found.fetchall()]


def as_json(line: str) -> Json | None:
    """Return the JSON object a line holds, or None where it holds none."""
    with contextlib.suppress(ValueError):
        event = json.loads(line)
        return event if isinstance(event, dict) else None
    return None


def as_number(given: object, of: str) -> float:
    """Return a number that a person typed, or raise InputError."""
    with contextlib.suppress(TypeError, ValueError):
        number = float(typing.cast(str, given))
        if math.isfinite(number):
            return number
    raise InputError(f"{given or 'nothing'} is no number of {of}", fix=f"give the {of} as a number, for example 4")


def start_of(asked: Json) -> int:
    """Return the place in a list that a page of it starts at, counted from 0."""
    return max(int(asked.get("start") or 0), 0)


# ---------- the command ----------


def main(argv: list[str] | None = None) -> int:
    """Serve the page of the run folder that the command line names, until Ctrl+C; return the exit code."""
    commands.utf8_output()
    p = argparse.ArgumentParser(prog="python -m nayose.gui", description="The GUI of a run on this PC.")
    p.add_argument("--out", required=True, type=Path, help="the run's folder")
    limits = "DuckDB's limits for the builds and updates: memory_limit=8GB threads=4"
    p.add_argument("--compute", nargs="*", default=[], metavar="KEY=VALUE", help=limits)
    a = p.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    with (a.out / ".gui.lock").open("w") as lock:
        if not commands.locked(lock):
            print(f"another GUI is open on {a.out}: use its page, or stop it with Ctrl+C", file=sys.stderr)
            return 75
        with Gui(a.out, a.compute) as gui:
            serve(gui)
    return 0


def serve(gui: Gui) -> None:
    """Print the link, open the page, and answer it until Ctrl+C, which stops a job that runs too."""
    print(f"Open {gui.link}\nCtrl+C stops the GUI, and a job that is running.", flush=True)
    webbrowser.open(gui.link)
    try:
        gui.serve_forever()
    except KeyboardInterrupt:
        if gui.job and gui.job.process and gui.runs():
            gui.job.process.terminate()
            gui.job.process.wait()


if __name__ == "__main__":
    sys.exit(main())
