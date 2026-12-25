"""Assumption changes in a person's terms, and how a run carries them.

A change to a whole assumption becomes a case with a shock, so one run holds the book before
and after. A change to some ages, some policy years or one column edits a copy of the table for
the new run. The person's own files are never written.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from .cards import NotFound
from .studio import Studio, StudioError

Json = dict[str, Any]
MAX_ROWS = 20_000

# assumption -> (what people call it, start of its table's name)
FAMILIES = {
    "mortality": ("Deaths", "mortality"),
    "morbidity": ("Claims from illness", "morbidity"),
    "lapse": ("Lapses", "lapse_rates"),
    "expense": ("Expenses", "expenses"),
    "inflation": ("Expense inflation", ""),
    "interest": ("Interest rates", "interest_rates"),
    "equity": ("Equity values", ""),
}
RATES = ("mortality", "morbidity", "lapse")  # a shock to these can cover part of the term
CUSTOMERS = r"(?:customers?|people|clients?|policyholders?|members?)"
ALIASES = {
    "mortality": r"mortalit|(?<!accidental )\bdeaths?\b(?! benefit)|\bdying\b|\bdies?\b|\bqx\b"
    r"|pandemic|epidemic",
    "morbidity": r"morbidit|illness|sickness|disabilit|\bill\b",
    "lapse": rf"\blaps|surrender|cancel|persisten|discontinu|\bchurn|attrition|walk away"
    rf"|{CUSTOMERS} (?:\w+ )?(?:leav|left\b|quit|drop out)|\bpaid-?up\b",
    "expense": r"expense|\bcosts?\b(?! (?:of (?:capital|guarantees?)|us|me|the company)\b)"
    r"|overhead|\bdearer\b",
    "inflation": r"inflation",
    "interest": (
        r"interest|discount|yield|\brates? curve|investment returns?|earned rate|risk-?free"
    ),
    "equity": r"equit|stock market|share price|\bstocks\b",
}


class Change(BaseModel):
    """One change to one assumption. Give `multiply_by` or `add`, not both."""

    model_config = ConfigDict(extra="forbid")
    assumption: str = Field(
        description="mortality, morbidity, lapse, expense, inflation, interest, equity, "
        "or the exact name of an input table",
        max_length=80,
    )
    multiply_by: float | None = Field(
        None, gt=0, le=20, description="1.15 raises every rate by 15%; 0.9 lowers it by 10%"
    )
    add: float | None = Field(
        None, ge=-1, le=1, description="Amount added to every rate: 0.01 adds one percentage point"
    )
    column: str | None = Field(
        None, description="Only this column of the table, such as female", max_length=80
    )
    from_age: int | None = Field(None, ge=0, le=130)
    to_age: int | None = Field(None, ge=0, le=130)
    from_year: int | None = Field(None, ge=1, le=100, description="First policy year changed")
    to_year: int | None = Field(None, ge=1, le=100, description="Last policy year changed")


def family(text: str) -> str | None:
    """The assumption an everyday word means."""
    lowered = text.lower()
    if lowered in FAMILIES:
        return lowered
    for name, pattern in ALIASES.items():
        if re.search(pattern, lowered):
            return name
    return None


def number(value: float) -> str:
    return f"{value:.6g}"


def _span(low: int | None, high: int | None, one: str, many: str) -> str:
    if low is None and high is None:
        return ""
    if low == high:
        return f"{one} {low}"
    if low is None:
        return f"{many} up to {high}"
    return f"{many} {low} to {high}" if high is not None else f"{many} {low} and over"


def where(change: Change) -> str:
    parts = [
        change.column or "",
        _span(change.from_age, change.to_age, "age", "ages"),
        _span(change.from_year, change.to_year, "year", "years"),
    ]
    return ", ".join(part for part in parts if part)


def subject(change: Change) -> str:
    name = change.assumption
    plain = FAMILIES[name][0] if name in FAMILIES else name.replace("_", " ").capitalize()
    place = where(change)
    return f"{plain} ({place})" if place else plain


def describe(change: Change) -> str:
    """ "Deaths up 15%"."""
    if change.multiply_by is not None:
        share = (change.multiply_by - 1) * 100
        return f"{subject(change)} {'up' if share > 0 else 'down'} {number(abs(share))}%"
    amount = (change.add or 0) * 100
    points = "point" if math.isclose(abs(amount), 1) else "points"
    return f"{subject(change)} {'up' if amount > 0 else 'down'} {number(abs(amount))} {points}"


def _cell(rows: list[Json], change: Change) -> tuple[Json, str] | None:
    """One rate that a change covers and where it stands: a middle age, or the first year."""
    held = []
    for row in rows:
        value = row["value"]
        if not isinstance(value, float) or value == 0:
            continue
        if not (
            (change.from_age or 0) <= row.get("age", 0) <= (change.to_age or math.inf)
            and (change.from_year or 0) <= row.get("year", 0) <= (change.to_year or math.inf)
        ):
            continue
        if change.column and change.column.lower() not in (str(v).lower() for v in row.values()):
            continue
        held.append(row)
    if not held:
        return None
    row = min(
        held,
        key=lambda row: (
            abs(row.get("age", 45) - 45),
            row.get("year", 0),
            "fixed" not in str(row.get("field", "fixed")),  # an amount, before a share
        ),
    )
    spots = [
        str(value) if isinstance(value, str) else f"{name} {value}"
        for name, value in row.items()
        if name not in ("value", "index")
    ]
    return row, ", ".join(spot.replace("_", " ") for spot in spots)


async def in_rates(studio: Studio, book: str, run_file: str, info: Json, change: Change) -> str:
    """The change as a factor or an amount, and what it does to one of the book's own rates."""
    factor, add = change.multiply_by, change.add or 0
    if factor is not None:
        text = f"{subject(change)} × {number(factor)}"
    else:
        points = "point" if math.isclose(abs(add), 0.01) else "points"
        size = f"{'+' if add > 0 else '−'} {number(abs(add) * 100)} percentage {points}"
        text = f"{subject(change)} {size}"
    table = table_for(change.assumption, info)
    name = table or ("product_parameters" if change.assumption == "inflation" else None)
    about: Json = next((item for item in info["tables"] if item["name"] == table), {})
    found = None
    if name:
        try:
            held = await studio.get(
                f"/api/workspaces/{book}/table", file=run_file, name=name, limit=MAX_ROWS
            )
        except StudioError:
            held = {"columns": [], "rows": []}
        rows = [dict(zip(held["columns"], line, strict=True)) for line in held["rows"]]
        if table is None:
            rows = [
                {"value": row.get("value")}
                for row in rows
                if (row.get("product"), row.get("parameter")) == (info["code"], "Inflation")
            ]
        if "value" in held["columns"]:
            found = _cell(rows, change)
    if found is None:  # no rate to show, so the change is shown on 100
        return (
            f"{text}, so every 100 becomes {number(100 * factor)}" if factor is not None else text
        )
    row, place = found
    for column in about.get("columns", ()):  # "ROI", as the Assumptions page writes it
        column = column if column.isupper() else column.lower()
        plain = re.sub(r"[^a-z]+", " ", column.lower()).strip()
        place = re.sub(rf"\b{re.escape(plain)}$", lambda _: column, place)  # noqa: B023
    old, new = row["value"], row["value"] * (1 if factor is None else factor) + add
    if about.get("units") == ["probability"]:
        new = min(max(new, 0.0), 1.0)
    share = about.get("units") != ["mixed"]
    before, after = (f"{v * 100:.4g}%" if share else f"{v:.6g}" for v in (old, new))
    return f"{text}, so {before} becomes {after}" + (f" ({place})" if place else "")


