"""Append decisions and their uses beside the queue."""

from __future__ import annotations

import hmac
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from avk_agents.jobs.approvals import ROLE_RANK, signing_key
from avk_agents.schemas.decisions import (
    Decision,
    DecisionBody,
    DecisionReceipt,
    DecisionScope,
    DecisionView,
    Permission,
    scrub_decision_note,
)
from avk_agents.schemas.provenance import canonical_json
from avk_agents.schemas.tools import Role

if TYPE_CHECKING:
    from avk_agents.config import Settings
    from avk_agents.jobs.queue import Connection, JobQueue, JobRow

# How far the clocks of two processes may differ when their times are put in order. Expiry is
# judged at the signed time of use and gets no allowance.
CLOCK_DIFFERENCE = timedelta(seconds=60)

SCHEMA = """
CREATE TABLE IF NOT EXISTS decisions (
    decision_id TEXT PRIMARY KEY,
    subject_sha256 TEXT NOT NULL,
    revokes TEXT,
    receipt_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS decisions_subject ON decisions (subject_sha256);
CREATE INDEX IF NOT EXISTS decisions_revokes ON decisions (revokes);
CREATE TABLE IF NOT EXISTS decision_runs (
    run_id TEXT NOT NULL,
    decision_id TEXT NOT NULL,
    PRIMARY KEY (run_id, decision_id)
);
CREATE TABLE IF NOT EXISTS decision_uses (
    job_id TEXT NOT NULL,
    decision_id TEXT NOT NULL,
    used_at REAL NOT NULL,
    signature TEXT NOT NULL,
    PRIMARY KEY (job_id, decision_id)
);
"""


def basis_changed(request: dict[str, Any]) -> bool:
    """Parameter overrides in a run or a ladder's base require basis approval."""
    return any(spec.get("parameter_overrides") for spec in (request, request.get("base") or {}))


def _target(receipt: DecisionReceipt) -> str | None:
    return receipt.linked[0] if receipt.decision == "revoke" else None


@dataclass(frozen=True)
class DecisionUse:
    decision_id: str
    at: float
    signature: str


def record_uses(connection: Connection, job_id: str, uses: Sequence[DecisionUse]) -> None:
    connection.executemany(
        "INSERT INTO decision_uses VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING",
        [(job_id, use.decision_id, use.at, use.signature) for use in uses],
    )


