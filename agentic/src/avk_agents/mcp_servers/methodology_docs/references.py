"""Pair documented output columns and stored settings with citations (plan §6.3 and A10)."""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence

import polars as pl

from avk_agents.schemas.docs import ColumnReference, Passage, SettingExplanation
from avk_agents.schemas.names import column_name
from avk_agents.schemas.provenance import canonical_json

from .lineage import dictionary

OUTPUT_COLUMNS = "docs/reference/output-columns.md"
RUN_FILE = "docs/reference/run-file.md"
ANALYSIS_SETTINGS = "docs/reference/analysis-settings.md"

_REPORT_MODES = ("Sensitivities", "StressCapital", "IFRS17", "TechnicalProvisions")
_SETTING_SECTIONS = frozenset(
    {
        "IFRS17",
        "Technical_Provisions",
        "Stress_Set",
        "Settings",
        "Operational_Risk",
        "Dynamic_Lapse",
        "Scenario_Summary",
        "Output_Request",
    }
)
# Only expose free-text values from settings with an actuarial or operational meaning.
_TEXT_SETTINGS = frozenset(
    {
        "Valuation_Date",
        "Run_Type",
        "Device",
        "Products_to_run",
        "Products_To_Run",
        "RA_Method",
        "Discount_Curve",
        "Current_Curve",
        "Locked_In_Curve",
        "Capital_Pooling",
        "Aggregation",
        "Basis_Version",
        "Currency",
        "Model",
        "Method",
    }
)
_TOKEN_VALUE = re.compile(r"(?=.*[A-Za-z]|\d{4}-\d{2}-\d{2}$)[A-Za-z0-9_.-]{1,80}")


def output_column(
    name: str,
    products: tuple[str, ...],
    passages: Sequence[Passage],
) -> ColumnReference | None:
    """Read the dictionary, with a direct link to the pinned output schema (§6.3). The name may
    be spelled in any way, and so may the pinned page: names were not always in capitals."""
    name = column_name(name)
    for mode in ("Valuation", *_REPORT_MODES):
        rows = dictionary(products, mode).filter(pl.col("Output") == name)
        if rows.height:
            break
    else:
        return None
    codes = tuple(sorted(rows["Product"].unique()))

    # Shared labels can have different definitions. Return fields common to all matching entries.
    def common(field: str) -> str | None:
        values = rows[field].unique()
        return str(values[0]) if len(values) == 1 and values[0] else None

    descriptions = tuple(sorted(set(filter(None, rows["Description"].to_list()))))
    numerator, denominator, ratio_sign = map(common, ("Numerator", "Denominator", "Ratio_Sign"))
    ratio = None
    if numerator and denominator:
        prefix = f"{float(ratio_sign):+g} x " if ratio_sign is not None else ""
        ratio = f"{prefix}{numerator} / {denominator}"
    marker = f"`{name}`".lower()
    found = [p for p in passages if marker in p.text.lower() and p.product in codes]
    exact = (p for p in found if f"| {marker} |" in p.text.lower())
    matched = next(exact, None) or next(iter(found), None)
    return ColumnReference(
        column=name,
        source=common("Source"),
        basis=common("Basis"),
        sign=common("Sign"),
        description=" / ".join(descriptions) or f"Engine output column {name}.",
        ratio_definition=ratio,
        products=codes,
        passage=matched,
    )


def _setting_evidence(
    key: str,
    passages: Sequence[Passage],
) -> tuple[str, Passage | None]:
    parts = key.split(".")
    setting = parts[-1]
    if len(parts) > 1:
        # The same leaf (for example Current_Curve) can have different meanings by section.
        section = "Stress_Set" if "Stress_Set" in parts[:-1] else parts[0]
        passages = [p for p in passages if p.path == RUN_FILE or p.anchor == section.lower()]
    quoted = "\x60" + setting + "\x60"
    token = re.compile(rf"(?<![\w]){re.escape(setting)}(?![\w])")
    for passage in passages:
        for line in passage.text.splitlines():
            if not line.startswith("|"):
                continue
            cols = [piece.strip() for piece in line.strip("|").split("|")]
            if len(cols) >= 4 and quoted in cols[:2] and passage.path == RUN_FILE:
                return f"Required: {cols[2]}. Schema: {cols[3]}", passage
            if len(cols) >= 2 and cols[0] in {setting, quoted}:
                return cols[1], passage
    for passage in passages:
        # The nested definitions and separate analysis reference use prose or JSON Schema.
        lines = passage.text.splitlines()
        for i, line in enumerate(lines):
            if not token.search(line) or (passage.path == RUN_FILE and f'"{setting}"' not in line):
                continue
            if passage.path == RUN_FILE:
                excerpt = " ".join(piece.strip() for piece in lines[i + 1 : i + 4])
                return f"Run-file schema for {setting}. {excerpt}", passage
            start = i
            while start > 0 and lines[start - 1].strip() and not lines[start - 1].startswith("#"):
                start -= 1
            end = i + 1
            while end < len(lines) and lines[end].strip() and not lines[end].startswith("#"):
                end += 1
            return " ".join(lines[start:end]), passage
    return "No explanation for this setting in the run's pinned reference.", None


def _setting_values(settings: dict[str, object], parent: str = "") -> Iterator[tuple[str, object]]:
    for name, value in sorted(settings.items()):
        key = f"{parent}.{name}" if parent else name
        yield key, value
        if name in _SETTING_SECTIONS and isinstance(value, dict):
            yield from _setting_values(value, key)


def _safe_value(setting: str, value: object, documented: bool) -> str:
    if value is None:
        return "null"
    if documented and isinstance(value, (int, bool, float)):
        return canonical_json(value).decode("utf-8")
    if setting in _TEXT_SETTINGS:
        if isinstance(value, str) and _TOKEN_VALUE.fullmatch(value):
            return value
        if (
            setting in {"Products_to_run", "Products_To_Run"}
            and isinstance(value, list)
            and all(isinstance(item, str) and _TOKEN_VALUE.fullmatch(item) for item in value)
        ):
            return canonical_json(value).decode("utf-8")
    return "[redacted]"


def explain_settings(
    settings: dict[str, object],
    passages: Sequence[Passage],
) -> list[SettingExplanation]:
    """Document settings and omit file locations or arbitrary nested values (plan §6.3 and R9)."""
    result = []
    for qualified, value in _setting_values(settings):
        name = qualified.rsplit(".", 1)[-1]
        explanation, passage = _setting_evidence(qualified, passages)
        if "." in qualified and passage is None:
            continue
        result.append(
            SettingExplanation(
                setting=qualified,
                value=_safe_value(name, value, documented=passage is not None),
                explanation=explanation,
                passage=passage,
            )
        )
    return result
