"""Make a product package from an existing product, ready to change.

The package starts as an exact copy in behaviour: the product's own composition under a new
code, with a small invented example book and every input table it reads.
"""

import inspect
import json
import re
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import polars as pl

from avk.extend import bases as described
from avk.extend import column_file
from avk.extend.own_columns import PolicyColumn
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
    "US_UNIVERSAL_LIFE",
    "UNIT_LINKED",
    "PARTICIPATING",
    "CREDIT_LIFE",
    "ACCIDENTAL_DEATH_RIDER",
    "CRITICAL_ILLNESS_RIDER",
    "DISABILITY_RIDER",
)
POLICIES = 6
LABEL = "Product Code"  # some policy tables name the product on every row

FORMULAS = '''"""{name}: {base_label} with changes."""

{formula_imports}


class {class_name}({parts}):
    """{name}."""

    CODE = "{code}"
    LABEL = "{name}"
{fields}{held}'''

FACTORY = '''"""What a run needs to know about {name}; the rest is inherited."""

{imports}


class {class_name}Factory({factory_parts}):
    code = "{code}"
    definition_class = {class_name}
{own_columns}{added}{capabilities}'''

CAPABILITIES = """    capabilities = Capabilities(
        {{
{modes}
        }},
        bases={bases},
        note="a package runs {supported}",
    )
"""

