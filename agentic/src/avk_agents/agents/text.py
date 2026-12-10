"""Placeholder grammar and the digit lint the graph applies to its own text (plan 3 P1, 8.6).

Grammar (interfaces.md section 6): evidence placeholders `{{E:ev_<12 hex>|<fmt>}}` with fmt in
`money`, `money_k`, `money_m`, `pct`, `bp`, `ratio`, `count`, `raw`; citations
`[[C:ps_<12 hex>]]`. The audit gate's A1 is the authority; this module lets the offline mode
check its own templates before they leave the graph.
"""

from __future__ import annotations

import re

from avk_agents.governance._language import lint_numbers
from avk_agents.schemas.provenance import EvidenceItem

FORMATS = ("money", "money_k", "money_m", "pct", "bp", "ratio", "count", "raw")
EVIDENCE = re.compile(r"\{\{E:(ev_[0-9a-f]{12})\|(" + "|".join(FORMATS) + r")\}\}")
CITATION = re.compile(r"\[\[C:(ps_[0-9a-f]{12})\]\]")
# Entity tokens A1 whitelists and that the offline templates use: the standards' names, and
# identifiers quoted in backticks that start with a letter (variant, portfolio, curve and column
# names, which A1 treats as entity names).
WHITELIST = re.compile(r"IFRS 17|Solvency II|`[A-Za-z][A-Za-z0-9_.\-]*`")
DIGIT = re.compile(r"\d")


def placeholder(item: EvidenceItem | str, fmt: str | None = None) -> str:
    """`{{E:<id>|<fmt>}}`, with the format chosen from the item's unit when not given."""
    if isinstance(item, str):
        if fmt is None:
            raise ValueError("a bare evidence id needs a format")
        evidence_id = item
    else:
        evidence_id = item.evidence_id
        fmt = fmt or default_format(item)
    if fmt not in FORMATS:
        raise ValueError(f"unknown placeholder format {fmt!r}")
    return f"{{{{E:{evidence_id}|{fmt}}}}}"


def cite(passage_id: str) -> str:
    return f"[[C:{passage_id}]]"


def default_format(item: EvidenceItem) -> str:
    return {
        "currency": "money",
        "fraction": "pct",
        "percent_points": "pct",
        "basis_points": "bp",
        "ratio": "ratio",
        "lives": "count",
        "count": "count",
        "months": "count",
    }[item.unit]


def evidence_ids(text: str) -> list[str]:
    return [match.group(1) for match in EVIDENCE.finditer(text)]


def citation_ids(text: str) -> list[str]:
    return [match.group(1) for match in CITATION.finditer(text)]


def free_text(text: str) -> str:
    """The text with placeholders, citations and whitelisted entity tokens removed."""
    return WHITELIST.sub(" ", CITATION.sub(" ", EVIDENCE.sub(" ", text)))


def free_digits(text: str) -> list[str]:
    """Digits outside placeholders, citations and whitelisted tokens (A1 would reject them)."""
    return DIGIT.findall(free_text(text))


def assert_no_free_digits(text: str, where: str) -> str:
    """Offline templates carry no figure outside a placeholder: no digit, and no number word
    or currency sign either, checked with the audit's own lint (A1, plan 8.6)."""
    if digits := free_digits(text):
        raise ValueError(f"{where}: {len(digits)} digit(s) outside placeholders")
    if lint_numbers(text):
        raise ValueError(f"{where}: a number word or sign outside placeholders")
    return text
