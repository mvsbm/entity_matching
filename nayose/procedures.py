"""What the deploy makes in a run's BigQuery dataset, in this order: a stub of each job's procedure, which refuses
(stubs); the functions (functions); and one procedure a job, in the stubs' place (procedures).

A procedure is its job's stages' statements in order, as the SQL files hold them, made for BigQuery: each of the
run's tables named with its dataset (in_dataset), each @value a declared variable, each -- when: an IF, decided at
the deploy where it reads only a declared TRUE or FALSE (folded) and asked once where IFs ask it again
(queried_once), and each -- while: a WHILE. deploy/deploy.py runs what these return; the engines (engines.py) run
the statements here and on DuckDB alike. For example, score.sql's

    -- when: NOT @lookup AND EXISTS (SELECT 1 FROM this_batch WHERE batch = 0)
    CREATE OR REPLACE TEMP TABLE rule_blocks AS ... FROM rule_keys ...

is in the build procedure, whose v_lookup is FALSE (values_of), as

    SET v_condition_3 = (EXISTS(SELECT 1 FROM this_batch WHERE batch = 0));   asked once: key_blocks asks it too,
    IF v_condition_3 THEN                                                        and the next two ask NOT it
    CREATE OR REPLACE TEMP TABLE rule_blocks AS ... FROM `project.dataset`.rule_keys ...;
    END IF

(this_batch is the job's temporary table, so it keeps no dataset).
"""

import hashlib
import json
import re
from collections.abc import Collection
from pathlib import Path

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.simplify import simplify

from nayose import method
from nayose.engines import BUILT_IN, COMPARISONS_JS, FUNCTIONS, bigquery_literal, bigquery_type, qualified
from nayose.method import TEMP_FUNCTION, WRITE, Values

# Damerau–Levenshtein within one edit, in SQL, as gamma_birth, gamma_cif and two_edits_apart ask it: no JavaScript call.
# A string one edit from another is the other with one character changed, dropped or added, or with two neighbours
# swapped. Each i tries those at the i-th character. Past one edit the distance given is 2, which fails a threshold
# of 1.
ONE_EDIT = """CASE WHEN a = b THEN 0
    WHEN EXISTS (SELECT 1 FROM UNNEST(GENERATE_ARRAY(1, GREATEST(LENGTH(a), LENGTH(b)))) AS i
                 WHERE CONCAT(LEFT(a, i - 1), SUBSTR(a, i + 1)) IN (b, CONCAT(LEFT(b, i - 1), SUBSTR(b, i + 1)))
                    OR CONCAT(LEFT(b, i - 1), SUBSTR(b, i + 1)) = a
                    OR CONCAT(LEFT(a, i - 1), SUBSTR(a, i + 1, 1), SUBSTR(a, i, 1), SUBSTR(a, i + 2)) = b) THEN 1
    ELSE 2 END"""
JAVASCRIPT_FROM = 2  # the threshold from which Damerau–Levenshtein calls its JavaScript: below it, ONE_EDIT answers


def stubs(dataset: str) -> list[str]:
    """Return a procedure for each job that only refuses (UNFINISHED). A deploy makes them first and the jobs'
    procedures last, so one stopped partway leaves no job calling functions of another version."""
    return [
        f"CREATE OR REPLACE PROCEDURE `{dataset}`.{job}("
        + ", ".join(f"v_{k} {kind}" for k, kind in ARGUMENTS.get(job, {}).items())
        + f")\nBEGIN\nSELECT ERROR({bigquery_literal(UNFINISHED)});\nEND"
        for job in JOBS
    ]


