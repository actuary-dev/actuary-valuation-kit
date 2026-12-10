"""Local regulatory and governance sources (plan §6.3, R7, R9 and R10)."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import avk.api
import yaml
from pydantic import Field, ValidationError

from avk_agents.config import Settings
from avk_agents.schemas.docs import GovernanceRecord, Passage, Regime
from avk_agents.schemas.provenance import Frozen
from avk_agents.schemas.tools import Principal

from .indexer import make_passage

_ARTICLE = re.compile(
    r"\bart(?:icle)?s?\.?\s*(\d+[a-z]?(?:\s*\([a-z0-9]+\))*"
    r"(?:\s*[-–]\s*\d+[a-z]?)?)$",
    re.I,
)
_PARAGRAPH = re.compile(
    r"^(?:ifrs\s*17(?:\s*[:,])?\s*)?(?:(?:paragraph|para|par)\.?\s*)?"
    r"([a-z]?\d+(?:\s*\([a-z0-9]+\))*(?:\s*[-–]\s*[a-z]?\d+)?)$",
    re.I,
)


class CorpusError(RuntimeError):
    """The configured local corpus is unreadable or malformed (plan §6.3)."""


class _RegulatorySource(Frozen):
    regime: Regime
    citation: str = Field(min_length=1)
    version: str | None = None
    active: bool = True
    text: str | None = None
    text_file: str | None = None


class _GovernanceSource(GovernanceRecord):
    products: tuple[str, ...] = ()
    legal_entities: tuple[str, ...] = ()


def _entries(root: Path) -> Iterator[tuple[str, object]]:
    for path in sorted(root.rglob("*")):
        if path.suffix.lower() not in {".json", ".yaml", ".yml"} or not path.is_file():
            continue
        if not path.resolve().is_relative_to(root.resolve()):
            raise CorpusError("A manifest resolves outside its configured corpus.")
        try:
            text = path.read_bytes().decode("utf-8")
            data = json.loads(text) if path.suffix.lower() == ".json" else yaml.safe_load(text)
        except (OSError, ValueError, yaml.YAMLError) as exc:
            raise CorpusError("A corpus manifest could not be read.") from exc
        for entry in data if isinstance(data, list) else [data]:
            yield path.relative_to(root).as_posix(), entry


def normalize_citation(regime: Regime, citation: str) -> tuple[str | None, str]:
    """Return the instrument and canonical article or paragraph slug (plan §6.3)."""
    text = citation.strip().casefold()
    if regime == "ifrs17":
        match = _PARAGRAPH.fullmatch(text)
        if not match:
            raise ValueError("Use an IFRS 17 paragraph number such as B119.")
        number = re.sub(r"\s+", "", match[1]).replace("–", "-")
        return "ifrs17", f"paragraph-{number}"
    if regime != "solvency_ii":
        raise ValueError("Use a supported regulatory regime.")
    match = _ARTICLE.search(text)
    if not match:
        raise ValueError("Use a Solvency II citation such as Article 39.")
    prefix = re.sub(r"[()]", "", text[: match.start()]).strip(" ,:")
    if re.fullmatch(r"(?:(?:commission )?(?:delegated )?regulation (?:eu )?)?2015/35", prefix):
        instrument = "2015-35"
    elif re.fullmatch(r"(?:directive )?2009/138(?:/ec)?", prefix):
        instrument = "2009-138-ec"
    elif not prefix:
        instrument = None
    else:
        raise ValueError("Use a supported Solvency II instrument.")
    return instrument, "article-" + re.sub(r"\s+", "", match[1]).replace("–", "-")


@dataclass(frozen=True)
class RegulatoryEntry:
    instrument: str
    passage: Passage
    active: bool


def regulatory_entries(root: Path | None) -> list[RegulatoryEntry]:
    """Load literal extracts from the operator-configured licensed directory (plan §6.3)."""
    if root is None or not root.is_dir():
        return []
    records: dict[str, RegulatoryEntry] = {}
    for manifest, raw in _entries(root):
        try:
            source = _RegulatorySource.model_validate(raw)
            instrument, anchor = normalize_citation(source.regime, source.citation)
            instrument = instrument or "2015-35"
            if (source.text is None) == (source.text_file is None):
                raise ValueError("Expected exactly one extract source.")
            path = manifest
            text = source.text
            if source.text_file is not None:
                target = (root / source.text_file).resolve()
                if not target.is_relative_to(root.resolve()):
                    raise ValueError("Extract is outside the corpus.")
                path = target.relative_to(root.resolve()).as_posix()
                text = target.read_bytes().decode("utf-8")
            if text is None or not text.strip():
                raise ValueError("Extract is empty.")
        except (ValidationError, ValueError, OSError) as exc:
            raise CorpusError("A regulatory extract is malformed or could not be read.") from exc
        doc_id = f"regulation:{source.regime}:{instrument}"
        if source.version:
            doc_id += f":{source.version}"
        passage = make_passage(
            doc_id=doc_id,
            path=path,
            anchor=anchor,
            heading=source.citation,
            text=text,
            doc_type="regulation",
            regime=source.regime,
        )
        previous = records.get(passage.passage_id)
        if previous is None or source.active:
            records[passage.passage_id] = RegulatoryEntry(instrument, passage, source.active)
    return list(records.values())


def _allows(
    principal: Principal,
    products: tuple[str, ...],
    entities: tuple[str, ...] = (),
) -> bool:
    return all(principal.may_see(product) for product in products) and (
        principal.legal_entities is None or set(entities) <= set(principal.legal_entities)
    )


@dataclass(frozen=True)
class GovernanceEntry:
    record: GovernanceRecord
    passage: Passage
    products: tuple[str, ...]
    aliases: tuple[str, ...] = ()

    def in_force(self, at: date) -> bool:
        return self.record.effective_from <= at and (
            self.record.effective_to is None or at <= self.record.effective_to
        )


def _governance_entry(
    record: GovernanceRecord,
    path: str,
    products: tuple[str, ...],
    aliases: tuple[str, ...] = (),
) -> GovernanceEntry:
    passage = make_passage(
        doc_id=f"governance:{record.record_id}",
        path=path,
        anchor=record.record_id,
        heading=record.subject,
        text=record.summary,
        doc_type="governance",
        product=products[0] if len(products) == 1 else None,
    )
    return GovernanceEntry(
        record.model_copy(update={"passage": passage}), passage, products, aliases
    )


def _utc_date(value: datetime) -> date:
    return value.astimezone(UTC).date() if value.tzinfo is not None else value.date()


def _effective_day(decision: avk.api.Decision) -> date:
    return max(_utc_date(decision.effective_at), _utc_date(decision.decided_at))


def _approval_entries(
    history: list[avk.api.Decision],
    principal: Principal,
) -> Iterator[GovernanceEntry]:
    # Date queries use the state at the end of the requested UTC day.
    revocations: dict[str, avk.api.Decision] = {}
    supersessions: dict[str, avk.api.Decision] = {}
    for event in sorted(history, key=lambda d: (_effective_day(d), d.decision_id)):
        if event.action == "revoke" and event.revokes:
            revocations.setdefault(event.revokes, event)
        if event.action == "approve" and event.supersedes:
            supersessions.setdefault(event.supersedes, event)

    for approval in history:
        scope = approval.scope
        if approval.action != "approve" or scope is None:
            continue
        products = tuple(scope.products)
        if not _allows(principal, products):
            continue
        begin = max(scope.effective_from, _effective_day(approval))
        end = scope.effective_to
        revocation = revocations.get(approval.decision_id)
        supersession = supersessions.get(approval.decision_id)
        endings = [_effective_day(event) for event in (revocation, supersession) if event]
        if endings and (end is None or min(endings) <= end):
            end = min(endings) - timedelta(days=1)
        aliases = (approval.assumption_set,)
        record = GovernanceRecord(
            record_id=approval.decision_id,
            subject=approval.version,
            kind="assumption_approval",
            decision="approved",
            decided_by=approval.by,
            effective_from=begin,
            effective_to=end,
            summary=f"AVK approval {approval.decision_id} covers {scope.text()}.",
        )
        if end is None or begin <= end:
            yield _governance_entry(record, "avk-approvals", products, aliases)
        if revocation is not None:
            begin = max(begin, _effective_day(revocation))
            if scope.effective_to is None or begin <= scope.effective_to:
                ended_record = record.model_copy(
                    update={
                        "record_id": revocation.decision_id,
                        "decision": "revoked",
                        "decided_by": revocation.by,
                        "effective_from": begin,
                        "effective_to": scope.effective_to,
                        "summary": (
                            f"AVK decision {revocation.decision_id} revoked {approval.decision_id}."
                        ),
                    }
                )
                yield _governance_entry(ended_record, "avk-approvals", products, aliases)


def governance_entries(settings: Settings, principal: Principal) -> Iterator[GovernanceEntry]:
    """Read local records and the public approval history without changing them (plan §6.3)."""
    for path, raw in _entries(settings.governance):
        try:
            source = _GovernanceSource.model_validate(raw)
        except ValidationError as exc:
            raise CorpusError("A governance record is malformed.") from exc
        if source.effective_to is not None and source.effective_to < source.effective_from:
            raise CorpusError("A governance record has an inverted effective interval.")
        if _allows(principal, source.products, source.legal_entities):
            record = GovernanceRecord.model_validate(
                source.model_dump(exclude={"products", "legal_entities", "passage"}),
            )
            yield _governance_entry(record, path, source.products)
    if principal.legal_entities is None:
        yield from _approval_entries(
            avk.api.approval_history(register=settings.approval_register),
            principal,
        )
