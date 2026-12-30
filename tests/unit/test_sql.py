"""How the SQL is read and sent (method.py, engines.py): written once, in BigQuery's dialect, run
there as written and translated for DuckDB, with the same answers on both."""

import math
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from nayose import method, procedures
from nayose.engines import BigQuery, DuckDB, avoided, bigquery_literal, duckdb_sql
from nayose.procedures import fingerprint
from nayose.run import Run
from tests.fake_bigquery import LIBRARY, FakeBigQuery

# ---------- the translation for DuckDB ----------


@pytest.mark.parametrize(
    ("sql", "named"),
    [
        ("SELECT COUNTIF(x = 'a') FROM t", "COUNTIF"),
        ("SELECT a, count(*) FROM t GROUP BY ALL", "GROUP BY ALL"),
        ("SELECT EDIT_DISTANCE(a, b) FROM t", "EDIT_DISTANCE"),
        ("SELECT NORMALIZE(a, NFKC) FROM t", "NORMALIZE"),
        ("SELECT CONCAT_WS('+', a, b) FROM t", "CONCAT_WS"),
        ("SELECT * FROM t UNPIVOT (v FOR c IN (a, b))", "UNPIVOT"),
        ("SELECT w + 0.5 FROM t", "decimal literal 0.5"),
    ],
)
def test_a_form_duckdb_would_answer_otherwise_is_refused_by_name(sql: str, named: str) -> None:
    assert any(named in reason for reason in avoided(sql))
    with pytest.raises(ValueError, match=named.split()[0]):
        duckdb_sql(sql)


@pytest.mark.parametrize(
    ("sql", "bigquery_s_answer"),
    [
        pytest.param(
            "SELECT COUNT(CASE WHEN z = 'y' THEN 1 END) FROM UNNEST([STRUCT(CAST(NULL AS STRING) AS z)])",
            [(0,)],
            id="a count of no match is 0",
        ),
        pytest.param("SELECT ARRAY_TO_STRING(['a', NULL, 'b'], ' + ')", [("a + b",)], id="a NULL isn't joined"),
        pytest.param("SELECT 3 * DIV(5 * 5 - 9, 2)", [(24,)], id="DIV takes its sides whole"),
        pytest.param(
            "SELECT id, EXISTS (SELECT 1 FROM UNNEST(a) AS p WHERE p IN UNNEST(b)), "
            "EXISTS (SELECT 1 FROM UNNEST(a) AS p, UNNEST(b) AS q WHERE DIV(p, 2) = DIV(q, 2) AND p <> q) "
            "FROM UNNEST([STRUCT(1 AS id, [1, 4] AS a, [9, 4] AS b), STRUCT(2, [1, 4], [5]), "
            "STRUCT(3, [1], ARRAY<INT64>[]), STRUCT(4, CAST(NULL AS ARRAY<INT64>), [1])]) ORDER BY id",
            [(1, True, False), (2, False, True), (3, False, False), (4, False, False)],
            id="an EXISTS over the items of lists",
        ),
        pytest.param("SELECT DIV(DIV(7 - 1, 2), 2)", [(1,)], id="a DIV in a DIV"),
        pytest.param(
            "SELECT i, x FROM UNNEST(['a', 'b']) AS x WITH OFFSET AS i ORDER BY i",
            [(0, "a"), (1, "b")],
            id="WITH OFFSET counts from 0",
        ),
        pytest.param(
            "SELECT i FROM (SELECT i, x FROM UNNEST(['a', 'b']) AS x WITH OFFSET AS i) ORDER BY i",
            [(0,), (1,)],
            id="an offset read from a subquery",
        ),
        pytest.param(
            "SELECT ARRAY_TO_STRING(ARRAY(SELECT CAST(i AS STRING) || x "
            "FROM UNNEST(['a', 'b']) AS x WITH OFFSET AS i ORDER BY i), ',')",
            [("0a,1b",)],
            id="an offset in an expression",
        ),
        pytest.param(
            "SELECT [10, 20, 30][OFFSET(i)], [10, 20, 30][OFFSET(1)] FROM UNNEST([0, 2]) AS i ORDER BY i",
            [(10, 20), (30, 20)],
            id="an item by its OFFSET, from 0",
        ),
        pytest.param(
            "SELECT DIV([10, 20, 30][OFFSET(i)], 2) FROM UNNEST([0, 2]) AS i ORDER BY i",
            [(5,), (15,)],
            id="an item in a DIV",
        ),
        pytest.param(r"SELECT REGEXP_EXTRACT('　a12', r'^[\x{3000}]a(\p{Nd}+)$')", [("12",)], id="RE2's own escapes"),
        pytest.param(r"SELECT REGEXP_EXTRACT('x', r'^(\d+)$')", [(None,)], id="no match is NULL"),
        pytest.param("SELECT REGEXP_EXTRACT('a', r'a(b*)')", [("",)], id="an empty match is empty"),
        pytest.param("SELECT REGEXP_EXTRACT('a1', REGEXP_EXTRACT('zz', r'^q'))", [(None,)], id="a regex that is NULL"),
        pytest.param(
            "SELECT REGEXP_EXTRACT(COALESCE(REGEXP_EXTRACT('abc', r'[0-9]+'), 'z9'), r'[0-9]')",
            [("9",)],
            id="no match within another's text is NULL too",
        ),
    ],
)
def test_the_translation_answers_as_bigquery_does(sql: str, bigquery_s_answer: list[tuple[Any, ...]]) -> None:
    assert DuckDB().rows(sql) == bigquery_s_answer


