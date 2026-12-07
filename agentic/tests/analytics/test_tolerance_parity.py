"""analytics.tolerance agrees with avk.testing.parity at the boundary; parity_bridge verdicts."""

from __future__ import annotations

import math
from pathlib import Path

import polars as pl
import pytest
from avk.testing.parity import ToleranceClass, compare

from avk_agents.analytics.parity_bridge import reproduces
from avk_agents.analytics.tolerance import allowed, scale_of, within


def _write(path: Path, name: str, values: list[float]) -> Path:
    pl.DataFrame({"Projection_Step": list(range(len(values))), name: values}).write_csv(path)
    return path


def _edge(golden: float, limit: float) -> float:
    """The largest float whose difference from golden is still within the limit."""
    candidate = golden + limit
    while candidate - golden > limit:
        candidate = math.nextafter(candidate, -math.inf)
    while math.nextafter(candidate, math.inf) - golden <= limit:
        candidate = math.nextafter(candidate, math.inf)
    return candidate


CASES: list[tuple[str, ToleranceClass, list[float]]] = [
    ("cashflows_total_reserve_reserving", "value", [1.0e9, 5.0e8, 123.0]),
    ("policies", "value", [10.0, 4.0, 1e-3]),  # non-monetary: no money floor
    ("cashflows_lives_inforce", "decrement", [1000.0, 990.0, 0.5]),
    ("discount_rate", "rate", [0.05, 0.04, 0.03]),
    ("total_reserve_change_pct", "rate", [12.5, 0.0, 3.0]),
]


@pytest.mark.parametrize(("name", "cls", "golden"), CASES)
def test_allowed_matches_parity_compare(
    tmp_path: Path, name: str, cls: ToleranceClass, golden: list[float]
) -> None:
    monetary = cls == "value" and name != "policies"
    change_pct = name.endswith("_change_pct")
    scale = scale_of(golden)
    limits = [allowed(cls, g, scale, monetary=monetary, change_pct=change_pct) for g in golden]
    inside = [_edge(g, limit) for g, limit in zip(golden, limits, strict=True)]
    outside = [math.nextafter(c, math.inf) for c in inside]
    classes: dict[str, ToleranceClass] = {"Projection_Step": "identifier", name: cls}
    g_path = _write(tmp_path / "golden.csv", name, golden)
    ok = compare(_write(tmp_path / "in.csv", name, inside), g_path, classes=classes)
    assert ok.ok, ok.to_markdown()
    bad = compare(_write(tmp_path / "out.csv", name, outside), g_path, classes=classes)
    assert not bad.ok
    assert all(
        within(cls, c, g, scale, monetary=monetary, change_pct=change_pct)
        for c, g in zip(inside, golden, strict=True)
    )
    assert not any(
        within(cls, c, g, scale, monetary=monetary, change_pct=change_pct)
        for c, g in zip(outside, golden, strict=True)
    )


def test_within_special_values() -> None:
    nan, inf = float("nan"), float("inf")
    assert within("value", nan, nan, 1.0)
    assert not within("value", 0.0, nan, 1.0)
    assert within("value", inf, inf, 1.0)
    assert not within("value", 1e308, inf, 1.0)


def _table(path: Path, values: list[float], ids: list[str]) -> Path:
    pl.DataFrame({"Policy_Number": ids, "cashflows_total_reserve_reserving": values}).write_csv(
        path
    )
    return path


CLASSES: dict[str, ToleranceClass] = {
    "Policy_Number": "text",
    "cashflows_total_reserve_reserving": "value",
}


def test_reproduces_verdicts(tmp_path: Path) -> None:
    golden = _table(tmp_path / "g.csv", [1000.0, 2000.0], ["001", "002"])
    same = _table(tmp_path / "same.csv", [1000.0, 2000.0], ["001", "002"])
    near = _table(tmp_path / "near.csv", [1000.0005, 2000.0], ["001", "002"])
    far = _table(tmp_path / "far.csv", [1001.0, 2000.0], ["001", "002"])
    renamed = _table(tmp_path / "ids.csv", [1000.0, 2000.0], ["1", "2"])

    assert reproduces(same, golden, classes=CLASSES).verdict == "bitwise"
    within_tolerance = reproduces(near, golden, classes=CLASSES)
    assert within_tolerance.verdict == "within_tolerance"
    column = {c.name: c for c in within_tolerance.columns}["cashflows_total_reserve_reserving"]
    assert column.max_relative == pytest.approx(5e-7, rel=1e-6)
    assert reproduces(far, golden, classes=CLASSES).verdict == "different"
    # PR #5 fix 1: CSV identifiers compare as written text, so "001" is not "1".
    assert reproduces(renamed, golden, classes=CLASSES).verdict == "different"


def test_reproduces_reports_structural_differences(tmp_path: Path) -> None:
    golden = _table(tmp_path / "g.csv", [1000.0, 2000.0], ["001", "002"])
    short = _table(tmp_path / "short.csv", [1000.0], ["001"])
    result = reproduces(short, golden, classes=CLASSES)
    assert result.verdict == "different"
    assert result.errors == ("Row count differs: 1 != 2",)
