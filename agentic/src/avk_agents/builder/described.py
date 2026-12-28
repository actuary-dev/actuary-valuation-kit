"""A reserving basis from its settings: a package written, proved and reported without a model.

The chat fills in the settings and the person approves them. The formulas, the second calculation
and the hand calculation are then all written by the engine from the same description."""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from avk import api
from pydantic import Field

from avk_agents.assistant.reading import listed
from avk_agents.assistant.specs import Args
from avk_agents.builder import engine
from avk_agents.builder.engine import Label, Second
from avk_agents.builder.loop import Build, Stopped, check_lines
from avk_agents.builder.shapes import BASES

PERCENT = {
    "interest_rate": "Interest, % a year",
    "interest_margin": "Added to the interest curve, percentage points",
    "interest_minimum": "Lowest interest, % a year",
    "mortality_margin": "Added to the death rates, %",
    "lapse_margin": "Added to the lapse rates, %",
    "expense_margin": "Added to the renewal expenses, %",
    "expense_inflation": "Expense inflation, % a year",
    "zillmer_rate": "Zillmer allowance, % of the sum assured",
}

AVK, AGAIN = "AVK, from your settings", "other code that comes with AVK"  # for the label
# The products that a basis can be added to, in words.
CARRIERS = {code: BASES[code] for code in ("TERM", "NONPAR_SAVINGS")} | {
    "IMMEDIATE_ANNUITY": "Immediate annuity"
}


class BasisArgs(Args):
    """Every setting that is left out keeps its usual value, which the proposal shows."""

    product: Literal["TERM", "NONPAR_SAVINGS", "IMMEDIATE_ANNUITY"] = Field(
        description="The product that gets it"
    )
    name: str = Field(description="A few plain words, such as Gross premium reserve")
    key: str = Field(description="2 to 12 small letters or digits for the results, such as gpr")
    method: Literal["gross premium", "net premium"] = Field(
        description="An annuity has gross premium only"
    )
    floor: Literal["zero", "surrender value", "none"] = Field(
        "zero",
        description="The least a reserve can be, usually zero. Term has no surrender value",
    )
    interest_rate: float | None = Field(
        None, description="A level rate in percent: 3 means 3% a year. Give this or a curve"
    )
    curve: Literal["roi", "vroi"] | None = Field(
        None,
        description="The book's own curve: roi is best estimate, vroi is the valuation rate. "
        "Only for a gross premium. The annuity has vroi only",
    )
    interest_margin: float | None = Field(
        None, description="Percentage points added to the curve: -0.5 lowers it by half a point"
    )
    interest_minimum: float | None = Field(None, description="Percent. Only with a curve")
    mortality_margin: float | None = Field(
        None, description="Percent added to each death rate: 20 means 1.2 times"
    )
    lapses: bool | None = Field(None, description="Gross premium only; usually included")
    lapse_margin: float | None = Field(None, description="Percent added to each lapse rate")
    expenses: bool | None = Field(None, description="Gross premium only; usually included")
    expense_margin: float | None = Field(None, description="Percent added to renewal expenses")
    commission: bool | None = Field(None, description="Gross premium only; usually included")
    expense_inflation: float | None = Field(None, description="Percent a year")
    zillmer_rate: float | None = Field(
        None, description="Percent of the sum assured. Net premium only"
    )
    reinsurance: bool | None = Field(
        None,
        description="Term only. The reserve after reinsurance, with the cover that the product "
        "cedes; usually before it",
    )
    capital: bool | None = Field(
        None, description="Also show the capital this basis would require; usually not"
    )


def as_toml(args: BasisArgs) -> str:
    """The engine's description of the basis, with only the settings that were given."""

    def share(value: float | None) -> float | None:
        return None if value is None else round(value / 100, 12)

    parts: dict[str, dict[str, Any]] = {
        "": {
            "name": args.name,
            "key": args.key,
            "method": args.method,
            "floor": args.floor,
            "reinsurance": args.reinsurance,
            "capital": args.capital,
        },
        "interest": {
            "rate": share(args.interest_rate),
            "curve": args.curve,
            "margin": share(args.interest_margin),
            "minimum": share(args.interest_minimum),
        },
        "mortality": {"margin": share(args.mortality_margin)},
        "lapse": {"include": args.lapses, "margin": share(args.lapse_margin)},
        "expenses": {
            "include": args.expenses,
            "margin": share(args.expense_margin),
            "commission": args.commission,
            "inflation": share(args.expense_inflation),
        },
        "zillmer": {"rate": share(args.zillmer_rate)},
    }
    lines = []
    for part, held in parts.items():
        given = {name: value for name, value in held.items() if value is not None}
        if given:
            lines += [f"\n[{part}]"] if part else []
            lines += [f"{name} = {json.dumps(value)}" for name, value in given.items()]
    return "\n".join(lines) + "\n"


def numbers(basis: engine.Basis) -> dict[str, float]:
    """The settings that are numbers, in percent, the usual ones included."""
    held = {name.removeprefix(f"{basis.key}_"): value for name, value in basis.parameters.items()}
    return {name: round(held[name] * 100, 10) for name in PERCENT if name in held}


def product_name(args: BasisArgs) -> str:
    """The product that carries the basis: both sit in one list, so the name says which it is."""
    name = args.name.strip()
    small = name if name[1:2].isupper() else name[:1].lower() + name[1:]
    return f"{CARRIERS[args.product]} with {small}"


