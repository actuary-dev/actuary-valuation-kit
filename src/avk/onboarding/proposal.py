"""Explain proposed column matches and ask about unresolved import decisions."""

import re
from collections import Counter
from dataclasses import dataclass, replace
from datetime import date
from difflib import SequenceMatcher
from typing import Literal

import polars as pl

from avk.onboarding.contracts import (
    SCALES,
    PolicyField,
    Value,
    normalise,
)
from avk.onboarding.mapping import FieldMapping, Mapping, Match, _unused
from avk.onboarding.profiling import (
    DATE_FORMATS,
    NUMBER_PATTERNS,
    ColumnProfile,
    date_conflicts,
    parsed_dates,
    profile,
    text_values,
)
from avk.onboarding.source import SourceTable
from avk.onboarding.tables import contract_for

type QuestionKind = Literal[
    "column",
    "unit",
    "scale",
    "modal_factors",
    "number_format",
    "date_format",
    "codes",
    "identifier",
    "constant",
    "status",
    "currency",
    "confirm",
]
type Choice = Value | tuple[str, ...]
_DUPLICATE = re.compile(r" \(column \d+\)$", re.IGNORECASE)


@dataclass(frozen=True)
class Option:
    """Present one possible answer to a mapping question with its evidence."""

    value: Choice
    label: str
    evidence: str = ""
    suggested: Choice | None = None


@dataclass(frozen=True)
class Question:
    """Ask the actuary to resolve a decision before confirming the mapping."""

    field: str
    kind: QuestionKind
    prompt: str
    options: tuple[Option, ...] = ()
    suggested: Choice | None = None
    reason: str = ""


def _candidates(source: SourceTable, f: PolicyField) -> dict[str, Match]:
    matches: dict[str, Match] = {}
    for column, header in zip(source.columns, source.headers, strict=True):
        key = normalise(_DUPLICATE.sub("", header))
        if header == f.name:
            matches[column] = "exact"
        elif key == normalise(f.name):
            matches[column] = "normalised"
        elif key in f.aliases:
            matches[column] = "alias"
    return matches


def _alike(header: str, name: str) -> float:
    """How far a header resembles a known name, from 0 to 1. A longer header that holds the
    whole name, as in `basic_sum_insured_inr`, comes close to a full match."""
    if len(name) >= 6 and name in header:
        return 0.95
    return SequenceMatcher(None, header, name, autojunk=False).ratio()


def _likely(
    source: SourceTable,
    fields: tuple[PolicyField, ...],
    candidates: dict[str, dict[str, Match]],
    profiles: dict[str, ColumnProfile],
) -> dict[str, str]:
    """One column for each required field that no header names, where a header comes close and
    its values fit. These are guesses: each stays a question until a person confirms it."""
    taken = {column for matches in candidates.values() for column in matches}
    scores = []
    for f in fields:
        if candidates[f.name] or not f.required:
            continue
        names = (normalise(f.name), *f.aliases)
        for column, header in zip(source.columns, source.headers, strict=True):
            if column in taken or not _compatible(f, profiles[column]):
                continue
            score = max(_alike(normalise(header), name) for name in names)
            if score >= 0.8:
                scores.append((score, f.name, column))
    found: dict[str, str] = {}
    for score, name, column in sorted(scores, reverse=True):
        rivals = [s for s, n, c in scores if (n == name) != (c == column) and s == score]
        if name not in found and column not in found.values() and not rivals:
            found[name] = column
    return found


def _identity(f: PolicyField, key: str) -> Value | None:
    if f.kind == "code":
        try:
            number = float(key)
        except ValueError:
            return None
        if number.is_integer() and (not f.values or number in f.values):
            return int(number)
    elif key in f.values or (f.name == "Currency" and re.fullmatch("[A-Z]{3}", key)):
        return key
    return None


def _suggest(f: PolicyField, key: str) -> Value | None:
    known = {normalise(str(k)): k for k in f.values}
    known.update({normalise(k): v for k, v in f.synonyms.items()})
    return known.get(normalise(key))


