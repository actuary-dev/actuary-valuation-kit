"""Checks product and regulation tables against the field catalogue in `fields.csv`: one
source of truth for each field's kind, allowed values, range and meaning."""

import csv
from dataclasses import dataclass
from importlib.resources import files
from typing import Literal, cast

import numpy as np
import polars as pl

from avk.inputs.validation import Issue, Stage

Kind = Literal["flag", "code", "int", "rate", "amount", "multiple"]


@dataclass(frozen=True)
class FieldRule:
    """One numeric field: `allowed` lists the only values for flags and codes; `minimum`
    and `maximum` bound the others (closed unless `minimum_open` / `maximum_open`)."""

    name: str
    kind: Kind
    allowed: frozenset[float] | None
    minimum: float | None
    maximum: float | None
    maximum_open: bool
    minimum_open: bool = False
    meaning: str = ""


def read_rules(package: str) -> dict[str, tuple[FieldRule, ...]]:
    """The field rules of a product's `fields.csv` by table, in file order. `>` before a
    minimum and `<` before a maximum exclude the bound itself."""
    text = files(package).joinpath("fields.csv").read_text(encoding="utf-8")
    tables: dict[str, tuple[FieldRule, ...]] = {}
    for row in csv.DictReader(text.splitlines()):
        low, high = row["minimum"], row["maximum"]
        bound = int if row["kind"] == "int" else float
        rule = FieldRule(
            row["name"],
            cast(Kind, row["kind"]),
            frozenset(map(float, row["allowed"].split())) if row["allowed"] else None,
            bound(low.removeprefix(">")) if low else None,
            bound(high.removeprefix("<")) if high else None,
            maximum_open=high.startswith("<"),
            minimum_open=low.startswith(">"),
            meaning=row["meaning"],
        )
        tables[row["table"]] = (*tables.get(row["table"], ()), rule)
    return tables


_RULES = read_rules("avk.products.unit_linked")
VARIANT_FIELDS = _RULES["variant"]
STRATEGY_FIELDS = _RULES["strategy"]
FUND_FIELDS = _RULES["fund"]
CAP_FIELDS = _RULES["cap"]
DISC_CAP_FIELDS = _RULES["disc_cap"]
SCALE_FIELDS = _RULES["scale"] + DISC_CAP_FIELDS
RIY_FIELDS = _RULES["riy"]


def _number(value: float) -> str:
    return f"{value:g}"


def table_fault(table: str, message: str, column: str | None = None) -> Issue:
    return Issue(
        "error",
        message,
        "basis.invalid_table",
        table=table,
        column=column,
        accepted=message,
        action=f"Correct {table} before preparing policies",
        stage=Stage.BASIS,
    )


def table_rule(table: str, rule: str) -> Issue:
    """A broken rule of a table, in a message that starts with the table's name."""
    return table_fault(table, f"{table}: {rule}")


def check_rules(frame: pl.DataFrame, rules: tuple[FieldRule, ...], table: str) -> list[str]:
    return [f.message for f in rule_findings(frame, rules, table)]


def rule_findings(frame: pl.DataFrame, rules: tuple[FieldRule, ...], table: str) -> list[Issue]:
    """Messages for every field of `frame` (one column per rule) that breaks its rule."""
    messages = []
    for rule in rules:
        if rule.name not in frame.columns:
            messages.append(table_fault(table, f"{table}: missing field {rule.name}", rule.name))
            continue
        values = frame[rule.name].cast(pl.Float64, strict=False).to_numpy()
        prefix = f"{table}: {rule.name}"
        if not np.isfinite(values).all():
            messages.append(table_fault(table, f"{prefix} must be finite", rule.name))
            continue
        if rule.allowed is not None:
            if not np.isin(values, sorted(rule.allowed)).all():
                allowed = ", ".join(_number(v) for v in sorted(rule.allowed))
                messages.append(
                    table_fault(table, f"{prefix} must be one of [{allowed}]", rule.name)
                )
            continue
        if rule.kind == "int" and not np.equal(values, np.floor(values)).all():
            messages.append(table_fault(table, f"{prefix} must be an integer", rule.name))
        if rule.name in ("variant_id", "regime_id", "revival_years"):
            scaled = values * 12 if rule.name == "revival_years" else values
            if (scaled >= 2**63).any():
                messages.append(
                    table_fault(table, f"{prefix} exceeds the model point integer range", rule.name)
                )
        if rule.minimum is not None:
            if rule.minimum_open and (values <= rule.minimum).any():
                messages.append(
                    table_fault(table, f"{prefix} must exceed {_number(rule.minimum)}", rule.name)
                )
            elif not rule.minimum_open and (values < rule.minimum).any():
                messages.append(
                    table_fault(
                        table, f"{prefix} must be at least {_number(rule.minimum)}", rule.name
                    )
                )
        if rule.maximum is not None:
            if rule.maximum_open and (values >= rule.maximum).any():
                messages.append(
                    table_fault(table, f"{prefix} must be below {_number(rule.maximum)}", rule.name)
                )
            elif not rule.maximum_open and (values > rule.maximum).any():
                messages.append(
                    table_fault(
                        table, f"{prefix} must be at most {_number(rule.maximum)}", rule.name
                    )
                )
    return messages
