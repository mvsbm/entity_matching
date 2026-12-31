"""The GUI of a run on a PC: a page in the browser, served to this machine alone, and the API that it asks.

    python -m nayose.gui --out runs/main
    python -m nayose.gui --out runs/main --compute memory_limit=8GB     DuckDB's limits for the builds and updates

The classes below are the one description of what the page gets. web/ makes its TypeScript types from them, so a part of
a page (web/pages.toml) that asks for a route or a field that isn't here doesn't compile. A route goes by its
function's name. The page itself is gui.html: `npm run build` in web/ writes it, and a PC needs no Node to show it.
"""

import argparse
import contextlib
import difflib
import re
import secrets
import socket
import sys
import types
import typing
import webbrowser
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Literal

import uvicorn
from fastapi import APIRouter, Body, Depends, FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, FiniteFloat

from nayose import method
from nayose.__main__ import utf8_output
from nayose.method import InputError
from nayose.run import build_again
from nayose.run_folder import locked
from nayose.session import SAVED, SHOWN, Session

PAGE = Path(__file__).with_name("gui.html")
Json = dict[str, typing.Any]
Decision = Literal["match", "no_match"]
JobName = Literal["build", "update", "match", "decide"]


# ---------- what the page gets ----------


class Problem(BaseModel):
    """What is wrong, and how to put it right."""

    error: str
    fix: str = ""
    lines: list[str] = []


class Listed[Row](BaseModel):
    """A page of a list: its rows from `start` on, and how many the whole list has."""

    total: int
    start: int
    rows: list[Row]


class Band(BaseModel):
    """A bar: how many things a band holds. `start` is where the band begins, if it is one of numbers."""

    name: str
    count: float
    start: float | None = None
    note: str = ""


class Piece(BaseModel):
    """A piece of a value, and whether the value beside it lacks it."""

    text: str
    differs: bool


class Value(BaseModel):
    """A value of a field, whether more than one of the records holds it, and what stands under it. `pieces` is the text
    again where the value beside it is nearly the same."""

    text: str
    shared: bool = False
    under: list[str] = []
    pieces: list[Piece] = []


class Held(BaseModel):
    """The values that one record holds in a field, and how many more it has than are shown."""

    values: list[Value]
    more: int = 0


class Field(BaseModel):
    """A field of records side by side: a Held for each record, and what its comparison says, if it is compared."""

    title: str
    note: str = ""
    held: list[Held]
    words: str | None = None
    points: float | None = None


class Named(BaseModel):
    """A record's ID and its name."""

    id: str
    name: str


class Beside(BaseModel):
    """Records side by side, field by field."""

    records: list[Named]
    fields: list[Field]


class Pair(Beside):
    """An open pair with its evidence. `rest` is what its points hold besides its fields' points. `before` and `after`
    are the places of the pairs that stand beside it in the list, which has `total` pairs."""

    place: int
    points: float
    rest: float
    absent: list[str]
    tags: list[str]
    decision: Decision | None
    why: str
    before: int | None
    after: int | None
    total: int


class PairRow(BaseModel):
    """An open pair in the list, and the answer that waits for it."""

    place: int
    name_l: str
    name_r: str
    points: float
    decision: Decision | None


class Answer(BaseModel):
    """What a person says of a pair."""

    id_l: str
    id_r: str
    name_l: str = ""
    name_r: str = ""
    decision: Decision | None
    why: str = ""


class EntityRow(BaseModel):
    """An entity in the list."""

    record: str
    name: str
    about: str
    records: int


class Entity(Beside):
    """An entity: its records side by side, and people's decisions on them."""

    entity: str
    name: str
    decisions: list[Answer]


class Match(BaseModel):
    """An entity that a record, or a customer described by hand, would join."""

    record: str
    name: str
    about: str
    evidence: str
    points: float


class Conflict(BaseModel):
    """A pair that a person called different, and that matches with other records still join."""

    record: str
    name: str
    about: str


class Figures(BaseModel):
    """A run in numbers."""

    records: int
    entities: int
    joined: int
    kept: int
    scores: list[Band]
    sizes: list[Band]
    conflicts: list[Conflict]


class Checked(BaseModel):
    """What a file holds, before any job reads it."""

    name: str
    records: int
    good: list[str]
    warnings: list[str]
    fields: list[Band]
    unread: list[str]
    usable: bool


class Stage(BaseModel):
    """A stage of a job: how long it took, or None while it hasn't ended."""

    title: str
    seconds: float | None