def functions(dataset: str) -> list[str]:
    """Return the statements that make the method's non-SQL functions in `dataset` (project.dataset), run once a deploy.

    They are: each comparison of FUNCTIONS, as cl_<name>_cut, over BigQuery's own function (BUILT_IN) or in JavaScript
    (its whole score, the threshold unread). Damerau–Levenshtein is SQL below a threshold of 2 (ONE_EDIT), and from 2
    it calls the JavaScript, made as cl_damerau_levenshtein_js. Then come the portable hash er_hash; first_item and
    row_hash, for the mapping; nfkc; and the Python UDFs, EM's fit_model and score's plan_keys, each the whole source
    of the module of its name.
    """
    library = COMPARISONS_JS.read_text(encoding="utf-8")
    out = []
    for name in FUNCTIONS:
        made = f"CREATE OR REPLACE FUNCTION `{dataset}`.cl_{name}_cut(a STRING, b STRING, threshold FLOAT64)"
        if name in BUILT_IN:  # BigQuery's own, counting characters; past the threshold, threshold + 1, as the twin
            out.append(f"{made} AS (CAST(LEAST({BUILT_IN[name]}(a, b), FLOOR(threshold) + 1) AS FLOAT64))")
            continue
        body = f"{library}\nreturn a === null || b === null ? null : {name}(a, b);"
        script = f'RETURNS FLOAT64 LANGUAGE js AS r"""{body}"""'
        if name != "damerau_levenshtein":
            out.append(f"{made} {script}")
            continue
        out.append(f"{made.replace('_cut(', '_js(')} {script}")
        out.append(
            f"{made} AS (CAST(CASE WHEN a IS NULL OR b IS NULL THEN NULL\n"
            f"  WHEN threshold >= {JAVASCRIPT_FROM} THEN `{dataset}`.cl_{name}_js(a, b, threshold)\n"
            f"  ELSE {ONE_EDIT} END AS FLOAT64))"
        )
    out.append(
        f"CREATE OR REPLACE FUNCTION `{dataset}`.er_hash(x ANY TYPE) AS "
        "(CAST(CONCAT('0x', SUBSTR(TO_HEX(MD5(COALESCE(CAST(x AS STRING), ''))), 1, 15)) AS INT64))"
    )
    out.append(
        f"CREATE OR REPLACE FUNCTION `{dataset}`.first_item(a ANY TYPE) AS ((SELECT CAST(x AS STRING) "
        "FROM UNNEST(a) AS x WITH OFFSET AS i WHERE x IS NOT NULL ORDER BY i LIMIT 1))"
    )
    out.append(f"CREATE OR REPLACE FUNCTION `{dataset}`.row_hash(r ANY TYPE) AS (FARM_FINGERPRINT(TO_JSON_STRING(r)))")
    out.append(f"CREATE OR REPLACE FUNCTION `{dataset}`.nfkc(x STRING) AS (NORMALIZE(x, NFKC))")
    # each with its arguments and the module's function it runs
    python_udfs = (
        ("fit_model", "counts STRING, settings STRING, given_fit STRING", "fit"),
        ("plan_keys", "given STRING", "plan"),
    )
    for name, args, entry in python_udfs:
        source = (method.HERE / f"{name}.py").read_text(
            encoding="utf-8"
        )  # python-3.11 there, the standard library only
        if "'''" in source:
            raise ValueError(f"{name}.py: no triple single quotes, which end BigQuery's raw string")
        out.append(
            f"CREATE OR REPLACE FUNCTION `{dataset}`.{name}({args}) RETURNS STRING LANGUAGE python "
            f"OPTIONS (runtime_version = 'python-3.11', entry_point = '{entry}') AS r'''{source}'''"
        )
    return out


