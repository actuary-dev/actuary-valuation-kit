"""What the agent package uses of the engine still exists, with the arguments it passes.

The agent package is released from its own folder and installs the engine as a wheel, so a
change to either side can break the other without failing that side's own tests. These checks
read the agent's source without importing it, so they run in the engine's environment too.
"""

import ast
import inspect
from collections.abc import Iterator
from pathlib import Path

import pytest

import avk.api
import avk.testing.parity

REPOSITORY = Path(__file__).resolve().parents[2]
AGENT = REPOSITORY / "agentic" / "src" / "avk_agents"
MODULES = {"avk.api": avk.api, "avk.testing.parity": avk.testing.parity}


def _uses(tree: ast.Module) -> tuple[dict[str, tuple[str, str]], dict[str, str]]:
    """Local names bound to an engine name, and local names bound to an engine module."""
    names: dict[str, tuple[str, str]] = {}
    modules: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in MODULES:
            for alias in node.names:
                names[alias.asname or alias.name] = (node.module, alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in MODULES:
                    modules[alias.asname or alias.name] = alias.name
    return names, modules


def _engine_name(
    node: ast.expr, names: dict[str, tuple[str, str]], modules: dict[str, str]
) -> tuple[str, str] | None:
    """The engine module and name an expression refers to, if it refers to one."""
    if isinstance(node, ast.Name):
        return names.get(node.id)
    if isinstance(node, ast.Attribute) and ast.unparse(node.value) in modules:
        return modules[ast.unparse(node.value)], node.attr
    return None


def _references() -> Iterator[tuple[str, str, str, ast.Call | None]]:
    for path in sorted(AGENT.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names, modules = _uses(tree)
        where = path.relative_to(AGENT).as_posix()
        for module, name in names.values():
            yield where, module, name, None
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                found = _engine_name(node, names, modules)
                if found is not None:
                    yield f"{where}:{node.lineno}", *found, None
            elif isinstance(node, ast.Call):
                found = _engine_name(node.func, names, modules)
                if found is not None:
                    yield f"{where}:{node.lineno}", *found, node


@pytest.fixture(scope="module")
def references() -> list[tuple[str, str, str, ast.Call | None]]:
    found = list(_references())
    assert {name for _, _, name, _ in found} >= {"submit_job", "job_result", "check"}
    return found


def test_every_engine_name_the_agents_use_exists(references):
    missing = {
        f"{where} uses {module}.{name}"
        for where, module, name, _ in references
        if not hasattr(MODULES[module], name)
    }
    assert not missing


def test_every_engine_call_the_agents_make_binds(references):
    problems = []
    for where, module, name, call in references:
        target = getattr(MODULES[module], name, None)
        if call is None or not callable(target):
            continue
        if any(isinstance(arg, ast.Starred) for arg in call.args) or any(
            keyword.arg is None for keyword in call.keywords
        ):
            continue  # the arguments are only known at run time
        keywords = {str(keyword.arg): None for keyword in call.keywords}
        try:
            inspect.signature(target).bind(*call.args, **keywords)
        except TypeError as error:
            problems.append(f"{where} calls {module}.{name}: {error}")
    assert not problems


def test_the_scan_sees_aliases_attributes_and_wrong_arguments():
    tree = ast.parse(
        "import avk.api\nfrom avk.api import submit_job as go\n"
        "go('x', stroe=1)\navk.api.nothing()\n"
    )
    names, modules = _uses(tree)
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    assert [_engine_name(call.func, names, modules) for call in calls] == [
        ("avk.api", "submit_job"),
        ("avk.api", "nothing"),
    ]
    with pytest.raises(TypeError, match="stroe"):
        inspect.signature(avk.api.submit_job).bind("x", stroe=1)