class Job(BaseModel):
    """The job that works, or the last one: its stages, and what it came to."""

    name: JobName
    title: str
    seconds: float
    last: float | None
    stages: list[Stage]
    works: bool
    said: str | None
    problem: Problem | None


class State(BaseModel):
    """Where everything stands (docs/domain.md draws the states). Each part of a page says in which of them it shows.
    A page of a list holds `shown` rows."""

    folder: str
    shown: int
    run: Literal["none", "ready", "outdated"]
    page: Literal["idle", "building", "listing", "applying"]
    pairs: Literal["none", "ready", "stale"]
    listed: float | None
    sample: int
    keep_from: float
    at_least: float
    answers: int
    conflicts: int
    columns: list[str]
    sources: list[str]
    job: Job | None


class Report(BaseModel):
    """report.txt."""

    text: str


class Saved(BaseModel):
    """What was done, in words."""

    said: str


# ---------- words ----------

FIELDS = {  # a pair's fields, and the comparison that reads each
    "person_name": ("Name", "name"),
    "company_name": ("Company", "company"),
    "address": ("Address", "address"),
    "address_code": ("Address code", None),
    "postal_code": ("Postal code", None),
    "phone": ("Phone", "phone"),
    "customer_number": ("Customer number", "customer number"),
    "birth_date": ("Birth date", "birth date"),
}
READ = {"id": "Record ID", "given_name": "Given name", **{field: title for field, (title, _) in FIELDS.items()}}
JOBS: dict[str, tuple[str, list[str]]] = {
    "build": ("Building the run", ["records", "model", "pairs", "entities"]),
    "update": ("Adding the records", ["records", "pairs", "entities"]),
    "match": ("Listing the pairs", []),
    "decide": ("Applying your answers", []),
}
STAGES = {
    "records": "Put the records in one form",
    "model": "Learn what each agreement is worth",
    "pairs": "Find and score the pairs",
    "entities": "Join the entities",
}
EVIDENCE = re.compile(r"^(.+?): (.+) ([+−])([\d.]+)$")
SIZES = {"1": (1, 1), "2": (2, 2), "3": (3, 3), "4 to 9": (4, 9), "10 or more": (10, 10**9)}
THIN = 0.3  # shortcut: the share of a field that is filled below which the check of a file says so


def many(n: int, one: str, more: str = "") -> str:
    """Return a count with its noun."""
    return f"{n:,} {one if n == 1 else more or one + 's'}"


def clock(seconds: float) -> str:
    """Return seconds as minutes and seconds."""
    return f"{int(seconds) // 60}:{int(seconds) % 60:02}"


def evidence(text: str | None) -> dict[str, tuple[str, float]]:
    """Return a pair's evidence by comparison: its words and its points."""
    found = [EVIDENCE.match(item) for item in (text or "").split(" · ")]
    return {m[1]: (m[2], float(m[4]) * (-1 if m[3] == "−" else 1)) for m in found if m}


def values(text: str | None) -> list[str]:
    """Return a field's values, which the run writes as one text."""
    return text.split(" | ") if text else []


def side_by_side(title: str, lists: list[list[str]], **said: typing.Any) -> Field:
    """Return a field of records side by side, the values that several of them hold first."""
    held = [value for one in lists for value in dict.fromkeys(one)]
    shared = {value for value in held if held.count(value) > 1}
    place = {value: i for i, value in enumerate(dict.fromkeys(held))}  # one order for all: a value stands beside itself
    ordered = [sorted(one, key=lambda value: (value not in shared, place[value])) for one in lists]
    alone = len(lists) == 1
    return Field(
        title=title,
        held=[Held(values=[Value(text=v, shared=v in shared and not alone) for v in one]) for one in ordered],
        **said,
    )


def pieces(a: str, b: str) -> tuple[list[Piece], list[Piece]]:
    """Return two values in pieces: those that both hold, and those of one alone. Two that share less than half are
    simply different, and give none."""
    left, right, shared = [], [], 0
    for how, i, i_end, j, j_end in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        left += [Piece(text=a[i:i_end], differs=how != "equal")] if i_end > i else []
        right += [Piece(text=b[j:j_end], differs=how != "equal")] if j_end > j else []
        shared += i_end - i if how == "equal" else 0
    return ([], []) if a == b or 2 * shared < max(len(a), len(b)) else (left, right)


# ---------- the answers, from what session.py reads ----------