def case_name(change: Change, first: bool) -> str:
    """The same words in the characters a case name may hold."""
    text = describe(change).replace("%", "pct")
    if not first:
        text = f"Plus {text[0].lower()}{text[1:]}"
    return re.sub(r"[^A-Za-z0-9 _.-]", "", text)[:80].strip()


def shown(changes: list[Change]) -> list[Json]:
    """The changes as the approval card lists them; `path` says which number `after` is."""
    listed = []
    for number_, change in enumerate(changes):
        factor = change.multiply_by is not None
        listed.append(
            {
                "label": subject(change)
                + (", multiplied by" if factor else ", added to each rate"),
                "path": f"changes.{number_}.{'multiply_by' if factor else 'add'}",
                "before": 1 if factor else 0,
                "after": change.multiply_by if factor else change.add,
            }
        )
    return listed


@dataclass
class Applied:
    """What a run needs so that it carries the changes."""

    shocks: list[tuple[Change, Json]] = field(default_factory=list)
    tables: dict[str, Json] = field(default_factory=dict)
    table_changes: list[Change] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _checked(change: Change, info: Json) -> Change:
    known = family(change.assumption)
    tables = [item["name"] for item in info["tables"]]
    named = change.assumption.strip()
    if named not in tables:
        if known is None:
            raise NotFound(
                f'{info["label"]} has no assumption called "{named}". '
                f"You can change: {', '.join(info['supported_shocks'])}, or a table by its name."
            )
        change = change.model_copy(update={"assumption": known})
    if (change.multiply_by is None) == (change.add is None):
        raise NotFound(f"Say how much {subject(change).lower()} should change, such as 10%.")
    if change.multiply_by == 1 or change.add == 0:
        raise NotFound("That leaves the assumption as it is. Give a different amount.")
    for low, high in ((change.from_age, change.to_age), (change.from_year, change.to_year)):
        if low is not None and high is not None and low > high:
            raise NotFound("The range ends before it starts. Give the lower number first.")
    return change


def table_for(words: str, info: Json) -> str | None:
    """The input table a person means: its own name, or the one that holds an assumption."""
    names = [item["name"] for item in info["tables"]]
    plain = words.strip().lower().replace(" ", "_")
    if plain in names:
        return plain
    known = family(words)
    start = FAMILIES[known][1] if known else plain
    held = [name for name in names if start and name.startswith(start)]
    if start in held:
        return start
    return held[0] if held else None


