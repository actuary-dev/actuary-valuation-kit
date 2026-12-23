"""One model as plain, sorted facts that do not depend on layout, comments or folders."""

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, packages_distributions, version

from avk.assumptions.context import AssumptionBinding
from avk.model.compiler.explain import render
from avk.model.compiler.manifest import bound
from avk.model.ir import Col, Lookup, Node, Param, Quantity, RunParam, transform, walk
from avk.model.lang import AxisRule, Component, Product
from avk.model.manifest import table_bindings
from avk.products.registry import ProductFactory
from avk.runs.compile import product_ir

_LANGUAGE = "avk.model.lang"
_OWN = ("avk", "actuary-valuation-kit")  # module and package
_RUN_TYPES = ("Valuation", "StressCapital", "IFRS17")

type Key = tuple[str, str]  # column and basis


@dataclass(frozen=True)
class ModelIdentity:
    """What was compared: enough to tell later whether it is still the same model."""

    code: str
    model: str  # the class that composes the formulas
    package: str
    version: str
    definition_sha256: str


@dataclass(frozen=True)
class Formula:
    """One column on one basis."""

    owner: str
    text: str
    doc: str
    columns: frozenset[Key]  # the columns it reads
    inputs: frozenset[tuple[str, str]]  # the inputs it reads: group and name


@dataclass(frozen=True)
class Model:
    identity: ModelIdentity
    bases: tuple[str, ...]
    formulas: Mapping[Key, Formula]
    items: Mapping[str, Mapping[str, str]]  # group -> name -> description


_GROUPS = {
    "tables": "table",
    "curves": "table",
    "scen_vars": "scenario variable",
    "policy_schedules": "policy schedule",
    "run_params": "run parameter",
}


def _name(cls: type) -> str:
    return f"{cls.__module__}.{cls.__qualname__}"


def _package(cls: type) -> tuple[str, str]:
    """The installed package a class comes from, and its version."""
    top = cls.__module__.partition(".")[0]
    known = [_OWN[1]] if top == _OWN[0] else sorted(set(packages_distributions().get(top, ())))
    for name in known:
        try:
            return name, version(name)
        except PackageNotFoundError:
            continue
    return top, "not an installed package"


def _on(node: Node, basis: str) -> Node:
    """The formula as read on one basis: a column of the same basis needs no basis name. A
    column called `t` is written `t(t)`: the text would else read as the month."""

    def change(item: Node) -> Node:
        if isinstance(item, Col) and item.basis in (None, basis):
            name = "t(t)" if item.name == "t" and item.offset == 0 else item.name
            return Col(name, None, item.offset, item.default)
        return item

    return transform(node, change)


def _reads(node: Node, basis: str) -> tuple[frozenset[Key], frozenset[tuple[str, str]]]:
    columns, inputs = set(), set()
    for item in walk(node):
        if isinstance(item, Col):
            columns.add((item.name, item.basis or basis))
        elif isinstance(item, Lookup):
            inputs.add((_GROUPS[item.kind], item.name))
        elif isinstance(item, Param):
            inputs.add(("parameter", item.name))
        elif isinstance(item, RunParam):
            inputs.add(("run parameter", item.name))
    return frozenset(columns), frozenset(inputs)


def _formulas(quantities: Iterable[Quantity], bases: tuple[str, ...]) -> dict[Key, Formula]:
    found = {}
    for quantity in quantities:
        if quantity.kind == "binding":
            continue
        for basis in (quantity.basis,) if quantity.basis is not None else bases:
            columns, inputs = _reads(quantity.expr, basis)
            found[quantity.name, basis] = Formula(
                quantity.owner,
                render(_on(quantity.expr, basis)),
                " ".join(quantity.doc.split()),
                columns,
                inputs,
            )
    return found


def _axis(rule: AxisRule) -> str:
    rules = (("below", rule.below), ("above", rule.above), ("unknown", rule.unknown))
    return f"{rule.field} ({rule.kind}; " + ", ".join(f"{k} {v}" for k, v in rules if v) + ")"