def name_of(row: Json, side: str = "") -> str:
    """Return the name that a record goes by: a person's, or else a company's."""
    return str(row.get(f"person_name{side}") or row.get(f"company_name{side}") or "No name")


def pair_row(p: Json, answer: Json) -> PairRow:
    """Return a pair as the list shows it, with the answer that waits for it."""
    return PairRow(
        place=p["place"],
        name_l=name_of(p, "_l"),
        name_r=name_of(p, "_r"),
        points=p["points"],
        decision=answer.get("decision"),
    )


def pair_of(p: Json, answer: Json, total: int) -> Pair:
    """Return a pair of a list of `total` as a person decides it, with the answer that waits for it."""
    said = evidence(p["evidence"])
    fields, absent = [], []
    for column, (title, comparison) in FIELDS.items():
        lists = [values(p.get(f"{column}_{side}")) for side in "lr"]
        words, points = said.get(comparison or "", (None, None))
        if any(lists):
            fields.append(compared(side_by_side(title, lists, words=words, points=points)))
        elif comparison:
            absent.append(title.lower())
    tags = {"a strict rule finds it": p["rule"], "maybe one household": p["maybe_household"]}
    return Pair(
        records=[Named(id=p[f"id_{side}"], name=name_of(p, f"_{side}")) for side in "lr"],
        fields=fields,
        place=p["place"],
        points=p["points"],
        rest=p["points"] - sum(points for _, points in said.values()),
        absent=absent,
        tags=[tag for tag, holds in tags.items() if holds],
        decision=answer.get("decision"),
        why=answer.get("why") or "",
        before=p.get("before"),
        after=p.get("after"),
        total=total,
    )


def compared(field: Field) -> Field:
    """Return a field of two records with the pieces of the values on top, where both have one."""
    if all(held.values for held in field.held):
        left, right = (held.values[0] for held in field.held)
        left.pieces, right.pieces = pieces(left.text, right.text)
    return field


def entity_of(found: Json, record: str) -> Entity:
    """Return the entity of a record."""
    rows, names = found["records"], {r["id"]: name_of(r) for r in found["records"]}
    fields = [
        side_by_side(title, [values(str(r[column])) if r[column] else [] for r in rows])
        for column, (title, _) in FIELDS.items()
        if any(r.get(column) for r in rows)
    ]
    decisions = [
        Answer(**{**x, "why": x["why"] or "", "name_l": names.get(x["id_l"], ""), "name_r": names.get(x["id_r"], "")})
        for x in found["decisions"]
    ]
    return Entity(
        entity=found["entity"],
        name=names[record],
        records=[Named(id=r["id"], name=names[r["id"]]) for r in rows],
        fields=fields,
        decisions=decisions,
    )


def match_of(e: Json) -> Match:
    """Return an entity that a record would join."""
    shown, agrees = (
        e["shown"],
        [f"{k} {words}" for k, (words, points) in evidence(e["evidence"]).items() if points > 0],
    )
    about = [values(str(shown[k]))[0] for k in ("address", "phone", "birth_date") if shown.get(k)]
    return Match(
        record=e["record"],
        name=name_of(shown),
        about=" · ".join(about),
        evidence=f"{'Likely' if e['likely'] else 'Possibly'} the same: {', '.join(agrees)}",
        points=e["points"],
    )


def figures_of(run: Json) -> Figures:
    """Return the run in numbers."""
    sizes = {name: sum(k for n, k in run["sizes"] if low <= n <= high) for name, (low, high) in SIZES.items()}
    return Figures(
        records=run["records"],
        entities=run["entities"],
        joined=sum(k for n, k in run["sizes"] if n > 1),
        kept=sum(n for _, n in run["scores"]),
        scores=[Band(name=name, count=n, start=start_of(name)) for name, n in reversed(run["scores"])],
        sizes=[Band(name=name, count=n) for name, n in sizes.items() if n or name in ("1", "2")],
        conflicts=[
            Conflict(record=x["id_l"], name=x["name"] or "No name", about=f"{x['id_l']} and {x['id_r']}")
            for x in run["conflicts"]
        ],
    )


def start_of(band: str) -> float | None:
    """Return where a band of points begins, from its name."""
    number = re.search(r"[-−]?\d+(\.\d+)?", band)
    return float(number[0].replace("−", "-")) if number else None


