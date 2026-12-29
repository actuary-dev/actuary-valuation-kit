"""The United States statutory reserves of a run, from its file `us_reserves.csv`: one row for each
product and item, with the amount and how it was decided."""

from __future__ import annotations

import re
from typing import Any

from avk import api

from .cards import (
    US_UL_MEANINGS,
    US_UL_NPR,
    US_UNIVERSAL_LIFE,
    Card,
    Json,
    card,
    money,
    source,
    table,
)

FILE, RUN_TYPE = "us_reserves.csv", "USReserves"
ANNUITY_RUN_TYPE = "USAnnuityReserves"
RUN_TYPES = (RUN_TYPE, ANNUITY_RUN_TYPE)
PRODUCTS = ("US_TERM", "US_WHOLE_LIFE", US_UNIVERSAL_LIFE)
NPR_DATE = "The net premium reserve is worked out at the valuation date only."
RUN_DATE = "This run works out the reserves at the valuation date only."
LATER_MONTH = re.compile(
    r"\b(?:month +[1-9]\d*|[1-9]\d* months? (?:later|after)|in [1-9]\d* months?"
    r"|(?:later|next) months?)\b"
)
DETERMINISTIC_EXCLUSION = re.compile(
    r"\bdeterministic exclusion(?: test)?\b|"
    r"\b(?:omit|skip|exclude|leave out)\b.*\bdeterministic reserve\b|"
    r"\bdeterministic reserve\b.*\b(?:omitted|skipped|excluded|left out)\b"
)
US_UL_DETERMINISTIC = "US universal life always needs the deterministic reserve."
LEAVE_OUT = (
    "Only whole life may leave out the deterministic reserve, and only when it passes both tests. "
    "Then set `Exclude_Deterministic_Reserve` to true in the run file."
)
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
ANNUITY_MEANINGS = {
    MINIMUM: "What the company must hold for these contracts: the reserve of the valuation law "
    "for the older ones, and the VM-22 reserve for the others.",
    "STOCHASTIC_RESERVE": "The average of the worst 30% of the reserves over many interest "
    "scenarios, on your own assumptions with your margins.",
    "DETERMINISTIC_RESERVE": "The reserve on one published interest scenario, number 12, for "
    "payments that your company certified as stable.",
    "FORMULA_RESERVE": "The reserve of the contracts that stay under the valuation law.",
    "EXCLUSION_RATIO": "How far the reserve moves between the 16 published interest scenarios, "
    "as a share of the benefits. Below your limit the product keeps the reserve of the "
    "valuation law.",
    "SINGLE_SCENARIO_RATIO": "The same ratio without a change in the mortality improvement. "
    "Below your limit one scenario is enough.",
}
RATIOS = ("EXCLUSION_RATIO", "SINGLE_SCENARIO_RATIO")

# What a valuation writes. The others come only from a run of this type.
WRITTEN = {
    NET_PREMIUM: US_UL_NPR,
    "DEFERRED_PREMIUM": "CASHFLOWS_DEFERRED_PREMIUM_RESERVING",
}


def named(words: str | None, whole: str = MINIMUM, *, annuity: bool = False) -> str | None:
    """The item a person means; `whole` is the one called just "the reserve"."""
    text = re.sub(r"[\W_]+", " ", (words or "").lower()).strip()
    if re.fullmatch(r"(?:the )?(?:statutory |total )?reserves?", text):
        return whole
    if not annuity and re.search(r"\bnpr\b", text):
        return NET_PREMIUM
    meanings = ANNUITY_MEANINGS if annuity else MEANINGS
    item = next((item for item in meanings if item.lower().replace("_", " ") in text), None)
    if (
        item is None
        and LATER_MONTH.search(text)
        and re.search(r"\breserve (?:at|for|in|after)\b", text)
    ):
        return whole
    return item


def in_valuation(words: str | None, known: Any) -> tuple[str | None, str | None]:
    """The column of a valuation that the words mean, and the item that it does not hold."""
    exact = words is None or "(" in words or (words.upper() in known and words.upper() != "NPR")
    item = None if exact else named(words, NET_PREMIUM)
    if item is None:
        return words, None
    return WRITTEN.get(item), None if item in WRITTEN else item


def annuity_valuation_item(words: str | None) -> str | None:
    """The VM-22 amounts a person can ask an ordinary annuity valuation for."""
    item = named(words, "FORMULA_RESERVE", annuity=True)
    return item if item in (MINIMUM, "STOCHASTIC_RESERVE", "DETERMINISTIC_RESERVE") else None


def _name(item: str) -> str:
    """The name in a sentence, without the remark on the unit that a table needs."""
    return api.column_label(item).removesuffix(" (decimal)")


