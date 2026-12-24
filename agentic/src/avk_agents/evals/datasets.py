"""The evaluation datasets (plan section 14): golden questions, adversarial cases, planted-driver
books, asymmetry books, the release thresholds and the question-class budgets, read from
`agentic/evals/`."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import Field, model_validator

from avk_agents.config import Settings
from avk_agents.schemas.experiments import ExperimentTarget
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


Mechanism = Literal["N1", "N2", "N3", "N4", "N5", "N6", "N7"]


class BookDigests(Frozen):
    """What a stored asymmetry book must still hash to (gap G12: store, don't regenerate)."""

    policies: str  # SHA-256 of the book's policy data file
    official: str  # the official template's content digest (settings and every input)
    variants: dict[Mechanism, str] = Field(default_factory=dict)  # counterfactual templates


class AsymmetryBook(Frozen):
    """One invented book with the asymmetry levers set one at a time (plan section 14,
    dataset 3), labelled with the mechanisms a Q3 answer must and must not name (plan 9.3)."""

    name: str
    description: str
    guarantee: Literal["demo", "off", "all"]  # the maturity guarantee: as generated, none, all
    dynamic_lapse: Literal["off", "mc", "reserving"]  # off, MC basis only, reserving and BE
    capital: bool = False  # an official StressCapital run is in scope (mechanism N2)
    must: tuple[Mechanism, ...]
    must_not: tuple[Mechanism, ...]
    digests: BookDigests | None = None

    @model_validator(mode="after")
    def disjoint(self) -> AsymmetryBook:
        if set(self.must) & set(self.must_not):
            raise ValueError(f"{self.name}: a mechanism is labelled both must and must not")
        return self


class AsymmetryBooks(Frozen):
    product: str
    policies: int = Field(ge=1, le=1000)
    seed: int
    question: str
    mechanisms: dict[Mechanism, str]
    unscored: tuple[Mechanism, ...] = ()  # present in every book; naming it is not scored
    books: tuple[AsymmetryBook, ...]

    @model_validator(mode="after")
    def labelled(self) -> AsymmetryBooks:
        scored = set(self.mechanisms) - set(self.unscored)
        names = [book.name for book in self.books]
        if len(names) != len(set(names)):
            raise ValueError("asymmetry book names must be unique")
        for book in self.books:
            labels = set(book.must) | set(book.must_not)
            if labels != scored:
                raise ValueError(f"{book.name}: label every scored mechanism exactly once")
        return self


class ClassBudget(Frozen):
    """The budget of one question class (plan section 14, cost and latency)."""

    median_seconds: float = Field(gt=0)
    median_model_tokens: int | None = Field(default=None, ge=0)  # checked where recorded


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


ASYMMETRY_BOOKS = DATASETS / "asymmetry_books.yaml"


def asymmetry_books(path: Path = ASYMMETRY_BOOKS) -> AsymmetryBooks:
    return AsymmetryBooks.model_validate(_load(path))


@dataclass(frozen=True)
class SuiteSelection:
    """A common selection for both sides of an experiment (plan section 14)."""

    examples: tuple[Example, ...]
    planted: PlantedBooks | None
    asymmetry: AsymmetryBooks | None


def subset(settings: Settings, name: str, ids: Iterable[str]) -> frozenset[str]:
    available = frozenset(ids)
    value = settings.tuning_value(f"dataset.{name}")
    if not isinstance(value, tuple):
        return available
    unknown = set(value) - available
    if unknown:
        raise ValueError(f"dataset.{name}: unknown IDs: {', '.join(sorted(unknown))}")
    return frozenset(value)


def select(settings: Settings, targets: tuple[ExperimentTarget, ...]) -> SuiteSelection:
    """Select named examples and books using the evaluation's configured subsets."""
    selected: list[Example] = []
    for name in ("golden", "adversarial"):
        pool = examples(name)
        ids = subset(settings, name, (item.id for item in pool))
        selected.extend(item for item in pool if item.id in ids)
    if len({item.id for item in selected}) != len(selected):
        raise ValueError("example ids must be unique across the datasets")
    planted = None
    if "planted_books" in targets:
        source = planted_books()
        changes = subset(settings, "planted_books", (item.change for item in source.books))
        planted = source.model_copy(
            update={"books": tuple(item for item in source.books if item.change in changes)}
        )
    asymmetry = None
    if "asymmetry_books" in targets:
        source_asymmetry = asymmetry_books()
        names = subset(settings, "asymmetry_books", (item.name for item in source_asymmetry.books))
        asymmetry = source_asymmetry.model_copy(
            update={"books": tuple(item for item in source_asymmetry.books if item.name in names)}
        )
    return SuiteSelection(tuple(selected), planted, asymmetry)


def thresholds(path: Path = THRESHOLDS) -> dict[str, float]:
    """The scalar release thresholds (the class budgets and windows are read apart)."""
    return {
        str(key): float(value)
        for key, value in _load(path).items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    }


def class_budgets(path: Path = THRESHOLDS) -> dict[str, ClassBudget]:
    """Budgets per question class (`class_budgets` in the thresholds file)."""
    raw = _load(path).get("class_budgets") or {}
    return {str(name): ClassBudget.model_validate(value) for name, value in raw.items()}


def business_hours(path: Path = THRESHOLDS) -> tuple[int, int]:
    """Local hours, Monday to Friday, in which no cold compile may happen (plan section 11)."""
    start, end = _load(path).get("cold_compile_business_hours", (9, 18))
    return int(start), int(end)