def test_an_offset_joined_by_using_is_refused() -> None:
    """DuckDB would join it counted from 1, so each row would take its neighbour's, without a word."""
    joined = "SELECT x, n FROM UNNEST(['a', 'b']) AS x WITH OFFSET AS i LEFT JOIN t USING (i)"

    with pytest.raises(ValueError, match=r"USING \(i\)"):
        duckdb_sql(joined)


def test_a_float64_stays_a_float_on_duckdb() -> None:
    """DuckDB reads 1.5 as a DECIMAL, whose sums round otherwise."""
    assert isinstance(DuckDB().value("SELECT CAST(1.5 AS FLOAT64)"), float)


def test_a_named_value_reaches_the_statement() -> None:
    assert DuckDB().rows("SELECT n FROM UNNEST([2, 3]) AS n WHERE n = @n", {"n": 2}) == [(2,)]


# ---------- a stage file read as statements ----------

TWO_STATEMENTS = """-- the first
CREATE TABLE a AS
SELECT @x AS x;

-- the second; a comment's ; ends nothing
/* the customer's ID */ SELECT @y + @x AS s, 'a' AS w
FROM a;
"""


def test_a_statement_ends_at_a_line_s_semicolon_not_at_a_comment_s() -> None:
    assert [sql.splitlines()[-1] for sql in method.statements(TWO_STATEMENTS)] == ["SELECT @x AS x", "FROM a"]


def test_a_file_that_ends_without_a_semicolon_is_refused() -> None:
    with pytest.raises(ValueError, match="closing"):
        method.statements("SELECT 1")


