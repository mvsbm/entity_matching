"""The SQL the deploy makes (procedures.py): one procedure a job, from the statements of sql/, with every
value they read declared and every table and function named with its dataset. Nothing here is run: the SQL is read."""

import re

import pytest
import sqlglot
from sqlglot import exp

from nayose import method
from nayose.engines import qualified
from nayose.procedures import (
    ARGUMENTS,
    JOBS,
    folded,
    folded_in,
    functions,
    in_dataset,
    in_procedure,
    job_statements,
    made_once,
    procedures as deployed,
    queried_once,
)
from tests.helpers import check_recorded, code_of


@pytest.fixture(scope="module")
def procedures() -> dict[str, str]:
    """Return each job's CREATE PROCEDURE statement, by the job's name."""
    made = [sql for sql in deployed("p.run") if sql.startswith("CREATE OR REPLACE PROCEDURE")]
    return {re.findall(r"PROCEDURE `p\.run`\.(\w+)\(", sql)[0]: sql for sql in made}


@pytest.fixture(scope="module")
def sql_functions() -> dict[str, str]:
    """Return the CREATE FUNCTION statement of each function sql/ makes, by its name."""
    made = [sql for sql in deployed("p.run") if "CREATE OR REPLACE FUNCTION" in sql]  # some after a comment
    return {re.findall(r"FUNCTION `p\.run`\.(\w+)\(", sql)[0]: sql for sql in made}


# ---------- the functions ----------


def test_every_body_is_within_bigquery_s_limit() -> None:
    """Past 32,768 bytes the deploy stops, with "Definition body too long"."""
    bodies = {
        re.findall(r"`\.(\w+)\(", sql)[0]: body
        for sql in functions("p.run")
        for _, body in re.findall(r"AS r(\'{3}|\"{3})([\s\S]*)\1", sql)
    }

    assert {"fit_model", "plan_keys"} < bodies.keys()
    assert {name: len(body.encode()) for name, body in bodies.items() if len(body.encode()) > 32_768} == {}


def test_a_body_is_sent_as_written() -> None:
    """Naming a call with its dataset is for SQL. In a function's Python or JavaScript it would break the code."""
    assert [qualified(sql, "p.run") for sql in functions("p.run")] == functions("p.run")


def test_a_comment_names_no_dataset() -> None:
    """A function that a comment mentions is not a call."""
    comments = [m[0] for sql in deployed("p.run") for m in method.NOT_CODE.finditer(sql) if m[0].startswith("--")]

    assert len(comments) > 100
    assert [c for c in comments if "p.run" in c] == []


def test_levenshtein_is_bigquery_s_own() -> None:
    (levenshtein,) = [sql for sql in functions("p.run") if ".cl_levenshtein" in sql]

    assert "EDIT_DISTANCE(a, b" in levenshtein
    assert "LANGUAGE js" not in levenshtein


@pytest.mark.parametrize("name", ["damerau_levenshtein", "hamming"])
def test_a_distance_calls_its_javascript_only_from_a_threshold_of_2(name: str) -> None:
    """Below 2, which the birth date, the customer ID and the phone ask, IN_SQL answers."""
    (cut,) = [sql for sql in functions("p.run") if f".cl_{name}_cut(" in sql]

    assert "LANGUAGE js" not in cut
    assert f"WHEN threshold >= 2 THEN `p.run`.cl_{name}_js(a, b, threshold)" in cut


def test_every_function_the_sql_makes_is_deployed(sql_functions: dict[str, str]) -> None:
    """A lookup calls them from Python, and would otherwise call one that isn't there."""
    made = {
        name
        for path in method.SQL.glob("*.sql")
        for name in re.findall(r"CREATE OR REPLACE TEMP FUNCTION (\w+)", path.read_text(encoding="utf-8"))
    }

    assert made == sql_functions.keys()


