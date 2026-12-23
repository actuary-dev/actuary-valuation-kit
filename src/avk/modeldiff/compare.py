"""The differences between two models, in an order that depends on their names only."""

import json
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from typing import Literal

from avk.modeldiff.model import Formula, Key, Model, ModelIdentity, describe
from avk.products.registry import ProductFactory, ProductRegistry

SCHEMA = "avk.model-comparison/1"
type Kind = Literal["added", "removed", "changed"]
_WORDS = {"added": "Added", "removed": "Removed", "changed": "Replaced"}
_TITLES = {
    "component": "Components",
    "table": "Assumption tables",
    "parameter": "Product parameters",
    "run parameter": "Run parameters",
    "scenario variable": "Scenario variables",
    "policy schedule": "Policy schedules",
    "policy field": "Policy fields that formulas read",
    "policy table": "Policy tables",
    "output": "Output columns",
    "run mode": "Run modes",
    "shock": "Shocks",
}


@dataclass(frozen=True)
class FormulaText:
    owner: str  # the component that defines it
    formula: str  # normalised: no layout, no comments
    documentation: str


@dataclass(frozen=True)
class FormulaChange:
    column: str
    bases: tuple[str, ...]
    kind: Kind
    before: FormulaText | None
    after: FormulaText | None


@dataclass(frozen=True)
class Affected:
    """A formula that is the same but reads, directly or not, something that is not."""

    column: str
    bases: tuple[str, ...]
    reads: tuple[str, ...]  # what it reads itself that changed or is affected


@dataclass(frozen=True)
class ItemChange:
    group: str
    name: str
    kind: Kind
    before: str
    after: str


@dataclass(frozen=True)
class ModelComparison:
    template: ModelIdentity
    extension: ModelIdentity
    formulas: tuple[FormulaChange, ...]
    affected: tuple[Affected, ...]
    items: tuple[ItemChange, ...]

    @property
    def same(self) -> bool:
        return not (self.formulas or self.affected or self.items)

    def json(self) -> str:
        """The same models give the same text. It is ASCII, so no console can change a byte."""
        record = {"schema": SCHEMA, "same": self.same, **asdict(self)}
        return json.dumps(record, indent=2) + "\n"

    def report(self) -> str:
        return _report(self)


def _text(formula: Formula | None) -> FormulaText | None:
    return None if formula is None else FormulaText(formula.owner, formula.text, formula.doc)


def _joined[T](
    found: Mapping[Key, T], bases: Iterable[str]
) -> list[tuple[str, tuple[str, ...], T]]:
    """One entry for the bases of a column on which the same thing is true."""
    order = {basis: at for at, basis in enumerate(bases)}
    groups: dict[tuple[str, T], list[str]] = {}
    for (column, basis), value in found.items():
        groups.setdefault((column, value), []).append(basis)
    joined = [
        (column, tuple(sorted(names, key=lambda name: (order.get(name, len(order)), name))), value)
        for (column, value), names in groups.items()
    ]
    return sorted(joined, key=lambda item: (item[0], item[1]))


def _formula_changes(
    a: Model, b: Model
) -> dict[Key, tuple[Kind, FormulaText | None, FormulaText | None]]:
    found: dict[Key, tuple[Kind, FormulaText | None, FormulaText | None]] = {}
    for key in {*a.formulas, *b.formulas}:
        before, after = a.formulas.get(key), b.formulas.get(key)
        if before is not None and after is not None and before.text == after.text:
            continue
        kind: Kind = "added" if before is None else "removed" if after is None else "changed"
        found[key] = (kind, _text(before), _text(after))
    return found


def _item_changes(a: Model, b: Model) -> list[ItemChange]:
    found = []
    for group in _TITLES:
        before, after = a.items[group], b.items[group]
        for name in sorted({*before, *after}):
            old, new = before.get(name), after.get(name)
            if old != new:
                kind: Kind = "added" if old is None else "removed" if new is None else "changed"
                found.append(ItemChange(group, name, kind, old or "", new or ""))
    return found


