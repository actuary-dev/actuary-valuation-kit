"""Fill audited placeholders and attach their sources (plan §§3 P1–P2 and 8.6)."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from decimal import Decimal

from avk_agents.schemas.docs import Passage
from avk_agents.schemas.plan import Draft, EvidenceAppendixRow
from avk_agents.schemas.provenance import (
    EvidenceItem,
    RunRef,
    SavedRunRef,
    Unit,
    canonical_json,
    sha256_hex,
)

from .redaction import scrub_text

CITATION_TOKEN = re.compile(r"\[\[C:(ps_[0-9a-f]{12})\]\]")

_FORMAT_UNITS: dict[str, frozenset[Unit]] = {
    "money": frozenset({"currency"}),
    "money_k": frozenset({"currency"}),
    "money_m": frozenset({"currency"}),
    "pct": frozenset({"fraction", "percent_points", "basis_points"}),
    "bp": frozenset({"fraction", "percent_points", "basis_points"}),
    "ratio": frozenset({"ratio"}),
    "number": frozenset({"duration"}),
    "count": frozenset({"lives", "count", "months"}),
}
_MONEY_FORMATS = {"money": (0, ""), "money_k": (-3, "k"), "money_m": (-6, "m")}
FORMATS = (*_FORMAT_UNITS, "raw")
EVIDENCE_TOKEN = re.compile(
    r"\{\{E:(ev_[0-9a-f]{12})\|((?:" + "|".join(FORMATS) + r")(?::abs)?)\}\}"
)


def format_compatible(unit: Unit, fmt: str) -> bool:
    """Check the unit against the base format of a placeholder (plan §8.6)."""
    fmt = fmt.removesuffix(":abs")
    return fmt == "raw" or unit in _FORMAT_UNITS.get(fmt, ())


def format_value(item: EvidenceItem, fmt: str, *, precision: int = 2) -> str:
    """Format a finite stored scalar. Scaling here only changes presentation (plan §8.6)."""
    if not format_compatible(item.unit, fmt):
        raise ValueError(f"Incompatible format {fmt} for unit {item.unit}")
    value = item.value
    if item.shape != "scalar" or value is None or not math.isfinite(value):
        raise ValueError("A placeholder requires a finite scalar")
    if fmt.endswith(":abs"):
        fmt = fmt.removesuffix(":abs")
        value = abs(value)
    if fmt == "raw":
        return str(0.0 if value == 0 else value)
    # The format flag `z` removes a minus from zero after display rounding.
    amount = Decimal(str(value))
    if fmt in _MONEY_FORMATS:
        shift, suffix = _MONEY_FORMATS[fmt]
        return f"{amount.scaleb(shift):z,.{precision}f}{suffix}"
    if fmt == "pct":
        shift = {"fraction": 2, "percent_points": 0, "basis_points": -2}[item.unit]
        return f"{amount.scaleb(shift):z,.2f}%"
    if fmt == "bp":
        shift = {"fraction": 4, "percent_points": 2, "basis_points": 0}[item.unit]
        return f"{amount.scaleb(shift):z,.2f} bp"
    if fmt == "ratio":
        return f"{value:z,.{precision}f}×"
    if fmt == "number":
        return f"{value:z,.{precision}f}"
    if fmt == "count":
        if item.unit == "months" and not value.is_integer():
            return f"{value:z,.{precision}f} months"
        return f"{value:z,.0f}" + (" months" if item.unit == "months" else "")
    raise ValueError(f"Unknown evidence format {fmt}")


def citation_source(passage: Passage) -> str:
    source = f"{passage.path}#{passage.anchor}"
    return f"{source}@{passage.commit}" if passage.commit else source


def render_sha256(
    draft: Draft,
    evidence: Mapping[str, EvidenceItem],
    passages: Mapping[str, Passage],
) -> str:
    """Bind a successful audit to the exact draft and visible ledger snapshot (§8.6)."""
    text = "\n\n".join((draft.markdown, *draft.caveats))
    snapshot = {
        "draft": draft.model_dump(mode="json"),
        "evidence": {
            match[1]: evidence[match[1]].model_dump(
                mode="json", exclude={"provenance": {"computed_at"}}
            )
            for match in EVIDENCE_TOKEN.finditer(text)
        },
        "passages": {
            match[1]: passages[match[1]].model_dump(mode="json", exclude={"score"})
            for match in CITATION_TOKEN.finditer(text)
        },
    }
    return sha256_hex(canonical_json(snapshot))


def appendix_row(
    item: EvidenceItem,
    formatted: str,
    *,
    runs: Mapping[str, RunRef | SavedRunRef] | None = None,
    templates: Mapping[str, str] | None = None,
) -> EvidenceAppendixRow:
    """Marshal the available run metadata and immutable provenance (plan §8.6)."""
    run_ids = item.provenance.run_ids
    refs = [(runs or {}).get(run_id) for run_id in run_ids]
    engine_refs = [run for run in refs if isinstance(run, RunRef)]
    provenance = item.provenance
    recipe = provenance.query_sql or provenance.function or provenance.tool
    if provenance.function and provenance.arguments is not None:
        recipe += f" {canonical_json(provenance.arguments).decode('utf-8')}"
    return EvidenceAppendixRow(
        evidence_id=item.evidence_id,
        label=scrub_text(item.label),
        formatted=formatted,
        run_ids=run_ids,
        templates=tuple(
            scrub_text(templates[run_id]) for run_id in run_ids if templates and run_id in templates
        ),
        valuation_dates=tuple(run.valuation_date.isoformat() for run in engine_refs),
        assumption_sets=tuple(
            scrub_text(run.assumption_set_id) for run in engine_refs if run.assumption_set_id
        ),
        engine_versions=tuple(scrub_text(run.engine_version) for run in engine_refs),
        kernel_identities=tuple(
            identity[:16]
            for run in engine_refs
            for _, identity in sorted(run.kernel_identities.items())
        ),
        query_or_function=scrub_text(recipe),
        source_digests=tuple(
            f"{source.path}@{source.sha256}"
            for source in provenance.source_files
            if source.sha256 is not None
        ),
    )


def _inline_code(text: str) -> str:
    fence = chr(96) * (1 + max(map(len, re.findall(r"\x60+", text)), default=0))
    return f"{fence} {' '.join(text.splitlines())} {fence}"


def render(
    draft: Draft,
    evidence: Mapping[str, EvidenceItem],
    passages: Mapping[str, Passage],
    *,
    precision: int = 2,
    runs: Mapping[str, RunRef | SavedRunRef] | None = None,
    templates: Mapping[str, str] | None = None,
    caveats: Sequence[str] | None = None,
) -> tuple[str, tuple[str, ...], tuple[EvidenceAppendixRow, ...]]:
    """Return markdown, citation sources in number order, and appendix rows (plan §8.6)."""
    if not 0 <= precision <= 15:
        raise ValueError("Precision must be between zero and fifteen")
    rows: dict[tuple[str, str], EvidenceAppendixRow] = {}
    citation_numbers: dict[str, int] = {}

    def fill(match: re.Match[str]) -> str:
        evidence_id, fmt = match.groups()
        item = evidence[evidence_id]
        formatted = format_value(item, fmt, precision=precision)
        key = (evidence_id, fmt)
        if key not in rows:
            rows[key] = appendix_row(item, formatted, runs=runs, templates=templates)
        return formatted

    def cite(match: re.Match[str]) -> str:
        passage_id = match[1]
        if passage_id not in citation_numbers:
            citation_numbers[passage_id] = len(citation_numbers) + 1
        return f"[{citation_numbers[passage_id]}]"

    content = draft.markdown
    notes = draft.caveats if caveats is None else caveats
    if notes:
        content += "\n\n### Caveats\n\n" + "\n".join(f"- {caveat}" for caveat in notes)
    markdown = CITATION_TOKEN.sub(cite, EVIDENCE_TOKEN.sub(fill, content)).rstrip()
    if any(marker in markdown for marker in ("{{E:", "[[C:")):
        raise ValueError("Malformed evidence or citation token")
    sources = tuple(citation_source(passages[passage_id]) for passage_id in citation_numbers)
    if sources:
        source_lines = [
            f"{number}. {_inline_code(source)}" for number, source in enumerate(sources, 1)
        ]
        markdown += "\n\n### Citations\n\n" + "\n".join(source_lines)
    if rows:
        markdown += "\n\n### Evidence appendix\n"
        for row in rows.values():
            context = (
                *row.run_ids,
                *row.templates,
                *row.valuation_dates,
                *row.assumption_sets,
                *row.engine_versions,
                *row.kernel_identities,
                row.query_or_function,
                *row.source_digests,
            )
            trace = ", ".join(_inline_code(value) for value in context)
            markdown += f"\n- **{row.formatted}** · {_inline_code(row.label)} · {row.evidence_id}\n"
            markdown += f"  \n  {trace}\n"
    return markdown, sources, tuple(rows.values())