def checked_of(path: str, c: Json) -> Checked:
    """Return what the check of a file says."""
    shares = {k: c["fields"][k]["filled"] / c["rows"] if c["rows"] else 0.0 for k in c["fields"]}
    usable = any(shares[k] for k in ("person_name", "company_name", "address", "phone"))
    no_id = c["rows"] - c["fields"]["id"]["filled"]
    good = [] if no_id else ["Every row has an ID"]
    good += [] if c["repeated"] else ["No ID comes twice"]
    warnings = [f"{many(no_id, 'row')} without an ID will be set aside"] if no_id else []
    warnings += (
        [f"{many(c['repeated'], 'row')} {'repeats' if c['repeated'] == 1 else 'repeat'} an ID"] if c["repeated"] else []
    )
    thin = [READ[k] for k in ("person_name", "address", "phone", "customer_number", "birth_date") if shares[k] < THIN]
    warnings += [f"Few records have a {name.lower()}, so it can help less" for name in thin] if usable else []
    warnings += [] if usable else ["No name, address or phone was found. Is it the right file?"]
    return Checked(
        name=re.split(r"[\\/]", path.strip(' "\\/'))[-1],
        records=c["records"],
        good=good,
        warnings=warnings,
        fields=[
            Band(name=READ[k], count=shares[k], note=str(c["fields"][k]["example"] or "")) for k in READ if k in shares
        ],
        unread=c["unread"],
        usable=usable,
    )


def job_of(session: Session) -> Job | None:
    """Return the job that works, or the last one."""
    if session.job is None:
        return None
    j = session.job.state()
    title, order = JOBS[j["name"]]
    took = {x["stage"]: x["seconds"] for x in j["stages"]}
    result = j["result"]
    failed = result is not None and "error" in result
    return Job(
        name=j["name"],
        title=title,
        seconds=j["seconds"],
        last=session.last_times().get(j["name"]),
        stages=[Stage(title=STAGES[x], seconds=took.get(x)) for x in order],
        works=result is None,
        said=None if failed or result is None else said_of(j["name"], result, j["seconds"]),
        problem=Problem.model_validate(result) if failed else None,
    )


def said_of(job: str, r: Json, seconds: float) -> str:
    """Return what a job that ended well came to."""
    if job == "build":
        return f"The run is built, in {clock(seconds)}. Now review its pairs."
    if job == "update":
        return (
            f"{many(r['added'], 'record')} added. List the pairs again to see new ones."
            if r["added"]
            else "The run already holds every record of the file."
        )
    if job == "decide":
        return f"{many(r['decisions'], 'answer')} applied. The run now has {many(r['entities'], 'entity', 'entities')}."
    return f"{many(r['pairs'], 'pair')} to review"


def state_of(session: Session) -> State:
    """Return where everything stands."""
    config, listed = method.config(), session.listed or {}
    run = session.run_state
    return State.model_validate(
        dict(
            folder=str(session.out),
            shown=SHOWN,
            run=run,
            page=session.place,
            pairs=session.list_state,
            listed=listed.get("threshold"),
            sample=listed.get("sample", 0),
            keep_from=config["pairs"]["keep_from"],
            at_least=config["lookup"]["at_least"],
            answers=len(session.answers),
            conflicts=len((session.numbers() or {}).get("conflicts", [])) if run == "ready" else 0,
            columns=[c for c in config["input"]["columns"] if c != config["input"]["id"]],
            sources=session.folder.sources(),
            job=job_of(session),
        )
    )


# ---------- the routes ----------
# One without the lock reads no run, and may take long: the others don't wait for it


def session_of(asked: Request) -> Session:
    """Return the session that this server serves."""
    return typing.cast(Session, asked.app.state.session)


api = APIRouter(prefix="/api", generate_unique_id_function=lambda route: route.name)
Open = Annotated[Session, Depends(session_of)]
Start = Annotated[int, Query(ge=0)]
FromPath = Annotated[str, Body(embed=True)]


@api.get("/state")
def state(session: Open) -> State:
    """Return where everything stands."""
    with session.lock:
        return state_of(session)


@api.get("/figures")
def figures(session: Open) -> Figures:
    """Return the run in numbers."""
    with session.lock:
        run = session.numbers()
    if run is None:
        raise InputError(method.CHANGED, fix=build_again("lookup"))
    return figures_of(run)


@api.get("/report")
def report(session: Open) -> Report:
    """Return report.txt."""
    return Report(text=session.report())