def in_words(basis: engine.Basis, base: str) -> str:
    """The choices of a basis that are not numbers."""
    product = CARRIERS[base].lower()
    if base == "IMMEDIATE_ANNUITY":
        said = [
            "A reserve for the immediate annuity: the payments still to come, while the annuitant "
            "lives or the guarantee lasts"
            + (", with the expense of each payment." if basis.expenses else ", without expenses.")
        ]
    elif basis.net:
        said = [
            f"A net premium reserve for {product}: a level premium is worked out from the "
            "benefits, the death rates and the interest alone. There are no lapses and no expenses."
        ]
    else:
        counted = [
            word
            for word, included in (
                ("lapses", basis.lapses),
                ("expenses", basis.expenses),
                ("commission", basis.commission),
            )
            if included
        ]
        left = [w for w in ("lapses", "expenses", "commission") if w not in counted]
        said = [
            f"A gross premium reserve for {product}: later benefits"
            + (f", {listed(counted)}" if counted else "")
            + " less the premiums that are really paid."
            + (f" Left out: {listed(left)}." if left else "")
        ]
    if basis.curve:
        curve = {"roi": "best estimate", "vroi": "valuation"}[basis.curve]
        said.append(f"Interest follows the {curve} curve ({basis.curve}).")
    said.append(
        {
            "zero": "A reserve is never below zero.",
            "surrender value": "A reserve is never below the surrender value.",
            "none": "A reserve can be negative.",
        }[basis.floor]
    )
    if basis.reinsurance:
        said.append(
            "It is after reinsurance: the product's ceded share of the cover above its retention "
            "is ceded, at the reinsurer's own death rates."
        )
    elif base == "TERM":
        said.append("It is before reinsurance.")
    if basis.capital:
        said.append("The capital it would require is a result too.")
    if basis.held:
        said.append("It is the reserve held.")
    return " ".join(said)


class Described(Build):
    """The build of one described basis."""

    def _run(self) -> None:
        state = self.state
        held = state.spec or {}
        self.stage("code", "Writing the basis")
        try:
            folder = self._package(held["base"], held["name"])
            engine.write_basis_checks(folder)
        except (engine.AvkError, OSError) as error:
            raise Stopped(f"The basis cannot be written: {error}") from error
        self.stage("checks", "Comparing it with the second calculation")
        report = self.check(folder, compare=True)
        if not report.proven:
            first = next((c for c in report.checks if c["status"] == "failed"), None)
            why = f"{first['name']}. {first['detail']}" if first else "a check is still open."
            raise Stopped(f"The basis is not proven: {why}")
        moved = {item["column"] for item in report.changed}
        if surprise := sorted(moved - set(held.get("moves", ()))):
            raise Stopped(
                f"A result moved that was not in the list: {api.column_label(surprise[0])}"
            )
        now = datetime.now().astimezone().isoformat(timespec="seconds")
        label = Label(report.digest, now, AVK, (Second(AGAIN, "agrees"),),
                      engine.unchecked(report.checks))  # fmt: skip
        label.write(folder)
        state.report = basis_report(folder, held, report, label)
        self.end("ready", "ready", "Every check passes. Read the report, then use it if it is "
                 "right.")  # fmt: skip
        self.told("ready", {"code": report.code, "proven": report.proven})

    def _package(self, base: str, name: str) -> Path:
        """The product with the basis added, and the product alone to show what was added."""
        state = self.state
        description = self.original.parent / "basis.toml"
        description.write_text(state.basis, encoding="utf-8", newline="\n")
        basis = engine.read_basis(description, base)
        start = f"{base.split('_')[-1].lower()}-{basis.key}{'-held' if basis.held else ''}"
        slug, number = start, 1
        while engine.package_folder(self.workspace, slug).exists():
            number += 1
            slug = f"{start}-{number}"
        folder = engine.new_package(self.workspace, slug, base, name=name, basis=description)
        state.slug = slug
        plain = engine.new_package(self.original.parent / "plain", slug, base, name=name)
        shutil.move(plain, self.original)
        return folder


def basis_report(folder: Path, held: dict[str, Any], report: engine.Report, label: Label) -> str:
    """What was built and what was checked, from the files and not from memory."""
    basis = engine.read_basis(folder / "basis.toml", held["base"])
    settings = numbers(basis)
    lines = [
        f"# {held['name']} ({report.code})",
        "",
        *(f"- {line}" for line in label.lines()),
        "",
        "The settings below are what was built. Only you can say that you meant this basis.",
        "",
        "## The basis",
        "",
        in_words(basis, held["base"]),
        "",
        *(f"- {PERCENT[name]}: {value:g}" for name, value in settings.items()),
        "",
        *_effect(basis, held["base"], report),
        "",
        "## Checks",
        "",
        *check_lines(report),
        "",
        "No AI model wrote formulas.",
        "",
        "## Not covered",
        "",
        "- The example policies and rates are invented. Test your own data before use.",
        "- Whether the basis meets your rules is for you to decide.",
        *(
            ["- The new basis is before reinsurance. The reserve it is compared with is after it."]
            if held["base"] == "TERM" and not basis.reinsurance and not basis.held
            else []
        ),
        f"- It runs in {engine.run_types(held['base'])}, and in no other kind of run.",
        "",
        (folder / "checks" / "hand.md").read_text(encoding="utf-8").replace("# ", "## ", 1),
    ]
    return "\n".join(lines)


def _effect(basis: engine.Basis, base: str, report: engine.Report) -> list[str]:
    """What the basis does to the results that the product already had."""
    product = CARRIERS[base].lower()
    if not basis.held:
        return [
            f"The rest of the product is {product}, unchanged: its reserve held, its best estimate "
            "and its other results do not move. Shocks to a run do not move the new basis."
        ]
    labels = sorted(api.column_label(item["column"]) for item in report.changed)
    return [
        f"It takes the place of the reserve held of {product}, so {len(labels)} results move. They "
        "are the ones you approved:",
        "",
        *(f"- {label}" for label in labels),
        "",
        "Every other result is the same to the last digit on the example policies.",
    ]
