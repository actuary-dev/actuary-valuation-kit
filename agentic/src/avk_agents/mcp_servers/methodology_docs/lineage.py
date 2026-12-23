"""Kernel-identified formula lineage from AVK's public compiler (plan §6.3 and §9)."""

from __future__ import annotations

import re
from collections import deque
from functools import lru_cache
from threading import RLock
from typing import Literal

import avk.api
import polars as pl

from avk_agents.schemas.docs import FormulaDependency, FormulaLineage
from avk_agents.schemas.names import column_name

_HEADER = re.compile(r"^  ([\w]+(?:@[\w]+)?)\s+(?:formula|state)\s+\S")
_NAME = r"[A-Za-z_]\w*(?:[@.]\w+)?"
_TOKEN = re.compile(rf'"[^"]*"|(?<![\w.])(?P<name>{_NAME})(?:\((?:"(?P<resource>[^"]*)")?)?')
_BUILTINS = {"and", "or", "not"}
_RESOURCES: dict[str, Literal["table", "parameter", "run_parameter"]] = {
    "table": "table",
    "policy_schedule": "table",
    "curve": "table",
    "param": "parameter",
    "run_param": "run_parameter",
}


class LineageError(RuntimeError):
    """The installed compiler did not provide its listing or explanation (plan §6.3)."""


@lru_cache(maxsize=1)
def product_codes() -> frozenset[str]:
    """Registered codes only, since the compile API also accepts local Python paths (§6.0)."""
    return frozenset(str(code) for code in avk.api.capabilities()["Product"].unique())


@lru_cache(maxsize=48)
def dictionary(products: tuple[str, ...], mode: str = "Valuation") -> pl.DataFrame:
    """Reuse public dictionary metadata for column aliases and descriptions (§6.3)."""
    return avk.api.output_dictionary(products, run_type=mode)


def plain_name(column: str) -> str:
    """The engine's plain name of a formula column, `gf_reserve_held@be`, or of an output."""
    name, _, basis = column.partition("@")
    return avk.api.column_label(f"{name}_{basis}" if basis else name)


def _parse(explanation: str) -> dict[str, str]:
    lines = explanation.splitlines()
    formulas = {}
    for header, body in zip(lines, lines[1:], strict=False):
        match = _HEADER.match(header)
        if match and body.startswith("    = "):
            formulas[match[1]] = body.removeprefix("    = ")
    return formulas


def _dependencies(
    label: str,
    formulas: dict[str, str],
    max_depth: int,
) -> tuple[FormulaDependency, ...]:
    queue = deque([(label, 1)])
    seen: set[tuple[str, str]] = set()
    expanded = {label}
    found = []
    while queue:
        current, depth = queue.popleft()
        if depth > max_depth:
            break
        for token in _TOKEN.finditer(formulas[current]):
            name, resource = token.group("name", "resource")
            if name is None or name in _BUILTINS:
                continue
            if name in formulas:
                item = FormulaDependency(
                    name=name,
                    label=plain_name(name),
                    kind="column",
                    expression=formulas[name],
                    depth=depth,
                )
            elif resource is not None and (kind := _RESOURCES.get(name)):
                item = FormulaDependency(
                    name=resource, label=plain_name(resource), kind=kind, depth=depth
                )
            elif name == "t" or name.startswith("policy.") or "(" in token[0]:
                display = f'{name}("{resource}")' if resource is not None else name
                item = FormulaDependency(name=display, kind="builtin", depth=depth)
            else:
                continue
            key = (item.kind, item.name)
            if key in seen:
                continue
            seen.add(key)
            found.append(item)
            if item.kind == "column" and item.name not in expanded:
                expanded.add(item.name)
                queue.append((item.name, depth + 1))
    return tuple(found)


class Lineage:
    """Cache parsed compiler explanations by the matching emitted kernel identity (plan §6.3)."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._listings: dict[str, avk.api.KernelInfo] = {}
        self._parsed: dict[str, dict[str, str]] = {}

    def _get(self, product: str) -> tuple[str, tuple[str, ...], dict[str, str]]:
        with self._lock:
            if product not in self._listings:
                (listing,) = avk.api.compile([product], listing=True)
                self._listings[product] = listing
            listing = self._listings[product]
            identity = listing.identity
            if not identity:
                raise LineageError("The installed compiler did not return a kernel identity.")
            if identity not in self._parsed:
                (checked,) = avk.api.compile([product], explain=True)
                formulas = _parse(checked.explanation or "")
                if set(formulas) != set(listing.columns):
                    raise LineageError("The compiler explanation did not match the kernel listing.")
                self._parsed[identity] = formulas
            return identity, listing.bases, self._parsed[identity]

    def explain(
        self,
        product: str,
        column: str,
        basis: str | None,
        depth: int,
    ) -> FormulaLineage:
        if product not in product_codes():
            raise KeyError("Unknown registered product.")
        identity, bases, formulas = self._get(product)
        name, separator, qualified_basis = column.partition("@")
        if separator:
            if basis and basis != qualified_basis:
                raise ValueError("The column qualifier conflicts with the requested basis.")
            basis = qualified_basis
        if basis is not None and basis not in bases:
            raise ValueError("The product does not support the requested compiler basis.")

        frame = dictionary((product,))
        entries = frame.filter(pl.col("Output") == column_name(name))
        if entries.height:
            output = entries.row(0, named=True)
            name = output["Source"] or name
            declared_basis = output["Basis"]
            if declared_basis in bases:
                if basis is not None and basis != declared_basis:
                    raise ValueError("The output column belongs to a different basis.")
                basis = declared_basis

        label = name
        if label not in formulas:
            candidates = (basis,) if basis is not None else bases
            for candidate in candidates:
                qualified = f"{name}@{candidate}"
                if qualified in formulas:
                    label, basis = qualified, candidate
                    break
        if label not in formulas:
            raise KeyError("The requested column has no formula in this product and basis.")

        if not entries.height:
            entries = frame.filter(pl.col("Source") == name)
        if basis is not None:
            preferred = entries.filter(pl.col("Basis") == basis)
            if preferred.height:
                entries = preferred
        docstring = entries["Description"][0] if entries.height else None
        dependencies = _dependencies(label, formulas, depth)
        return FormulaLineage(
            product=product,
            column=column,
            label=plain_name(column),
            basis=basis,
            expression=formulas[label],
            docstring=docstring or None,
            dependencies=dependencies,
            tables=tuple(sorted(d.name for d in dependencies if d.kind == "table")),
            parameters=tuple(sorted(d.name for d in dependencies if d.kind == "parameter")),
            run_parameters=tuple(sorted(d.name for d in dependencies if d.kind == "run_parameter")),
            kernel_identity=identity[:16],
            source="avk.api.compile(explain=True)",
        )
