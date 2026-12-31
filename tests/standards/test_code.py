"""The code's own shape, which nothing else would notice drifting: how many files the repository holds, which module
imports which, how deep the calls go, and how the SQL is written (CONTRIBUTING.md, "The rules"). Nothing is run: the
files are read. The linters of pyproject.toml hold each file to the rest."""

import ast
import graphlib
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import Scope, build_scope, traverse_scope

from nayose import method, policies, run, session
from nayose.engines import duckdb_sql
from nayose.procedures import TEMP_TABLE
from scripts import design
from tests.helpers import reserved_names

ROOT = Path(__file__).resolve().parents[2]
FILE_BUDGET = 117  # the most tracked files the repository holds, 18 of them the source of the GUI's page (web/)
DEEPEST = 10  # the most functions one inside another, from a command to the last one it reaches

# ---------- the files ----------


def test_the_repository_holds_no_more_files_than_its_budget() -> None:
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=False)
    if tracked.returncode:
        pytest.skip("not a git checkout: no tracked files to count")

    count = len(tracked.stdout.splitlines())

    assert count <= FILE_BUDGET, (
        f"{count} tracked files, over the budget of {FILE_BUDGET}: remove one, "
        "or raise FILE_BUDGET in this file and say why in the pull request"
    )


# ---------- the Python ----------

# they run the commands whole, so a chain is counted from there
CHECKS = ("deploy.compare_engines", "deploy.bigquery_check")


def code_of_each_module(*folders: str) -> dict[str, ast.Module]:
    """Return each module's code by its dotted name, a package's __init__.py by the package's alone."""
    return {
        ".".join(path.relative_to(ROOT).with_suffix("").parts).removesuffix(".__init__"): ast.parse(
            path.read_text(encoding="utf-8")
        )
        for folder in folders
        for path in sorted((ROOT / folder).rglob("*.py"))
    }


MODULES = code_of_each_module("nayose", "deploy", "scripts")


def test_no_module_imports_one_that_imports_it() -> None:
    imports = {name: {module_of(target) for target in imported(tree).values()} for name, tree in MODULES.items()}

    try:
        graphlib.TopologicalSorter({name: found - {None, name} for name, found in imports.items()}).prepare()
    except graphlib.CycleError as e:
        pytest.fail(f"modules that import each other in a circle: {' → '.join(reversed(e.args[1]))}")


def test_no_test_imports_another() -> None:
    """What two of them need is in conftest.py or helpers.py, so each test file reads alone."""
    for name, tree in code_of_each_module("tests").items():
        assert [target for target in imported(tree).values() if ".test_" in target] == [], name


def test_no_chain_of_calls_is_deeper_than_the_limit() -> None:
    calls = calls_of_each_function()

    def deepest_from(function: str, above: tuple[str, ...] = ()) -> tuple[str, ...]:
        chain = (*above, function)
        return max([chain, *(deepest_from(x, chain) for x in calls[function] if x not in chain)], key=len)

    deepest = max(map(deepest_from, calls), key=len)
    assert len(deepest) <= DEEPEST, f"{len(deepest)} functions deep, over {DEEPEST}: {' → '.join(deepest)}"


@pytest.mark.parametrize("module", ["fit_model.py", "plan_keys.py"])
def test_a_module_bigquery_runs_is_python_3_11_of_the_standard_library_alone(module: str) -> None:
    """The deploy sends each as a function's body, and BigQuery runs it without a package."""
    tree = ast.parse((method.HERE / module).read_text(encoding="utf-8"), feature_version=(3, 11))

    packages = {target.split(".")[0] for target in imported(tree).values()}

    assert packages <= sys.stdlib_module_names


def imported(tree: ast.Module) -> dict[str, str]:
    """Return each name a module imports, anywhere in it, with what it names in full."""
    names: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.asname or a.name: a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            names |= {a.asname or a.name: f"{node.module}.{a.name}" for a in node.names}
    return names


def module_of(name: str) -> str | None:
    """Return the module of this repository a full name is in (or is), or None."""
    return max((m for m in MODULES if f"{name}.".startswith(f"{m}.")), key=len, default=None)