def missing(item: str, run_type: str = RUN_TYPE) -> str:
    """What to do for an amount that a valuation does not hold."""
    if run_type == ANNUITY_RUN_TYPE:
        return (
            f"A valuation has no {_name(item).lower()}. Use the run type "
            f"{run_type} ({api.run_type_label(run_type)}). The demo run file is reserves.json. "
            f"{ANNUITY_MEANINGS[item]}"
        )
    return (
        f"A valuation has no {_name(item).lower()}. Run the book with the run type "
        f'"{api.run_type_label(RUN_TYPE)}": an invented book has the run file reserves.json for it.'
    )


def meaning(item: str) -> str:
    return (
        f"{_name(item)}: {MEANINGS[item]} "
        f'A run of the type "{api.run_type_label(RUN_TYPE)}" works it out.'
    )


def _products(code: str) -> str:
    """One product in words, or both when the run holds one amount for the two together."""
    return " and ".join(api.product_label(one) for one in code.split(" + "))


def _unit(item: str, currency: str | None) -> str:
    return "" if item in RATIOS else currency or ""


def _said(row: Json, currency: str | None, whose: str = "") -> str:
    """One amount in a sentence, with how it was decided."""
    label, note = f"{_name(row['Item'])}{whose}", str(row["NOTE"] or "")
    if note and not note.endswith("."):
        note += "."
    tail = f" {note}" if note else ""
    if row["AMOUNT"] is None:
        return f"{label}: there is none.{tail}"
    if row["Item"] in RATIOS:
        return f"{label} is {row['AMOUNT']:.4f}.{tail}"
    return f"{label} is {money(row['AMOUNT'], _unit(row['Item'], currency))}.{tail}"


def figure(item: str, rows: list[Json], run: Json) -> tuple[str, list[Card]]:
    """One amount for each product of the run, with its meaning."""
    held = [row for row in rows if row["Item"] == item]
    annuity = run["run_type"] == ANNUITY_RUN_TYPE
    meanings = ANNUITY_MEANINGS if annuity else MEANINGS
    notice = (
        [str(row["NOTE"]) for row in rows if row["Item"] == "NOT_COVERED"]
        if annuity and item == MINIMUM
        else []
    )
    if not held and annuity:
        return " ".join([f"This run has no {_name(item).lower()}.", meanings[item], *notice]), []
    if not held:
        return (
            f"This run has no {_name(item).lower()}: its run file names no "
            f"Scenario_File. {MEANINGS[item]}",
            [],
        )
    several = len(run["products"]) > 1
    said, shown = [], []
    for row in held:
        whose = f" of {_products(row['Product'])}" if several else ""
        said.append(_said(row, run["currency"], whose))
        if annuity and row["AMOUNT"] is None:
            continue
        shown.append(
            card(
                "metric",
                f"{api.column_label(item)}{whose}",
                _unit(item, run["currency"]),
                {"value": row["AMOUNT"], "note": str(row["NOTE"] or "")},
                [source(run["id"], FILE, "AMOUNT")],
            )
        )
    descriptions = [meanings[item]]
    if not annuity and any(row["Product"] == US_UNIVERSAL_LIFE for row in held):
        if item == NET_PREMIUM:
            descriptions = [US_UL_MEANINGS[US_UL_NPR][1]]
            if any(row["Product"] != US_UNIVERSAL_LIFE for row in held):
                descriptions.insert(0, meanings[item])
        if item == "DETERMINISTIC_RESERVE":
            descriptions.append(US_UL_DETERMINISTIC)
    return " ".join([*said, *descriptions, *notice]), shown


def overview(rows: list[Json], run: Json) -> tuple[str, list[Card]]:
    """The minimum reserve in a sentence, and the amounts and tests of each product."""
    annuity = run["run_type"] == ANNUITY_RUN_TYPE
    products = list(dict.fromkeys(row["Product"] for row in rows if row["Product"]))
    said, shown = [], []
    for code in products:
        mine = [row for row in rows if row["Product"] == code]
        whose = f" of {_products(code)}" if len(products) > 1 else ""
        said += [_said(row, run["currency"], whose) for row in mine if row["Item"] == MINIMUM]
        amounts = [
            {
                "figure": api.column_label(row["Item"]),
                "value": row["AMOUNT"],
                "note": str(row["NOTE"] or ""),
            }
            for row in mine
            if row["Item"] not in (*RATIOS, "NOT_COVERED")
            and (not annuity or row["AMOUNT"] is not None)
        ]
        heads = (
            ("figure", "Result", "text"),
            ("value", "Value", "number"),
            ("note", "How it was decided", "text"),
        )
        held = table(f"{_products(code)}: statutory reserves", heads, amounts)
        held["unit"] = run["currency"] or ""
        held["sources"] = [source(run["id"], FILE, "AMOUNT")]
        if amounts:
            shown.append(held)
        said += [_said(row, None, whose) for row in mine if row["Item"] in RATIOS]
    if annuity:
        said.append(ANNUITY_MEANINGS[MINIMUM])
    said += list(dict.fromkeys(str(row["NOTE"]) for row in rows if row["Item"] == "NOT_COVERED"))
    return " ".join(said), shown