def _draft(
    f: PolicyField,
    matches: dict[str, Match],
    uses: Counter[str],
    profiles: dict[str, ColumnProfile],
) -> FieldMapping:
    if not matches:
        return FieldMapping(reason="No header matches the field name or a known alias.")
    column = next(iter(matches))
    if len(matches) > 1 or uses[column] > 1 or _DUPLICATE.search(column):
        return FieldMapping(reason="The header is duplicated or has competing matches.")
    match = matches[column]
    reason = {
        "exact": "The header matches the contract name exactly.",
        "normalised": "The names agree after ignoring case, spaces and punctuation.",
        "alias": f"{column} is a known name for {f.name}.",
        "likely": f"{column} looks like {f.name}. Check that it is.",
    }[match]
    p = profiles[column]
    codes = {}
    if f.kind in ("label", "code"):
        codes = {k: v for k in p.values if (v := _identity(f, k)) is not None}
    dates: tuple[str, ...] = ()
    if f.kind == "date" and len(p.date_formats) == 1 and "%y" not in p.date_formats[0]:
        dates = p.date_formats
    return FieldMapping(
        source=column,
        match=match,
        reason=reason,
        codes=codes,
        date_formats=dates,
        number_format="plain" if is_number(f) and p.number_formats == ("plain",) else None,
    )


def propose(
    source: SourceTable, product: str, name: str = "", table: str | None = None
) -> tuple[Mapping, tuple[Question, ...]]:
    """Match by the names and aliases in the chosen contract. A header that only resembles one
    is proposed as `likely`. Every match but an exact one waits for a person to confirm it. Name
    the table when the product's book has several."""
    contract = contract_for(product, table)
    profiles = profile(source)
    candidates = {f.name: _candidates(source, f) for f in contract.fields}
    for name, column in _likely(source, contract.fields, candidates, profiles).items():
        candidates[name] = {column: "likely"}
    uses = Counter(c for matches in candidates.values() for c in matches)
    fields = {f.name: _draft(f, candidates[f.name], uses, profiles) for f in contract.fields}
    mapping = Mapping(
        product=product,
        table=table,
        name=name or source.path.stem,
        fields=fields,
        source_columns=source.columns,
        unused=_unused(source.columns, fields),
        reader=source.options,
    )
    questions = _questions(source, mapping, profiles)
    pending = {q.field for q in questions}
    for k, m in fields.items():
        if m.match == "exact" and k not in pending:
            fields[k] = m.model_copy(update={"confirmed": True})
    return mapping.model_copy(update={"fields": fields}), questions


def with_source_columns(source: SourceTable, mapping: Mapping) -> Mapping:
    """Record the reviewed column list on a new copy after accepting additional columns."""
    return mapping.model_copy(
        update={
            "source_columns": source.columns,
            "unused": _unused(source.columns, mapping.fields),
            "confirmed_by": None,
            "confirmed_at": None,
        }
    )


def is_number(f: PolicyField) -> bool:
    return f.kind in ("years", "months", "amount", "quantity", "rate", "count")


def _compatible(f: PolicyField, p: ColumnProfile) -> bool:
    if not p.non_blank:
        return False
    if is_number(f):
        return bool(p.number_formats)
    if f.kind == "date":
        return p.temporal or bool(p.date_formats or p.mixed_formats)
    if f.kind == "identifier":
        return p.all_distinct or f.repeats
    return p.distinct <= 50 or f.kind == "text"


def _evidence(p: ColumnProfile) -> str:
    if p.all_distinct and p.non_blank:
        return f"All {p.non_blank} nonblank values are distinct."
    return f"There are {p.distinct} distinct values and {p.blank} blanks."


