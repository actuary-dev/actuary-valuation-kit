"""Placeholder grammar and the digit lint the graph applies to its own text (plan 3 P1, 8.6).

The offline templates share the audit gate's evidence and citation grammar (interfaces.md
section 6). This module lets the offline mode check templates before they leave the graph.
"""

from __future__ import annotations

import re

from avk_agents.governance._language import lint_numbers
from avk_agents.governance.render import CITATION_TOKEN, EVIDENCE_TOKEN, FORMATS
from avk_agents.schemas.provenance import EvidenceItem

CITATION = CITATION_TOKEN
EVIDENCE = EVIDENCE_TOKEN

# Entity tokens A1 whitelists and that the offline templates use: the standards' names, and
# identifiers quoted in backticks that start with a letter (variant, portfolio, curve and column
# names, which A1 treats as entity names).
WHITELIST = re.compile(r"IFRS 17|Solvency II|`[A-Za-z][A-Za-z0-9_.\-]*`")
DIGIT = re.compile(r"\d")


def phrase(label: str) -> str:
    """A label as it reads mid-sentence."""
    return label[:1].lower() + label[1:] if label[:2] != label[:2].upper() else label


def placeholder(item: EvidenceItem | str, fmt: str | None = None) -> str:
    """Build an evidence token with a unit-based default format (plan §8.6)."""
    if isinstance(item, str):
        if fmt is None:
            raise ValueError("a bare evidence id needs a format")
        evidence_id = item
    else:
        evidence_id = item.evidence_id
        fmt = fmt or default_format(item)
    if fmt.removesuffix(":abs") not in FORMATS:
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
        "duration": "number",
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
