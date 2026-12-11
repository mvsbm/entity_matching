"""A stand-in for BigQuery, so that the tests need no account: a dataset in memory, and a client that answers the
statements nayose.engines.BigQuery and deploy/ send it.

    client = FakeBigQuery({"records": "old"}, makes={"records": "new"})    the dataset's tables; what a CALL leaves
    client.before("CALL", failing("boom"))                                 what happens just before a statement ...
    client.after("CALL", interrupted)                                      ... or just after one, once
    run.main(["p.run", "build"], client=client, bigquery=LIBRARY)

A table is a name with a version, which is any value: a test sees by it which tables a job changed, dropped or put
back. No SQL is run. A statement that copies, renames or drops a table does so, a CALL leaves the tables of `makes`,
and any other statement is kept in `sent` and answered with `answer`.
"""

import functools
import re
from collections.abc import Callable, Mapping
from types import SimpleNamespace
from typing import Any, NoReturn

from nayose.procedures import procedures
from tests.helpers import code_of, reserved_names

Rows = list[dict[str, Any]]


class LoadJobConfig(SimpleNamespace):
    """As BigQuery's: parquet_options keeps a copy and gives a copy, so a field set on it is lost."""

    @property
    def parquet_options(self) -> SimpleNamespace:
        return SimpleNamespace(**vars(self.__dict__.get("given_options", SimpleNamespace())))

    @parquet_options.setter
    def parquet_options(self, options: SimpleNamespace) -> None:
        self.__dict__["given_options"] = SimpleNamespace(**vars(options))


LIBRARY: Any = SimpleNamespace(  # what nayose uses of the module google.cloud.bigquery
    QueryJobConfig=SimpleNamespace,
    ConnectionProperty=lambda key, value: SimpleNamespace(key=key, value=value),
    LoadJobConfig=LoadJobConfig,
    ParquetOptions=SimpleNamespace,
    ScalarQueryParameter=lambda name, kind, value: (name, kind, value),
    ArrayQueryParameter=lambda name, kind, value: (name, kind, value),
)


def failing(message: str) -> Callable[[], NoReturn]:
    """Return what BigQuery does when a statement fails with `message`."""

    def fail() -> NoReturn:
        raise RuntimeError(message)

    return fail


def interrupted() -> NoReturn:
    """Stop the job as Ctrl-C does, with nothing left running in BigQuery."""
    raise KeyboardInterrupt


@functools.cache
def deployed_procedures() -> dict[str, str]:
    """Return the body of each procedure the deploy makes in p.run, as INFORMATION_SCHEMA.ROUTINES holds it."""
    made = [sql for sql in procedures("p.run") if sql.startswith("CREATE OR REPLACE PROCEDURE")]
    return {re.findall(r"`p\.run`\.(\w+)\(", sql)[0]: sql[sql.index("\nBEGIN\n") :] for sql in made}