def _column(
    source: SourceTable, mapping: Mapping, f: PolicyField, profiles: dict[str, ColumnProfile]
) -> Question | None:
    m = mapping.fields[f.name]
    names = _candidates(source, f)
    available = _unused(source.columns, mapping.fields)
    options = tuple(
        Option(c, c, _evidence(profiles[c]))
        for c in (names or [c for c in available if _compatible(f, profiles[c])])
    )
    if m.source is not None:
        return Question(
            f.name,
            "column",
            f"Which column now supplies {f.name}?",
            options,
            reason=f"The mapped column {m.source} is missing from this file.",
        )
    if not names:
        if f.name == "Currency":
            return Question(
                f.name,
                "currency",
                "Which column or single three-letter currency code applies to this book?",
                options,
                reason=f.meaning,
            )
        if f.name == "Policy Status":
            return Question(
                f.name,
                "status",
                "Which column gives policy status, or what status applies to the entire book?",
                options,
                reason=f.meaning + " " + f.note,
            )
        if f.ask:
            return Question(
                f.name,
                "column",
                f"Which column supplies {f.name}, or does the extract have none?",
                options,
                reason=f"{f.meaning} {f.note}",
            )
        if not f.required:
            return None
    return Question(f.name, "column", f"Which column supplies {f.name}?", options, reason=m.reason)


def _codes(
    source: SourceTable, f: PolicyField, m: FieldMapping, p: ColumnProfile
) -> list[Question]:
    assert m.source is not None
    known = m.codes.keys() | m.exclude.keys()
    counts = p.values
    if p.distinct > 50:
        text = text_values(source.frame[m.source]).drop_nulls()
        remaining = text.filter(~text.is_in(list(known))).rename("value")
        batch = remaining.value_counts().sort("value").head(50)
        counts = dict(zip(batch["value"].to_list(), batch["count"].to_list(), strict=True))
    options = tuple(
        Option(k, k, f"{n} row(s).", _suggest(f, k)) for k, n in counts.items() if k not in known
    )
    qs = []
    if options:
        qs.append(
            Question(
                f.name,
                "codes",
                f"What does each unmapped code in {m.source} mean?",
                options,
                reason="Map each code or give a reason to exclude its rows.",
            )
        )
    if f.name == "Currency":
        currencies = {m.codes[k] for k in counts if k in m.codes}
        if m.blank != "reject" and p.blank:
            currencies.add(m.blank)
        if not m.confirmed or len(currencies) > 1:
            qs.append(
                Question(
                    f.name,
                    "currency",
                    f"Does {m.source} give one currency for the whole book?",
                    reason=f.meaning + " Split books with different currencies.",
                )
            )
    if f.name == "Policy Status" and not m.confirmed:
        qs.append(
            Question(
                f.name,
                "status",
                f"Does {m.source} identify the policies to include?",
                reason=(f.meaning + " " + f.note).strip(),
            )
        )
    return qs


def _identifier(
    source: SourceTable, f: PolicyField, column: str, p: ColumnProfile
) -> list[Question]:
    issues = []
    if p.numeric or (source.format == "xlsx" and column in source.number_formats):
        issues.append(
            f"The column has numeric cells among {p.non_blank} entries. "
            "Leading zeroes may already have been lost."
        )
    if p.zero_collisions:
        issues.append(f"{p.zero_collisions} distinct identifiers differ only in leading zeroes.")
    if p.duplicate_rows and f.kind == "identifier" and not f.repeats:
        issues.append(f"{p.duplicate_rows} rows have duplicate identifiers.")
    if p.blank:
        issues.append(f"{p.blank} rows have blank identifiers.")
    if not issues:
        return []
    return [
        Question(
            f.name,
            "identifier",
            f"Should {column} be used unchanged?",
            reason=" ".join(issues),
        )
    ]


def date_label(fmt: str) -> str:
    """The last day of 2024 as this format writes it, with the format for the command line."""
    if fmt == "excel_serial":
        return "Excel day numbers, like 45657"
    return f"{date(2024, 12, 31).strftime(fmt)} ({fmt})"


