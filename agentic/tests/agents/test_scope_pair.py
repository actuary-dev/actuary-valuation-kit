"""Opening and closing pairs (agents.nodes.scope.pair): an earlier-dated opening when one
exists; otherwise a same-date restatement of the same template lineage, created earlier
(the planted-driver books of plan 14)."""

from __future__ import annotations

from datetime import UTC, date, datetime

from avk_agents.agents.nodes.scope import pair
from avk_agents.schemas.provenance import RunRef

OPEN, CLOSE = date(2025, 6, 30), date(2025, 12, 31)


def _run(n: int, on: date, hour: int, lineage: str | None = "ul-demo") -> RunRef:
    return RunRef(
        run_id=f"run_{n:016x}",
        run_type="Valuation",
        products=("UNIT_LINKED",),
        valuation_date=on,
        status="completed",
        engine_version="demo",
        engine_build="a" * 64,
        engine_commit="c" * 40,
        kernel_identities={"UNIT_LINKED": "b" * 64},
        spec_sha256=f"{n:064x}",
        config_sha256="d" * 64,
        assumption_set_id="demo@1",
        inputs=(),
        cases=("Base",),
        stresses=(),
        purpose="Invented test fixture",
        created_at=datetime(2026, 1, 1, hour, tzinfo=UTC),
        template_lineage=lineage,
    )


def test_an_earlier_dated_run_opens_the_pair() -> None:
    opening, closing = _run(1, OPEN, 9), _run(2, CLOSE, 10)
    restated = _run(3, CLOSE, 8)
    assert pair([restated, opening, closing]) == (opening, closing)


def test_a_same_date_restatement_of_the_lineage_opens_the_pair() -> None:
    base, changed = _run(1, OPEN, 9), _run(2, OPEN, 10)
    assert pair([changed, base]) == (base, changed)


def test_a_same_date_run_of_another_lineage_does_not() -> None:
    other, changed = _run(1, OPEN, 9, lineage="term-demo"), _run(2, OPEN, 10)
    assert pair([other, changed]) == (None, changed)
    assert pair([_run(3, OPEN, 9, None), _run(4, OPEN, 10, None)])[0] is None