@api.get("/pairs")
def pairs(session: Open, start: Start = 0, record: str = "") -> Listed[PairRow]:
    """Return a page of the list of pairs, or the pairs of one record."""
    with session.lock:
        found = session.pairs(start, record.strip())
        rows = [pair_row(p, session.answers.get((p["id_l"], p["id_r"]), {})) for p in found["pairs"]]
    return Listed(total=found["total"], start=start, rows=rows)


@api.get("/pair")
def pair(session: Open, place: Annotated[int, Query(ge=1)], record: str = "") -> Pair:
    """Return the pair at a place of the list, with its evidence and the places beside it, or beside it among the pairs
    of one record."""
    with session.lock:
        found = session.pair(place, record.strip())
        total = (session.listed or {})["pairs"]
        return pair_of(found, session.answers.get((found["id_l"], found["id_r"]), {}), total)


@api.get("/policies")
def policies(session: Open, records: Annotated[list[str], Query()]) -> list[Field]:
    """Return the policies and claims of records."""
    held = session.policies(records)
    rows = []
    for k, kind in enumerate(next(iter(held.values()), [])):
        beside = [held[record][k] if record in held else {} for record in records]
        shown = [Held(values=x.get("values", []), more=x.get("more", 0)) for x in beside]
        rows.append(Field(title=kind["title"], note=kind["note"], held=shown))
    return [row for row in rows if any(x.values for x in row.held)]


@api.get("/answers")
def answers(session: Open) -> list[Answer]:
    """Return the answers that wait, the newest first."""
    with session.lock:
        return [Answer.model_validate({k: v or "" for k, v in x.items()}) for x in session.answers.values()][::-1]


@api.post("/answer")
def answer(session: Open, given: Answer) -> State:
    """Keep a person's answer on a pair, or drop it where it has no decision."""
    with session.lock:
        session.answer(given.model_dump())
        return state_of(session)


@api.get("/entities")
def entities(session: Open, start: Start = 0) -> Listed[EntityRow]:
    """Return a page of the entities of two records or more, the largest first."""
    with session.lock:
        found = session.entities(start)
    rows = [
        EntityRow(
            record=e["entity"],
            name=e["name"] or "No name",
            about=" · ".join(str(e[k]) for k in ("address", "phone") if e[k]),
            records=e["n"],
        )
        for e in found["entities"]
    ]
    return Listed(total=found["total"], start=start, rows=rows)


@api.get("/entity")
def entity(session: Open, record: str) -> Entity:
    """Return the entity of a record."""
    with session.lock:
        return entity_of(session.entity(record.strip()), record.strip())


@api.post("/matches")
def matches(
    session: Open,
    record: Annotated[str, Body()] = "",
    typed: Annotated[dict[str, str] | None, Body()] = None,
    at_least: Annotated[FiniteFloat | None, Body()] = None,
) -> list[Match]:
    """Return the entities that a record, or a customer described by hand, could join, its own left out."""
    least = float(method.config()["lookup"]["at_least"]) if at_least is None else at_least
    with session.lock:
        found = session.look_up(record, typed or {}, least)
        own = session.entity(record)["entity"] if record else None
    return [match_of(e) for e in found if e["entity"] != own]


@api.post("/choose")
def choose(session: Open) -> str:
    """Open the system's window to choose a file, and return its path, or nothing if none was chosen."""
    return session.choose()


@api.get("/check")
def check(session: Open, path: str) -> Checked:
    """Return what a file holds, before any job reads it."""
    return checked_of(path, session.check(path))


@api.post("/source")
def source(session: Open, path: FromPath) -> Saved:
    """Take a file as the one that the run's records came from."""
    return Saved(said=f"{many(session.source(path), 'file')} noted")


@api.post("/build")
def build(session: Open, path: FromPath) -> State:
    """Start a build from a file. It replaces the run, if there is one."""
    with session.lock:
        session.build(path)
        return state_of(session)


@api.post("/update")
def update(session: Open, path: FromPath) -> State:
    """Start an update that adds the records of a file."""
    with session.lock:
        session.update(path)
        return state_of(session)


@api.post("/match")
def match(session: Open, threshold: Annotated[FiniteFloat, Body()], sample: Annotated[int, Body(ge=0)] = 0) -> State:
    """Start the job that lists the open pairs from a threshold up, or a sample of them."""
    with session.lock:
        session.match(threshold, sample)
        return state_of(session)


