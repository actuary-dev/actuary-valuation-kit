"""What the code of a product package may contain, read from its syntax tree.

Three kinds of file, each with its own imports:

- formula files (every file of the package except `factory.py`): the authoring API and other
  formula modules, exactly as the engine's own formula files;
- `factory.py`: the definition layer that every product factory uses, numpy and polars;
- `checks/independent.py`: a few standard-library modules, and nothing of AVK, so that the
  second calculation cannot share code with the first.

Files, processes, the network, dynamic code and private attributes are out of reach in all
three. The rules keep honest code honest and make it easy to review; the process that runs the
code is limited as well (`avk.extend.guard`).
"""

import ast
from dataclasses import dataclass

from avk.extend.packages import Package

FORMULAS = ("avk.model.lang", "avk.products.common")
FACTORY = (
    "avk.assumptions.context",
    "avk.assumptions.models",
    "avk.extend.added_basis",
    "avk.extend.own_columns",
    "avk.inputs.policies",
    "avk.inputs.validation",
    "avk.model.data",
    "avk.model.manifest",
    "avk.outputs.names",
    "avk.outputs.schema",
    "avk.products",
    "avk.runtime.errors",
    "collections.abc",
    "dataclasses",
    "datetime",
    "math",
    "numpy",
    "numpy.typing",
    "polars",
    "typing",
)
INDEPENDENT = (
    "bisect",
    "collections",
    "collections.abc",
    "dataclasses",
    "datetime",
    "decimal",
    "fractions",
    "functools",
    "itertools",
    "math",
    "typing",
)
FORBIDDEN_NAMES = frozenset(
    "__builtins__ __import__ __loader__ __spec__ breakpoint compile delattr dir eval exec exit "
    "getattr globals help input locals memoryview open quit setattr vars".split()
)
# Attributes that lead from an allowed module to files, processes or other modules.
FORBIDDEN_ATTRIBUTES = frozenset(
    "builtins ctypes ctypeslib deserialize dump dumps entry_points f2py fromfile genfromtxt "
    "importlib io lib load loadtxt memmap open os pickle plugins read_text read_bytes save "
    "savetxt savez savez_compressed serialize show_versions subprocess sys testing tofile "
    "unlink write_text write_bytes".split()
)
FORBIDDEN_STARTS = ("read_", "scan_", "sink_", "write_")
# polars and numpy names that only build or convert values
ALLOWED_DUNDERS = frozenset({"__init__", "__post_init__"})


@dataclass(frozen=True)
class Breach:
    """One line that breaks a rule, in words for the person who fixes it."""

    file: str
    line: int
    told: str

    def __str__(self) -> str:
        return f"{self.file}:{self.line}: {self.told}"


def package_breaches(package: Package) -> list[Breach]:
    """Every breach in the package's own code."""
    found: list[Breach] = []
    for name, data in package.sources.items():
        if not name.endswith(".py"):
            continue
        factory = name == f"src/{package.module}/factory.py"
        found += breaches(name, data, "factory" if factory else "formulas", package.module)
    return found


def _allowed(module: str, kind: str, own: str) -> bool:
    if kind == "independent":
        return module in INDEPENDENT
    if module == own or module.startswith(own + "."):
        return kind == "factory" or not module.endswith(".factory")
    if kind == "factory":
        return module in FACTORY or module.startswith("avk.products.")
    if module.startswith("avk.products."):
        # The engine's own rule: a formula file reads formula files, never a definition layer.
        definition = {"factory", "preparation", "validation", "bindings", "output_columns"}
        product_file = module.count(".") >= 3 and module.rpartition(".")[2] not in definition
        return product_file or module.startswith(FORMULAS[1] + ".")
    return module == FORMULAS[0]


def breaches(file: str, data: bytes, kind: str, own: str = "") -> list[Breach]:
    """The breaches of one file. `kind` is formulas, factory or independent."""
    try:
        tree = ast.parse(data, filename=file)
    except (SyntaxError, ValueError) as error:
        return [Breach(file, getattr(error, "lineno", None) or 1, f"not valid Python: {error}")]
    found: list[Breach] = []

    def refuse(node: ast.AST, told: str) -> None:
        found.append(Breach(file, getattr(node, "lineno", 1), told))

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if not _allowed(alias.name, kind, own):
                    refuse(node, f"import {alias.name} is not allowed in {_kind(kind)}")
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                module = ".".join(part for part in (own, module) if part)
                if node.level > 1:
                    refuse(node, "write imports from the package's own top folder")
            if not _allowed(module, kind, own):
                refuse(node, f"import from {module} is not allowed in {_kind(kind)}")
            for alias in node.names:
                if alias.name == "*":
                    refuse(node, "import each name; * hides where a name comes from")
                elif _hidden(alias.name) or _reaches_out(alias.name):
                    refuse(node, f"{alias.name} is not available to a product package")
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
            refuse(node, f"{node.id} is not available to a product package")
        elif isinstance(node, ast.Attribute):
            if _hidden(node.attr) or _reaches_out(node.attr):
                refuse(node, f".{node.attr} is not available to a product package")
            elif isinstance(node.ctx, ast.Store | ast.Del) and not (
                isinstance(node.value, ast.Name) and node.value.id == "self"
            ):
                refuse(node, "a package may not change an object of another module")
        elif isinstance(node, ast.Global | ast.AsyncFunctionDef | ast.Await):
            refuse(node, "global statements and asynchronous code are not used in products")
        elif isinstance(node, ast.FunctionDef) and _hidden(node.name):
            refuse(node, f"a package may not define {node.name}")
        elif kind != "formulas" and isinstance(node, ast.Constant):
            if isinstance(node.value, str) and "__" in node.value and "{" in node.value:
                refuse(node, "a format text may not reach private attributes")
    if kind == "formulas":
        for item in tree.body:
            if not isinstance(
                item, ast.Import | ast.ImportFrom | ast.ClassDef | ast.Assign | ast.AnnAssign
            ) and not (isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant)):
                refuse(item, "a formula file holds imports, constants and classes only")
    return sorted(found, key=lambda item: item.line)


def _hidden(name: str) -> bool:
    return name.startswith("__") and name.endswith("__") and name not in ALLOWED_DUNDERS


def _reaches_out(name: str) -> bool:
    return name in FORBIDDEN_ATTRIBUTES or name.startswith(FORBIDDEN_STARTS)


def _kind(kind: str) -> str:
    return {
        "formulas": "a formula file",
        "factory": "factory.py",
        "independent": "the independent calculation",
    }[kind]
