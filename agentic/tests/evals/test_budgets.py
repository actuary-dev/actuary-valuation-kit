"""Cost and latency by question class, and cold compiles in business hours (plan sections 11
and 14), on hand-made runs and job logs."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, cast

from avk_agents.evals import datasets
from avk_agents.evals.budgets import (
    QUESTION_CLASSES,
    class_costs,
    cold_compiles,
    in_business_hours,
    job_log_homes,
    question_class,
)
from avk_agents.evals.datasets import ClassBudget
from avk_agents.evals.driver import ExampleRun

IST = timezone(timedelta(hours=5, minutes=30))


@dataclass
class _Example:
    id: str


@dataclass
class _Call:
    tool: str


@dataclass
class _Run:
    """The fields the class rules read from an `ExampleRun`."""

    id: str
    status: str = "answered"
    target: str = "world"
    seconds: float = 1.0
    family: str = "movement"
    tools: tuple[str, ...] = ()
    state: dict[str, Any] = field(init=False)
    calls: tuple[_Call, ...] = field(init=False)
    example: _Example = field(init=False)

    def __post_init__(self) -> None:
        self.state = {"scope": {"family": self.family}}
        self.calls = tuple(_Call(tool) for tool in self.tools)
        self.example = _Example(self.id)


def _runs(*runs: _Run) -> list[ExampleRun]:
    return cast(list[ExampleRun], list(runs))


def test_the_class_follows_what_the_run_did() -> None:
    classes = [
        question_class(run)
        for run in _runs(
            _Run("refused", status="refused", tools=("submit_aoc",)),  # unanswered comes first
            _Run("q2", family="cross_basis", tools=("submit_valuation",)),
            _Run("q1", tools=("get_template", "submit_aoc")),
            _Run("q4", tools=("query_measures",)),
        )
    ]
    assert classes == ["clarification_or_refusal", "cross_basis", "on_demand_compute", "read_only"]


def test_class_medians_against_their_budgets() -> None:
    """read_only: world 10, 20, 30 s and one workspace answer of 50 s -> the workspace median,
    50 s, within 60 s. cross_basis: world 100 s, within 120 s. on_demand_compute: world 500 and
    700 s -> median 600 s, within 600 s. clarification_or_refusal: none -> no verdict, so the
    metric as a whole has none either."""
    seconds = dict(zip(QUESTION_CLASSES, (60, 600, 120, 30), strict=True))
    budgets = {name: ClassBudget(median_seconds=limit) for name, limit in seconds.items()}
    runs = _runs(
        *(_Run(f"r{s}", seconds=s) for s in (10.0, 20.0, 30.0)),
        _Run("w50", seconds=50.0, target="workspace"),
        _Run("x", seconds=100.0, family="cross_basis"),
        _Run("c1", seconds=500.0, tools=("submit_aoc",)),
        _Run("c2", seconds=700.0, tools=("submit_aoc",)),
    )
    costs = class_costs(runs, budgets)
    rows = costs["classes"]
    assert rows["read_only"] | {"examples": None} == {
        "count": 1,
        "target": "workspace",
        "median_seconds": 50.0,
        "budget_seconds": 60,
        "median_model_tokens": None,
        "budget_model_tokens": None,
        "met": True,
        "examples": None,
    }
    assert (rows["cross_basis"]["median_seconds"], rows["cross_basis"]["met"]) == (100.0, True)
    assert rows["on_demand_compute"]["median_seconds"] == 600.0
    assert rows["on_demand_compute"]["met"] is True and rows["on_demand_compute"]["count"] == 2
    assert rows["clarification_or_refusal"]["met"] is None and costs["met"] is None
    # A refusal of 31 s misses its 30 s budget, and the metric with it.
    slow = class_costs([*runs, *_runs(_Run("no", status="refused", seconds=31.0))], budgets)
    assert slow["classes"]["clarification_or_refusal"]["met"] is False and slow["met"] is False


def test_every_class_has_a_budget_and_business_hours_are_nine_to_six() -> None:
    budgets = datasets.class_budgets()
    assert set(budgets) == set(QUESTION_CLASSES)
    assert budgets["read_only"].median_seconds == datasets.thresholds()["median_read_only_seconds"]
    assert datasets.business_hours() == (9, 18)
    assert "class_budgets" not in datasets.thresholds()


def test_business_hours_are_weekdays_from_nine_up_to_six() -> None:
    wednesday = datetime(2026, 12, 9, tzinfo=IST)
    inside = [wednesday.replace(hour=9), wednesday.replace(hour=17, minute=59)]
    outside = [
        wednesday.replace(hour=8, minute=59),
        wednesday.replace(hour=18),
        datetime(2026, 12, 12, 10, tzinfo=IST),  # a Saturday
    ]
    assert [in_business_hours(at, (9, 18)) for at in inside] == [True, True]
    assert [in_business_hours(at, (9, 18)) for at in outside] == [False, False, False]


def _log(home: Path, *entries: tuple[str, str]) -> None:
    folder = home / "job-logs"
    folder.mkdir(parents=True)
    lines = [json.dumps({"at": at, "cache": cache, "run_id": f"run_{at}"}) for at, cache in entries]
    (folder / "kernel-cache.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_cold_compiles_count_the_misses_inside_business_hours(tmp_path: Path) -> None:
    """Since Wednesday 08:00: a miss at 10:00 Wednesday (counted), a miss at 11:00 Saturday (not
    in business hours), a hit at 12:00 Wednesday; a miss on Tuesday is before the evaluation.
    Three runs observed, two misses, one inside business hours: not met."""
    home = tmp_path / "home"
    _log(home, ("2026-12-08T10:00:00+05:30", "miss"), ("2026-12-09T10:00:00+05:30", "miss"))
    _log(
        home / "asymmetry-books" / "a",
        ("2026-12-12T11:00:00+05:30", "miss"),
        ("2026-12-09T12:00:00+05:30", "hit"),
    )
    (home / "planted-books" / "b").mkdir(parents=True)
    homes = job_log_homes(home)
    assert homes == [home, home / "planted-books" / "b", home / "asymmetry-books" / "a"]
    since = datetime(2026, 12, 9, 8, tzinfo=IST)
    found = cold_compiles(homes, since, (9, 18))
    assert (found["observed"], found["misses"], found["in_business_hours"]) == (3, 2, 1)
    assert found["observed_in_business_hours"] == 2 and found["met"] is False
    # Since 11:00 Wednesday: the hit at 12:00 is the one run in business hours, and it was warm.
    later = cold_compiles(homes, datetime(2026, 12, 9, 11, tzinfo=IST), (9, 18))
    assert (later["observed"], later["in_business_hours"], later["met"]) == (2, 0, True)
    # Since Thursday: only the Saturday miss, so no run started in business hours: no verdict.
    weekend = cold_compiles(homes, datetime(2026, 12, 10, tzinfo=IST), (9, 18))
    assert (weekend["observed"], weekend["observed_in_business_hours"]) == (1, 0)
    assert weekend["met"] is None
    assert cold_compiles(homes, datetime(2026, 12, 13, tzinfo=IST), (9, 18))["met"] is None


def test_an_unknown_cache_state_leaves_cold_compiles_unverified(tmp_path: Path) -> None:
    _log(tmp_path, ("2026-12-12T11:00:00+05:30", "hit"), ("2026-12-12T11:05:00+05:30", "unknown"))
    found = cold_compiles([tmp_path], datetime(2026, 12, 12, tzinfo=IST), (9, 18))
    assert (found["observed"], found["unknown"], found["met"]) == (2, 1, None)