# Each job BigQuery runs as a procedure of the run's dataset: its stages in order, each with what values_of() is told.
# An update is the build's procedure called with new_run FALSE: the same statements, but NEW_RUN's stages, on the
# run's tables as the last job left them. There is no lookup procedure: lookup.py runs its own statements, each
# step in a session of its own (BigQuery.scratch), writing temporary tables alone.
# To add a job, change, besides JOBS:
#   sql/<stage>.sql          a new stage's file
#   values_of                what a new stage reads (method.py); the fingerprint hashes each stage named here
#   ARGUMENTS, KEPT          below: the values the procedure takes when called, and the tables a build keeps
#   the local job and CLI    __init__.py, __main__.py
#   deploy/run.py            call_procedure: the files it loads, the arguments it passes
#   tests/functional/test_deploy.py
JOBS: dict[str, list[tuple[str, dict[str, bool]]]] = {
    "build": [
        ("functions", {}),
        ("mapping", {}),
        ("records", {}),
        ("fit", {"refit": True}),
        ("score", {}),
        ("decide", {"given": False}),
        ("report", {}),
    ],
    "decide": [("functions", {}), ("decide", {"given": True})],
    "match": [("functions", {}), ("match", {})],
}
# a procedure's own values: given when it is called, not declared
ARGUMENTS = {"build": {"new_run": "BOOL"}, "match": {"threshold": "FLOAT64"}}
NEW_RUN = ("fit",)  # the build's stages only a new run runs (IF v_new_run): an update scores with the build's model
UNFINISHED = "deploy: the last deploy did not finish; deploy again"  # what a job's stub says (stubs)
KEPT = ("decisions",)  # people's decisions: a build keeps them, as the CLI's build does


def fingerprint(mapping_file: Path | None = None) -> str:
    """Return the hash of what every job after a build needs unchanged since it.

    It covers the code of every stage file and of the input's mapping (code_of: a comment may change), config.toml's
    values but those of [bigquery], which says where the run is, not how it matches. It also covers every function the
    deploy makes outside the SQL files (functions: the comparisons, the hash, nfkc and the Python UDFs, each its module
    whole, comments too), and every value the stages read as the Python makes it from config.toml (values_of: the
    regexes, the kana maps). DuckDB's twins of the comparisons are held to them by
    tests/unit/test_functions.py. A build stores the hash in the table method; every other job (update, decide, match,
    lookup) refuses a run whose hash differs. `mapping_file` is the deployment's mapping, where the deploy has one.
    """
    digest = hashlib.sha256()
    for path in [*sorted(method.SQL.glob("*.sql")), mapping_file or method.mapping()]:
        digest.update(f"{path.name}\0{method.code_of(path.read_text(encoding='utf-8'))}\0".encode())
    digest.update("\0".join(functions("dataset.d")).encode() + b"\0")  # as the deploy makes them, any dataset alike
    stages = [stage for job in JOBS.values() for stage, _ in job]
    method_values = {name: part for name, part in method.config().items() if name != "bigquery"}
    values = {"config": method_values} | {stage: method.values_of(stage) for stage in stages}
    digest.update(json.dumps(values, sort_keys=True, ensure_ascii=False, default=str).encode())  # the Python's part
    return digest.hexdigest()


def in_dataset(sql: str, dataset: str, temp: Collection[str] = ()) -> str:
    """Return a statement with each table it names written with the dataset, but a WITH's names and `temp`'s.

    BigQuery reads a procedure's and a view's tables without a default dataset: SET @@dataset_id names none there.
    The rest of the statement is as written, its comments too: each name is found by its place in the parse.
    """
    tree = sqlglot.parse_one(sql, read="bigquery")
    ctes = {c.alias_or_name for c in tree.find_all(exp.CTE)}
    starts = {
        t.this.meta["start"]
        for t in tree.find_all(exp.Table)
        if isinstance(t.this, exp.Identifier) and not t.args.get("db") and t.name not in ctes | set(temp)
    }
    for start in sorted(starts, reverse=True):
        sql = f"{sql[:start]}`{dataset}`.{sql[start:]}"
    return sql


def procedures(dataset: str, mapping: Path | None = None) -> list[str]:
    """Return the statements the deploy runs in `dataset` (project.dataset), after functions().

    First, the method's own SQL functions (sql_functions). Then one procedure a job (JOBS): its stages' statements in
    order, with the values they read (@name, from method.values_of) declared at its top as v_name. `mapping` is the
    deployment's mapping.sql. Every call of the method's functions names the dataset, where the deploy made them.
    """
    method.check_mapping(mapping or method.mapping())
    checked = bigquery_literal(fingerprint(mapping))  # what each job after a build checks
    out = sql_functions(dataset, mapping)
    for job, stages in JOBS.items():
        body, declared, written = job_statements(job, stages, dataset, mapping)
        out.append(procedure(job, body=body, declared=declared, written=written, dataset=dataset, fingerprint=checked))
    return out


