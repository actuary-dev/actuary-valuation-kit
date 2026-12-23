"""Signed human decisions and the subjects they cover."""

from __future__ import annotations

import re
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, Field, model_validator

from avk_agents.governance.redaction import REDACTED, scrub_text

from .provenance import Frozen, Sha256, canonical_json, sha256_hex
from .tools import Role

Permission = Literal["compute", "basis", "release"]
Decision = Literal["approve", "reject", "release", "return_for_rework", "revoke"]
DecisionId = Annotated[str, Field(pattern=r"^dec_[0-9a-f]{24}$")]
Standing = Literal["official", "research", "unrecorded"]

_NOTE_PRIVATE = re.compile(
    r"""(?<![\w/])(?:[A-Za-z]:[/\\]|\\\\|/)[^\s<>"']+"""
    r"|\b[\w-]{16,}\.[\w-]{16,}(?:\.[\w-]{16,})?\b"
    r"|(?i:\bbearer\s+\S+)"
    r"|(?i:\b(?:secret|password|(?:access[_ -]?)?token|(?:api|signing)[_ -]?key)\s*[:=]\s*\S+)"
)


def scrub_decision_note(note: str | None) -> str | None:
    """Scrub personal values, credentials and paths before retaining a decision note."""
    return _NOTE_PRIVATE.sub(REDACTED, scrub_text(note)) if note else None


class DecisionScope(Frozen):
    """Names the computation or audited render the person decided about."""

    submit_tool: str | None = None
    request_sha256: Sha256 | None = None
    spec_sha256: Sha256 | None = None
    run_ids: tuple[str, ...] = ()
    products: tuple[str, ...] = ()
    template_ids: tuple[str, ...] = ()
    artefacts: dict[str, Sha256] = {}
    thread_id: str | None = None
    render_sha256: Sha256 | None = None


class DecisionBody(Frozen):
    """The canonical fields covered by the receipt's digest."""

    permission: Permission
    decision: Decision
    decided_by: str
    role: Role
    requester: str
    independent: bool
    decided_at: AwareDatetime
    expires_at: AwareDatetime | None = None
    scope: DecisionScope
    subject_sha256: Sha256
    linked: tuple[DecisionId, ...] = ()
    note: str | None = None
    # Set only when a reviewer made the run official, never by approving its basis alone.
    designated: bool = False

    def content_digest(self) -> str:
        left_out = {"decision_id", "digest", "signature"}
        if not self.designated:
            left_out.add("designated")  # receipts signed before the field existed still verify
        return sha256_hex(canonical_json(self.model_dump(mode="json", exclude=left_out)))

    @model_validator(mode="after")
    def subject_matches_scope(self) -> Self:
        scope = self.scope
        if self.permission == "release":
            if (
                not scope.thread_id
                or scope.render_sha256 != self.subject_sha256
                or scope.submit_tool is not None
                or scope.request_sha256 is not None
                or scope.spec_sha256 is not None
                or scope.template_ids
                or scope.artefacts
                or self.decision not in ("release", "return_for_rework", "revoke")
            ):
                raise ValueError("a release decision needs an audited render and thread")
        elif (
            not scope.submit_tool
            or scope.request_sha256 is None
            or scope.spec_sha256 != self.subject_sha256
            or scope.thread_id is not None
            or scope.render_sha256 is not None
            or self.decision not in ("approve", "reject", "revoke")
        ):
            raise ValueError("a compute or basis decision needs a resolved submit request")
        if self.independent != (self.decided_by != self.requester):
            raise ValueError("independence must match the decider and requester")
        if self.designated and (self.permission, self.decision) != ("basis", "approve"):
            raise ValueError("only a basis approval can make a run official")
        if self.decision == "revoke" and len(self.linked) != 1:
            raise ValueError("a revocation must identify one decision")
        return self


class DecisionReceipt(DecisionBody):
    decision_id: DecisionId
    digest: Sha256
    signature: Sha256


class DecisionView(Frozen):
    """A stored decision, whoever withdrew it, and why it no longer holds, if it does not."""

    receipt: DecisionReceipt
    revocations: tuple[DecisionReceipt, ...] = ()
    problem: str | None = None


class RunStanding(Frozen):
    """A run's standing, and the decisions about it that were withdrawn or changed."""

    standing: Standing
    withdrawn: tuple[str, ...] = ()