def test_every_call_of_a_function_names_its_dataset(procedures: dict[str, str], sql_functions: dict[str, str]) -> None:
    for name, sql in (procedures | sql_functions).items():
        bare = [f for f in sql_functions if re.search(rf"(?<![\w.`]){f}\s*\(", code_of(sql))]
        assert bare == [], f"{name} calls them without the dataset"

    assert "`p.run`.fit_model(" in procedures["build"]
    assert "`p.run`.cl_jaro_winkler_cut(" in sql_functions["name_similarity"]


# ---------- a procedure as a whole ----------


def test_there_is_a_procedure_for_each_job(procedures: dict[str, str]) -> None:
    assert procedures.keys() == {"build", "decide", "match"}


def test_a_procedure_declares_every_value_it_reads(procedures: dict[str, str]) -> None:
    for job, sql in procedures.items():
        declared = set(re.findall(r"DECLARE (v_\w+)", sql)) | {f"v_{name}" for name in ARGUMENTS.get(job, {})}

        assert set(re.findall(r"\bv_\w+", code_of(sql))) == declared, job


def test_a_procedure_holds_no_query_parameter_and_no_function(procedures: dict[str, str]) -> None:
    for job, sql in procedures.items():
        assert re.findall(r"(?<!@)@\w+", code_of(sql)) == [], job
        assert "TEMP FUNCTION" not in code_of(sql), job


def test_a_declaration_parses_as_bigquery(procedures: dict[str, str]) -> None:
    for sql in procedures.values():
        for declaration in re.findall(r"^DECLARE [\s\S]*?(?=;\n)", sql, re.M):
            assert sqlglot.parse_one(declaration, read="bigquery") is not None


def test_a_procedure_is_made_before_the_tables_it_reads(procedures: dict[str, str]) -> None:
    for sql in procedures.values():
        assert ") OPTIONS (strict_mode = FALSE)\nBEGIN" in sql


def test_a_limit_is_a_number(procedures: dict[str, str]) -> None:
    """BigQuery takes no variable there."""
    for sql in procedures.values():
        assert re.findall(r"\bLIMIT (?!\d)\S+", code_of(sql)) == []

    assert f"LIMIT {method.config()['model']['fit_records']})" in procedures["build"]


def test_every_table_is_named_with_its_dataset_but_a_temporary_one() -> None:
    """In a procedure BigQuery reads no default dataset, and it refuses a temporary table's name with one."""
    for job, stages in JOBS.items():
        for sql, temporary in statements_of(job, stages):
            tree = sqlglot.parse_one(sql, read="bigquery")
            withs = {x.alias_or_name for x in tree.find_all(exp.CTE)}
            with_dataset = {t.name for t in tree.find_all(exp.Table) if t.args.get("db")}
            bare = {t.name for t in tree.find_all(exp.Table) if not t.args.get("db")}

            assert bare - withs - temporary == set(), f"{job}: no dataset in {sql[:80]}"
            assert with_dataset & temporary == set(), f"{job}: a dataset in {sql[:80]}"


def statements_of(job: str, stages: list[tuple[str, dict[str, bool]]]) -> list[tuple[str, set[str]]]:
    """Return each of a job's statements and conditions, out of its IF, with the job's temporary tables."""
    body = [sql for new_run in (True, False) for sql in job_statements(job, stages, "p.run", None, new_run)[0]]
    made = re.compile(r"\bCREATE (?:OR REPLACE )?TEMP TABLE (?:IF NOT EXISTS )?(\w+)")
    temporary = {name for sql in body for name in made.findall(" ".join(code_of(sql).split()))}
    out = []
    for sql in body:
        conditions = re.findall(r"^SET v_\w+ = \((.*)\);\n", sql) + re.findall(r"^IF ([\s\S]*?) THEN\n", sql, re.M)
        guarded = re.search(r"^IF [\s\S]*? THEN\n([\s\S]*);\nEND IF", sql, re.M)
        out += [f"SELECT {condition}" for condition in conditions] + [guarded[1] if guarded else sql]
    return [(sql, temporary) for sql in out]


# ---------- a build, an update and what each keeps ----------