class DecisionBook:
    """Read and verify receipts using the workspace key and the queue's database."""

    def __init__(self, queue: JobQueue, settings: Settings) -> None:
        self.queue = queue
        self.settings = settings

    def _sign(self, digest: str) -> str:
        return hmac.digest(
            signing_key(self.settings), b"avk-decision-receipt-v1\x00" + digest.encode(), "sha256"
        ).hex()

    def issue(
        self,
        *,
        permission: Permission,
        decision: Decision,
        decided_by: str,
        role: Role,
        requester: str,
        decided_at: datetime,
        scope: DecisionScope,
        expires_at: datetime | None = None,
        linked: tuple[str, ...] = (),
        note: str | None = None,
        designated: bool = False,
    ) -> DecisionReceipt:
        """Sign the canonical decision for storage or transport."""
        subject = scope.render_sha256 if permission == "release" else scope.spec_sha256
        if subject is None:
            raise ValueError("decision scope has no subject")
        body = DecisionBody(
            permission=permission,
            decision=decision,
            decided_by=decided_by,
            role=role,
            requester=requester,
            independent=decided_by != requester,
            decided_at=decided_at,
            expires_at=expires_at,
            scope=scope,
            subject_sha256=subject,
            linked=linked,
            note=scrub_decision_note(note),
            designated=designated,
        )
        digest = body.content_digest()
        return DecisionReceipt(
            **body.model_dump(),
            decision_id="dec_" + digest[:24],
            digest=digest,
            signature=self._sign(digest),
        )

    def _authentic(self, receipt: DecisionReceipt) -> bool:
        digest = receipt.content_digest()
        return (
            receipt.decision_id == "dec_" + digest[:24]
            and digest == receipt.digest
            and hmac.compare_digest(self._sign(digest), receipt.signature)
        )

    def record(self, receipt: DecisionReceipt) -> None:
        """Append an authentic receipt and index every run it covers."""
        if not self._authentic(receipt):
            raise ValueError("decision receipt is invalid")
        with self.queue._connect() as connection:
            connection.execute(self.queue._BEGIN)
            try:
                connection.execute(
                    "INSERT INTO decisions VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING",
                    [
                        receipt.decision_id,
                        receipt.subject_sha256,
                        _target(receipt),
                        receipt.model_dump_json(),
                    ],
                )
                connection.executemany(
                    "INSERT INTO decision_runs VALUES (?, ?) ON CONFLICT DO NOTHING",
                    [
                        (run_id, receipt.decision_id)
                        for run_id in dict.fromkeys(receipt.scope.run_ids)
                    ],
                )
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise

    def _read(self, row: Any) -> DecisionReceipt | None:
        try:
            receipt = DecisionReceipt.model_validate_json(row["receipt_json"])
        except ValidationError:
            return None
        if (
            row["decision_id"] != receipt.decision_id
            or row["subject_sha256"] != receipt.subject_sha256
            or row["revokes"] != _target(receipt)
            or not self._authentic(receipt)
        ):
            return None
        return receipt

    def get(self, decision_id: str) -> DecisionReceipt | None:
        with self.queue._connect() as connection:
            row = connection.execute(
                "SELECT * FROM decisions WHERE decision_id = ?", [decision_id]
            ).fetchone()
        return self._read(row) if row is not None else None

    def for_subject(self, sha: str) -> tuple[DecisionReceipt, ...]:
        with self.queue._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM decisions WHERE subject_sha256 = ? ORDER BY decision_id", [sha]
            ).fetchall()
        return tuple(receipt for row in rows if (receipt := self._read(row)) is not None)

    def for_run(self, run_id: str) -> tuple[DecisionReceipt, ...]:
        with self.queue._connect() as connection:
            rows = connection.execute(
                "SELECT d.* FROM decisions d JOIN decision_runs r ON d.decision_id = r.decision_id"
                " WHERE r.run_id = ? ORDER BY d.decision_id",
                [run_id],
            ).fetchall()
        return tuple(
            receipt
            for row in rows
            if (receipt := self._read(row)) is not None and run_id in receipt.scope.run_ids
        )

    def withdrawn(self, run_id: str) -> tuple[str, ...]:
        """The decisions about the run itself that were revoked or no longer verify."""
        with self.queue._connect() as connection:
            rows = connection.execute(
                "SELECT d.* FROM decisions d JOIN decision_runs r ON d.decision_id = r.decision_id"
                " WHERE r.run_id = ?",
                [run_id],
            ).fetchall()
        found = set()
        for row in rows:
            receipt = self._read(row)
            if receipt is None:
                found.add(str(row["decision_id"]))
            elif receipt.permission != "release" and (target := _target(receipt)) is not None:
                found.add(target)
        return tuple(sorted(found))

    def _withdrawal(
        self, receipt: DecisionReceipt
    ) -> tuple[tuple[DecisionReceipt, ...], str | None]:
        """The revocations of a decision, and why it no longer holds."""
        with self.queue._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM decisions WHERE revokes = ? OR subject_sha256 = ?",
                [receipt.decision_id, receipt.subject_sha256],
            ).fetchall()
        related = [self._read(row) for row in rows]
        revoked = tuple(
            found
            for found in related
            if found is not None and _target(found) == receipt.decision_id
        )
        if revoked:
            return revoked, "decision was revoked"
        # A changed row may have been the revocation, so it cannot be passed over.
        if any(found is None for found in related):
            return (), "a decision about this subject was changed"
        return (), None

    def view(self, decision_id: str) -> DecisionView | None:
        """A verified decision with its revocations, for the people who may read it."""
        receipt = self.get(decision_id)
        if receipt is None:
            return None
        revocations, problem = self._withdrawal(receipt)
        return DecisionView(receipt=receipt, revocations=revocations, problem=problem)

    def revoke(
        self, decision_id: str, by: str, note: str | None, *, role: Role = "reviewer"
    ) -> DecisionReceipt | None:
        """Append a reviewer's withdrawal of the named decision."""
        target = self.get(decision_id)
        if target is None or target.decision == "revoke" or ROLE_RANK[role] < ROLE_RANK["reviewer"]:
            return None
        receipt = self.issue(
            permission=target.permission,
            decision="revoke",
            decided_by=by,
            role=role,
            requester=target.requester,
            decided_at=datetime.now(UTC),
            scope=target.scope,
            linked=(decision_id,),
            note=note,
        )
        self.record(receipt)
        return receipt

    def use(self, job_id: str, decision_id: str, at: datetime) -> None:
        with self.queue._connect() as connection:
            record_uses(connection, job_id, (self.queue_use(job_id, decision_id, at),))

    def _sign_use(self, job_id: str, decision_id: str, at: float) -> str:
        return hmac.digest(
            signing_key(self.settings),
            b"avk-decision-use-v1\x00" + canonical_json([job_id, decision_id, at]),
            "sha256",
        ).hex()

    def queue_use(self, job_id: str, decision_id: str, at: datetime) -> DecisionUse:
        """Bind the decision and its time of use to this job attempt."""
        timestamp = at.timestamp()
        return DecisionUse(decision_id, timestamp, self._sign_use(job_id, decision_id, timestamp))

    def used(self, job_id: str) -> tuple[tuple[str, datetime], ...]:
        with self.queue._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM decision_uses WHERE job_id = ? ORDER BY decision_id", [job_id]
            ).fetchall()
        uses = []
        for row in rows:
            decision_id, at, signature = row["decision_id"], row["used_at"], row["signature"]
            if not isinstance(signature, str):
                continue
            try:
                valid = hmac.compare_digest(
                    self._sign_use(job_id, decision_id, at).encode(),
                    signature.encode("ascii", "replace"),
                )
                if valid:
                    uses.append((decision_id, datetime.fromtimestamp(at, UTC)))
            except (ValueError, TypeError, OverflowError, OSError):
                continue
        return tuple(uses)

    def dispatch_refusal(self, job: JobRow, run_id: str) -> str | None:
        """Check each permission that was required when the job entered the queue."""
        required = job.estimate.requires_approval_by
        changed = basis_changed(job.request)
        if required == "none" and not changed:
            return None
        now = datetime.now(UTC)
        used = self.used(job.job_id)
        verified: dict[Permission, DecisionReceipt] = {}
        for decision_id, at in used:
            receipt = self.get(decision_id)
            if (
                receipt is None
                or receipt.permission == "release"
                or run_id not in receipt.scope.run_ids
                or at > now + CLOCK_DIFFERENCE
                or (at + CLOCK_DIFFERENCE).timestamp() < job.created_at
            ):
                return "the queued decision is missing or invalid"
            role: Role = (
                "reviewer"
                if changed or required == "reviewer" or receipt.permission == "basis"
                else "requester"
            )
            ok, reason = self.check(decision_id, receipt.permission, job.spec_sha256, role, at)
            if not ok:
                return reason
            if receipt.permission in verified:
                return "the queued decisions are inconsistent"
            verified[receipt.permission] = receipt
        compute = verified.get("compute")
        if compute is None:
            return "the job has no queued compute decision"
        if changed:
            basis = verified.get("basis")
            if (
                basis is None
                or basis.linked != (compute.decision_id,)
                or basis.scope != compute.scope
            ):
                return "the job has no linked basis decision"
        return None

    def check(
        self,
        decision_id: str,
        permission: Permission,
        subject_sha256: str,
        required_role: Role,
        at: datetime,
    ) -> tuple[bool, str]:
        """Verify a grant at the time of use, including any subsequent withdrawal."""
        receipt = self.get(decision_id)
        if receipt is None:
            return False, "decision receipt is missing or invalid"
        if receipt.permission != permission or receipt.subject_sha256 != subject_sha256:
            return False, "decision does not cover this permission and subject"
        if receipt.decision != ("release" if permission == "release" else "approve"):
            return False, "decision did not grant permission"
        if ROLE_RANK[receipt.role] < ROLE_RANK[required_role]:
            return False, "decision was made without the required role"
        if at + CLOCK_DIFFERENCE < receipt.decided_at:
            return False, "decision had not been made at the time of use"
        if receipt.expires_at is not None and at >= receipt.expires_at:
            return False, "decision expired"
        _, problem = self._withdrawal(receipt)
        return problem is None, problem or "decision verified"
