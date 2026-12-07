"""Reproduction verdicts through `avk.testing.parity`, the engine's sole tolerance policy.

`reproduces` compares a candidate table with a golden one, row for row in writer order, using
the golden's manifest classes unless classes are given. The verdict is:

- bitwise: parity passes and every compared value is equal (no tolerance used);
- within_tolerance: parity passes, using its tolerances somewhere;
- different: parity fails (or the tables differ in shape).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal

from avk.testing.parity import ToleranceClass, compare

from avk_agents.analytics.registry import analytic
from avk_agents.schemas.provenance import Frozen

Verdict = Literal["bitwise", "within_tolerance", "different"]


class ColumnParity(Frozen):
    name: str
    tolerance_class: str
    mismatches: int
    max_relative: float
    max_scaled: float


class Reproduction(Frozen):
    verdict: Verdict
    errors: tuple[str, ...]
    columns: tuple[ColumnParity, ...]
    report: str  # avk.testing.parity markdown


@analytic("identifier")
def reproduces(
    candidate: Path,
    golden: Path,
    *,
    classes: Mapping[str, ToleranceClass] | None = None,
    columns: Sequence[str] | None = None,
) -> Reproduction:
    report = compare(candidate, golden, classes=classes, columns=columns)
    results = tuple(
        ColumnParity(
            name=c.name,
            tolerance_class=c.tolerance_class,
            mismatches=c.mismatches,
            max_relative=c.max_relative,
            max_scaled=c.max_scaled,
        )
        for c in report.columns
    )
    if not report.ok:
        verdict: Verdict = "different"
    elif all(c.max_relative == 0 and c.max_scaled == 0 for c in results):
        verdict = "bitwise"
    else:
        verdict = "within_tolerance"
    return Reproduction(
        verdict=verdict, errors=tuple(report.errors), columns=results, report=report.to_markdown()
    )