def sql_functions(dataset: str, mapping: Path | None) -> list[str]:
    """Return each stage file's CREATE TEMP FUNCTION made a function of `dataset`, in the order the jobs meet them."""
    made: dict[str, str] = {}
    for stage in dict.fromkeys(stage for stages in JOBS.values() for stage, _ in stages):
        for sql in method.stage_statements(stage, mapping):
            if function := TEMP_FUNCTION.match(sql):
                rest = sql[function.end() :]
                made.setdefault(
                    function["name"],
                    f"{function['lead']}CREATE OR REPLACE FUNCTION `{dataset}`.{function['name']}{rest}",
                )
    return [qualified(sql, dataset) for sql in made.values()]


def job_statements(
    job: str, stages: list[tuple[str, dict[str, bool]]], dataset: str, mapping: Path | None
) -> tuple[list[str], Values, list[str]]:
    """Return one job's statements for its procedure, the values they read, and the run's tables they write.

    Each statement is as the procedure runs it (in_procedure), or left out where its `-- when:` condition is false
    whatever the run holds, and a statement with a `-- while:` condition is a WHILE loop. A CREATE TEMP FUNCTION is
    left out: sql_functions makes it a function of the dataset. A NEW_RUN stage's statements are one IF v_new_run
    block. The tables written are the run's (run_table_written), in the order first written.
    """
    declared: Values = {}
    own: dict[str, list[str]] = {}
    for stage, told in stages:
        declared |= method.values_of(stage, **told)
        own[stage] = [sql for sql in method.stage_statements(stage, mapping) if not TEMP_FUNCTION.match(sql)]
    plain = [sql for statements in own.values() for sql in statements]
    temp = {t for sql in plain for t in TEMP_TABLE.findall(method.NOT_CODE.sub(" ", sql))}
    known = {f"v_{k}": v for k, v in declared.items() if isinstance(v, bool) and k not in ARGUMENTS.get(job, {})}
    body = []
    for stage, statements in own.items():
        made = list(filter(None, (in_procedure(sql, dataset, temp, known) for sql in statements)))
        body += [f"IF v_new_run THEN\n{';\n'.join(made)};\nEND IF"] if stage in NEW_RUN else made
    body, conditions = queried_once(body)
    declared |= dict.fromkeys(conditions, False)
    written = list(dict.fromkeys(filter(None, map(run_table_written, plain))))
    if both := temp & set(written):
        raise ValueError(f"{job}: tables both temporary and the run's: {', '.join(sorted(both))}")
    arguments = ARGUMENTS.get(job, {})
    return body, {k: v for k, v in declared.items() if k not in arguments}, written


def in_procedure(sql: str, dataset: str, temp: set[str], known: dict[str, bool]) -> str | None:
    """Return a stage's statement as its procedure runs it, or None where it never runs there.

    Each @name becomes v_name, in the code and in its -- comments, where a condition is read from, but never
    in a string, a quoted name or a /* */ comment, which run_statement leaves as written too. Each of the run's
    tables is named with its dataset (in_dataset); the job's temporary tables (`temp`) aren't.

    A statement with a `-- when:` condition is wrapped in IF ... END IF, its condition first given each value the
    procedure declares as TRUE or FALSE (`known`, v_name: value), as folded() does: a condition then always true needs
    no IF, and a statement whose condition is always false is left out. BigQuery runs each other condition as a query
    of its own, about a second. A statement with a `-- while:` condition is wrapped in WHILE ... END WHILE, its
    condition as written, as it changes from one pass to the next.
    """
    sql = in_dataset(VALUE_OR_NOT_CODE.sub(as_variable, sql), dataset, temp)
    # the condition is a -- comment, which in_dataset leaves: its tables get the dataset further down
    condition = method.when(sql)
    if condition is None:
        return sql
    loop = method.repeats(sql)
    lead = method.lead_of(sql)  # the condition's line is dropped: the IF says it, or the deploy has decided it
    sql = re.sub(r"^[ \t]*--\s*(?:when|while):.*\n", "", lead, count=1, flags=re.M | re.I) + sql[len(lead) :]
    guard = condition if loop else folded(condition, known)
    if guard is False:
        return None
    if guard is True:
        return sql
    test = in_dataset(f"SELECT {guard}", dataset, temp).removeprefix("SELECT ")
    return f"WHILE {test} DO\n{sql};\nEND WHILE" if loop else f"IF {test} THEN\n{sql};\nEND IF"


