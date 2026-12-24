"""Load and validate the semantic layer (plan section 6.2): measures, the sign registry and
the capability matrix."""

from __future__ import annotations

from functools import cache
from importlib.resources import files
from typing import Any, Literal

import yaml
from pydantic import model_validator

from avk_agents.schemas.engine import CapabilityMatrix, ProductCode
from avk_agents.schemas.names import column_name
from avk_agents.schemas.provenance import Basis, Frozen, RunType, Unit

MeasureKind = Literal["column", "derived", "ratio", "bridge"]
Aggregation = Literal["sum", "none", "book_ratio", "bridge"]


class SignConvention(Frozen):
    key: str
    explanation: str
    expected: Literal["nonnegative", "nonpositive", "any"]
    additive: bool

    def admits(self, value: float) -> bool:
        if self.expected == "nonnegative":
            return value >= 0
        if self.expected == "nonpositive":
            return value <= 0
        return True


class Measure(Frozen):
    key: str
    kind: MeasureKind
    label: str
    products: tuple[ProductCode, ...] | Literal["any"]
    run_types: tuple[RunType, ...]
    unit: Unit
    sign: str
    aggregation: Aggregation
    doc: str
    table: str | None = None
    column: str | None = None
    step: int | Literal["capital_step"] | None = None
    basis: Basis = "none"
    identity: tuple[str, ...] = ()  # measures added to make this one
    identity_subtract: tuple[str, ...] = ()  # measures subtracted (e.g. ledger outflows)
    function: str | None = None  # analytics function, "module.name"
    inputs: tuple[str, ...] = ()
    numerator: str | None = None
    denominator: str | None = None
    balance: str | None = None
    steps: tuple[str, ...] = ()
    group_keys: tuple[str, ...] = ()
    movement_sign: str | None = None
    release_sign: str | None = None
    note: str | None = None
    selectors: dict[str, str] = {}  # fixed dimensions of a long-form output item

    @model_validator(mode="after")
    def complete(self) -> Measure:
        required: dict[str, tuple[str, ...]] = {
            "column": ("table", "column"),
            "derived": ("function",),
            "ratio": ("table", "column"),
            "bridge": ("table", "balance", "movement_sign", "release_sign"),
        }
        missing = [name for name in required[self.kind] if getattr(self, name) is None]
        if missing:
            raise ValueError(f"{self.key}: a {self.kind} measure needs {missing}")
        if self.kind == "derived" and len(self.inputs) < 1:
            raise ValueError(f"{self.key}: a derived measure needs inputs")
        if self.kind == "bridge" and (
            len(self.steps) < 3 or self.steps[0] != "opening" or self.steps[-1] != "closing"
        ):
            raise ValueError(f"{self.key}: a bridge runs from opening to closing")
        if (self.aggregation == "book_ratio") != (self.kind == "ratio"):
            raise ValueError(f"{self.key}: only ratio measures use book_ratio aggregation")
        if self.kind == "ratio" and self.numerator is None and self.denominator is not None:
            raise ValueError(f"{self.key}: a ratio with a denominator needs its numerator")
        if self.identity_subtract and not self.identity:
            raise ValueError(f"{self.key}: an identity subtracts from at least one added measure")
        if self.selectors and (self.kind != "column" or "Product" in self.selectors):
            raise ValueError(
                f"{self.key}: selectors require a column measure and cannot set Product"
            )
        return self

    def applies_to(self, product: str) -> bool:
        """Listed (or `any`) and reported: one of the measure's run types is a run type of the
        product in the capability matrix, so `any` capital and IFRS 17 measures skip products
        without StressCapital or IFRS17 runs."""
        if self.products != "any" and product not in self.products:
            return False
        matrix = capabilities().products
        if product not in matrix:
            return False
        return any(run_type in matrix[product].run_types for run_type in self.run_types)

    def columns(self) -> tuple[str, ...]:
        """Output columns this measure reads directly (bridges: every balance step)."""
        if self.kind == "bridge":
            return tuple(column_name(f"{self.balance}_{step}") for step in self.steps)
        return tuple(c for c in (self.column, self.numerator, self.denominator) if c)


class SemanticLayer(Frozen):
    measures: dict[str, Measure]
    signs: dict[str, SignConvention]

    @model_validator(mode="after")
    def consistent(self) -> SemanticLayer:
        for measure in self.measures.values():
            for sign in (measure.sign, measure.movement_sign, measure.release_sign):
                if sign is not None and sign not in self.signs:
                    raise ValueError(f"{measure.key}: unknown sign convention {sign!r}")
            for key in (*measure.identity, *measure.identity_subtract, *measure.inputs):
                if key not in self.measures:
                    raise ValueError(f"{measure.key}: unknown measure {key!r}")
            if measure.aggregation == "book_ratio" and self.signs[measure.sign].additive:
                raise ValueError(f"{measure.key}: a book ratio needs a non-additive sign")
        return self

    def measure(self, key: str) -> Measure:
        try:
            return self.measures[key]
        except KeyError:
            raise KeyError(f"unknown semantic measure {key!r}") from None


def _yaml(name: str) -> Any:
    return yaml.safe_load(files("avk_agents.semantic").joinpath(name).read_text("utf-8"))


@cache
def load() -> SemanticLayer:
    measures = {key: Measure(key=key, **body) for key, body in _yaml("measures.yaml").items()}
    signs = {
        key: SignConvention(key=key, **body) for key, body in _yaml("sign_conventions.yaml").items()
    }
    return SemanticLayer(measures=measures, signs=signs)


@cache
def capabilities() -> CapabilityMatrix:
    return CapabilityMatrix.model_validate(_yaml("product_capabilities.yaml"))