def calls_of_each_function() -> dict[str, set[str]]:
    """Return each function of the package and of deploy/, by its full name, with those it calls, or hands to a call.

    A method is found where it is called on self, and a class's __init__ where the class is called. A call on any other
    object (engine.run) isn't followed: what it reaches is behind that object's own few names.
    """
    functions: dict[str, tuple[str, ast.FunctionDef]] = {}  # each with the module, or the class, it is in
    for module, tree in MODULES.items():
        if module.startswith(("nayose", "deploy")) and module not in CHECKS:
            functions |= {f"{module}.{f.name}": (module, f) for f in tree.body if isinstance(f, ast.FunctionDef)}
            for c in (c for c in tree.body if isinstance(c, ast.ClassDef)):
                name = f"{module}.{c.name}"
                functions |= {f"{name}.{f.name}": (name, f) for f in c.body if isinstance(f, ast.FunctionDef)}
    return {name: called_by(code, owner) & functions.keys() - {name} for name, (owner, code) in functions.items()}


def called_by(code: ast.FunctionDef, owner: str) -> set[str]:
    """Return the full names a function of the module or class `owner` calls, or hands to a call."""
    module = module_of(owner) or owner
    names = imported(MODULES[module]) | {"self": owner}
    own = {x.arg for x in ast.walk(code) if isinstance(x, ast.arg)} - {"self"}  # its own names aren't functions
    own |= {x.id for x in ast.walk(code) if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store)}
    called = set()
    for call in (x for x in ast.walk(code) if isinstance(x, ast.Call)):
        registers = ast.unparse(call.func).endswith("create_function")  # for the SQL to call
        handed = [] if registers else [*call.args, *(k.value for k in call.keywords)]
        for part in [call.func, *handed]:
            first, _, rest = ast.unparse(part).partition(".")
            if first not in own:
                named = f"{names.get(first, f'{module}.{first}')}.{rest}".rstrip(".")
                called |= {named, f"{named}.__init__"}
    return called


# ---------- the SQL ----------

# the stage files in the order the jobs run them, and the mapping: one before it makes each table a file reads
RUN = ("definitions", "records", "model", "pairs", "entities", "report", "review", "lookup")
STAGES = [method.SQL / f"{name}.sql" for name in RUN]
STAGES.insert(1, method.HERE / "mapping.sql")
by_file = pytest.mark.parametrize("path", STAGES, ids=lambda path: path.name)


def parsed(path: Path) -> Iterator[tuple[str, exp.Expr]]:
    """Give each statement of a stage file, as written and as BigQuery's parser reads it."""
    for sql in method.statements(path.read_text(encoding="utf-8")):
        tree = sqlglot.parse_one(sql, read="bigquery")
        yield sql, tree.expressions[0] if isinstance(tree, exp.Block) else tree  # a comment after its ;


def table_made(tree: exp.Expr) -> str | None:
    """Return the table or view a statement makes, or None where it makes neither."""
    if not (isinstance(tree, exp.Create) and tree.kind in ("TABLE", "VIEW")):
        return None
    return str((tree.this.this if isinstance(tree.this, exp.Schema) else tree.this).name)


def made_in(path: Path) -> dict[str, list[exp.Expr]]:
    """Return each table a stage file makes, with the statements that make it."""
    made: dict[str, list[exp.Expr]] = {}
    for _, tree in parsed(path):
        if table := table_made(tree):
            made.setdefault(table, []).append(tree)
    return made


def strings(tree: exp.Expr) -> set[str]:
    """Return the strings a statement holds."""
    return {literal.this for literal in tree.find_all(exp.Literal) if literal.is_string}


def test_every_stage_file_is_checked_here() -> None:
    assert set(method.SQL.glob("*.sql")) < set(STAGES)


@by_file
def test_every_statement_translates_for_duckdb(path: Path) -> None:
    """duckdb_sql refuses a form that DuckDB would answer otherwise than BigQuery."""
    for sql, _ in parsed(path):
        duckdb_sql(sql)


@by_file
def test_no_line_is_over_120_characters_its_strings_aside(path: Path) -> None:
    """A regex in a string can't be split. A comment is measured whole."""
    string = re.compile(r"r?'(?:[^'\\]|\\.)*'")
    lines = path.read_text(encoding="utf-8").splitlines()

    measured = [line if line.lstrip().startswith("--") else string.sub("''", line) for line in lines]

    assert [n for n, line in enumerate(measured, 1) if len(line) > 120] == []


