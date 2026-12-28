"""Review the basis beside an import and prepare a separate run file."""

import math
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

import polars as pl

from avk.demo.generate import generate
from avk.onboarding.contracts import _registry
from avk.onboarding.importing import _digest, _read_manifest
from avk.onboarding.mapping import load_mapping
from avk.products.registry import made_from
from avk.runs.workbench import describe_product, describe_run, read_input
from avk.runtime.errors import AvkError, InputError


@dataclass(frozen=True)
class BasisItem:
    """Identify one table or actuarial check to review before a run."""

    name: str
    category: str
    meaning: str
    file: str | None = None
    present: bool | None = None
    format: str | None = None
    origin: Literal["demonstration", "supplied"] | None = None


def _modal_check(run_file: str | Path, product: str, mapping_file: Path | None) -> str:
    prompt = "Confirm the basis uses the same modal factors as the import mapping."
    if mapping_file is None:
        return prompt
    mapping = load_mapping(mapping_file)
    factors = {
        name: value.modal_factors
        for name, value in mapping.fields.items()
        if value.unit == "instalment"
    }
    if not factors:
        return prompt
    try:
        table = read_input(run_file, "premium_frequency_factors")
        field = (
            _registry().for_code(product).assumption_spec().parameter_column or product
        ).lower()
        selected = table.filter(pl.col("field").str.to_lowercase() == field)
        observed = dict(
            zip(
                selected["frequency"].cast(pl.Int64).to_list(),
                selected["value"].cast(pl.Float64).to_list(),
                strict=True,
            )
        )
    except (AvkError, OSError, pl.exceptions.PolarsError):
        return prompt + " The frequency factor table could not be read."
    differences = [
        f"{name} at frequency {frequency}"
        for name, entries in factors.items()
        for frequency, factor in entries.items()
        if int(frequency) not in observed
        or not math.isclose(observed[int(frequency)], factor, rel_tol=1e-12)
    ]
    if differences:
        return (
            "The basis differs from the mapping or lacks a factor for "
            + ", ".join(differences)
            + "."
        )
    return "The stated import factors match the run file's frequency factor table."


def channel_problem(run_file: str | Path, product: str, policies: pl.DataFrame) -> str:
    """The channels of an imported book that the basis tables do not hold, or an empty text.
    Without this check the run itself stops, after the book has been attached."""
    if "Distribution Channel" not in policies:
        return ""
    used = set(policies["Distribution Channel"].cast(pl.String).unique().to_list())
    tables = {table.name for table in describe_product(_registry().for_code(product)).tables}
    missing: set[str] = set()
    gaps = []
    for item in describe_run(run_file).inputs:
        if item.name not in tables or not item.exists:
            continue
        table = read_input(run_file, item.name)
        if "channel" not in table.columns:
            continue
        held = set(table["channel"].cast(pl.String).drop_nulls().unique().to_list())
        if absent := used - held:
            missing |= absent
            gaps.append(f"{item.name} (it has {', '.join(sorted(held))})")
    if not gaps:
        return ""
    return (
        f"Distribution Channel {', '.join(sorted(missing))} is in the imported book but not in "
        f"{'; '.join(gaps)}. Match the channel codes again, or use tables that hold them."
    )


def basis_checklist(run_file: str | Path, product: str) -> list[BasisItem]:
    """List the basis files, their demo provenance and the confirmations an actuary makes."""
    description = describe_run(run_file)
    factory = _registry().for_code(product)
    info = describe_product(factory)
    declared = {item.name: item for item in description.inputs}
    policy = declared.get(factory.policy_table)
    mapping_file = None
    if policy and policy.path:
        folder = Path(policy.path).parent
        if (folder / "import.json").is_file() and (folder / "mapping.json").is_file():
            try:
                record = _read_manifest(folder)
                if (
                    record["output"]["file"] == Path(policy.path).name
                    and record["product"] == product
                ):
                    mapping_file = folder / "mapping.json"
            except (OSError, ValueError, TypeError, KeyError):
                raise InputError(
                    "Cannot read the attached import record. Verify the import."
                ) from None
    result = []
    with TemporaryDirectory() as temporary:
        demo = describe_run(generate(Path(temporary), made_from(product), 1, 1))
        demo_paths = {
            item.name: Path(item.path) for item in demo.inputs if item.exists and item.path
        }
        policy_names = {
            factory.policy_table,
            *factory.companion_tables,
            *factory.optional_companion_tables,
        }
        for table in info.tables:
            name = table.name
            if name in policy_names:
                continue
            item = declared.get(name)
            path = Path(item.path) if item and item.path else None
            demo_path = demo_paths.get(name)
            present = item.exists if item else False
            origin: Literal["demonstration", "supplied"] = "supplied"
            if present and path and demo_path and _digest(path) == _digest(demo_path):
                origin = "demonstration"
            description_of_units = ", ".join(table.units)
            meaning = "Confirm the table applies to this book and valuation date."
            if description_of_units:
                meaning += f" Check units ({description_of_units})."
            result.append(
                BasisItem(
                    name,
                    table.category,
                    meaning,
                    path.name if path else None,
                    present,
                    item.format if item else table.format,
                    origin,
                )
            )
    result.extend(
        [
            BasisItem(
                "Basis version and effective date",
                "Review",
                "Confirm the basis version is effective for the valuation date.",
            ),
            BasisItem("Modal factors", "Review", _modal_check(run_file, product, mapping_file)),
            BasisItem(
                "Reinsurance terms", "Review", "Confirm treaty terms and the policies they cover."
            ),
            BasisItem("Expense units", "Review", "Confirm currency, scale and expense timing."),
            BasisItem(
                "Projection term",
                "Review",
                "Confirm the projection covers the last maturity in the import.",
            ),
        ]
    )
    return result
