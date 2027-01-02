"""Readable names and number kinds for a replica workbook's columns.

The words are those of `avk.outputs.labels`. AVK's identifiers stay in the workbook beside
every readable name, so that a formula can be traced to its source. Number kinds come from
AVK's own values (their size, and whether they are whole), so a new column is formatted
without being listed.
"""

import re
from typing import Literal

from avk.outputs.labels import readable

__all__ = ["basis_label", "component_label", "number_kind", "readable"]

# How a column's numbers are shown. The cell always keeps the full double.
type NumberKind = Literal["whole", "rate", "factor", "money"]

BASES = {
    None: "Shared",
    "reserving": "Reserving",
    "be": "Best estimate",
    "mc": "Market consistent",
}


def basis_label(basis: str | None) -> str:
    """A basis code as a reader says it: `be` is Best estimate."""
    return BASES.get(basis) or str(basis).replace("_", " ").capitalize()


def component_label(owner: str) -> str:
    """A component class as words: `TermDecrementRates` is Term decrement rates."""
    words = re.findall(r"[A-Z]+(?![a-z])|[A-Z][a-z0-9]*|[a-z0-9]+", owner)
    text = " ".join(word if word.isupper() and len(word) > 1 else word.lower() for word in words)
    return text[:1].upper() + text[1:]


def rate_column(name: str) -> bool:
    return "rate" in name.split("_") or name in ("q", "w") or name.startswith("q_")


def number_kind(name: str, largest: float, whole: bool) -> NumberKind:
    """How to show a column, from the largest absolute value AVK gives it over the testbed
    and whether every value is a whole number."""
    if whole and largest > 0:
        # Whole amounts of money still read as money: a sum assured, a level premium.
        return "whole" if largest < 5_000 else "money"
    if largest <= 1.5:
        return "rate" if rate_column(name) and largest <= 1 else "factor"
    return "money"
