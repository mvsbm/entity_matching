"""The repository's own shape, which nothing else would notice drifting: how many files it holds, which module imports
which, and how many calls deep the code goes (CONTRIBUTING.md, "The rules")."""

import ast
import graphlib
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FILE_BUDGET = 95  # the most tracked files the repository holds
DEEPEST = 10  # the most functions one inside another, from a command to the last one it reaches
CHECKS = ("deploy.smoke", "deploy.bigquery_check")  # they run the commands whole, so a chain is counted from there
MODULES = {  # each module's code, by its name: nayose (its __init__.py), nayose.method, deploy.run, ...
    ".".join(path.relative_to(ROOT).with_suffix("").parts).removesuffix(".__init__"): ast.parse(
        path.read_text(encoding="utf-8")
    )
    for folder in ("nayose", "deploy", "design", "scripts")
    for path in sorted((ROOT / folder).glob("*.py"))
}


def test_the_repository_holds_no_more_files_than_its_budget():
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=False)
    if tracked.returncode:
        pytest.skip("not a git checkout: no tracked files to count")
    count = len(tracked.stdout.splitlines())
    assert count <= FILE_BUDGET, (
        f"{count} tracked files, over the budget of {FILE_BUDGET}: remove one, "
        "or raise FILE_BUDGET in this file and say why in the pull request"
    )


def test_no_module_imports_one_that_imports_it():
    imports = {name: {module_of(target) for target in imported(tree).values()} for name, tree in MODULES.items()}
    try:
        graphlib.TopologicalSorter({name: found - {None, name} for name, found in imports.items()}).prepare()
    except graphlib.CycleError as e:
        pytest.fail(f"modules that import each other in a circle: {' → '.join(reversed(e.args[1]))}")


def test_no_chain_of_calls_is_deeper_than_the_limit():
    calls = calls_of_each_function()

    def deepest_from(function: str, above: tuple[str, ...] = ()) -> tuple[str, ...]:
        chain = (*above, function)
        return max([chain, *(deepest_from(x, chain) for x in calls[function] if x not in chain)], key=len)

    deepest = max(map(deepest_from, calls), key=len)
    assert len(deepest) <= DEEPEST, f"{len(deepest)} functions deep, over {DEEPEST}: {' → '.join(deepest)}"


# ---------- reading the code ----------


def imported(tree: ast.Module) -> dict[str, str]:
    """Return each name a module imports, anywhere in it, with what it names in full."""
    names = {}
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
    """Return each function of nayose/ and deploy/, by its full name, with those of them it calls, or hands to a call.

    A method is found where it is called on self, and a class's __init__ where the class is called. A call on any other
    object (engine.run) isn't followed: what it reaches is behind that object's own few names.
    """
    functions = {}
    for module, tree in MODULES.items():
        if module.startswith(("nayose", "deploy")) and module not in CHECKS:
            functions |= {f"{module}.{f.name}": (module, f) for f in tree.body if isinstance(f, ast.FunctionDef)}
            for c in (c for c in tree.body if isinstance(c, ast.ClassDef)):
                name = f"{module}.{c.name}"
                functions |= {f"{name}.{f.name}": (name, f) for f in c.body if isinstance(f, ast.FunctionDef)}
    calls = {}
    for function, (owner, code) in functions.items():
        module = module_of(owner)
        names = imported(MODULES[module]) | {"self": owner}
        own = {x.arg for x in ast.walk(code) if isinstance(x, ast.arg)} - {"self"}
        own |= {x.id for x in ast.walk(code) if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store)}
        calls[function] = set()
        for call in (x for x in ast.walk(code) if isinstance(x, ast.Call)):
            registers = ast.unparse(call.func).endswith("create_function")  # for the SQL to call
            handed = [] if registers else [*call.args, *(k.value for k in call.keywords)]
            for part in [call.func, *handed]:
                first, _, rest = ast.unparse(part).partition(".")
                if first in own:  # a value of the function's own, named as a function elsewhere
                    continue
                named = f"{names.get(first, f'{module}.{first}')}.{rest}".rstrip(".")
                calls[function] |= {named, f"{named}.__init__"} & functions.keys() - {function}
    return calls
