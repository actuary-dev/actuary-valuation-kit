"""The figures to show from a connected product's run or example checks."""

import math
import re
from decimal import Decimal
from html import escape
from pathlib import Path
from typing import Any

import polars as pl

from avk.extend.child import PASSED
from avk.extend.create import base_factory
from avk.extend.guard import BUILD
from avk.extend.label import last_report
from avk.extend.packages import Package
from avk.outputs.labels import column_label, in_currency, product_label, run_type_label
from avk.products.registry import ProductFactory, ProductRegistry
from avk.replication.labels import basis_label
from avk.review.finished import PATH, STEP, FinishedRun
from avk.runs.jobs.manifest import read_record
from avk.runs.operator.dictionary import TABLE_BOTH, Entry, product_entries
from avk.runs.operator.measures import AGGREGATE, REGISTER
from avk.runs.pairing import currency_of
from avk.runtime.errors import InputError

Json = dict[str, Any]


def _plain(text: str) -> str:
    """Keep a name on one line, even when it contains Markdown or HTML."""
    return re.sub(r"([\\`*_~|\[\]])", r"\\\1", escape(" ".join(text.split()), quote=False))


def _entries(factory: ProductFactory, kind: str = "Valuation") -> dict[str, Entry]:
    return {e.Output: e for e in product_entries(factory, kind) if e.Table == TABLE_BOTH}


def _figures_table(
    figures: Json, entries: dict[str, Entry], base: str, currency: str | None, heading: str
) -> str:
    lines = [f"| Result | Column | Unit | {heading} |", "| --- | --- | --- | ---: |"]
    bases = dict.fromkeys(basis_label(entries[n].Basis) for n in figures if n in entries)
    for name, value in figures.items():
        if not re.fullmatch(r"[A-Z0-9_]+", name):
            raise InputError("Check the column names in the results.")
        if value is None:
            number = "Missing"
        elif isinstance(value, float) and not math.isfinite(value):
            number = str(value)
        elif isinstance(value, int | float):
            number = format(Decimal(str(value)), ",f")
        elif value in ("nan", "inf", "-inf"):
            number = value
        else:
            raise InputError("A result is not a number. Check the output table.")
        entry = entries.get(name)
        declared = REGISTER.get((base, AGGREGATE, name))
        units = declared.units if declared else entry.Units if entry else "Not recorded"
        unit = in_currency(units, currency or "currency not stated")
        label = entry.Name if entry else column_label(name)
        lines.append(f"| {_plain(label)} | `{name}` | {_plain(unit)} | {number} |")
    basis = ", ".join(bases) or "Not recorded"
    return f"**Basis** {_plain(basis)}\n\n" + "\n".join(lines)


