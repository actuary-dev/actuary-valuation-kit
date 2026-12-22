"""Readable names and number kinds for a replica workbook's columns.

AVK's identifiers stay in the workbook beside every readable name, so a label never has to
be exact enough to cite: it is there to be read. Number kinds come from AVK's own values
(their size, and whether they are whole), so a new column is formatted without being listed.
"""

import re
from typing import Literal

# How a column's numbers are shown. The cell always keeps the full double.
type NumberKind = Literal["whole", "rate", "factor", "money"]

BASES = {
    None: "Shared",
    "reserving": "Reserving",
    "be": "Best estimate",
    "mc": "Market consistent",
}

# Columns whose names are too short to expand word by word.
WHOLE_NAMES = {
    "q": "Mortality in the month",
    "w": "Lapse in the month",
    "bel": "Best estimate liability",
    "bel_pp": "Best estimate liability per policy",
    "csm": "Contractual service margin",
    "coc": "Cost of capital",
    "fcc": "Frictional cost of capital",
    "pvfp": "Present value of future profits",
}

WORDS = {
    "acq": "acquisition",
    "avk": "AVK",
    "be": "best estimate",
    "bel": "BEL",
    "cf": "cash flow",
    "coc": "cost of capital",
    "crnhr": "CRNHR",
    "csm": "CSM",
    "disc": "discounted",
    "dyn": "dynamic",
    "emr": "EMR",
    "fcc": "FCC",
    "fcf": "FCF",
    "gsv": "GSV",
    "i17": "IFRS 17",
    "ifrs": "IFRS",
    "ifrs17": "IFRS 17",
    "lrc": "LRC",
    "mc": "market consistent",
    "mcev": "MCEV",
    "mult": "multiple",
    "nf": "non-financial",
    "nh": "non-hedgeable",
    "ph": "policyholder",
    "pp": "per policy",
    "pup": "paid-up",
    "pv": "PV",
    "pvfp": "PVFP",
    "ra": "RA",
    "reins": "reinsurance",
    "res": "reserve",
    "rsm": "required margin",
    "sa": "sum assured",
    "sar": "sum at risk",
    "sh": "shareholder",
    "sm": "solvency margin",
    "ssv": "SSV",
    "sv": "surrender value",
    "tvog": "TVOG",
    "vif": "VIF",
    "vnb": "VNB",
}


def basis_label(basis: str | None) -> str:
    """A basis code as a reader says it: `be` is Best estimate."""
    return BASES.get(basis) or str(basis).replace("_", " ").capitalize()


def readable(name: str) -> str:
    """An AVK identifier as words: `reins_premiums` is Reinsurance premiums."""
    if name in WHOLE_NAMES:
        return WHOLE_NAMES[name]
    words = [word for word in re.split(r"[_\s]+", name) if word]
    # `_if` closes a name for an amount weighted by survival; `if` is no other word here.
    if len(words) > 1 and words[-1].lower() == "if":
        words[-1:] = ["in", "force"]
    # A leading `as_` is an asset share column of a participating product.
    if len(words) > 1 and words[0] == "as":
        words[:1] = ["asset", "share"]
    text = " ".join(
        WORDS.get(word.lower(), word if word.isupper() else word.lower()) for word in words
    )
    return text[:1].upper() + text[1:]


def component_label(owner: str) -> str:
    """A component class as words: `TermDecrementRates` is Term decrement rates."""
    words = re.findall(r"[A-Z]+(?![a-z])|[A-Z][a-z0-9]*|[a-z0-9]+", owner)
    text = " ".join(word if word.isupper() and len(word) > 1 else word.lower() for word in words)
    return text[:1].upper() + text[1:]


def number_kind(name: str, largest: float, whole: bool) -> NumberKind:
    """How to show a column, from the largest absolute value AVK gives it over the testbed
    and whether every value is a whole number."""
    if whole and largest > 0:
        # Whole amounts of money still read as money: a sum assured, a level premium.
        return "whole" if largest < 5_000 else "money"
    if largest <= 1.5:
        rate = "rate" in name.split("_") or name in ("q", "w") or name.startswith("q_")
        return "rate" if rate and largest <= 1 else "factor"
    return "money"