@api.post("/decide")
def decide(session: Open) -> State:
    """Start the job that applies the answers that wait."""
    with session.lock:
        session.decide()
        return state_of(session)


@api.post("/save")
def save(session: Open) -> Saved:
    """Write each record's entity to a file beside the run."""
    with session.lock:
        records = session.save()
    return Saved(said=f"The entity of each of {many(records, 'record')} is saved in {session.out / SAVED}")


# ---------- the server ----------

HEADERS = {  # nothing stores what is sent, and the page can load nothing from elsewhere
    "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "font-src data:; connect-src 'self'",
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
}


def described() -> Json:
    """Return the API's description in OpenAPI, from which web/make.ts makes the page's types."""
    return FastAPI(title="nayose", routes=api.routes).openapi()


def refused(status: int, error: str, fix: str) -> JSONResponse:
    """Return what is wrong, and the fix, as every refusal says it."""
    return JSONResponse(Problem(error=error, fix=fix).model_dump(), status)


def served(session: Session, token: str) -> FastAPI:
    """Return the page of a session and its API, which answer only this machine, with the token of the link."""
    app = FastAPI(title="nayose", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.session = session
    app.include_router(api)

    @app.get("/")
    def page() -> HTMLResponse:
        return HTMLResponse(PAGE.read_text(encoding="utf-8"))

    @app.middleware("http")
    async def guard(asked: Request, go: Callable[[Request], Awaitable[Response]]) -> Response:
        given = asked.headers.get("X-Token") or asked.query_params.get("token") or ""
        here = (asked.headers.get("Host") or "").rsplit(":", 1)[0] in ("127.0.0.1", "localhost")
        if not here or not secrets.compare_digest(given.encode(), token.encode()):
            return refused(403, "this link is from another start of the GUI", "open the link printed last")
        answer = await go(asked)
        answer.headers.update(HEADERS)
        return answer

    @app.exception_handler(InputError)
    def wrong(_: Request, e: InputError) -> JSONResponse:
        return refused(400, str(e), e.fix)

    @app.exception_handler(RequestValidationError)
    def misread(_: Request, e: RequestValidationError) -> JSONResponse:
        first = e.errors()[0]
        return refused(400, f"{first['loc'][-1]}: {first['msg']}", "type it again, or load the page again")

    @app.exception_handler(Exception)
    def broke(_: Request, e: Exception) -> JSONResponse:  # a bug, or a file gone bad: said on the page
        return refused(500, f"{type(e).__name__}: {e}", "Load the page again. If it stays, report this message.")

    return app


# ---------- the command ----------


def main(argv: list[str] | None = None) -> int:
    """Serve the page of the run folder that the command line names, until Ctrl+C; return the exit code."""
    utf8_output()
    p = argparse.ArgumentParser(prog="python -m nayose.gui", description="The GUI of a run on this PC.")
    p.add_argument("--out", required=True, type=Path, help="the run's folder")
    limits = "DuckDB's limits for the builds and updates: memory_limit=8GB threads=4"
    p.add_argument("--compute", nargs="*", default=[], metavar="KEY=VALUE", help=limits)
    a = p.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    with (a.out / ".gui.lock").open("w") as lock:
        if not locked(lock):
            print(f"another GUI is open on {a.out}: use its page, or stop it with Ctrl+C", file=sys.stderr)
            return 75
        serve(Session(a.out, a.compute))
    return 0


class Server(uvicorn.Server):
    """The server of a session. Ctrl+C stops a job that works at once, and the server once it has answered what is
    asked. A second Ctrl+C doesn't wait for that."""

    def __init__(self, session: Session, token: str) -> None:
        super().__init__(uvicorn.Config(served(session, token), log_level="warning", lifespan="off"))
        self.session = session

    def handle_exit(self, sig: int, frame: types.FrameType | None) -> None:
        """Stop the job, then the server."""
        self.session.stop()
        super().handle_exit(sig, frame)


def serve(session: Session) -> None:
    """Print the link, open the page, and answer it until Ctrl+C."""
    token = secrets.token_urlsafe(24)
    with socket.create_server(("127.0.0.1", 0)) as listening:
        link = f"http://127.0.0.1:{listening.getsockname()[1]}/?token={token}"
        print(f"Open {link}\nCtrl+C stops the GUI, and a job that is running.", flush=True)
        webbrowser.open(link)
        with contextlib.suppress(KeyboardInterrupt):
            Server(session, token).run([listening])


if __name__ == "__main__":
    sys.exit(main())
