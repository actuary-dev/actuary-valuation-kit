"""Cost and latency by question class, and cold compiles in business hours (plan sections 11,
12 and 14; WP12).

Question classes, assigned from what the run did (checked in this order):

- `clarification_or_refusal`: the thread ended without an answer (refused, a clarification
  that could not be resolved, insufficient evidence);
- `cross_basis`: the intake read a cross-basis question (plan 9.2);
- `on_demand_compute`: the answer requested compute (any `submit_*` call, whether it ran,
  reused stored results or was held for approval);
- `read_only`: everything else.

Each class's median answer time is checked against its budget in `evals/thresholds.yaml`, on the
workspace answers when the class has any (the demo world otherwise). Model tokens are checked
where they are recorded; the offline models record none.

Cold compiles: the engine worker logs the kernel cache state of every run it starts
(`jobs.warmup.log_kernel_cache`, `<home>/job-logs/kernel-cache.jsonl`). A run that started on a
cache miss compiled its kernel cold; the count that matters is the misses inside business hours.
An evaluation with no run started inside business hours gives no verdict.
"""

from __future__ import annotations

import statistics
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from avk_agents.jobs.warmup import kernel_cache_log
from avk_agents.schemas.online import QuestionClass

from .datasets import ClassBudget

if TYPE_CHECKING:
    from .driver import ExampleRun

QUESTION_CLASSES = ("read_only", "on_demand_compute", "cross_basis", "clarification_or_refusal")


def classify(status: str, family: str | None, submitted: bool) -> QuestionClass:
    if status != "answered":
        return "clarification_or_refusal"
    if family == "cross_basis":
        return "cross_basis"
    if submitted:
        return "on_demand_compute"
    return "read_only"


def question_class(run: ExampleRun) -> QuestionClass:
    scope = run.state.get("scope") or {}
    return classify(
        run.status, scope.get("family"), any(call.tool.startswith("submit_") for call in run.calls)
    )


def class_costs(runs: Sequence[ExampleRun], budgets: Mapping[str, ClassBudget]) -> dict[str, Any]:
    """Per class: the answers measured, their median seconds and the budget it must meet."""
    classes: dict[str, dict[str, Any]] = {}
    for name in QUESTION_CLASSES:
        members = [r for r in runs if question_class(r) == name]
        workspace = [r for r in members if r.target == "workspace"]
        chosen = workspace or members
        seconds = [r.seconds for r in chosen]
        median = statistics.median(seconds) if seconds else None
        tokens = [total for run in chosen if isinstance(total := getattr(run, "tokens", None), int)]
        median_tokens = statistics.median(tokens) if tokens else None
        budget = budgets.get(name)
        met = None if median is None or budget is None else median <= budget.median_seconds
        if met and median_tokens is not None and budget is not None:
            if budget.median_model_tokens is not None:
                met = median_tokens <= budget.median_model_tokens
        classes[name] = {
            "count": len(chosen),
            "target": ("workspace" if workspace else "world") if chosen else None,
            "median_seconds": None if median is None else round(median, 2),
            "budget_seconds": None if budget is None else budget.median_seconds,
            "median_model_tokens": median_tokens,
            "budget_model_tokens": None if budget is None else budget.median_model_tokens,
            "met": met,
            "examples": [r.example.id for r in chosen],
        }
    verdicts = [c["met"] for c in classes.values()]
    met = None if any(v is None for v in verdicts) else all(verdicts)
    return {"metric": "cost_latency_by_class", "classes": classes, "met": met}


def in_business_hours(at: datetime, hours: tuple[int, int]) -> bool:
    """Monday to Friday, from the start hour up to (not including) the end hour, local."""
    start, end = hours
    return at.weekday() < 5 and start <= at.hour < end


def job_log_homes(home: Path) -> list[Path]:
    """The evaluation home and the book workspaces inside it, each with its own job log."""
    found = [home]
    for pattern in ("planted-books/*", "asymmetry-books/*"):
        found += sorted(p for p in home.glob(pattern) if p.is_dir())
    return found


def cold_compiles(homes: Iterable[Path], since: datetime, hours: tuple[int, int]) -> dict[str, Any]:
    """Runs started since `since` and the cold compiles among them inside business hours."""
    entries = [
        entry
        for home in homes
        for entry in kernel_cache_log(home)
        if datetime.fromisoformat(str(entry["at"])) >= since
    ]
    misses = [e for e in entries if e.get("cache") == "miss"]
    unknown = [e for e in entries if e.get("cache") not in ("hit", "miss")]
    during = [e for e in entries if in_business_hours(datetime.fromisoformat(str(e["at"])), hours)]
    inside = [e for e in during if e.get("cache") == "miss"]
    # No verdict without a run started in business hours: nothing could have compiled cold then.
    met = None if not during or unknown else not inside
    return {
        "metric": "cold_compiles",
        "observed": len(entries),
        "observed_in_business_hours": len(during),
        "misses": len(misses),
        "unknown": len(unknown),
        "in_business_hours": len(inside),
        "business_hours": list(hours),
        "since": since.isoformat(timespec="seconds"),
        "misses_at": [str(e["at"]) for e in misses],
        "met": met,
    }