def totals(output: Path, run_id: str) -> tuple[list[Json], list[str]]:
    """Read the aggregate results at each product's reporting step, one row per scenario."""
    sections = [
        f"**Run** {run_id}\n\n"
        "Each case and scenario shows the recorded aggregate values at the product's reporting "
        "step. Zero values, individual policies, other steps and other tables are omitted. "
        "Missing, nan and inf are unavailable or undefined values. Do not add scenarios together."
    ]
    if output.resolve() != output.absolute():
        raise InputError("Remove links from the results folder and run again.")
    aggregates = set()
    for path in output.rglob("*"):
        if path.is_symlink() or path.is_junction():
            raise InputError("Remove links from the results folder and run again.")
        if path.stem.endswith("_aggregate_output") and path.suffix in (".csv", ".parquet"):
            aggregates.add(path.relative_to(output).as_posix())
    record = read_record(output)
    for name in record.get("outputs") or {}:
        if (
            name.endswith(("_aggregate_output.csv", "_aggregate_output.parquet"))
            and name not in aggregates
        ):
            raise InputError("An aggregate file is missing. Run the product again.")
    settings = record.get("settings") or {}
    kind = settings.get("Run_Type", "Valuation")
    date = settings.get("Valuation_Date", "Not recorded")
    sections.append(f"**Run type** {run_type_label(kind)} · **Valuation date** {date}")
    if record.get("status") == "completed" and not aggregates:
        return [], [
            *sections,
            "No aggregate tables. Use describe_run to see the available outputs.",
        ]
    run = FinishedRun(output)
    products = ProductRegistry.default()
    found = []
    entries: dict[str, dict[str, Entry]] = {}
    for table in run.named("aggregate"):
        code = table.product
        assert code is not None
        factory = products.for_code(code)
        step = factory.case_impact_step
        case = table.case or "Base"
        base = factory.made_from
        label = product_label(code) if code == base else factory.definition().LABEL
        title = (
            f"**Product** {_plain(label)} (`{code}`) · **Case** {_plain(case)} · **Step** {step}"
        )
        if run.altered(table):
            raise InputError("An aggregate file has changed. Run the product again.")
        if STEP not in table.columns:
            raise InputError("The aggregate table lacks Projection_Step. Run the product again.")
        frame = table.scan().filter(pl.col(STEP).cast(pl.Float64) == step).collect()
        if frame.is_empty():
            sections.append(f"{title}\n\nNo reporting row. Check the aggregate table.")
            continue
        if code not in entries:
            entries[code] = _entries(factory, kind)
        currency = run.currency(code, case) or run.settings.get("Currency")
        seen = set()
        for row in frame.iter_rows(named=True):
            del row[STEP]
            keys = {PATH: row.pop(PATH)} if PATH in row else {}
            scenario = keys.get(PATH)
            if scenario in seen:
                raise InputError("The reporting row is repeated. Check the aggregate table.")
            seen.add(scenario)
            figures = {
                name: str(value) if isinstance(value, float) and not math.isfinite(value) else value
                for name, value in row.items()
                if value != 0
            }
            found.append({"table": table.source.stem, **keys, "figures": figures})
            sections.append(title + (f" · **Scenario** {_plain(str(scenario))}" if keys else ""))
            sections.append(
                _figures_table(figures, entries[code], base, currency, "Value")
                if figures
                else "No nonzero values at this step."
            )
    if not found:
        sections.append("No aggregate results were available at the reporting steps.")
    return found, sections


def comparison_table(package: Package) -> list[str]:
    build = package.folder / BUILD
    for path in (build / "report.json", build / "output" / "run_record.json"):
        if path.resolve() != path:
            raise InputError("Remove links from the product's check results and check it again.")
    report = last_report(package) or {}
    sections = [
        f"**Example valuation** {_plain(package.name)} (`{package.code}`) "
        f"against {product_label(package.base)} (`{package.base}`)",
        "For each changed column shared by both products, the checks subtract the base total "
        "from the new total over all example policies and steps. Changes can cancel out. "
        "These figures do not show individual changes or use your policy data.",
    ]
    changed = report.get("changed") or []
    if not changed:
        compared = any(
            item["name"] == f"What changed from {package.base}" and item["status"] == PASSED
            for item in report.get("checks", ())
        )
        return [
            *sections,
            "No shared results changed."
            if compared
            else "No current comparison is available. Run check_product first.",
        ]
    if any(not r.get("column") or r.get("sum_of_changes") is None for r in changed):
        raise InputError("A change is missing its column or value. Check the product again.")
    figures = {r["column"]: r["sum_of_changes"] for r in changed}
    if len(figures) != len(changed):
        raise InputError("The report repeats a result. Check the product again.")
    record = read_record(build / "output")
    settings = record.get("settings") or {}
    currency = currency_of(record, package.code) or settings.get("Currency")
    return [
        *sections,
        f"**Valuation date** {settings.get('Valuation_Date', 'Not recorded')}",
        _figures_table(
            figures, _entries(base_factory(package.base)), package.base, currency, "Change"
        ),
    ]
