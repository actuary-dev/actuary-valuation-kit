"""Deterministic token and claim vocabulary for plan §8.6."""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date

from .render import CITATION_TOKEN, EVIDENCE_TOKEN

_NUMBER_WORDS = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty "
    "ninety hundred thousand million billion trillion quadrillion crore lakh dozen "
    "half halves quarter quarters third thirds fourth fourths fifth fifths sixth sixths "
    "seventh sevenths eighth eighths ninth ninths tenth tenths hundredth thousandth "
    "first second twelfth twentieth single double doubled doubles doubling triple quadruple "
    "twice thrice halved halves "
    "hundreds thousands millions billions trillions dozens"
)
_NUMBERS = re.compile(
    r"\d+|[⁰¹²³⁴⁵⁶⁷⁸⁹¼½¾⅐-⅞]|(?<![^\W\d_])(?:"
    + "|".join(_NUMBER_WORDS.split())
    + r")(?![^\W\d_])|[%‰‱$€£₹¥]",
    re.IGNORECASE,
)
_MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|"
    r"Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)
_ARTICLE = r"[A-Z]?\d+[a-z]?(?:\([0-9a-z]+\))*"
_REF_DELIMITER = r"(?:\s*[,–-]\s*(?:and\s+)?|\s+and\s+)"
_ISO_DATE = re.compile(r"(?<!\w)[0-9]{4}-[0-9]{2}-[0-9]{2}(?!\w)")
_ENTITIES = re.compile(
    r"(?<![\w])(?:IFRS[ \t]+17|Solvency[ \t]+II|Q1|S\d+|"
    r"\d{1,2}/\d{1,2}/\d{4}|"
    rf"\d{{1,2}}[ \t]+{_MONTH}[ \t]+\d{{4}}|{_MONTH}[ \t]+\d{{1,2}},?[ \t]+\d{{4}}|"
    rf"(?:articles?|art\.|paragraphs?|paras?\.?)\s+{_ARTICLE}(?:{_REF_DELIMITER}{_ARTICLE})*|"
    r"(?:Directive|Regulation(?: \(EU\))?)\s+\d{4}/\d+(?:/[A-Z]+)?"
    r")(?![\w])",
    re.IGNORECASE,
)
_METHOD = re.compile(
    r"\b(?:methodolog\w*|formula\w*|calculat\w*|defined as|measured as|computed as|"
    r"discount(?:ing|ed)|convexity|lineage|interpolat\w*|extrapolat\w*|amorti[sz]\w*|"
    r"probability-weight\w*|"
    r"(?:zero|reserve|days-based|per-policy|negative-rate|general-fund|bind\w*) floor\w*|"
    r"floor(?:ed|ing|s)?\s+(?:large|at|per|individual|appl\w*|prevent\w*|bind\w*|"
    r"held|operat\w*|switch\w*|is|adds)|"
    r"(?:valuation|measurement|aggregation|revaluation|accounting) (?:method|rule|basis)|"
    r"contractual service margin (?:represents|reflects|defers)|"
    r"coverage units|capital charge|loss recognition|negative rates?|"
    r"guarantee\w* (?:cost|option|payoff|bind\w*)|"
    r"dynamic lapse|decrement ordering|management action\w*|bonus rule\w*)\b",
    re.IGNORECASE,
)
_SENTENCES = re.compile(
    r"(?<!\bArt)(?<!\bpar)(?<!\bPara)(?<=[.!?])(?:[ \t]+|(?=\n))"
    r"|\n\s*\n|\n(?=[ \t]*(?:[-*>#] |\|))",
    re.IGNORECASE,
)
_TRAILING_CITATIONS = re.compile(rf"[.!?](?P<citations>(?:[ \t]*{CITATION_TOKEN.pattern})+)")
_CLAUSES = re.compile(
    r"\s*;\s*|,\s+(?=(?:but|while|whereas|and)\b)|\s+(?=while\b|whereas\b)",
    re.IGNORECASE,
)


def _hide_iso_date(match: re.Match[str]) -> str:
    try:
        date.fromisoformat(match[0])
    except ValueError:
        return match[0]
    return " "


def lint_numbers(text: str, terms: Iterable[str] = ()) -> bool:
    text = EVIDENCE_TOKEN.sub(" ", text)
    text = CITATION_TOKEN.sub(" ", text)
    for term in sorted(set(terms), key=len, reverse=True):
        if term:
            text = re.sub(rf"(?<!\w){re.escape(term)}(?!\w)", " ", text, flags=re.IGNORECASE)
    return _NUMBERS.search(_ENTITIES.sub(" ", _ISO_DATE.sub(_hide_iso_date, text))) is not None


def sentences(text: str) -> list[str]:
    # A citation immediately after sentence punctuation belongs to the preceding claim.
    text = _TRAILING_CITATIONS.sub(lambda match: f"{match['citations']}{match[0][0]}", text)
    return [part.strip() for part in _SENTENCES.split(text) if part.strip()]


def clauses(text: str) -> list[str]:
    return _CLAUSES.split(text)


def methodological(text: str) -> bool:
    return _METHOD.search(text) is not None