class FakeBigQuery:
    """A BigQuery client whose only dataset, p.run, is in memory."""

    def __init__(
        self,
        tables: Mapping[str, object] | None = None,
        makes: Mapping[str, object] | None = None,
        deployed: dict[str, str] | None = None,
    ) -> None:
        """Hold a dataset of `tables`. A CALL leaves what `makes` says: each table's new version, None for one it
        drops. `deployed` gives the bodies of procedures that aren't the deploy's, by name."""
        self.tables, self.makes = dict(tables or {}), makes or {}
        self.deployed = deployed_procedures() | (deployed or {})
        self.clones: set[str] = set()  # the tables BigQuery lists as clones, not as base tables
        self.mark: dict[str, Any] = {}  # what the table job_running holds
        self.sent: list[str] = []  # every script, and with it ...
        self.configs: list[Any] = []  # ... its configuration
        self.loaded: list[tuple[str, list[str]]] = []  # each load: the table, and its files
        self.answer: Rows = []  # what a query no form below knows gives
        self.sessions, self.session = 0, ""  # how many were made, and the last query's
        self.running: set[str] = set()  # the sessions where a query still runs, its caller gone
        self.loading = False  # whether a load still runs, its caller gone
        self.checked_in: list[Any] = []  # the session each look at BigQuery's running jobs ran in
        self.events: list[tuple[str, str, Callable[[], object]]] = []

    # ---------- what a test makes happen ----------

    def before(self, piece: str, do: Callable[[], object]) -> None:
        """Do something once, just before the next statement that holds `piece`. A load's statement is LOAD <table>."""
        self.events.append(("before", piece, do))

    def after(self, piece: str, do: Callable[[], object]) -> None:
        """Do something once, just after the next statement that holds `piece`."""
        self.events.append(("after", piece, do))

    def left_running(self) -> NoReturn:
        """Stop the job as Ctrl-C does during a query: BigQuery carries on with it in its session."""
        self.running.add(self.session)
        raise KeyboardInterrupt

    def load_left_running(self) -> NoReturn:
        """Stop the job as Ctrl-C does during a load: BigQuery carries on with it, outside every session."""
        self.loading = True
        raise KeyboardInterrupt

    def marked_by_another(self) -> None:
        """Let another job mark the dataset as its own."""
        self.tables["job_running"], self.mark = "mark", {"session": "another", "tables": []}

    # ---------- the client's own calls ----------

    def query(self, sql: str, job_config: Any = None, job_retry: object = "the library's own") -> SimpleNamespace:
        """Run a script, statement by statement, and return its job: the last statement's rows, and its session."""
        assert job_retry is None, "a CALL the library sends again whole loses the batch's records"
        assert not reserved_names(sql), f"BigQuery refuses a reserved keyword as a name: {reserved_names(sql)}"
        kinds = {name: kind for name, kind, _ in getattr(job_config, "query_parameters", [])}
        assert kinds.keys() == set(re.findall(r"(?<!@)@(\w+)", code_of(sql))), "each @name has its value"
        assert set(kinds.values()) <= {"STRING", "INT64", "FLOAT64", "BOOL"}
        self.sent.append(sql)
        self.configs.append(job_config)
        self.session = self.session_of(job_config)
        if self.session in self.running and "ABORT_SESSION" not in sql:
            raise RuntimeError(f"Resources exceeded: session {self.session} is running a query")
        whole = re.match(r"CREATE OR REPLACE (PROCEDURE|FUNCTION)", sql)  # one statement, whatever it holds
        rows = self.answer
        for statement in [sql] if whole else sql.split(";\n"):
            rows = self.happening(statement, functools.partial(self.run, statement, job_config))
        return SimpleNamespace(result=lambda: rows, session_info=SimpleNamespace(session_id=self.session))

    def load_table_from_uri(self, files: list[str], table: str, job_config: Any = None) -> SimpleNamespace:
        """Load files into a table, as list columns need: each Parquet list read as an array."""
        assert job_config.parquet_options.enable_list_inference

        def load() -> Rows:
            self.loaded.append((table, list(files)))
            self.tables[table.split(".")[-1]] = "loaded"
            return []

        self.happening(f"LOAD {table}", load)
        return SimpleNamespace(result=lambda: None)

    def get_table(self, table: str) -> SimpleNamespace:
        """Return a loaded table's schema, where the file gave a list column plain, as text."""
        return SimpleNamespace(schema=[SimpleNamespace(name="PHONE_NUM_PHONE", field_type="STRING", mode="NULLABLE")])

    def get_dataset(self, dataset: str) -> SimpleNamespace:
        """Return where the dataset is."""
        return SimpleNamespace(location="asia-northeast1")

    # ---------- how a statement is answered ----------

    def session_of(self, config: Any) -> str:
        """Return the session a query runs in: a new one where it asks, the one it names, or none."""
        if getattr(config, "create_session", False):
            self.sessions += 1
            return f"s{self.sessions}"
        named = getattr(config, "connection_properties", None)
        return str(named[0].value) if named else ""

    def happening(self, statement: str, do: Callable[[], Rows]) -> Rows:
        """Run a statement between what a test asked to happen before it and after it."""

        def happen(when: str) -> None:
            for event in [x for x in self.events if x[0] == when and x[1] in statement][:1]:
                self.events.remove(event)
                event[2]()

        happen("before")
        rows = do()
        happen("after")
        return rows

    def run(self, statement: str, config: Any) -> Rows:
        """Do what a statement does to the dataset, and return its rows: the first of FORMS that fits answers."""
        given = {name: value for name, _, value in getattr(config, "query_parameters", [])}
        for form, act in FORMS.items():
            if found := re.match(form, statement):
                return act(self, found, given) or []
        return self.answer

    def list_tables(self, asked: re.Match[str], _: dict[str, Any]) -> Rows:
        kind = {name: "CLONE" if name in self.clones else "BASE TABLE" for name in self.tables}
        return [{"table_name": name} for name in sorted(self.tables) if f"'{kind[name]}'" in asked.string]

    def routine(self, _: re.Match[str], given: dict[str, Any]) -> Rows:
        return [{"routine_definition": body} for name, body in self.deployed.items() if name == given["job"]]

    def jobs_running(self, asked: re.Match[str], given: dict[str, Any]) -> Rows:
        self.checked_in.append(self.session)
        sees_loads = "job_type = 'LOAD'" in asked.string and given["dataset"] == "run" and "input" in given["loaded"]
        return [{"running": int(given["session"] in self.running or (self.loading and sees_loads))}]

    def read_mark(self, *_: object) -> Rows:
        return [self.mark]

    def make_mark(self, made: re.Match[str], _: dict[str, Any]) -> None:
        self.refuse_existing("job_running")
        self.tables["job_running"] = "mark"
        self.mark = {"session": made["session"], "tables": re.findall(r"'(\w*)'", made["tables"])}

    def clone(self, made: re.Match[str], _: dict[str, Any]) -> None:
        if not made["replace"]:
            self.refuse_existing(made["new"])
        self.tables[made["new"]] = self.tables[made["old"]]
        self.clones.add(made["new"])

    def rename(self, made: re.Match[str], _: dict[str, Any]) -> None:
        self.tables[made["new"]] = self.tables.pop(made["old"])

    def drop(self, dropped: re.Match[str], _: dict[str, Any]) -> None:
        if not dropped["if_exists"] or dropped["table"] in self.tables:
            del self.tables[dropped["table"]]
            self.clones.discard(dropped["table"])

    def call(self, *_: object) -> None:
        for name, version in self.makes.items():
            self.tables[name] = version
            self.clones.discard(name)
            if version is None:
                del self.tables[name]

    def refuse_existing(self, table: str) -> None:
        if table in self.tables:
            raise RuntimeError(f"Already Exists: {table}")


