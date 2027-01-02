"""What the engine itself says about a product: which results each parameter goes into, and the
pages that explain it. The compiler's description of the formulas is the source, so an answer
cannot differ from what a run does."""

from __future__ import annotations

import functools
import re

from avk import api

from .cards import Json

DOCS = "https://github.com/actuary-dev/actuary-valuation-kit/blob/main/docs/"
PAGES = {
    "IMMEDIATE_ANNUITY": ("Immediate annuity", "products/immediate-annuity.md"),
    "NONPAR_SAVINGS": ("Non-participating savings", "products/savings.md"),
    "PARTICIPATING": ("Participating", "products/participating.md"),
    "TERM": ("How a term product is written", "tutorials/term.md"),
    "UNIT_LINKED": ("Unit-linked", "products/unit-linked.md"),
    "UNIVERSAL_LIFE": ("Universal life", "products/universal-life.md"),
    "US_TERM": ("United States products and reserves", "united-states.md"),
    "US_WHOLE_LIFE": ("United States products and reserves", "united-states.md"),
    "US_UNIVERSAL_LIFE": (
        "United States universal life with a no-lapse guarantee",
        "united-states.md#universal-life-with-a-no-lapse-guarantee",
    ),
    "US_FIXED_ANNUITY": ("Annuities", "united-states.md#annuities"),
    "US_INCOME_ANNUITY": ("Annuities", "united-states.md#annuities"),
}
COMMON = (
    ("How a valuation works", "concepts.md"),
    ("Every result and its meaning", "reference/output-dictionary.md"),
)
HEADER = re.compile(r"^  (\w+)(?:@\w+)?\s+(?:formula|state)\s+\S")


def links(code: str) -> str:
    """Pages to read on, as Markdown."""
    pages = ([PAGES[code]] if code in PAGES else []) + list(COMMON)
    return "Read more: " + ", ".join(f"[{label}]({DOCS}{path})" for label, path in pages) + "."


@functools.lru_cache(maxsize=32)
def formulas(code: str) -> dict[str, str]:
    """The text of each formula of a valuation, all bases together. Takes about a second."""
    (told,) = api.compile([code], explain=True)
    lines = (told.explanation or "").splitlines()
    found: dict[str, str] = {}
    for head, body in zip(lines, lines[1:], strict=False):
        match = HEADER.match(head)
        if match and body.startswith("    = "):
            found[match[1]] = f"{found.get(match[1], '')} {body[6:]}"
    return found


def goes_into(info: Json) -> dict[str, list[str]]:
    """For each parameter, the nearest results that read it, directly or through steps between;
    else the steps that read it."""
    texts = formulas(info["code"])
    readers: dict[str, set[str]] = {}
    for name, text in texts.items():
        for used in set(re.findall(r"\b\w+\b", re.sub(r'"[^"]*"', "", text))) & texts.keys():
            readers.setdefault(used, set()).add(name)
    results = {item["source"] for item in info["outputs"]}
    found = {}
    for parameter in info["parameters"]:
        first = {name for name, text in texts.items() if f'param("{parameter}")' in text}
        near = first
        seen = set(near)
        while near and not near & results:
            near = {r for name in near for r in readers.get(name, ())} - seen
            seen |= near
        found[parameter] = sorted({api.column_label(name) for name in near & results or first})
    return found
