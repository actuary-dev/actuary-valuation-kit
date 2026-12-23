"""The record beside the figures a person gives for the present process."""

import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from avk.journey.record import STEPS, Journey, Step, load_journey
from avk.runtime.errors import InputError

BASELINE = "avk.journey-baseline/1"
FIGURES = ("hands-on", "waiting", "rework")
MISSING = "missing"
type _Minutes = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Step(_Strict):
    hands_on_minutes: _Minutes | None = None
    waiting_minutes: _Minutes | None = None
    rework_minutes: _Minutes | None = None


class Baseline(_Strict):
    """The present process, as a person states it."""

    schema_: Annotated[Literal["avk.journey-baseline/1"], Field(alias="schema")]
    name: str
    scope: str
    steps: dict[Step, _Step]
    packs_accepted: Annotated[int, Field(ge=0)] | None = None
    hourly_cost: Annotated[float, Field(gt=0, allow_inf_nan=False)] | None = None
    currency: str = ""


@dataclass(frozen=True)
class Row:
    """One figure of one step, in minutes. Nothing is None unless nobody gave it."""

    step: str
    figure: str
    present: float | None  # entered by the user
    measured: float | None
    entered: float | None

    @property
    def recorded(self) -> float | None:
        known = [value for value in (self.measured, self.entered) if value is not None]
        return sum(known) if known else None

    @property
    def difference(self) -> float | None:
        if self.present is None or self.recorded is None:
            return None
        return self.recorded - self.present


@dataclass(frozen=True)
class Comparison:
    """Both sides, figure by figure. It draws no conclusion."""

    journey: Journey
    baseline: Baseline
    packs_accepted: int | None
    rows: tuple[Row, ...]

    @property
    def same_scope(self) -> bool:
        a, b = self.journey.scope, self.baseline.scope
        return " ".join(a.split()).casefold() == " ".join(b.split()).casefold()

    @property
    def shared(self) -> tuple[Row, ...]:
        """The figures that both sides have."""
        return tuple(row for row in self.rows if row.difference is not None)

    def markdown(self) -> str:
        return _markdown(self)


def _load_baseline(path: str | Path) -> Baseline:
    path = Path(path)
    try:
        return Baseline.model_validate(json.loads(path.read_text(encoding="utf-8-sig")))
    except ValidationError as error:
        found = "; ".join(
            f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
            for item in error.errors(include_url=False, include_context=False)[:5]
        )
        raise InputError(f"The figures in {path.name} are not valid. {found}") from None
    except (OSError, ValueError) as error:
        raise InputError(f"The figures in {path.name} cannot be read as JSON.") from error


def _minutes(seconds: Iterable[float]) -> float | None:
    known = list(seconds)
    return sum(known) / 60 if known else None


def _rows(journey: Journey, baseline: Baseline) -> Iterable[Row]:
    for step in STEPS:
        entries = [entry for entry in journey.entries if entry.step == step]
        commands = [entry for entry in entries if entry.source == "measured"]
        given = baseline.steps.get(step) or _Step()
        first = _minutes(entry.seconds for entry in commands if entry.attempt == 1)
        # One attempt and no more is a measured rework of zero; no attempt says nothing.
        again = sum(e.seconds for e in commands if e.attempt != 1) / 60 if commands else None
        by_hand, waiting = (
            _minutes(entry.seconds for entry in entries if entry.kind == kind)
            for kind in ("hands-on", "waiting")
        )
        yield Row(step, "hands-on", given.hands_on_minutes, None, by_hand)
        yield Row(step, "waiting", given.waiting_minutes, first, waiting)
        yield Row(step, "rework", given.rework_minutes, again, None)


def compare_journey(
    record: str | Path, baseline: str | Path, *, packs_accepted: int | None = None
) -> Comparison:
    """Hold a record against the present process that the user described."""
    if packs_accepted is not None and packs_accepted < 0:
        raise InputError("The number of accepted packs cannot be negative.")
    journey, given = load_journey(record), _load_baseline(baseline)
    return Comparison(journey, given, packs_accepted, tuple(_rows(journey, given)))


def _shown(value: float | None) -> str:
    return MISSING if value is None else f"{value:,.1f}"


def _changed(value: float | None) -> str:
    return "not available" if value is None else f"{value:+,.1f}"


def _table(headers: tuple[str, ...], rows: Iterable[tuple[str, ...]]) -> list[str]:
    return [
        "| " + " | ".join(headers) + " |",
        "|" + " --- |" * len(headers),
        *("| " + " | ".join(cell.replace("|", "/") for cell in row) + " |" for row in rows),
    ]


def _markdown(found: Comparison) -> str:
    baseline, rows, shared = found.baseline, found.rows, found.shared
    lines = ["# Time for each step", ""]
    if not found.same_scope:
        lines += ["**The scopes differ, so the two sides do not describe the same work.**", ""]
    lines += [
        f"- Record: {found.journey.name}. Scope: {found.journey.scope}.",
        f"- Present process: {baseline.name}. Scope: {baseline.scope}. Every figure was entered.",
        "",
        "Minutes. The time a command took counts as waiting; every attempt after the first "
        "counts as rework.",
        "",
        *_table(
            ("Step", "Time", "Present, entered", "Record, measured", "Record, entered",
             "Difference"),
            [
                (
                    row.step,
                    row.figure,
                    _shown(row.present),
                    "-" if row.figure == "hands-on" else _shown(row.measured),
                    "-" if row.figure == "rework" else _shown(row.entered),
                    _changed(row.difference),
                )
                for row in rows
            ],
        ),
        "",
    ]  # fmt: skip
    before = sum(row.present or 0.0 for row in shared)
    after = sum(row.recorded or 0.0 for row in shared)
    if shared:
        lines.append(
            f"Over the {len(shared)} of {len(rows)} figures that both sides have: {before:,.1f} "
            f"minutes present, {after:,.1f} minutes recorded, difference {after - before:+,.1f}."
        )
    else:
        lines.append("There is no figure that both sides have, so there is no total.")
    if len(shared) < len(rows):
        lines.append("A missing figure is not zero and is in no total.")
    packs = (baseline.packs_accepted, found.packs_accepted)
    lines += [
        "",
        "Packs accepted: "
        + ", ".join(
            f"{name} {MISSING if count is None else count}"
            for name, count in zip(("present", "recorded"), packs, strict=True)
        )
        + ".",
    ]
    if shared and packs[0] and packs[1]:
        lines.append(
            f"Minutes for each accepted pack, same figures: {before / packs[0]:,.1f} present, "
            f"{after / packs[1]:,.1f} recorded."
        )
    if baseline.hourly_cost is not None:
        lines += ["", *_cost(found, baseline.hourly_cost)]
    lines += [
        "",
        "This report draws no conclusion. It compares one record with figures that a person "
        "entered.",
    ]
    return "\n".join(lines) + "\n"


def _cost(found: Comparison, rate: float) -> list[str]:
    """Only hands-on time costs a person's hour here."""
    rows = [row for row in found.shared if row.figure == "hands-on"]
    if not rows:
        return ["Cost: not available. No step has hands-on minutes on both sides."]
    before = sum(row.present or 0.0 for row in rows) / 60 * rate
    after = sum(row.recorded or 0.0 for row in rows) / 60 * rate
    unit = found.baseline.currency or "currency not given"
    return [
        f"Cost of the hands-on time at {rate:,.2f} an hour ({unit}), for "
        f"{', '.join(row.step for row in rows)}: {before:,.2f} present, {after:,.2f} recorded, "
        f"difference {after - before:+,.2f}."
    ]