FORMS: dict[str, Callable[..., Rows | None]] = {  # each form of statement the dataset answers, and how
    r"SELECT table_name FROM `p\.run`\.INFORMATION_SCHEMA\.TABLES": FakeBigQuery.list_tables,
    r"SELECT routine_definition FROM `p\.run`\.INFORMATION_SCHEMA\.ROUTINES": FakeBigQuery.routine,
    r"SELECT COUNT\(\*\) FROM `region-asia-northeast1`\.INFORMATION_SCHEMA\.JOBS_BY_USER": FakeBigQuery.jobs_running,
    r"SELECT session, tables FROM `p\.run`\.job_running": FakeBigQuery.read_mark,
    r"CREATE TABLE `p\.run`\.job_running AS .*'(?P<session>\w*)' AS session, (?P<tables>.*)": FakeBigQuery.make_mark,
    r"CREATE (?P<replace>OR REPLACE )?TABLE `p\.run`\.(?P<new>\w+) CLONE `p\.run`\.(?P<old>\w+)": FakeBigQuery.clone,
    r"ALTER TABLE `p\.run`\.(?P<old>\w+) RENAME TO (?P<new>\w+)": FakeBigQuery.rename,
    r"DROP TABLE (?P<if_exists>IF EXISTS )?`p\.run`\.(?P<table>\w+)": FakeBigQuery.drop,
    r"CALL `p\.run`\.\w+\(": FakeBigQuery.call,
}
