"""Tolerance classes for output columns, under the engine's single tolerance policy.

The class rules themselves (relative and absolute tolerances, floors) come from
`avk.testing.parity`. This module decides which class a column belongs to, for outputs that
have no saved-manifest entry: exact columns from `column_classes.yaml`, numeric columns by the
same name rules the engine uses when it captures saved results. A test checks that these
rules reproduce every class in tests/saved/demo/MANIFEST.json.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from functools import cache
from importlib.resources import files

import yaml
from avk.testing.parity import EXACT_CLASSES, NON_MONETARY_VALUES, ToleranceClass

from avk_agents.schemas.names import column_name

DECREMENT_MARKERS = (
    "lives_",
    "deaths",
    "lapses",
    "maturities",
    "adj_px",
    "claimant",
    "event_count",
)
RATE_MARKERS = ("rate", "factor", "fraction")


@cache
def exact_columns() -> tuple[frozenset[str], frozenset[str]]:
    """(identifier names in lower case, text names) from column_classes.yaml."""
    text = files("avk_agents.semantic").joinpath("column_classes.yaml").read_text("utf-8")
    raw = yaml.safe_load(text)
    return (
        frozenset(name.lower() for name in raw["identifier"]),
        frozenset(raw["text"]),
    )


def exact_class(name: str) -> ToleranceClass | None:
    """ "identifier" or "text" for a registered exact column, else None."""
    identifiers, texts = exact_columns()
    if name.lower() in identifiers:
        return "identifier"
    if column_name(name) in texts:
        return "text"
    return None


def numeric_class(name: str) -> ToleranceClass:
    """The class of a numeric output column, by name (the engine's capture rules)."""
    lower = name.lower()
    if lower.startswith("decrements_") or any(marker in lower for marker in DECREMENT_MARKERS):
        return "decrement"
    if lower in NON_MONETARY_VALUES:
        return "value"
    if lower == "payout_ratio" or lower.endswith("_pct") or any(m in lower for m in RATE_MARKERS):
        return "rate"
    return "value"


def column_class(name: str) -> ToleranceClass:
    return exact_class(name) or numeric_class(name)


def classes_for(
    columns: Iterable[str], reference: Mapping[str, ToleranceClass] | None = None
) -> dict[str, ToleranceClass]:
    """Classes for a table under its current column names: a saved-manifest entry when it
    covers exactly these columns, otherwise the rules above."""
    names = [column_name(name) for name in columns]
    if reference is not None:
        known = {column_name(name): cls for name, cls in reference.items()}
        if set(known) == set(names):
            return {name: known[name] for name in names}
    return {name: column_class(name) for name in names}


def is_exact(tolerance_class: str) -> bool:
    return tolerance_class in EXACT_CLASSES