def _shock(change: Change, info: Json) -> Json:
    name = change.assumption
    if name not in info["supported_shocks"]:
        raise NotFound(
            f"{info['label']} does not depend on {FAMILIES[name][0].lower()}. "
            f"You can change: {', '.join(info['supported_shocks'])}."
        )
    if name == "equity":
        drop = 1 - change.multiply_by if change.multiply_by is not None else -(change.add or 0)
        if not 0 < drop < 1:
            raise NotFound("An equity change here is a fall, such as equity down 20%.")
        return {"Additive": drop}
    if name == "expense" and change.add is not None:
        raise NotFound(
            "Expenses mix amounts and percentages, so they change by a percentage, such as 10%."
        )
    shock: Json = (
        {"Multiplicative": change.multiply_by}
        if change.multiply_by is not None
        else {"Additive": change.add}
    )
    if change.from_year is not None or change.to_year is not None:
        if name not in RATES:
            raise NotFound(f"{subject(change)}: change this one for the whole term.")
        shock["Start_Month"] = ((change.from_year or 1) - 1) * 12 + 1
        shock["End_Month"] = change.to_year * 12 if change.to_year else "last"
    return shock


async def _edited(
    studio: Studio, book: str, run_file: str, name: str, change: Change, probability: bool
) -> Json:
    """The table with the change made to the rows and columns it covers."""
    held = await studio.get(
        f"/api/workspaces/{book}/table", file=run_file, name=name, limit=MAX_ROWS
    )
    if held["total"] > len(held["rows"]) or not held["editable"]:
        raise NotFound(f"The table {name} cannot be changed here. Open it on the Assumptions page.")
    columns, rows = held["columns"], [list(line) for line in held["rows"]]
    for key, low, high in (
        ("age", change.from_age, change.to_age),
        ("year", change.from_year, change.to_year),
    ):
        if (low is not None or high is not None) and key not in columns:
            raise NotFound(f"The table {name} has no {key}s, so give a change without them.")
    values = [n for n, item in enumerate(columns) if held["dtypes"].get(item) == "float"]
    wanted = (change.column or "").lower()
    if wanted:
        wide = [n for n in values if columns[n].lower() == wanted]
        texts = [n for n, item in enumerate(columns) if held["dtypes"].get(item) == "text"]
        if wide:
            values, wanted = wide, ""
        elif not any(str(line[n]).lower() == wanted for line in rows for n in texts):
            names = sorted({str(line[n]) for line in rows for n in texts})[:12]
            raise NotFound(
                f'The table {name} has no "{change.column}". It has: {", ".join(names)}.'
            )
    touched = 0
    for line in rows:
        spot = dict(zip(columns, line, strict=True))
        if not (
            (change.from_age or 0) <= spot.get("age", 0) <= (change.to_age or math.inf)
            and (change.from_year or 0) <= spot.get("year", 0) <= (change.to_year or math.inf)
            and (not wanted or any(str(item).lower() == wanted for item in line))
        ):
            continue
        for n in values:
            if line[n] is None:
                continue
            new = line[n] * (change.multiply_by or 1) + (change.add or 0)
            if probability and not 0 <= new <= 1:
                raise NotFound(
                    "That would take some rates below 0 or above 100%. Use a smaller change."
                )
            touched += new != line[n]
            line[n] = new
    if not touched:
        raise NotFound(f"No rate in {name} is in that range, so nothing would change.")
    return {"columns": columns, "rows": rows, "touched": touched}


async def apply(
    studio: Studio, book: str, run_file: str, info: Json, changes: list[Change]
) -> tuple[list[Change], Applied]:
    """Work out how the run carries each change, or say why it cannot."""
    done, checked = Applied(), []
    for given in changes:
        change = _checked(given, info)
        checked.append(change)
        name = change.assumption
        table = table_for(name, info)
        about: Json = next((item for item in info["tables"] if item["name"] == table), {})
        by_year = change.from_year is not None or change.to_year is not None
        in_table = (
            name not in FAMILIES
            or change.column is not None
            or change.from_age is not None
            or change.to_age is not None
            or (
                by_year
                and any("year" in kind or "annual" in kind for kind in about.get("kinds", ()))
            )
        )
        if not in_table:
            if any(name == other.assumption for other, _ in done.shocks):
                raise NotFound(f"{subject(change)} is changed twice. Put it in one change.")
            done.shocks.append((change, _shock(change, info)))
            continue
        if table is None:
            raise NotFound(f"{info['label']} has no table for {subject(change).lower()}.")
        if table in done.tables:
            raise NotFound(f"The table {table} is changed twice. Make one change at a time.")
        probability = about.get("units") == ["probability"]
        edited = await _edited(studio, book, run_file, table, change, probability)
        done.notes.append(f"{edited.pop('touched'):,} rates change in {table}.")
        done.tables[table] = edited
        done.table_changes.append(change)
    return checked, done