def _affected(
    model: Model, changed: Iterable[Key], items: Iterable[ItemChange]
) -> dict[Key, tuple[str, ...]]:
    """Follow the changes through every formula that reads them, until nothing is added."""
    direct = set(changed)
    inputs = {(item.group, item.name) for item in items}
    readers: dict[Key, list[Key]] = {}
    for key, formula in model.formulas.items():
        for column in formula.columns:
            readers.setdefault(column, []).append(key)
    touched = {
        key
        for key, formula in model.formulas.items()
        if key not in direct and formula.inputs & inputs
    }
    waiting = [*direct, *touched]
    while waiting:
        for reader in readers.get(waiting.pop(), ()):
            if reader not in touched and reader not in direct:
                touched.add(reader)
                waiting.append(reader)
    found = {}
    for key in touched:
        formula = model.formulas[key]
        columns = {
            name if basis == key[1] else f"{name} on {basis}"
            for name, basis in formula.columns
            if (name, basis) in direct | touched and (name, basis) != key
        }
        changed_inputs = {f"{group} {name}" for group, name in formula.inputs & inputs}
        found[key] = tuple(sorted(columns | changed_inputs))
    return found


def _factory(product: str | ProductFactory) -> ProductFactory:
    if isinstance(product, ProductFactory):
        return product
    return ProductRegistry.default().for_code(product)


def compare_models(
    template: str | ProductFactory, extension: str | ProductFactory
) -> ModelComparison:
    """What `extension` adds, replaces and removes against `template`.

    Name registered products by their code, or pass factories. Layout, comments and
    documentation are no change of a formula, and neither is the class that defines it.
    """
    a = describe(_factory(template))
    b = describe(_factory(extension))
    bases = tuple(dict.fromkeys((*a.bases, *b.bases)))
    changes, items = _formula_changes(a, b), _item_changes(a, b)
    return ModelComparison(
        a.identity,
        b.identity,
        tuple(
            FormulaChange(column, names, kind, before, after)
            for column, names, (kind, before, after) in _joined(changes, bases)
        ),
        tuple(
            Affected(column, names, reads)
            for column, names, reads in _joined(_affected(b, changes, items), bases)
        ),
        tuple(items),
    )


def _identity(label: str, model: ModelIdentity) -> list[str]:
    return [
        f"{label}: {model.code}, {model.model}",
        f"  {model.package} {model.version}, definition {model.definition_sha256}",
    ]


def _side(label: str, text: FormulaText | None) -> list[str]:
    if text is None:
        return []
    documentation = [f"    {text.documentation}"] if text.documentation else []
    return [f"  {label} ({text.owner})", *documentation, f"    = {text.formula}"]


def _report(found: ModelComparison) -> str:
    lines = [*_identity("Template", found.template), *_identity("Extension", found.extension), ""]
    if found.same:
        return "\n".join([*lines, "No difference."]) + "\n"
    counts = {kind: sum(item.kind == kind for item in found.formulas) for kind in _WORDS}
    lines.append(
        f"Formulas: {counts['added']} added, {counts['changed']} replaced, "
        f"{counts['removed']} removed, {len(found.affected)} affected. "
        f"Other changes: {len(found.items)}."
    )
    for kind, title in _WORDS.items():
        for item in found.formulas:
            if item.kind == kind:
                lines += ["", f"{title}: {item.column} [{', '.join(item.bases)}]"]
                lines += _side("template", item.before) + _side("extension", item.after)
    for group, title in _TITLES.items():
        changed = [item for item in found.items if item.group == group]
        if changed:
            lines += ["", title]
        for change in changed:
            lines.append(f"  {change.kind}: {change.name}")
            if change.kind == "changed":
                lines += [f"    template:  {change.before}", f"    extension: {change.after}"]
    if found.affected:
        lines += ["", "The same formula, but it reads something that changed"]
        lines += [
            f"  {item.column} [{', '.join(item.bases)}] reads {', '.join(item.reads)}"
            for item in found.affected
        ]
    lines += ["", "This list does not say whether a change is right."]
    return "\n".join(lines) + "\n"