RUN_TABLES = {"records", "dummy_values", "set_aside", "fit", "model", "name_counts", "blocking_keys", "chosen_keys"} | {
    "scored_pairs",
    "entities",
}


def new_run_and_update(procedures: dict[str, str]) -> tuple[str, str]:
    """Return the two parts of the build's procedure: what build(TRUE) runs, and what build(FALSE), an update, does."""
    (parts,) = re.findall(r"^IF v_new_run THEN\n([\s\S]*);\nELSE\n([\s\S]*);\nEND IF;\nEND$", procedures["build"], re.M)
    new_run, update = parts
    return new_run, update


def test_a_new_run_makes_each_of_its_tables_anew_but_keeps_people_s_decisions(procedures: dict[str, str]) -> None:
    new_run, _ = new_run_and_update(procedures)

    replaced = set(re.findall(r"CREATE OR REPLACE TABLE `p\.run`\.(\w+)", new_run))
    if_missing = set(re.findall(r"CREATE TABLE IF NOT EXISTS `p\.run`\.(\w+)", new_run))

    assert replaced == RUN_TABLES | {"method"}
    assert if_missing == {"decisions"}


def test_a_new_run_is_refused_by_every_other_job_until_it_is_whole(procedures: dict[str, str]) -> None:
    """Each other job reads the fingerprint in the table method first."""
    new_run, _ = new_run_and_update(procedures)

    assert new_run.startswith("DROP TABLE IF EXISTS `p.run`.method;\n")
    assert re.search(r"CREATE OR REPLACE TABLE `p\.run`\.method AS SELECT '\w+' AS fingerprint$", new_run)


def test_an_update_keeps_the_run_and_its_model(procedures: dict[str, str]) -> None:
    _, update = new_run_and_update(procedures)

    assert "DROP TABLE" not in update
    assert "fit_model(" not in update
    assert "TABLE `p.run`.method" not in update


def test_every_job_after_a_build_refuses_a_run_another_method_built(procedures: dict[str, str]) -> None:
    check, _ = in_dataset(method.UNCHANGED, "p.run").split("@fingerprint")

    assert f"ELSE\n{check}" in procedures["build"], "an update is a build that isn't new"
    assert check in procedures["decide"]
    assert check in procedures["match"]


def test_a_view_names_its_tables_with_their_dataset(procedures: dict[str, str]) -> None:
    views = re.findall(r"CREATE OR REPLACE VIEW [^;]*", procedures["build"])

    assert views
    assert {dataset for view in views for dataset in re.findall(r"\bFROM (\S+)\.\w+", view)} == {"`p.run`"}


def test_only_a_decide_reads_the_decisions_given(procedures: dict[str, str]) -> None:
    assert "new_decisions" not in re.findall(r"\bFROM\s+(?:`p\.run`\.)?(\w+)", code_of(procedures["build"]))
    assert "given_text" not in procedures["build"]
    assert "FROM `p.run`.new_decisions)" in procedures["decide"]


# ---------- one statement of a procedure ----------


def test_a_value_becomes_a_variable_outside_strings_alone() -> None:
    sql = (
        "-- when: @a\n-- the run's @b\n/* the customer's @c */ "
        "SELECT '@x' AS s, \"@x\" AS d, r'@x' AS r, `@x`.y, @x AS v FROM t"
    )

    assert in_procedure(sql, "p.run", set(), {}) == (
        "IF v_a THEN\n-- the run's v_b\n/* the customer's @c */ "
        "SELECT '@x' AS s, \"@x\" AS d, r'@x' AS r, `@x`.y, v_x AS v FROM `p.run`.t;\nEND IF"
    )


def test_a_condition_names_its_tables_as_its_statement_does() -> None:
    sql = "-- when: EXISTS (SELECT 1 FROM scored_pairs) AND EXISTS (SELECT 1 FROM t)\nSELECT 1"

    said = in_procedure(sql, "p.run", {"t"}, {})

    assert said == "IF EXISTS (SELECT 1 FROM `p.run`.scored_pairs) AND EXISTS (SELECT 1 FROM t) THEN\nSELECT 1;\nEND IF"


