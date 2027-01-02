"""Cards: the figures the assistant shows. Every value comes from a result file through code."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from avk import api

Card = dict[str, Any]
Json = dict[str, Any]

US_UNIVERSAL_LIFE = "US_UNIVERSAL_LIFE"
US_UL_NPR = "CASHFLOWS_NET_PREMIUM_RESERVE_RESERVING"
US_UL_MEANINGS = {
    US_UL_NPR: (
        "Net premium reserve",
        "The formula reserve of the rules: the higher of the value with the guarantee and "
        "without it, and never below the surrender value.",
    ),
    "NPR_WITH_GUARANTEE": (
        "Value with the guarantee",
        "What the reserve would be if only the guarantee kept the policies in force.",
    ),
    "NPR_WITHOUT_GUARANTEE": (
        "Value without the guarantee",
        "What the reserve would be if there were no guarantee.",
    ),
    "CONTRACT_GUARANTEE_ACCOUNT": (
        "Guarantee account",
        "A second account that only tests whether the guarantee still holds. It is never paid out.",
    ),
}

ANNUITY_PRODUCTS = ("US_FIXED_ANNUITY", "US_INCOME_ANNUITY")
FORMULA_RESERVE = "CASHFLOWS_FORMULA_RESERVE_RESERVING"
OWN_ASSUMPTION_VALUE = "CASHFLOWS_RESERVE_BE"
ANNUITY_MEANINGS = {
    FORMULA_RESERVE: (
        "Formula reserve",
        "The statutory reserve under the valuation law, for contracts issued before the company "
        "moved them to VM-22. The interest rate and the mortality are fixed at issue. "
        "Your own assumptions do not change it.",
    ),
    OWN_ASSUMPTION_VALUE: (
        "Own-assumption value",
        "The value today of all later benefits and expenses, on your own assumptions.",
    ),
    "CASHFLOWS_SURRENDER_VALUE_RESERVING": (
        "Surrender value",
        "What the holders would get today if they all gave up their contracts.",
    ),
    "VALUATION_RATE": (
        "Valuation rate",
        "The yearly interest rate of the statutory reserve, fixed when the contract was issued.",
    ),
}


def annuity_column(words: str | None) -> str | None:
    """The annuity column named in a question about the valuation."""
    text = re.sub(r"[\W_]+", " ", (words or "").lower()).strip().removeprefix("the ")
    if text in ("reserve", "statutory reserve", "formula reserve"):
        return FORMULA_RESERVE
    if text in ("own assumption value", "best estimate reserve"):
        return OWN_ASSUMPTION_VALUE
    return {
        "surrender value": "CASHFLOWS_SURRENDER_VALUE_RESERVING",
        "valuation rate": "VALUATION_RATE",
    }.get(text)


# The person's word -> part of an output's name, tried in order on the product's headline figures.
WORDS = (
    (r"(ifrs|csm)", ("IFRS_BEL", "CSM")),
    (r"(future profit|pvfp|profit|embedded value|value of new|vif)", ("PVFP", "VIF")),
    (r"(solvency|capital)", ("SOLVENCY_CAPITAL",)),
    (r"(frictional|fcc)", ("FCC",)),
    (r"(?:minimum|deterministic|stochastic) reserve", ()),  # read by reserves.py
    (r"\b(?:exclusion|single[- ]scenario) ratio\b", ()),
    (r"net (?:premium )?reserve", ("NET_RESERVE", "NET_PREMIUM_RESERVE")),
    (r"gross premium value", ("GROSS_PREMIUM_VALUE",)),
    (r"gross premium reserve", ("GROSS_RESERVE", "RESERVE_PP")),
    (r"premium", ("PV_PREMIUM",)),
    (r"\b(?:formula reserve|own[- ]assumption value|surrender value|valuation rate)\b", ()),
    (r"(gross reserve|statutory|reserves? per)", ("GROSS_RESERVE", "RESERVE_PP")),
    (r"(best estimate reserve)", ("BE_RESERVES", "LIABILITY_PP")),
    (r"(\bbel\b|liabilit|best estimate)", ("MCEV_BEL", "BEL_BE", "LIABILITY")),
    (r"reserve", ("GROSS_RESERVE", "RESERVE_PP", "RESERVE")),
)
# What a run is read for first, in the order of the Studio's results page: its capital, else its
# best estimate liability.
LEAD = (
    r"^TOTAL_CAPITAL$", r"^MCEV_BEL_BE$", r"^CASHFLOWS_RESERVE_BE$", r"LIABILITY.*_BE$",
    r"BE_RESERVES", r"RESERVE",
)  # fmt: skip


class NotFound(Exception):
    """What the person named is not there; the message says what is."""


@dataclass(frozen=True)
class Measure:
    """One output, as a person reads it."""

    name: str
    label: str
    money: bool
    summable: bool
    description: str
    formula: str

    def unit(self, currency: str | None) -> str:
        return (currency or "") if self.money else ""


def measures(product: str, run_type: str = "Valuation") -> dict[str, Measure]:
    found: dict[str, Measure] = {}
    for row in api.output_dictionary([product], run_type=run_type).to_dicts():
        name = str(row["Output"])
        if name in found:
            continue
        about = str(row["Description"] or "")
        label = api.column_label(name)
        if product in ANNUITY_PRODUCTS:
            label, about = ANNUITY_MEANINGS.get(name, (label, about))
        if product == US_UNIVERSAL_LIFE:
            label, about = US_UL_MEANINGS.get(name, (label, about))
        # A sign that differs from the word "liability" is said wherever the figure is shown.
        if "income positive" in about:
            label += " (income positive)"
        found[name] = Measure(
            name,
            label,
            "$" in str(row["Units"] or ""),
            bool(row["Summable"]),
            about,
            str(row["Formula"] or ""),
        )
    return found


def pick(words: str | None, headline: Sequence[str], known: dict[str, Measure]) -> Measure:
    """The output a person means, from its exact name, its label or an everyday word."""

    def held(name: str) -> Measure:
        plain = Measure(name, api.column_label(name), True, False, "", "")
        return known.get(name, plain)

    if not words:
        for part in LEAD:
            for name in headline:
                if re.search(part, name):
                    return held(name)
        return held(headline[0])
    text = words.strip()
    if text.upper() in known or text.upper() in headline:
        return held(text.upper())
    lowered = text.lower()
    for name in (*headline, *known):
        if held(name).label.lower() == lowered:
            return held(name)
    for pattern, parts in WORDS:
        if re.search(pattern, lowered):
            for part in parts:
                for name in headline:
                    if part in name:
                        return held(name)
    raise NotFound(
        f'No result here is called "{text}". The main ones are: '
        + "; ".join(held(name).label for name in headline)
        + "."
    )


def source(
    run_id: str, table: str, column: str | None = None, step: int | None = None, case: str = ""
) -> Json:
    return {"run_id": run_id, "table": table, "column": column, "step": step, "case": case or None}


def card(kind: str, title: str, unit: str, data: Json, sources: Iterable[Json]) -> Card:
    return {"kind": kind, "title": title, "unit": unit, "data": data, "sources": list(sources)}


def row(label: str, a: float | None, b: float | None) -> Json:
    """One compared figure. The percentage is of the size of A, as on the Compare screen."""
    if a is None or b is None:
        return {"label": label, "a": a, "b": b, "change": None, "change_pct": None}
    change = b - a
    return {
        "label": label,
        "a": a,
        "b": b,
        "change": change,
        "change_pct": change / abs(a) * 100 if a else None,
    }


def table(title: str, columns: Sequence[tuple[str, str, str]], rows: list[Json]) -> Card:
    """A table that is not from one result file: `columns` are (key, label, format)."""
    heads = [{"key": key, "label": label, "format": form} for key, label, form in columns]
    return card("table", title, "", {"columns": heads, "rows": rows}, [])


def money(value: float | None, unit: str = "") -> str:
    """A figure as it is written in a sentence."""
    if value is None:
        return "nothing recorded"
    digits = 0 if abs(value) >= 1000 else 2
    text = f"{value:,.{digits}f}"
    if float(text.replace(",", "")) == 0:
        text = "0"
    return f"{unit} {text}".strip()


def moved(label: str, line: Json, unit: str = "") -> str:
    """One sentence for one compared figure."""
    a, b, change = line["a"], line["b"], line["change"]
    if change is None:
        return f"{label} is missing from one of the runs."
    if abs(change) <= 1e-9 * max(abs(a), abs(b), 1.0):
        return f"{label} did not change: {money(b, unit)}."
    share = line["change_pct"]
    pct = f" ({abs(share):.1f}%)" if share is not None and abs(share) >= 0.05 else ""
    return (
        f"{label} {'rose' if change > 0 else 'fell'} by {money(abs(change), unit)}{pct}, "
        f"from {money(a, unit)} to {money(b, unit)}."
    )


def figures(value: Any) -> list[float]:
    """Every number a card or a proposal shows."""
    if isinstance(value, bool) or value is None:
        return []
    if isinstance(value, int | float):
        return [float(value)]
    if isinstance(value, dict):
        return [n for key, item in value.items() if key != "sources" for n in figures(item)]
    if isinstance(value, list | tuple):
        return [n for item in value for n in figures(item)]
    return []
