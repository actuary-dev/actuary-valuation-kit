"""The United States statutory reserves of a run, from its file `us_reserves.csv`: one row for each
product and item, with the amount and how it was decided."""

from __future__ import annotations

import re
from typing import Any

from avk import api

from .cards import Card, Json, card, money, source, table

FILE, RUN_TYPE = "us_reserves.csv", "USReserves"
PRODUCTS = ("US_TERM", "US_WHOLE_LIFE")
MINIMUM, NET_PREMIUM = "MINIMUM_RESERVE", "NET_PREMIUM_RESERVE"
MEANINGS = {
    MINIMUM: "What the company must hold for the whole group under VM-20: the net premium "
    "reserve, and more when the reserves from the interest scenarios are higher.",
    NET_PREMIUM: "The reserve of each policy on the assumptions that VM-20 prescribes, "
    "added up. Your own assumptions do not change it.",
    "DEFERRED_PREMIUM": "The net premiums that still fall due in the current policy year.",
    "DETERMINISTIC_RESERVE": "The reserve on one prescribed interest scenario, number 12, with "
    "your own assumptions and assets.",
    "STOCHASTIC_RESERVE": "The average of the worst 30% of the reserves over many interest "
    "scenarios, with your own assumptions and assets.",
    "EXCLUSION_RATIO": "How far the reserve moves between the 16 prescribed interest scenarios, "
    "as a share of the benefits. Below 0.06 the stochastic reserve may be left out.",
}
# What a valuation writes. The others come only from a run of this type.
WRITTEN = {
    NET_PREMIUM: "CASHFLOWS_NET_PREMIUM_RESERVE_RESERVING",
    "DEFERRED_PREMIUM": "CASHFLOWS_DEFERRED_PREMIUM_RESERVING",
}


def named(words: str | None, whole: str = MINIMUM) -> str | None:
    """The item a person means; `whole` is the one called just "the reserve"."""
    text = re.sub(r"[\W_]+", " ", (words or "").lower()).strip()
    if re.fullmatch(r"(?:the )?(?:statutory |total )?reserves?", text):
        return whole
    if re.search(r"\bnpr\b", text):
        return NET_PREMIUM
    return next((item for item in MEANINGS if item.lower().replace("_", " ") in text), None)


def in_valuation(words: str | None, known: Any) -> tuple[str | None, str | None]:
    """The column of a valuation that the words mean, and the item that it does not hold."""
    exact = words is None or "(" in words or (words.upper() in known and words.upper() != "NPR")
    item = None if exact else named(words, NET_PREMIUM)
    if item is None:
        return words, None
    return WRITTEN.get(item), None if item in WRITTEN else item


def missing(item: str) -> str:
    """What to do for an amount that a valuation does not hold."""
    return (
        f"A valuation has no {api.column_label(item).lower()}. Run the book with the run type "
        f'"{api.run_type_label(RUN_TYPE)}": an invented book has the run file reserves.json for it.'
    )


def meaning(item: str) -> str:
    return (
        f"{api.column_label(item)}: {MEANINGS[item]} "
        f'A run of the type "{api.run_type_label(RUN_TYPE)}" works it out.'
    )


def _unit(item: str, currency: str | None) -> str:
    return "" if item == "EXCLUSION_RATIO" else currency or ""


def _said(row: Json, currency: str | None, whose: str = "") -> str:
    """One amount in a sentence, with how it was decided."""
    label, note = f"{api.column_label(row['Item'])}{whose}", str(row["NOTE"] or "")
    if row["AMOUNT"] is None:
        return f"{label}: there is none. {note}."
    if row["Item"] == "EXCLUSION_RATIO":
        return f"{label} is {row['AMOUNT']:.4f}. {note}."
    return f"{label} is {money(row['AMOUNT'], _unit(row['Item'], currency))}. {note}."


def figure(item: str, rows: list[Json], run: Json) -> tuple[str, list[Card]]:
    """One amount for each product of the run, with its meaning."""
    held = [row for row in rows if row["Item"] == item]
    if not held:  # only the stochastic reserve can be left out
        return (
            f"This run has no {api.column_label(item).lower()}: its run file names no "
            f"Scenario_File. {MEANINGS[item]}",
            [],
        )
    several = len({row["Product"] for row in rows}) > 1
    said, shown = [], []
    for row in held:
        whose = f" of {api.product_label(row['Product'])}" if several else ""
        said.append(_said(row, run["currency"], whose))
        shown.append(
            card(
                "metric",
                f"{api.column_label(item)}{whose}",
                _unit(item, run["currency"]),
                {"value": row["AMOUNT"], "note": str(row["NOTE"] or "")},
                [source(run["id"], FILE, "AMOUNT")],
            )
        )
    return f"{' '.join(said)} {MEANINGS[item]}", shown


def overview(rows: list[Json], run: Json) -> tuple[str, list[Card]]:
    """The minimum reserve in a sentence, and the amounts and tests of each product."""
    products = list(dict.fromkeys(row["Product"] for row in rows))
    said, shown = [], []
    for code in products:
        mine = [row for row in rows if row["Product"] == code]
        whose = f" of {api.product_label(code)}" if len(products) > 1 else ""
        said += [_said(row, run["currency"], whose) for row in mine if row["Item"] == MINIMUM]
        amounts = [
            {
                "figure": api.column_label(row["Item"]),
                "value": row["AMOUNT"],
                "note": str(row["NOTE"] or ""),
            }
            for row in mine
            if row["Item"] not in ("EXCLUSION_RATIO", "NOT_COVERED")
        ]
        heads = (
            ("figure", "Result", "text"),
            ("value", "Value", "number"),
            ("note", "How it was decided", "text"),
        )
        held = table(f"{api.product_label(code)}: statutory reserves", heads, amounts)
        held["unit"] = run["currency"] or ""
        held["sources"] = [source(run["id"], FILE, "AMOUNT")]
        shown.append(held)
        said += [_said(row, None, whose) for row in mine if row["Item"] == "EXCLUSION_RATIO"]
    said += list(dict.fromkeys(str(row["NOTE"]) for row in rows if row["Item"] == "NOT_COVERED"))
    return " ".join(said), shown