def _dates(
    source: SourceTable, f: PolicyField, m: FieldMapping, p: ColumnProfile
) -> list[Question]:
    assert m.source is not None
    if p.temporal:
        return []
    choices = m.date_formats
    needs_pivot = any("%y" in fmt for fmt in choices) and m.century_pivot is None
    conflicts = p.ambiguous_dates
    bad = p.bad_dates
    if choices and not needs_pivot:
        parsed = parsed_dates(text_values(source.frame[m.source]), choices, m.century_pivot)
        conflicts = date_conflicts(parsed)
        bad = p.non_blank - parsed.select(pl.coalesce(pl.all()).count()).item()
        if not conflicts:
            if m.confirmed:
                return []
            if not bad and p.non_blank:
                return [
                    Question(
                        f.name,
                        "confirm",
                        f"Should {m.source} supply {f.name}, with dates written like "
                        f"{' or '.join(date_label(c) for c in choices)}?",
                        tuple(Option(c, date_label(c)) for c in choices),
                        choices[0] if len(choices) == 1 else choices,
                        f"{m.reason} {p.days_above_12} of {p.non_blank} dates have a day above 12.",
                    )
                ]
    formats = p.date_formats or p.mixed_formats or DATE_FORMATS
    suggested = None
    if needs_pivot or (p.date_formats or p.mixed_formats) and any("%y" in x for x in formats):
        reason = "Set an explicit century pivot for two-digit years."
    elif conflicts:
        reason = f"{conflicts} dates have two different readings. Choose the intended order."
    elif p.mixed_formats:
        suggested = p.mixed_formats
        reason = "These formats together parse every date without conflicting readings."
    else:
        reason = f"No single format covers all {p.non_blank} nonblank dates."
        if bad:
            reason += f" There are {bad} unrecognised dates."
            if p.first_bad_date:
                reason += f" Check data row {p.first_bad_date} first."
    options = tuple(
        Option(c, date_label(c), "Requires an explicit century pivot." if "%y" in c else "")
        for c in formats
    )
    if suggested:
        options = (Option(suggested, "Use these formats together", reason), *options)
    return [
        Question(
            f.name,
            "date_format",
            f"How are dates written in {m.source}?",
            options,
            suggested,
            reason,
        )
    ]


def _unit(f: PolicyField, column: str, p: ColumnProfile | None) -> Question:
    opts = tuple(Option(u.value, u.label, u.evidence) for u in f.units)
    prompt = f"Which units does {column} use for {f.name}?"
    suggestion = None
    reason = f.meaning
    if f.units[0].value == "annual":
        prompt = f"Is {column} the premium for a full year or for one instalment?"
        reason += " " + f.note
    elif f.units[0].value == "completed":
        prompt = f"How is age at entry defined in {column}?"
    elif p and p.number_min is not None and p.number_max is not None:
        lo, hi = p.number_min, p.number_max
        span = f"Values run from {lo:g} to {hi:g}"
        if f.kind == "rate":
            suggestion = "percent" if p.percent_signs or max(abs(lo), abs(hi)) > 1 else "fraction"
            reason = f"{span} and {p.percent_signs} carry a percent sign."
        elif f.kind in ("years", "months"):
            # Between 50 and 100 the values could be either, so nothing is suggested.
            if hi > 100:
                suggestion = "months"
            elif hi <= 50 and f.kind == "years":
                suggestion = "years"
            reason = span + (", which is implausible in years." if hi > 100 else ". " + f.meaning)
    return Question(f.name, "unit", prompt, opts, suggestion, reason)


def _factors(
    source: SourceTable, mapping: Mapping, f: PolicyField, m: FieldMapping
) -> Question | None:
    mode = mapping.fields["Premium Frequency"]
    needed = set()
    if mode.constant is not None:
        needed.add(str(int(float(mode.constant))))
    if mode.source is not None and mode.source in source.frame:
        values = set(text_values(source.frame[mode.source]).drop_nulls().unique().to_list())
        needed.update(str(int(float(v))) for k, v in mode.codes.items() if k in values)
    if mode.blank != "reject":
        needed.add(str(int(float(mode.blank))))
    missing = sorted(needed - m.modal_factors.keys())
    if m.modal_factors and not missing:
        return None
    return Question(
        f.name,
        "modal_factors",
        "What modal factor does the basis use for each premium frequency?",
        tuple(Option(k, f"{k} per year") for k in missing),
        reason=f.note,
    )