IF_BLOCK = re.compile(r"IF ([\s\S]*?) THEN\n([\s\S]*);\nEND IF")  # a statement under its condition (in_procedure)


def queried_once(body: list[str]) -> tuple[list[str], list[str]]:
    """Return a procedure's statements with each condition its IFs ask more than once asked once, and the names of the
    variables (condition_1, ...) that hold the answers, which the procedure declares.

    BigQuery runs each IF's condition as a query of its own, about a second. So a condition is asked once where:
    - two IFs or more ask it: the same SQL once sqlglot writes it, a NOT in front counting as the same condition;
    - no statement from the first IF's own statement up to the last IF may write a table the condition reads
      (may_write); the variable then holds what each query would have found.
    Its first IF becomes SET v_condition_n = (condition), numbered in the job's order, and each IF reads the
    variable, or NOT it.
    """
    blocks = {i: block for i, sql in enumerate(body) if (block := IF_BLOCK.fullmatch(sql))}
    places: dict[str, list[tuple[int, str]]] = {}  # each condition's IFs: which, and "NOT " where it asks the contrary
    for i, block in blocks.items():
        tree = sqlglot.parse_one(block[1], read="bigquery")
        asked = tree.this if isinstance(tree, exp.Not) else tree
        places.setdefault(asked.sql(dialect="bigquery"), []).append((i, "NOT " * (asked is not tree)))
    names: list[str] = []
    for condition, at in places.items():
        first, last = at[0][0], at[-1][0]
        reads = {t.name for t in sqlglot.parse_one(f"SELECT {condition}", read="bigquery").find_all(exp.Table)}
        if len(at) < 2 or any(may_write(sql, reads) for sql in body[first:last]):
            continue
        names.append(f"condition_{len(names) + 1}")
        for i, negation in at:
            body[i] = f"IF {negation}v_{names[-1]} THEN\n{blocks[i][2]};\nEND IF"
        body[first] = f"SET v_{names[-1]} = ({condition});\n{body[first]}"
    return body, names


WRITES = (exp.Create, exp.Insert, exp.Delete, exp.Update, exp.Merge, exp.Drop, exp.Alter, exp.TruncateTable)
ASKED = re.compile(r"^SET v_\w+ = \(.*\);\n")  # the SET queried_once puts before an IF: a variable written, no table


def may_write(sql: str, tables: set[str]) -> bool:
    """Return whether a procedure's statement may write one of `tables`: a query, and a SET, write none, and a statement
    this can't read (a CALL) may write any."""
    sql = ASKED.sub("", sql, count=1)
    block = IF_BLOCK.fullmatch(sql)
    for tree in sqlglot.parse(block[2] if block else sql, read="bigquery"):
        if tree is None or isinstance(tree, (exp.Semicolon, exp.Query, exp.Set)):  # nothing (a comment after ;), a read
            continue
        written = tree.find(exp.Table) if isinstance(tree, WRITES) else None
        if written is None or written.name in tables:  # None: it can't tell
            return True
    return False


def folded(condition: str, known: dict[str, bool]) -> str | bool:
    """Return a condition with each of `known`'s values (v_name: TRUE or FALSE) put in, as far as they decide it.

    True or False where they decide it alone, the rest of the condition where they decide a part (NOT v_lookup AND x
    is x where v_lookup is FALSE), and the condition as written where it names none of them.
    """

    def value(node: exp.Expr) -> exp.Expr:
        return (
            exp.Boolean(this=known[node.name])
            if isinstance(node, exp.Column) and not node.table and node.name in known
            else node
        )

    tree = sqlglot.parse_one(condition, read="bigquery")
    if not any(value(c) is not c for c in tree.find_all(exp.Column)):
        return condition
    tree = simplify(tree.transform(value))
    return bool(tree.this) if isinstance(tree, exp.Boolean) else tree.sql(dialect="bigquery")


