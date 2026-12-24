"""Build the immutable answer released through the ledger (plan §§5, 8.5 and 8.6)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from avk_agents.schemas.data import Waterfall
from avk_agents.schemas.docs import Passage
from avk_agents.schemas.plan import (
    AnswerRecord,
    ApprovalRecord,
    AuditReport,
    Draft,
    EvidenceAppendixRow,
    ThreadStatus,
)
from avk_agents.schemas.provenance import (
    EvidenceItem,
    RunRef,
    SavedRunRef,
    canonical_json,
    sha256_hex,
)

from .redaction import redact, scrub_text
from .render import render, render_sha256


def figure_runs(appendix: Iterable[EvidenceAppendixRow], extra: Mapping[str, Any]) -> set[str]:
    runs = {run_id for row in appendix for run_id in row.run_ids}
    if (raw := extra.get("aoc_waterfall")) is not None:
        bridge = Waterfall.model_validate(raw)
        runs.add(bridge.run_id)
        for step in bridge.steps:
            runs.update(step.provenance.run_ids)
    return runs


def build_answer_record(
    *,
    thread_id: str,
    question: str,
    user_id: str,
    draft: Draft | None = None,
    markdown: str = "",
    evidence: Mapping[str, EvidenceItem] | None = None,
    passages: Mapping[str, Passage] | None = None,
    runs: Mapping[str, RunRef | SavedRunRef] | None = None,
    templates: Mapping[str, str] | None = None,
    precision: int = 2,
    audit: AuditReport | None = None,
    approvals: Sequence[ApprovalRecord] = (),
    status: ThreadStatus = "answered",
    prompt_hashes: Mapping[str, str] | None = None,
    models: Mapping[str, str] | None = None,
    tool_versions: Mapping[str, str] | None = None,
    created_at: datetime | None = None,
    extra: Mapping[str, Any] | None = None,
    figure_run_ids: Iterable[str] = (),
) -> AnswerRecord:
    """Build a release from the audited snapshot, or a record of a stopped thread (§8.5)."""
    appendix: tuple[EvidenceAppendixRow, ...] = ()
    citations: tuple[str, ...] = ()
    if status == "answered":
        if audit is None or audit.verdict == "fail" or draft is None or markdown:
            raise ValueError("A released answer requires rendering an audited draft")
        visible_evidence = evidence or {}
        visible_passages = passages or {}
        try:
            fingerprint = render_sha256(draft, visible_evidence, visible_passages)
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("The audited render snapshot is unavailable") from exc
        if fingerprint != audit.render_sha256:
            raise ValueError("The draft or sources differ from the audited snapshot")
        markdown, citations, appendix = render(
            draft,
            visible_evidence,
            visible_passages,
            precision=precision,
            runs=runs,
            templates=templates,
            caveats=audit.caveats,
        )
    retained_draft = draft if status == "answered" else None
    safe_approvals = tuple(
        approval.model_copy(
            update={
                "approval_token": None,
                "note": scrub_text(approval.note) if approval.note else approval.note,
            }
        )
        for approval in approvals
    )
    safe_extra = redact(extra or {})
    assert isinstance(safe_extra, dict)
    safe_extra["figure_run_ids"] = sorted(figure_runs(appendix, safe_extra).union(figure_run_ids))
    record = AnswerRecord(
        answer_id="",
        thread_id=thread_id,
        question=scrub_text(question),
        user_id=user_id,
        status=status,
        verdict=audit.verdict if audit else None,
        markdown=scrub_text(markdown),
        draft_sha256=sha256_hex(
            canonical_json(retained_draft.model_dump(mode="json") if retained_draft else None)
        ),
        draft=retained_draft,
        evidence_ids=tuple(dict.fromkeys(row.evidence_id for row in appendix)),
        appendix=tuple(appendix),
        citations=tuple(citations),
        approvals=safe_approvals,
        audit=audit,
        prompt_hashes=dict(prompt_hashes or {}),
        models=dict(models or {}),
        tool_versions=dict(tool_versions or {}),
        created_at=created_at or datetime.now(UTC),
        extra=safe_extra,
    )
    digest = sha256_hex(canonical_json(record.model_dump(mode="json", exclude={"answer_id"})))
    return record.model_copy(update={"answer_id": f"ans_{digest[:24]}"})