@by_file
def test_no_name_is_a_keyword_bigquery_reserves(path: Path) -> None:
    for sql, _ in parsed(path):
        assert reserved_names(sql) == set()


def test_a_table_made_under_either_of_two_conditions_has_the_same_columns() -> None:
    """A statement under `-- when: X` may have a twin under `-- when: NOT X`, which makes the table empty."""
    made: dict[str, list[list[str]]] = {}
    for tree in [tree for path in STAGES for sql, tree in parsed(path) if method.when(sql)]:
        if table := table_made(tree):
            listed = tree.this.expressions if isinstance(tree.this, exp.Schema) else tree.expression.selects
            made.setdefault(table, []).append([column.alias_or_name for column in listed])
    twins = {table: columns for table, columns in made.items() if len(columns) > 1}

    assert twins
    for table, (first, *others) in twins.items():
        assert [columns for columns in others if columns not in (first, ["*"])] == [], table


@by_file
def test_no_function_is_handed_a_whole_row_of_records(path: Path) -> None:
    """BigQuery may bill a row passed whole as every column of its table, and records is the widest."""
    for sql, tree in parsed(path):
        if method.TEMP_FUNCTION.match(sql):
            continue
        rows_of_records = {t.alias for t in tree.find_all(exp.Table) if t.alias and t.name == "records"}
        handed = {
            argument.name
            for function in tree.find_all(exp.Func)
            for argument in function.iter_expressions()
            if isinstance(argument, exp.Column) and not argument.table
        }
        assert rows_of_records & handed == set(), sql[:80]


def test_no_column_is_read_bare_where_a_table_has_its_name() -> None:
    """BigQuery reads the table's whole row there, and DuckDB the column. A row read on purpose is no clash: no source
    in scope has a column of its name (x and y, handed to a comparison)."""
    columns = {  # of each table so far, those Python makes first
        "input": set(method.config()["input"]["columns"]),
        "new_decisions": {"id_l", "id_r", "decision", "why"},
        "method": {"fingerprint"},
    }
    for path in STAGES:
        for sql, tree in parsed(path):
            assert {table.name for table in tables_read(tree)} <= columns.keys(), f"{path.name}: {sql[:80]}"
            assert read_as_rows(tree, columns) == [], f"{path.name}: {sql[:80]}"
            if table := table_made(tree):
                listed = isinstance(tree.this, exp.Schema)  # CREATE TABLE t (a INT64, ...), not AS a query
                columns[table.lower()] = (
                    {column.name for column in tree.this.expressions}
                    if listed
                    else selected(build_scope(tree.expression), columns)
                )


def tables_read(tree: exp.Expr) -> list[exp.Table]:
    """Return the tables a statement's queries read, its own WITHs and subqueries aside."""
    return [
        source for scope in traverse_scope(tree) for source in scope.sources.values() if isinstance(source, exp.Table)
    ]


def read_as_rows(tree: exp.Expr, columns: dict[str, set[str]]) -> list[str]:
    """Return the columns a statement reads bare where a FROM item in scope has their name. An UNNEST's name is its
    element on both engines."""
    found = []
    for scope in traverse_scope(tree):
        items = {name for name, source in scope.sources.items() if not is_unnest(source)}
        given = {name for source in scope.sources.values() for name in columns_of(source, columns)}
        found += [column.name for column in scope.columns if not column.table and column.name in items & given]
    return found


def is_unnest(source: exp.Expr | Scope) -> bool:
    """Return whether a FROM item is an UNNEST."""
    return isinstance(source, Scope) and isinstance(source.expression, exp.Unnest)


def columns_of(source: exp.Expr | Scope, columns: dict[str, set[str]]) -> set[str]:
    """Return the columns a FROM item gives: a WITH's, a subquery's or an UNNEST's, or a table's (`columns`)."""
    return selected(source, columns) if isinstance(source, Scope) else columns.get(source.name.lower(), set())


def selected(scope: Scope | None, columns: dict[str, set[str]]) -> set[str]:
    """Return the names a query gives its reader, a * read as its sources' columns."""
    assert scope is not None, "a statement without a query"
    query = scope.expression
    if isinstance(query, exp.SetOperation):
        return selected(scope.set_operation_scopes[0], columns)
    if isinstance(query, exp.Unnest):  # its alias's names, or its STRUCTs' fields
        alias = query.args.get("alias")
        named = alias.columns if alias and alias.columns else next(query.find_all(exp.Struct)).expressions
        return {column.alias_or_name for column in named}
    assert isinstance(query, exp.Query)
    return {
        name for e in query.selects for name in (behind_a_star(e, scope, columns) if e.is_star else [e.alias_or_name])
    }


