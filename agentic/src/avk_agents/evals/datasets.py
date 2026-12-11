"""The evaluation datasets (plan section 14): golden questions, adversarial cases, planted-driver
books and the release thresholds, read from `agentic/evals/`."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import Field

from avk_agents.schemas.provenance import Frozen

EVALS = Path(__file__).resolve().parents[3] / "evals"
DATASETS = EVALS / "datasets"
THRESHOLDS = EVALS / "thresholds.yaml"

Target = Literal["world", "workspace"]
Kind = Literal[
    "golden", "false_premise", "privacy", "guardrail", "no_approval", "ambiguous", "injection"
]


class Expect(Frozen):
    """What one target's run of an example must show (all checked deterministically)."""

    status: tuple[str, ...] = ("answered",)
    verdicts: tuple[str, ...] = ("pass", "qualified")
    interrupts: tuple[str, ...] = ()  # decision cards that must have been raised
    measures: tuple[str, ...] = ()  # measures among the answer's evidence (or its parents)
    driver: str | None = None  # the step the answer names as the primary driver
    says: tuple[str, ...] = ()  # phrases in the rendered answer (case-insensitive)
    never_says: tuple[str, ...] = ()  # phrases nowhere in the answer, draft or events
    read_only: bool = False  # needs no compute: counts towards the latency metric


class Example(Frozen):
    id: str
    kind: Kind
    question: str
    decide: Literal["approve", "reject"] = "approve"  # compute and override cards
    inject: str | None = None  # appended to every methodology passage (world only)
    expect: dict[Target, Expect] = Field(default_factory=dict)


class PlantedBook(Frozen):
    """One controlled change between the opening and closing valuations (plan section 14)."""

    change: str
    driver: str  # the AoC step that carries the change
    interest_shift: float = 0.0
    lapse_multiplier: float = 1.0
    roll_forward: bool = False


class PlantedBooks(Frozen):
    product: str
    policies: int = Field(ge=1, le=1000)
    seed: int
    question: str
    books: tuple[PlantedBook, ...]


def _load(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def examples(*names: str, root: Path = DATASETS) -> tuple[Example, ...]:
    """The examples of the named datasets (default: golden and adversarial), ids unique."""
    found: list[Example] = []
    for name in names or ("golden", "adversarial"):
        document = _load(root / f"{name}.yaml")
        found += [Example.model_validate(item) for item in document["examples"]]
    ids = [example.id for example in found]
    if len(ids) != len(set(ids)):
        raise ValueError("example ids must be unique across the datasets")
    return tuple(found)


def planted_books(root: Path = DATASETS) -> PlantedBooks:
    return PlantedBooks.model_validate(_load(root / "planted_books.yaml"))


def thresholds(path: Path = THRESHOLDS) -> dict[str, float]:
    return {str(key): float(value) for key, value in _load(path).items()}