# values the procedure declares, so the deploy knows them, and an answer that it knows
KNOWN = {"v_lookup": False, "v_given": True, "EXISTS(SELECT 1 FROM known)": True}


@pytest.mark.parametrize(
    ("condition", "left"),
    [
        ("NOT v_lookup", True),
        ("v_lookup", False),
        ("v_given", True),
        ("NOT v_lookup AND (SELECT batch FROM this_batch) = 0", "(SELECT batch FROM this_batch) = 0"),
        ("v_lookup OR EXISTS (SELECT 1 FROM t)", "EXISTS(SELECT 1 FROM t)"),
        ("EXISTS (SELECT 1 FROM changed WHERE redone)", "EXISTS (SELECT 1 FROM changed WHERE redone)"),
        ("NOT v_lookup AND EXISTS (SELECT 1 FROM known)", True),
        ("v_given AND NOT EXISTS (SELECT 1 FROM known)", False),
    ],
)
def test_a_condition_is_decided_as_far_as_the_deploy_knows_its_values(condition: str, left: str | bool) -> None:
    """BigQuery runs each condition left as a query of its own, about a second."""
    assert folded(condition, KNOWN) == left


def test_a_statement_that_never_runs_is_left_out() -> None:
    assert in_procedure("-- when: @lookup\nSELECT 1", "p.run", set(), KNOWN) is None


def test_a_statement_that_repeats_is_a_while_loop() -> None:
    sql = "-- while: EXISTS (SELECT 1 FROM t WHERE moved)\nCREATE OR REPLACE TEMP TABLE t AS SELECT * FROM t"

    said = in_procedure(sql, "p.run", {"t"}, {})

    assert said == (
        "WHILE EXISTS (SELECT 1 FROM t WHERE moved) DO\nCREATE OR REPLACE TEMP TABLE t AS SELECT * FROM t;\nEND WHILE"
    )


def test_a_statement_that_always_runs_has_no_condition(procedures: dict[str, str]) -> None:
    assert in_procedure("-- when: NOT @lookup\nSELECT 1", "p.run", set(), KNOWN) == "SELECT 1"

    for sql in procedures.values():
        assert re.findall(r"^IF [^\n]*\bv_(?:lookup|given)\b", sql, re.M) == []


# ---------- a condition asked again ----------

FIRST = "IF EXISTS (SELECT 1 FROM t) THEN\nDELETE FROM a WHERE TRUE;\nEND IF"
AGAIN = "IF EXISTS (SELECT 1 FROM t) THEN\nDELETE FROM b WHERE TRUE;\nEND IF"


def test_a_condition_asked_again_is_queried_once() -> None:
    body, names = queried_once([FIRST, "SELECT 1", AGAIN])

    assert names == ["condition_1"]
    assert body == [
        "SET v_condition_1 = (EXISTS(SELECT 1 FROM t));\nIF v_condition_1 THEN\nDELETE FROM a WHERE TRUE;\nEND IF",
        "SELECT 1",
        "IF v_condition_1 THEN\nDELETE FROM b WHERE TRUE;\nEND IF",
    ]


def test_a_condition_and_its_contrary_are_queried_once() -> None:
    body, _ = queried_once([FIRST, AGAIN.replace("IF EXISTS", "IF NOT EXISTS")])

    assert body[1].startswith("IF NOT v_condition_1 THEN")


@pytest.mark.parametrize(
    ("first", "between"),
    [
        pytest.param(FIRST, "CREATE OR REPLACE TEMP TABLE t AS SELECT 1 AS x", id="t is made again"),
        pytest.param(FIRST, "CREATE OR REPLACE TEMP TABLE t AS SELECT 1;  -- a note", id="... with a comment after"),
        pytest.param(FIRST, "CALL `p.run`.x()", id="a CALL may write t"),
        pytest.param(FIRST.replace("FROM a", "FROM t"), "SELECT 1", id="the first one's own statement writes t"),
    ],
)
def test_a_condition_is_asked_again_where_its_table_may_have_changed(first: str, between: str) -> None:
    assert queried_once([first, between, AGAIN]) == ([first, between, AGAIN], [])