ADDED = """    added_basis = AddedBasis(
        "{key}",
        parameters={{
{parameters}
        }},
        net_premium={net},{more}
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
    basis: str | Path | None = None,
    columns: Sequence[PolicyColumn] = (),
    policies: int = POLICIES,
) -> Path:
    """Write `<workspace>/extensions/<slug>/` and return its folder. `basis` is a file that
    describes a reserving basis to add (`avk.extend.bases`), and `columns` are columns to add to
    its policy file (`avk.extend.column_file`)."""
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
    column_file.refuse_taken(columns, base)
    if folder.exists():
        raise ConfigError(f"{folder} exists already. Choose another name")

    added = None if basis is None else described.read_basis(basis, base)
    basis_source = "" if added is None else described.formulas(added, base)

    definition, kind = factory.definition(), type(factory)
    class_name = "".join(part.capitalize() for part in re.split(r"[-_]", slug))
    layers = tuple(definition.BASES)
    declared = factory.capabilities is None
    imports = [f"from {kind.__module__} import {kind.__name__}"]
    if declared:
        imports.append("from avk.products.capabilities import Capabilities")
    formula_imports = [f"from {definition.__module__} import {definition.__name__}"]
    own_part = ""
    if added is not None:
        imports.append("from avk.extend.added_basis import AddedBasis, WithAddedBasis")
        own_part = described.class_name(added)
        formula_imports.append(f"from {module_name(slug)}.{added.key}_basis import {own_part}")
        if added.held:
            formula_imports.insert(0, "from avk.model.lang import override")
    if columns:
        imports.append("from avk.extend.own_columns import PolicyColumn, WithOwnColumns")
    imports.sort()
    own = f"from {module_name(slug)}.formulas import {class_name}"
    values = {
        "name": name,
        "code": code,
        "class_name": class_name,
        "base_label": definition.LABEL,
        "formula_imports": "\n".join(formula_imports),
        "parts": ", ".join(filter(None, (own_part, definition.__name__))),
        "held": described.held_formulas(added) if added is not None and added.held else "",
        "fields": _named(definition.__name__, columns),
        "own_columns": column_file.source(columns) if columns else "",
        "factory_parts": ("WithOwnColumns, " if columns else "")
        + ("WithAddedBasis, " if added is not None else "")
        + kind.__name__,
        "added": _added(added, base) if added is not None else "",
        "imports": "\n".join([*imports, own]),
        "capabilities": _capabilities(layers, base) if declared else "",
    }
    root = folder / "src" / module_name(slug)
    _write(root / "__init__.py", f'"""{name}."""\n')
    _write(root / "formulas.py", FORMULAS.format(**values))
    _write(root / "factory.py", FACTORY.format(**values))
    if added is not None and basis is not None:
        _write(root / f"{added.key}_basis.py", basis_source)
        _write(folder / "basis.toml", Path(basis).read_text(encoding="utf-8"))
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
    write_example(folder, factory, code, policies, columns)
    (folder / "checks").mkdir()
    return folder


def write_example(
    folder: Path,
    factory: ProductFactory,
    code: str,
    policies: int,
    columns: Sequence[PolicyColumn] = (),
) -> None:
    """An invented book of the original product with only the tables that it reads."""
    from avk.demo.generate import generate

    example = folder / "example"
    with tempfile.TemporaryDirectory() as temporary:
        run_file = generate(Path(temporary), factory.code, policies, 7)
        settings: dict[str, Any] = json.loads(run_file.read_text(encoding="utf-8"))
        inputs = settings["Inputs"]["Replace"]
        spec = factory.assumption_spec()
        wanted = {factory.policy_table, "product_parameters", *factory.companion_tables}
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
            if LABEL in table.columns:
                table = table.with_columns(pl.lit(code).alias(LABEL))
            if name == factory.policy_table:
                table = column_file.fill(table, columns)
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


def for_product(settings: dict[str, Any], book: Path, code: str, target: Path) -> dict[str, Any]:
    """The run settings of `book` for another product on the same policies. A table that names
    the product on its rows is copied to `target` with the other code."""
    tables = dict(settings["Inputs"]["Replace"])
    for name, place in tables.items():
        source = book / place["Path"]
        table = pl.read_csv(source, infer_schema=False)
        if LABEL in table.columns:
            copy = target / f"{source.stem}-{code.lower()}.csv"
            _write(copy, table.with_columns(pl.lit(code).alias(LABEL)).write_csv())
            within = copy.is_relative_to(book)
            path = copy.relative_to(book).as_posix() if within else str(copy.resolve())
            tables[name] = {**place, "Path": path}
    return {**settings, "Products_to_run": [code], "Inputs": {"Replace": tables}}


def _named(definition: str, columns: Sequence[PolicyColumn]) -> str:
    """The line that lets the formulas read the new columns."""
    if not columns:
        return ""
    names = "".join(f"        {json.dumps(column.field)},\n" for column in columns)
    return f"    FIELDS = (\n        *{definition}.FIELDS,\n{names}    )\n"


def _added(basis: described.Basis, base: str) -> str:
    rows = "\n".join(
        f'            "{name}": {value!r},' for name, value in basis.parameters.items()
    )
    again = described.start_tables(basis, base)
    more = f"\n        tables={json.dumps(again)}," if again else ""
    more += "\n        reinsurance=True," if basis.reinsurance else ""
    more += '\n        lives="in_force_end",' if base == described.ANNUITY else ""
    more += "\n        capital=True," if basis.capital else ""
    return ADDED.format(key=basis.key, parameters=rows, net=basis.net, more=more)


def run_types(base: str) -> str:
    """The runs of a package made from `base`, in words: from term, every run that term has."""
    if base == "TERM":
        return "valuations, cases, stress capital, IFRS 17 and its roll-forward"
    return "valuations and cases"


def _capabilities(layers: tuple[str, ...], base: str) -> str:
    modes = {"Valuation": layers, "Cases": layers}
    if base == "TERM":
        modes |= dict.fromkeys(("StressCapital", "IFRS17", "IFRS17 roll-forward"), ("be",))
    return CAPABILITIES.format(
        modes="\n".join(f'            "{mode}": {_tuple(on)},' for mode, on in modes.items()),
        bases=_tuple(layers),
        supported=run_types(base),
    )


def _tuple(items: tuple[str, ...]) -> str:
    return (
        "(" + ", ".join(json.dumps(item) for item in items) + ("," if len(items) == 1 else "") + ")"
    )


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(inspect.cleandoc(text) + "\n" if path.suffix == ".md" else text,
                    encoding="utf-8", newline="\n")  # fmt: skip