def behind_a_star(e: exp.Expr, scope: Scope, columns: dict[str, set[str]]) -> set[str]:
    """Return the columns a query's * stands for, or its t.*."""
    star = e.this if isinstance(e, exp.Column) else e
    read = [scope.sources[e.table]] if isinstance(e, exp.Column) else scope.sources.values()
    left_out = {column.name for column in star.args.get("except_") or []}
    return {name for source in read for name in columns_of(source, columns)} - left_out


def test_an_insert_of_records_sql_gives_the_columns_of_its_table_in_their_order() -> None:
    """An INSERT pairs its query's columns with the table's by their position."""
    path = method.SQL / "records.sql"
    every = [column.name for column in made_in(path)["records"][0].this.expressions]
    inserts = [tree for _, tree in parsed(path) if isinstance(tree, exp.Insert)]

    given = [[e.alias_or_name for e in tree.expression.selects] for tree in inserts]

    wanted = [
        [c.name for c in tree.this.expressions] if isinstance(tree.this, exp.Schema) else every for tree in inserts
    ]
    assert len(inserts) == 3
    assert given == wanted


def test_the_kinds_of_key_and_the_rules_name_only_parts_that_pairs_sql_makes() -> None:
    """A misspelt part would make no key, and a misspelt field after a ~ no test, without a word."""
    (keys,) = made_in(method.SQL / "pairs.sql")["made_keys"]
    said = {m["name"]: tree for sql, tree in parsed(STAGES[0]) if (m := method.TEMP_FUNCTION.match(sql))}
    parts = strings(keys) | {f"{x}_typo" for x in ("name", "birth_date", "phone", "customer_number")}

    rules = [rule.split(" ~ ") for rule in strings(said["strict_rules"])]
    kinds = [*strings(said["key_kinds"]), *(rule[0] for rule in rules)]
    shared = {x.strip("~") for level in said["levels"].find_all(exp.Struct) for x in strings(level.expressions[-1])}

    assert {part for kind in kinds for part in kind.split(" + ")} <= parts
    assert {part.strip("~") for text in shared for part in text.split()} <= parts | {"|", ""}
    assert {f"~ {field}" for rule in rules for field in rule[1:]} <= strings(said["is_close"])


def test_no_statement_reads_the_policies() -> None:
    """The page shows a record's policies and claims beside it (policies.py). No key, score or rule may read them."""
    policy_columns = {column.casefold() for column in policies.columns_read()} - {"cont_id"}

    for path in STAGES:
        named = {name.name.casefold() for _, tree in parsed(path) for name in tree.find_all(exp.Identifier)}
        assert named & policy_columns == set(), path.name


# ---------- the docs ----------

DOMAIN = (ROOT / "docs" / "domain.md").read_text(encoding="utf-8")


def test_the_docs_draw_the_states_of_a_run_as_the_code_holds_them() -> None:
    chart = DOMAIN.split('title: "State diagram: a run"')[1].split("```")[0]
    arrows = re.findall(r"^  (\w+) --> \w+: (.+)$", chart, re.M)

    drawn = {state: {job for left, jobs in arrows if left == state for job in jobs.split(", ")} for state, _ in arrows}

    assert drawn.pop("ready") == run.ALLOWED["ready"] | {"the method changes"}
    assert drawn == {state: jobs for state, jobs in run.ALLOWED.items() if state != "ready"}


def test_the_docs_list_the_states_of_the_page_as_the_code_holds_them() -> None:
    rows = re.findall(r"^\| (idle|building|listing|applying) \| ([^|]+) \| ([^|]+) \|$", DOMAIN, re.M)

    takes = {state: set(taken.split(", ")) - {"nothing"} for state, _, taken in rows}
    works = {job: state for state, jobs, _ in rows for job in jobs.split(", ") if job != "none"}

    assert takes == session.ALLOWED
    assert works == session.WORKS