def test_no_procedure_queries_a_condition_twice(procedures: dict[str, str]) -> None:
    new_run, update = new_run_and_update(procedures)
    for job, sql in (procedures | {"build": update, "a new run": new_run}).items():
        asked = re.findall(r"^IF (.*) THEN$", sql, re.M) + re.findall(r"^SET v_\w+ = \((.*)\);$", sql, re.M)
        queries = [condition for condition in asked if "SELECT" in condition]

        assert len(queries) == len(set(queries)), job


# ---------- fewer statements ----------

MAKES_A = "-- a's note\nCREATE OR REPLACE TEMP TABLE a AS\nSELECT x FROM t"


@pytest.mark.parametrize(
    ("reader", "made"),
    [
        ("CREATE OR REPLACE TABLE b CLUSTER BY x AS\nSELECT x FROM a", "SELECT x FROM a"),
        ("CREATE OR REPLACE TABLE b CLUSTER BY x AS\nWITH c AS (SELECT x FROM a) SELECT x FROM c", "c AS ("),
        ("INSERT INTO b (x) SELECT x FROM a", "SELECT x FROM a"),
    ],
)
def test_a_temporary_table_named_once_becomes_a_with_of_its_reader(reader: str, made: str) -> None:
    """BigQuery waits over a second before each statement, and bills each table a statement reads."""
    (one,) = folded_in([MAKES_A, reader])

    assert "WITH\n-- a's note\na AS (\nSELECT x FROM t\n)" in one
    assert one.index(made) > one.index("a AS (")
    assert next(sqlglot.parse_one(one, read="bigquery").find_all(exp.CTE)).alias == "a"


READS_A = "CREATE OR REPLACE TABLE b AS SELECT x FROM a"


@pytest.mark.parametrize(
    "body",
    [
        pytest.param([MAKES_A, READS_A, "SELECT x FROM a"], id="two statements read it"),
        pytest.param([MAKES_A, READS_A + " JOIN a AS again USING (x)"], id="one statement names it twice"),
        pytest.param([MAKES_A, "INSERT INTO t SELECT 1", READS_A], id="what it reads changes before its reader"),
        pytest.param([MAKES_A, f"IF v_x THEN\n{READS_A};\nEND IF"], id="its reader runs only at times"),
        pytest.param([MAKES_A, "SELECT 1"], id="no statement reads it"),
    ],
)
def test_a_temporary_table_stays_one_where(body: list[str]) -> None:
    assert folded_in(body) == body


def test_a_new_run_makes_a_table_by_the_insert_that_fills_it() -> None:
    empty = "CREATE TABLE IF NOT EXISTS `p.run`.b CLUSTER BY x AS SELECT x FROM a WHERE FALSE"

    body = made_once([empty, "SELECT 1", "INSERT INTO `p.run`.b SELECT x FROM a"])

    assert body == ["SELECT 1", "CREATE OR REPLACE TABLE `p.run`.b CLUSTER BY x AS\nSELECT x FROM a"]


def test_a_new_run_makes_a_table_empty_where_a_statement_reads_it_before_its_insert() -> None:
    body = made_once(["CREATE TABLE IF NOT EXISTS `p.run`.b (x INT64)", "SELECT x FROM `p.run`.b"])

    assert body == ["CREATE OR REPLACE TABLE `p.run`.b (x INT64)", "SELECT x FROM `p.run`.b"]


def test_the_jobs_run_as_many_statements_as_recorded() -> None:
    """BigQuery takes over a second for each statement, whatever it does. A change that adds one says why in its pull
    request."""
    count = {job: len(job_statements(job, stages, "p.run", None)[0]) for job, stages in JOBS.items()}
    count["a new run"] = len(job_statements("build", JOBS["build"], "p.run", None, new_run=True)[0])

    check_recorded("statements", count)