def _field_questions(
    source: SourceTable, mapping: Mapping, f: PolicyField, profiles: dict[str, ColumnProfile]
) -> list[Question]:
    m = mapping.fields[f.name]
    if m.absent:
        return []
    if m.constant is None and m.source not in profiles:
        q = _column(source, mapping, f, profiles)
        return [q] if q else []
    column = m.source or f.name
    p = profiles.get(column) if m.source is not None else None
    qs = []
    if p:
        if f.kind == "date":
            stated = m.date_formats and (
                m.century_pivot is not None or not any("%y" in fmt for fmt in m.date_formats)
            )
            if not (stated and mapping.confirmed_by):
                qs.extend(_dates(source, f, m, p))
        elif f.kind in ("code", "label"):
            qs.extend(_codes(source, f, m, p))
        elif f.kind in ("identifier", "text") and not m.confirmed:
            qs.extend(_identifier(source, f, column, p))
        elif is_number(f):
            if (p.bad_numbers or not p.non_blank) and not (m.confirmed and m.number_format):
                why = (
                    f"{p.bad_numbers} values are not numbers, first at data row "
                    f"{p.first_bad_number}."
                    if p.bad_numbers
                    else "Every cell is blank."
                )
                return [
                    Question(
                        f.name,
                        "column",
                        f"Does {column} really supply {f.name}?",
                        (Option(column, column, why),),
                        reason=why,
                    )
                ]
            if (
                not (m.confirmed and m.number_format)
                and m.number_format not in p.compatible_numbers
                and (m.number_format or p.number_formats != ("plain",))
            ):
                opts = tuple(Option(k, k) for k in (p.number_formats or NUMBER_PATTERNS))
                qs.append(
                    Question(
                        f.name,
                        "number_format",
                        f"How are numbers written in {column}?",
                        opts,
                        opts[0].value if len(opts) == 1 else None,
                        "Check the grouping and decimal separators before reading the amounts.",
                    )
                )
    if f.units and not m.unit:
        qs.append(_unit(f, column, p))
    if f.kind == "amount" and not m.scale:
        qs.append(
            Question(
                f.name,
                "scale",
                f"What scale does {column} use?",
                tuple(Option(u.value, u.label, u.evidence) for u in SCALES),
                "1",
                "Check how much one unit in your file is worth.",
            )
        )
    if m.unit == "instalment":
        factor = _factors(source, mapping, f, m)
        if factor:
            qs.append(factor)
    if not m.confirmed and m.match != "exact" and not any(q.kind == "confirm" for q in qs):
        qs.append(
            Question(
                f.name,
                "confirm",
                f"Should {column} supply {f.name}?"
                if p
                else f"Should the stated value apply to every {f.name}?",
                reason=m.reason,
            )
        )
    return qs


def _questions(
    source: SourceTable, mapping: Mapping, profiles: dict[str, ColumnProfile]
) -> tuple[Question, ...]:
    result = [
        q
        for f in contract_for(mapping.product, mapping.table).fields
        for q in _field_questions(source, mapping, f, profiles)
    ]
    extra = tuple(
        c for c in _unused(source.columns, mapping.fields) if c not in mapping.source_columns
    )
    if extra:
        result.append(
            Question(
                "unused",
                "confirm",
                "Should these new columns remain unused?",
                tuple(Option(c, c, _evidence(profiles[c])) for c in extra),
                reason="These columns were absent when the mapping was saved.",
            )
        )
    return tuple(result)


def open_questions(source: SourceTable, mapping: Mapping) -> tuple[Question, ...]:
    """Recheck a draft or a saved mapping against the current extract."""
    retained = pl.repeat(True, source.frame.height, eager=True)
    for field in mapping.fields.values():
        if field.exclude and field.source is not None and field.source in source.frame:
            retained &= ~text_values(source.frame[field.source]).is_in(
                list(field.exclude)
            ).fill_null(False)
    selected = replace(
        source, frame=source.frame.filter(retained), row_numbers=source.row_numbers.filter(retained)
    )
    return _questions(selected, mapping, profile(selected))