def _source(binding: AssumptionBinding) -> str:
    optional = (
        f", optional {', '.join(binding.optional_columns)}" if binding.optional_columns else ""
    )
    layout = f", format {binding.format_name}" if binding.format_name else ""
    return (
        f"{binding.model.__name__} {binding.kind} in {binding.units}, columns "
        f"{', '.join(binding.columns) or 'any'}{optional}{layout}; below {binding.below}, above "
        f"{binding.above}, unknown {binding.unknown}"
    )


def _tables(factory: ProductFactory, definition: type[Product]) -> dict[str, str]:
    """Every assumption table: how the formulas look values up, and how the file is read."""
    lookups = {
        name: f"value {binding.value or 'by column'}, by "
        + (", ".join(_axis(rule) for rule in binding.axes) or "month")
        for name, binding in table_bindings(definition).items()
    }
    sources = {
        binding.logical_name: _source(binding)
        for binding in factory.assumption_spec().tables.values()
    }
    return {
        name: "; ".join(text for text in (lookups.get(name), sources.get(name)) if text)
        for name in {*lookups, *sources}
    }


def _outputs(factory: ProductFactory) -> dict[str, str]:
    found = {}
    for run_type in _RUN_TYPES:
        schema = factory.output_schema(run_type)
        ratios = factory.aggregate_ratios(schema)
        for name, column, basis in schema.entries:
            told = column if basis is None else f"{column} on {basis}"
            if name in ratios:
                numerator, denominator, on, sign = ratios[name]
                told += f"; for the book {sign:+g} x {numerator} / {denominator} on {on}"
            found[f"{run_type}: {name}"] = told
        for name, column, basis, step in schema.seriatim:
            found[f"{run_type}, by policy: {name}"] = (
                f"{column}{'' if basis is None else f' on {basis}'} at step {step}"
            )
    return found


def _modes(factory: ProductFactory) -> dict[str, str]:
    if factory.capabilities is None:
        return {"not declared": "the product's own checks decide"}
    return {name: f"bases {', '.join(bases)}" for name, bases in factory.capabilities.modes.items()}


def _digest(
    bases: tuple[str, ...],
    formulas: Mapping[Key, Formula],
    items: Mapping[str, Mapping[str, str]],
) -> str:
    """Of every formula, input and output, whatever the order they are written in."""
    facts = {
        "bases": bases,
        "formulas": {f"{name}@{basis}": found.text for (name, basis), found in formulas.items()},
        "items": items,
    }
    return hashlib.sha256(json.dumps(facts, sort_keys=True).encode("utf-8")).hexdigest()


def describe(factory: ProductFactory) -> Model:
    """Compile the definition of a product and list everything a reviewer can compare."""
    definition = factory.definition()
    ir = product_ir(definition)
    declared = bound(ir)
    package, number = _package(definition)
    items = {
        "component": {
            _name(cls): ""
            for cls in definition.__mro__
            if issubclass(cls, Component) and cls.__module__ != _LANGUAGE
        },
        "table": _tables(factory, definition),
        "parameter": dict.fromkeys(declared.params, ""),
        "run parameter": dict.fromkeys(declared.run_params, ""),
        "scenario variable": dict.fromkeys(declared.scen_vars, ""),
        "policy schedule": dict.fromkeys(declared.policy_schedules, ""),
        "policy field": dict.fromkeys(declared.fields, ""),
        "policy table": {
            factory.policy_table: "policies",
            **dict.fromkeys(factory.companion_tables, "companion"),
            **dict.fromkeys(factory.optional_companion_tables, "optional companion"),
        },
        "output": _outputs(factory),
        "run mode": _modes(factory),
        "shock": dict.fromkeys(factory.usable_shocks, ""),
    }
    formulas = _formulas(ir.quantities, ir.bases)
    return Model(
        ModelIdentity(
            factory.code, _name(definition), package, number, _digest(ir.bases, formulas, items)
        ),
        ir.bases,
        formulas,
        items,
    )