@pytest.fixture
def two_statements(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Make TWO_STATEMENTS the stage s, and return the list its run fills: the values each statement was given."""
    (tmp_path / "s.sql").write_text(TWO_STATEMENTS, encoding="utf-8")
    monkeypatch.setattr(method, "SQL", tmp_path)
    return []


def test_a_statement_is_given_the_values_it_names_alone(two_statements: list[dict[str, Any]]) -> None:
    """BigQuery refuses a parameter that a statement doesn't read."""
    engine: Any = SimpleNamespace(name="a test's", run=lambda sql, values: two_statements.append(values))

    Run(engine).stage("s", x=1, y=2, z=3)

    assert two_statements == [{"x": 1}, {"x": 1, "y": 2}]


@pytest.mark.usefixtures("two_statements")
def test_a_value_no_one_gives_is_refused_by_name() -> None:
    engine: Any = SimpleNamespace(name="a test's", run=lambda *_: None)

    with pytest.raises(ValueError, match="@y"):
        Run(engine).stage("s", x=1)


@pytest.mark.parametrize(
    ("sql", "condition"),
    [
        ("-- the first\n-- when: @a  -- why\nSELECT 1", "@a"),
        ("/* a note */\n-- when: @b\nSELECT 1", "@b"),
        ("/* a */ -- when: @c\nSELECT 1", "@c"),
        ("/* a note\n-- when: @a\n*/\nSELECT 1", None),  # a block comment's text
        ("/* a */ SELECT 1 /*\n-- when: @a\n*/", None),
    ],
)
def test_a_condition_is_a_line_of_the_leading_comments(sql: str, condition: str | None) -> None:
    assert method.when(sql) == condition


@pytest.mark.parametrize(
    ("sql", "why"),
    [
        ("-- when: @a\n-- when: @b\nSELECT 1", "one condition at most"),
        ("SELECT 1\n-- when: @a\nFROM t", "stands in its leading comments"),
        ("-- when: @a\nCREATE TEMP FUNCTION f(x INT64) AS (x)", "a function holds no condition"),
        ("-- while:\nSELECT 1", "a -- while: line holds a condition"),
        ("-- while: -- of the last pass\nSELECT 1", "a -- while: line holds a condition"),
    ],
)
def test_a_condition_anywhere_else_is_refused(sql: str, why: str) -> None:
    with pytest.raises(ValueError, match=why):
        method.when(sql)


# ---------- the method's fingerprint ----------


@pytest.fixture
def one_stage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Make the method one stage file, a.sql, and a config.toml of its own, both in the folder returned."""
    (tmp_path / "a.sql").write_text("-- one\n-- when: @a\nSELECT '--1';\n", encoding="utf-8")
    (tmp_path / "config.toml").write_text((method.HERE / "config.toml").read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(method, "SQL", tmp_path)
    monkeypatch.setenv("NAYOSE_CONFIG", str(tmp_path / "config.toml"))
    return tmp_path


def replace_in(path: Path, old: str, new: str) -> None:
    """Replace a text that a file holds once."""
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1
    path.write_text(text.replace(old, new), encoding="utf-8")


@pytest.mark.parametrize(
    ("file", "old", "new"),
    [
        ("a.sql", "-- one\n", "/* two\nlines */\n\n"),
        ("a.sql", "'--1';", "'--1'; -- it's one"),
        ("config.toml", "seed = ", "# a comment\nseed = "),
    ],
)
def test_a_comment_leaves_the_fingerprint_as_it_is(one_stage: Path, file: str, old: str, new: str) -> None:
    before = fingerprint()

    replace_in(one_stage / file, old, new)

    assert fingerprint() == before


@pytest.mark.parametrize(
    ("file", "old", "new"),
    [
        pytest.param("a.sql", "when: @a", "when: @b", id="a condition"),
        pytest.param("a.sql", "'--1'", "'--2'", id="a string that looks like a comment"),
        pytest.param("config.toml", "seed = ", "seed = 9", id="a value"),
    ],
)
def test_a_change_of_code_or_value_moves_the_fingerprint(one_stage: Path, file: str, old: str, new: str) -> None:
    before = fingerprint()

    replace_in(one_stage / file, old, new)

    assert fingerprint() != before


def test_a_change_of_a_deployed_function_moves_the_fingerprint(monkeypatch: pytest.MonkeyPatch) -> None:
    """fit_model.py, plan_keys.py and comparisons.js are code of the method too."""
    before = fingerprint()

    monkeypatch.setattr(procedures, "functions", lambda dataset: ["CREATE FUNCTION another"])

    assert fingerprint() != before


def test_a_run_with_this_method_s_fingerprint_is_accepted() -> None:
    engine = DuckDB()
    engine.run("CREATE TABLE method AS SELECT 'f' AS fingerprint")

    engine.run(method.UNCHANGED, {"fingerprint": "f"})


@pytest.mark.parametrize(
    "stored",
    [
        "SELECT 'another' AS fingerprint",
        "SELECT CAST(NULL AS STRING) AS fingerprint",  # NULL <> 'f' is NULL, which an IF reads as false
        "SELECT 'f' AS fingerprint WHERE FALSE",
    ],
    ids=["another", "NULL", "none"],
)
def test_a_run_with_any_other_fingerprint_is_refused(stored: str) -> None:
    engine = DuckDB()
    engine.run(f"CREATE TABLE method AS {stored}")

    with pytest.raises(Exception, match="changed since the run was built"):
        engine.run(method.UNCHANGED, {"fingerprint": "f"})


# ---------- what BigQuery is sent ----------


def test_bigquery_is_sent_a_statement_as_written_with_its_values() -> None:
    client = FakeBigQuery()
    client.answer = [{"n": 3}]
    engine = BigQuery("p.run", client=client, bigquery=LIBRARY)
    sql = "SELECT COUNT(*) AS n FROM records WHERE w >= @t AND s IN UNNEST(@s)"

    n = engine.value(sql, {"t": 6.0, "s": ["a", "b"]})

    assert n == 3
    assert client.sent == [sql]
    assert client.configs[0].default_dataset == "p.run"
    assert client.configs[0].query_parameters == [("t", "FLOAT64", 6.0), ("s", "STRING", ["a", "b"])]


def test_every_statement_of_a_job_runs_in_one_session() -> None:
    """Its temporary tables live in the session."""
    client = FakeBigQuery()
    engine = BigQuery("p.run", client=client, bigquery=LIBRARY)

    engine.run("CREATE TEMP TABLE x AS SELECT 1 AS a")
    engine.run("SELECT a FROM x")

    first, second = client.configs
    assert first.create_session is True
    assert second.create_session is False
    assert second.connection_properties[0].value == "s1"


def test_a_call_names_the_dataset_of_the_method_s_functions_alone() -> None:
    client = FakeBigQuery()
    engine = BigQuery("p.run", client=client, bigquery=LIBRARY)

    engine.run(
        "SELECT cl_jaro_winkler_cut(a, b, 0), er_hash(a), nfkc(a), company_level(x, y), my_cl_x(a), LOWER(a) FROM t"
    )

    assert client.sent == [
        "SELECT `p.run`.cl_jaro_winkler_cut(a, b, 0), `p.run`.er_hash(a), `p.run`.nfkc(a), "
        "`p.run`.company_level(x, y), my_cl_x(a), LOWER(a) FROM t"
    ]


def test_bigquery_is_sent_no_function_to_make() -> None:
    """The deploy made each of them in the dataset."""
    client = FakeBigQuery()

    Run(BigQuery("p.run", client=client, bigquery=LIBRARY)).stage("definitions")

    assert not re.search("CREATE.*FUNCTION", "\n".join(client.sent))


@pytest.mark.parametrize(
    ("value", "sql"),
    [
        ("a\\b'c\td", "'a\\\\b\\'c\\U00000009d'"),
        (["x", "y"], "ARRAY<STRING>['x', 'y']"),
        ([1.5], "ARRAY<FLOAT64>[CAST(1.5 AS FLOAT64)]"),
        (True, "TRUE"),
        (64, "64"),
        (-math.inf, "CAST('-inf' AS FLOAT64)"),
    ],
)
def test_a_value_is_written_as_bigquery_reads_it(value: object, sql: str) -> None:
    assert bigquery_literal(value) == sql


BIGQUERY = method.config()["bigquery"]


@pytest.mark.parametrize(
    ("given", "dataset"),
    [("p.d", "p.d"), ("p", f"p.{BIGQUERY['dataset']}"), (None, f"{BIGQUERY['project']}.{BIGQUERY['dataset']}")],
    ids=["both given", "a project alone", "nothing given"],
)
def test_a_dataset_given_in_part_takes_the_rest_from_config_toml(given: str | None, dataset: str) -> None:
    assert method.dataset(given) == dataset
