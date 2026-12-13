"""A two-basis movement bridge with explicit unknowns and residuals (plan sections 7 and 9.2)."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from functools import cache
from importlib.resources import files
from typing import Literal

import yaml

from avk_agents.analytics.attribution import delta
from avk_agents.analytics.registry import analytic
from avk_agents.schemas.provenance import Frozen


class BridgeLine(Frozen):
    """One line of the bridge. `match: all` needs every listed key of a basis; `match: any`
    sums the listed keys that are present (the capital modules of one product are a subset of
    the modules every product can have), and is null when none is."""

    line: str
    ifrs: tuple[str, ...]
    sii: tuple[str, ...]
    mechanism: str
    match: Literal["all", "any"] = "all"


class CrossBasisMap(Frozen):
    mechanisms: dict[str, tuple[str, ...]]
    products: dict[str, dict[str, str | tuple[str, ...]]]
    bridge: tuple[BridgeLine, ...]
    # Semantic measure key -> the bridge key that names it on the Solvency II side.
    sii_keys: dict[str, str] = {}


class CrossBasisRow(Frozen):
    line: str
    ifrs: float | None
    sii: float | None
    mechanism: str


@cache
def mapping_registry() -> CrossBasisMap:
    resource = files("avk_agents.semantic").joinpath("crossbasis_map.yaml")
    return CrossBasisMap.model_validate(yaml.safe_load(resource.read_text(encoding="utf-8")))


@analytic("value")
def diversification(combined: float, modules: Sequence[float]) -> float:
    """Combined capital less the sum of the module capitals (plan sections 6.2 and 9.2).

    The engine aggregates module capitals with a correlation matrix (the square root of
    m' C m, then any diversification floor), which is not additive. Diversification is
    therefore stated as the difference, so the modules plus this amount give the combined
    capital by definition; it is zero or negative when every module is.
    """
    if not modules:
        raise ValueError("Diversification needs at least one module capital")
    return math.fsum([combined, *(-module for module in modules)])


@analytic("value")
def bridge(
    items_a: Mapping[str, float],
    items_b: Mapping[str, float],
    mapping: Literal["semantic/crossbasis_map.yaml"] = "semantic/crossbasis_map.yaml",
) -> tuple[CrossBasisRow, ...]:
    """Reconcile each basis on its own terms using the bundled mapping.

    Inputs are named amounts in liability or capital units for the chosen bases. A missing
    movement remains null. Any movement outside the mapped lines stays in the residual.
    """
    if mapping != "semantic/crossbasis_map.yaml":
        raise ValueError("Use the bundled cross-basis mapping")
    if not items_a or not items_b:
        raise ValueError("The bridge needs evidence from both bases")

    def amount(items: Mapping[str, float], keys: tuple[str, ...], match: str) -> float | None:
        present = [key for key in keys if key in items]
        if not present or (match == "all" and len(present) != len(keys)):
            return None
        return math.fsum(items[key] for key in present)

    rows = [
        CrossBasisRow(
            line=row.line,
            ifrs=amount(items_a, row.ifrs, row.match),
            sii=amount(items_b, row.sii, row.match),
            mechanism=row.mechanism,
        )
        for row in mapping_registry().bridge
    ]

    def unexplained(items: Mapping[str, float], mapped: list[float | None]) -> float | None:
        if "opening" not in items or "closing" not in items:
            return None
        return math.fsum(
            [
                delta(items["opening"], items["closing"]),
                *(-value for value in mapped if value is not None),
            ]
        )

    rows.insert(
        -1,
        CrossBasisRow(
            line="Unexplained",
            ifrs=unexplained(items_a, [r.ifrs for r in rows[1:-1]]),
            sii=unexplained(items_b, [r.sii for r in rows[1:-1]]),
            mechanism="Residual after mapped movements",
        ),
    )
    return tuple(rows)