VALUE_OR_NOT_CODE = re.compile(method.NOT_CODE.pattern + r"|@(\w+)", re.S)  # what isn't code, or a value it reads


def as_variable(part: re.Match[str]) -> str:
    """Return a part VALUE_OR_NOT_CODE found as a procedure reads it: @name as v_name, also in a -- comment."""
    if part[1]:
        return f"v_{part[1]}"
    return method.PARAMETER.sub(r"v_\1", part[0]) if part[0].startswith("--") else part[0]


def run_table_written(sql: str) -> str | None:
    """Return the run's table a statement writes, or None: a view, a temporary table and KEPT's tables aren't."""
    head = WRITE.match(sql)
    if not head:
        return None
    verb = method.verb_of(head)
    return None if "VIEW" in verb or "TEMP" in verb or head["table"] in KEPT else head["table"]


TEMP_TABLE = re.compile(r"\bCREATE\s+(?:OR\s+REPLACE\s+)?TEMP(?:ORARY)?\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)", re.I)
LIMIT_VALUE = re.compile(r"\bLIMIT v_(\w+)")  # a LIMIT of a value, as in_procedure writes it


def procedure(job: str, body: list[str], declared: Values, written: list[str], dataset: str, fingerprint: str) -> str:
    """Return the CREATE PROCEDURE statement of one job, from its statements (job_statements).

    The procedure declares its values. A build of a new run first drops every table it writes, so it starts as an
    empty run, and last stores the method's fingerprint; every other job, an update too, first refuses a run whose
    fingerprint differs. Each of the run's tables is named with its dataset. strict_mode is off: BigQuery would
    otherwise refuse, when the deploy makes it, a procedure that reads a table no build has made yet; each statement is
    checked when it runs instead. A LIMIT takes its value as a number, as BigQuery takes a literal or a query parameter
    there, never a variable. So a procedure reads:

        CREATE OR REPLACE PROCEDURE `project.dataset`.job(its arguments) OPTIONS (strict_mode = FALSE)
        BEGIN
        DECLARE v_name TYPE DEFAULT value;                   each value its stages read
        IF v_new_run THEN DROP TABLE IF EXISTS table; ...    a build: each run's table it writes,
        ELSE SELECT IF(... UNCHANGED ...); END IF;           else (an update) the fingerprint checked
          or SELECT IF(... UNCHANGED ...);                   every other job: the fingerprint checked
        the stages' statements, each as in_procedure gives it;
        IF v_new_run THEN CREATE OR REPLACE TABLE method AS ...; END IF;   the fingerprint stored (METHOD)
        END
    """
    arguments = ", ".join(f"v_{k} {kind}" for k, kind in ARGUMENTS.get(job, {}).items())
    head = [f"DECLARE v_{k} {bigquery_type(v)} DEFAULT {bigquery_literal(v)}" for k, v in declared.items()]
    unchanged = in_dataset(method.UNCHANGED.replace("@fingerprint", fingerprint), dataset)
    if job == "build":
        dropped = ";\n".join(f"DROP TABLE IF EXISTS `{dataset}`.{x}" for x in written)
        head.append(f"IF v_new_run THEN\n{dropped};\nELSE\n{unchanged};\nEND IF")
        stored = in_dataset(method.METHOD.replace("@fingerprint", fingerprint), dataset)
        body = [*body, f"IF v_new_run THEN\n{stored};\nEND IF"]
    else:
        head.append(unchanged)
    body = [LIMIT_VALUE.sub(lambda m: f"LIMIT {int(declared[m[1]])}", qualified(sql, dataset)) for sql in body]
    statements = ";\n".join([*head, *body])
    return (
        f"CREATE OR REPLACE PROCEDURE `{dataset}`.{job}({arguments}) OPTIONS (strict_mode = FALSE)\n"
        f"BEGIN\n{statements};\nEND"
    )
