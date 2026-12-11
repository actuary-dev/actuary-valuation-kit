"""Selecting evidence items by what they are, not by position (plan sections 5 and 7).

The specialists' offline recipes read tool results through these helpers. They rely on the
evidence conventions in interfaces.md section 5.1: derived items from `run_analytic` name their
part in `filters` (for example `{"driver": "Economic", "rank": "1"}` from
`attribution.rank_drivers`), and items read from a run carry that run in `provenance.run_ids`.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

from avk_agents.agents.text import default_format, placeholder
from avk_agents.schemas.provenance import EvidenceItem
from avk_agents.schemas.tools import AnalyticResult, ComparisonResult


def matches(
    item: EvidenceItem,
    *,
    measure: str | None = None,
    run_id: str | None = None,
    function: str | None = None,
    filters: Mapping[str, str] | None = None,
) -> bool:
    if measure is not None and item.measure != measure:
        return False
    if run_id is not None and item.provenance.run_ids != (run_id,):
        return False
    if function is not None and not (item.provenance.function or "").endswith(function):
        return False
    for key, value in (filters or {}).items():
        if item.filters.get(key) != value:
            return False
    return True


def pick(
    items: Iterable[EvidenceItem],
    *,
    measure: str | None = None,
    run_id: str | None = None,
    function: str | None = None,
    filters: Mapping[str, str] | None = None,
) -> list[EvidenceItem]:
    return [
        item
        for item in items
        if matches(item, measure=measure, run_id=run_id, function=function, filters=filters)
    ]


def first(
    items: Iterable[EvidenceItem],
    *,
    measure: str | None = None,
    run_id: str | None = None,
    function: str | None = None,
    filters: Mapping[str, str] | None = None,
) -> EvidenceItem | None:
    found = pick(items, measure=measure, run_id=run_id, function=function, filters=filters)
    return found[0] if found else None


def scalar(item: EvidenceItem | None) -> EvidenceItem | None:
    """The item when it can fill a placeholder (a finite scalar), else None."""
    if item is None or item.shape != "scalar" or item.value is None:
        return None
    if item.value != item.value or item.value in (float("inf"), float("-inf")):
        return None
    return item


def sign(item: EvidenceItem | None) -> int:
    """-1, 0 or +1 for a scalar item (a comparison with zero; no arithmetic)."""
    if item is None or item.value is None:
        return 0
    return (item.value > 0) - (item.value < 0)


def direction_word(
    item: EvidenceItem | None, up: str = "rose", down: str = "fell", flat: str = "did not move"
) -> str:
    return {1: up, -1: down, 0: flat}[sign(item)]


def movement_phrase(item: EvidenceItem) -> str:
    """Describe a signed delta followed by its display magnitude (plan §8.6)."""
    word = direction_word(item)
    if not sign(item):
        return word
    return f"{word} by {placeholder(item, default_format(item) + ':abs')}"


def direction(item: EvidenceItem | None) -> str:
    return {1: "increase", -1: "decrease", 0: "none"}[sign(item)]


def row(
    result: ComparisonResult, measure: str
) -> tuple[EvidenceItem, EvidenceItem, EvidenceItem] | None:
    """(a, b, delta) of one measure in a comparison (no grouping)."""
    for found in result.rows:
        if found.measure == measure and not found.keys:
            return found.a, found.b, found.delta
    return None


def analytic_items(result: AnalyticResult, **filters: str) -> list[EvidenceItem]:
    return pick(result.evidence, filters=filters or None)


def analytic_one(result: AnalyticResult, **filters: str) -> EvidenceItem | None:
    found = analytic_items(result, **filters)
    if found:
        return found[0]
    return result.evidence[0] if not filters and result.evidence else None


def ids(items: Sequence[EvidenceItem | None]) -> tuple[str, ...]:
    return tuple(item.evidence_id for item in items if item is not None)
