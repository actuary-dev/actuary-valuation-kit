"""Make a product package from an existing product, ready to change.

The package starts as an exact copy in behaviour: the product's own composition under a new
code, with a small invented example book and every input table it reads.
"""

import inspect
import json
import re
import tempfile
from pathlib import Path
from typing import Any

import polars as pl

from avk.extend.packages import CODE, module_name, package_folder
from avk.products.registry import ProductFactory, ProductRegistry
from avk.runtime.errors import ConfigError

# Products whose factory lets a variant keep the parameters and policy table of the original.
BASES = (
    "TERM",
    "NONPAR_SAVINGS",
    "DEFERRED_ANNUITY",
    "IMMEDIATE_ANNUITY",
    "UNIVERSAL_LIFE",
)
POLICIES = 6

FORMULAS = '''"""{name}: {base_label} with changes."""

from {formula_module} import {base_class}


class {class_name}({base_class}):
    """{name}."""

    CODE = "{code}"
    LABEL = "{name}"
'''

FACTORY = '''"""What a run needs to know about {name}; everything else is inherited."""

{imports}


class {class_name}Factory({base_factory}):
    code = "{code}"
    definition_class = {class_name}
{capabilities}'''

CAPABILITIES = """    capabilities = Capabilities(
        {{"Valuation": {bases}, "Cases": {bases}}},
        bases={bases},
        note="a product package supports valuations and cases",
    )
"""

PYPROJECT = """[build-system]
requires = ["uv_build>=0.12,<0.13"]
build-backend = "uv_build"

[project]
name = "avk-ext-{slug}"
version = "0.1.0"
description = {description}
requires-python = ">=3.13"
dependencies = []

[project.entry-points."avk.products"]
{entry} = "{module}.factory:{class_name}Factory"

[tool.avk]
name = {name}
code = "{code}"
base = "{base}"
"""


def base_factory(code: str) -> ProductFactory:
    if code not in BASES:
        raise ConfigError(f"A package cannot be built on {code} yet. Use one of {', '.join(BASES)}")
    return ProductRegistry.default(extensions=False).for_code(code)


def new_package(
    workspace: str | Path,
    slug: str,
    base: str,
    *,
    name: str | None = None,
    code: str | None = None,
    policies: int = POLICIES,
) -> Path:
    """Write `<workspace>/extensions/<slug>/` and return its folder."""
    folder = package_folder(workspace, slug)
    code = code or slug.replace("-", "_").upper()
    name = " ".join((name or slug.replace("-", " ").capitalize()).split())
    factory = base_factory(base)
    if not CODE.fullmatch(code):
        raise ConfigError(f"{code!r} is not a product code. Use capitals, digits and _")
    if code in ProductRegistry.default(extensions=False).codes():
        raise ConfigError(f"{code} is already the code of a product. Choose another")
    if '"' in name or "\\" in name or "{" in name:
        raise ConfigError("A product name holds no quotation marks, braces or backslashes")
    if folder.exists():
        raise ConfigError(f"{folder} exists already. Choose another name")

    definition, kind = factory.definition(), type(factory)
    class_name = "".join(part.capitalize() for part in re.split(r"[-_]", slug))
    bases = tuple(definition.BASES)
    declared = factory.capabilities is None
    imports = [f"from {kind.__module__} import {kind.__name__}"]
    if declared:
        imports.append("from avk.products.capabilities import Capabilities")
    imports.sort()
    own = f"from {module_name(slug)}.formulas import {class_name}"
    values = {
        "name": name,
        "code": code,
        "class_name": class_name,
        "base_label": definition.LABEL,
        "formula_module": definition.__module__,
        "base_class": definition.__name__,
        "base_factory": kind.__name__,
        "imports": "\n".join([*imports, own]),
        "capabilities": CAPABILITIES.format(bases=_tuple(bases)) if declared else "",
    }
    root = folder / "src" / module_name(slug)
    _write(root / "__init__.py", f'"""{name}."""\n')
    _write(root / "formulas.py", FORMULAS.format(**values))
    _write(root / "factory.py", FACTORY.format(**values))
    _write(
        folder / "pyproject.toml",
        PYPROJECT.format(
            slug=slug,
            entry=slug.replace("-", "_"),
            module=module_name(slug),
            class_name=class_name,
            code=code,
            base=base,
            name=json.dumps(name),
            description=json.dumps(name),
        ),
    )
    _write(folder / ".gitignore", ".build/\n__pycache__/\n")
    write_example(folder, factory, code, policies)
    (folder / "checks").mkdir()
    return folder


def write_example(folder: Path, factory: ProductFactory, code: str, policies: int) -> None:
    """An invented book of the original product with only the tables that it reads."""
    from avk.demo.generate import generate

    example = folder / "example"
    with tempfile.TemporaryDirectory() as temporary:
        run_file = generate(Path(temporary), factory.code, policies, 7)
        settings: dict[str, Any] = json.loads(run_file.read_text(encoding="utf-8"))
        inputs = settings["Inputs"]["Replace"]
        spec = factory.assumption_spec()
        wanted = {factory.policy_table, "product_parameters"}
        wanted |= {binding.logical_name or name for name, binding in spec.tables.items()}
        kept: dict[str, Any] = {}
        for name, place in inputs.items():
            if name not in wanted:
                continue
            place = place if isinstance(place, dict) else {"Path": place}
            source = Path(place["Path"])
            table = pl.read_csv(source, infer_schema=False)
            if name == "product_parameters":
                table = table.filter(pl.col("product") == spec.parameter_column)
            target = "policies.csv" if name == factory.policy_table else f"basis/{source.name}"
            _write(example / target, table.write_csv(line_terminator="\n"))
            kept[name] = {**place, "Path": target}
    settings.update(
        Products_to_run=[code],
        Output_path="../.build/output",
        Output_seriatim_cf_flag=1,
        Inputs={"Replace": kept},
    )
    _write(example / "run.json", json.dumps(settings, indent=2) + "\n")


def _tuple(items: tuple[str, ...]) -> str:
    return (
        "(" + ", ".join(json.dumps(item) for item in items) + ("," if len(items) == 1 else "") + ")"
    )


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(inspect.cleandoc(text) + "\n" if path.suffix == ".md" else text,
                    encoding="utf-8", newline="\n")  # fmt: skip