def test_the_docs_name_each_word_s_place_in_the_code() -> None:
    """The table of words says which table or function holds what each word means."""
    held = "\n".join(path.read_text(encoding="utf-8") for path in STAGES)
    words = DOMAIN.split("| Word | Meaning | In the code |")[1].split("\n\n")[0]

    named = {name for row in words.splitlines()[2:] for name in re.findall(r"`(\w+)(?:\(\))?`", row.split(" | ")[-1])}

    assert named
    assert [name for name in sorted(named) if not re.search(rf"\b{name}\b", held)] == []


LINEAGE = re.compile(r"<!-- lineage[^\n]*-->\n(.*?)<!-- /lineage -->", re.S)  # its place in docs/architecture.md


def lineage() -> str:
    """Return a Mermaid flowchart of the run's tables each stage file writes and reads. A table that a statement makes
    TEMP is a job's own, so it is left out, and so is a stage's read of a table it writes itself."""
    code = [method.NOT_CODE.sub(" ", path.read_text(encoding="utf-8")) for path in STAGES]
    temp = {name.lower() for text in code for name in TEMP_TABLE.findall(text)}
    stages, tables, edges = [], set(), []
    for path in STAGES:
        wrote, read = set(), set()
        for sql, tree in parsed(path):
            wrote |= {made.lower()} - temp if (made := method.table_made(sql)) else set()
            read |= {table.name.lower() for table in tables_read(tree)} - temp
        stage = f"s_{path.stem}"
        edges += [f"  t_{t} --> {stage}" for t in sorted(read - wrote)]
        edges += [f"  {stage} --> t_{t}" for t in sorted(wrote)]
        stages += [f'  {stage}["{path.name}"]'] if read | wrote else []
        tables |= read | wrote
    return "\n".join(
        [
            "---",
            "title: Lineage of the run's tables",
            "---",
            "flowchart LR",
            *stages,
            *(f'  t_{t}[("{t}")]' for t in sorted(tables)),
            *edges,
        ]
    )


def test_the_architecture_s_lineage_is_the_code_s() -> None:
    """The design template draws which stage file writes and reads which of the run's tables, as lineage() finds it."""
    drawn = LINEAGE.search(design.TEMPLATE.read_text(encoding="utf-8"))
    found = f"```mermaid\n{lineage()}\n```\n"

    assert drawn, "docs/architecture.template.md has no lineage marks"
    assert drawn[1] == found, (
        f"paste this between docs/architecture.template.md's lineage marks, then run"
        f" python scripts/design.py {design.TRACKED}:\n{found}"
    )


def test_the_architecture_doc_is_what_the_template_writes() -> None:
    """docs/architecture.md is the design document scripts/design.py writes for the tracked setup."""
    assert (ROOT / "docs" / "architecture.md").read_text(encoding="utf-8") == design.page(design.TRACKED), (
        f"docs/architecture.md is stale: python scripts/design.py {design.TRACKED}"
    )


def test_each_setup_s_design_names_only_what_the_setup_has() -> None:
    """Each setup's design document names Jenkins, Dataform and the BigQuery console only where the setup has them,
    and keeps no mark of the template's."""
    for setup, (tags, *_) in design.SETUPS.items():
        text = design.page(setup)
        named = {
            tag
            for word, tag in [("Jenkins", "jenkins"), ("Dataform", "dataform"), ("BigQuery console", "console")]
            if word in text
        }

        assert not re.search(r"<!-- /?only|%% /?only", text), f"{setup}: a mark of the template is left"
        assert named == tags & {"jenkins", "dataform", "console"}, (
            f"{setup} names {sorted(named)}: move the text into a block"
        )


def test_the_data_docs_cluster_each_table_as_the_sql_does() -> None:
    """docs/data.md's list of the run's tables gives each table the columns the SQL clusters it by."""
    listed = re.findall(
        r"^\| \[`(\w+)`\][^|]*\|[^|]+\|[^|]*\|([^|]*)\|", (ROOT / "docs" / "data.md").read_text(encoding="utf-8"), re.M
    )
    clustered = {
        str(method.table_made(sql)).lower(): [column.name for column in cluster.expressions]
        for path in STAGES
        for sql, tree in parsed(path)
        if (cluster := tree.find(exp.ClusterProperty))
    }

    assert {table: re.findall(r"`(\w+)`", cells) for table, cells in listed if "`" in cells} == clustered
