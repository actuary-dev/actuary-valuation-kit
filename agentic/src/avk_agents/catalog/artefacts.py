"""Content-addressed store of derived artefacts (plan section 6.1, guardrail G-5).

A derived artefact is a run input made by a deterministic transform (`transforms/`): a shocked
curve, a filtered policy tape, a table taken from another assumption group. Each one records the
transform, its version, the digests of its inputs and its parameters, so it can be re-derived
and checked. The id hashes all of that together with the content digest, so the same transform
of the same inputs always gives the same id and storing it again is a no-op.

Layout under `Settings.artefacts`::

    <artefact_id>/artefact.json    ArtefactRef without approval
    <artefact_id>/<file_name>      the content, byte for byte
    <artefact_id>/approval.json    first approval, for existing readers
    <artefact_id>/decisions/<decision_id>.json    one receipt per decision

A folder appears only complete: it is built under `.staging` and renamed into place.

With object storage (WP22; plan section 12) the bucket holds the same layout under
`artefacts/`, written once: the content first, then `artefact.json` as the commit marker, and
all approvals with create-only puts. An artefact stored by another replica is fetched on
first use and its id and content digest are checked before it is visible.
"""

from __future__ import annotations

import json
import os
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from avk_agents.schemas.decisions import DecisionReceipt
from avk_agents.schemas.engine import ArtefactKind, ArtefactRef
from avk_agents.schemas.provenance import Frozen, canonical_json, sha256_hex

if TYPE_CHECKING:
    from avk_agents.catalog.object_store import Bucket

ID_PREFIX = "art_"


class ArtefactError(RuntimeError):
    pass


class _Approval(Frozen):
    approved_by: str
    role: str
    approved_at: datetime
    sha256: str


def artefact_id_for(body: dict[str, Any]) -> str:
    return ID_PREFIX + sha256_hex(canonical_json(body))[:16]


BODY_FIELDS = (
    "kind",
    "logical_name",
    "product",
    "file_name",
    "sha256",
    "rows",
    "transform",
    "transform_version",
    "inputs",
    "parameters",
)


class ArtefactStore:
    def __init__(self, root: Path, bucket: Bucket | None = None) -> None:
        self.root = root.resolve()
        self.bucket = bucket  # WP22: the bucket this folder mirrors; None for a local store

    # Reading -------------------------------------------------------------------------------

    def folder(self, artefact_id: str) -> Path:
        if not artefact_id.startswith(ID_PREFIX) or "/" in artefact_id or "\\" in artefact_id:
            raise ArtefactError(f"not an artefact id: {artefact_id!r}")
        return self.root / artefact_id

    def exists(self, artefact_id: str) -> bool:
        try:
            return (self.folder(artefact_id) / "artefact.json").is_file() or self._fetch(
                artefact_id
            )
        except ArtefactError:
            return False

    def get(self, artefact_id: str) -> ArtefactRef:
        path = self.folder(artefact_id) / "artefact.json"
        if not path.is_file() and not self._fetch(artefact_id):
            raise ArtefactError(f"unknown artefact {artefact_id}")
        ref = ArtefactRef.model_validate_json(path.read_bytes())
        approval = self._approval(artefact_id)
        receipts = self._receipts(ref)
        ref = ref.model_copy(
            update={
                "decision_ids": tuple(r.decision_id for r in receipts),
                "basis_approved": any(r.permission == "basis" for r in receipts),
            }
        )
        if approval is not None and approval.sha256 == ref.sha256:
            ref = ref.model_copy(
                update={"approval": "approved", "approved_by": approval.approved_by}
            )
        return ref

    def approvals(self, artefact_id: str) -> tuple[DecisionReceipt, ...]:
        """Read the signed decisions that name this artefact and its content digest."""
        path = self.folder(artefact_id) / "artefact.json"
        if not path.is_file() and not self._fetch(artefact_id):
            raise ArtefactError(f"unknown artefact {artefact_id}")
        return self._receipts(ArtefactRef.model_validate_json(path.read_bytes()))

    def _receipts(self, ref: ArtefactRef) -> tuple[DecisionReceipt, ...]:
        directory = self.folder(ref.artefact_id) / "decisions"
        if self.bucket is not None:
            for key in self.bucket.keys(self.key(ref.artefact_id, "decisions")):
                path = directory / key.rsplit("/", 1)[-1]
                if path.is_file() or not path.name.endswith(".json"):
                    continue
                data = self.bucket.read(key)
                if data is not None:
                    create_exclusive(path, data.decode("utf-8").rstrip("\n"))
        receipts = []
        for path in sorted(directory.glob("dec_*.json")):
            try:
                receipt = DecisionReceipt.model_validate_json(path.read_bytes())
            except ValidationError:
                continue  # a changed file approves nothing
            if (
                receipt.decision_id == path.stem
                and receipt.decision_id == "dec_" + receipt.digest[:24]
                and receipt.content_digest() == receipt.digest
                and receipt.decision == "approve"
                and receipt.scope.artefacts.get(ref.artefact_id) == ref.sha256
            ):
                receipts.append(receipt)
        return tuple(receipts)

    def path(self, artefact_id: str) -> Path:
        """The content file, after checking it still has its recorded digest."""
        ref = self.get(artefact_id)
        path = self.folder(artefact_id) / ref.file_name
        if not path.is_file() or sha256_hex(path.read_bytes()) != ref.sha256:
            raise ArtefactError(f"artefact {artefact_id} content changed or is missing")
        return path

    def list(self, product: str | None = None) -> list[ArtefactRef]:
        if self.bucket is not None:
            from avk_agents.catalog.object_store import ARTEFACTS

            for name in self.bucket.folders(ARTEFACTS):
                if name.startswith(ID_PREFIX) and not (self.root / name).is_dir():
                    self.exists(name)
        if not self.root.is_dir():
            return []
        refs = [
            self.get(p.name)
            for p in sorted(self.root.iterdir())
            if p.name.startswith(ID_PREFIX) and (p / "artefact.json").is_file()
        ]
        return [r for r in refs if product is None or r.product == product]

    def _approval(self, artefact_id: str) -> _Approval | None:
        path = self.folder(artefact_id) / "approval.json"
        if not path.is_file() and self.bucket is not None:
            stored = self.bucket.read(self.key(artefact_id, "approval.json"))
            if stored is not None:
                _Approval.model_validate_json(stored)  # refuse an unreadable record
                create_exclusive(path, stored.decode("utf-8").rstrip("\n"))
        if not path.is_file():
            return None
        return _Approval.model_validate_json(path.read_bytes())

    # The bucket (WP22) ------------------------------------------------------------------------

    @staticmethod
    def key(artefact_id: str, name: str) -> str:
        from avk_agents.catalog.object_store import ARTEFACTS

        return f"{ARTEFACTS}/{artefact_id}/{name}"

    def _fetch(self, artefact_id: str) -> bool:
        """Mirror an artefact stored in the bucket, after checking its id and digest."""
        if self.bucket is None:
            return False
        folder = self.folder(artefact_id)
        data = self.bucket.read(self.key(artefact_id, "artefact.json"))
        if data is None:
            return False
        ref = ArtefactRef.model_validate_json(data)
        body = ref.model_dump(mode="json", include=set(BODY_FIELDS))
        if ref.artefact_id != artefact_id or artefact_id_for(body) != artefact_id:
            raise ArtefactError(f"stored artefact {artefact_id} does not match its id; refused")
        if Path(ref.file_name).name != ref.file_name or not ref.file_name:
            raise ArtefactError(f"stored artefact {artefact_id} names an unsafe file")
        staging = self.root / ".staging" / uuid.uuid4().hex
        staging.mkdir(parents=True)
        try:
            for _ in range(3):
                got = self.bucket.download(
                    self.key(artefact_id, ref.file_name), staging / ref.file_name
                )
                if got == ref.sha256:
                    break
            else:
                raise ArtefactError(f"stored artefact {artefact_id} failed verification; refused")
            (staging / "artefact.json").write_bytes(data)
            try:
                os.replace(staging, folder)
            except OSError:
                if not (folder / "artefact.json").is_file():
                    raise
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        return True

    def publish(self, artefact_id: str) -> None:
        """Store a local artefact in the bucket write-once: content, marker, then approvals."""
        if self.bucket is None:
            return
        from avk_agents.catalog.object_store import ObjectConflict, put_once

        folder = self.folder(artefact_id)
        ref = ArtefactRef.model_validate_json((folder / "artefact.json").read_bytes())
        try:
            put_once(self.bucket, self.key(artefact_id, ref.file_name), folder / ref.file_name)
            put_once(self.bucket, self.key(artefact_id, "artefact.json"), folder / "artefact.json")
        except ObjectConflict as error:
            raise ArtefactError(f"artefact {artefact_id}: {error}") from error
        approval = folder / "approval.json"
        if approval.is_file():
            self.bucket.create(self.key(artefact_id, "approval.json"), approval)
        for path in sorted((folder / "decisions").glob("dec_*.json")):
            self.bucket.create(self.key(artefact_id, f"decisions/{path.name}"), path)

    # Writing -------------------------------------------------------------------------------

    def put(
        self,
        content: bytes,
        *,
        kind: ArtefactKind,
        logical_name: str,
        product: str,
        file_name: str,
        rows: int,
        transform: str,
        transform_version: str,
        inputs: dict[str, str],
        parameters: dict[str, Any],
    ) -> ArtefactRef:
        """Store derived content once; return its record (the existing one if identical)."""
        if Path(file_name).name != file_name or not file_name:
            raise ArtefactError(f"artefact file name must be a bare name: {file_name!r}")
        digest = sha256_hex(content)
        # Canonical parameters: refuse what JSON cannot carry exactly (NaN, infinity).
        parameters = json.loads(canonical_json(parameters))
        body = {
            "kind": kind,
            "logical_name": logical_name,
            "product": product,
            "file_name": file_name,
            "sha256": digest,
            "rows": rows,
            "transform": transform,
            "transform_version": transform_version,
            "inputs": dict(sorted(inputs.items())),
            "parameters": parameters,
        }
        artefact_id = artefact_id_for(body)
        if self.exists(artefact_id):
            return self.get(artefact_id)
        ref = ArtefactRef(artefact_id=artefact_id, **body)
        staging = self.root / ".staging" / uuid.uuid4().hex
        staging.mkdir(parents=True)
        try:
            (staging / file_name).write_bytes(content)
            (staging / "artefact.json").write_text(
                ref.model_dump_json(indent=2) + "\n", encoding="utf-8"
            )
            target = self.folder(artefact_id)
            try:
                os.replace(staging, target)
            except OSError:
                if not self.exists(artefact_id):  # not a concurrent identical put
                    raise
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        self.publish(artefact_id)
        return self.get(artefact_id)

    def approve(self, artefact_id: str, *, by: str, role: str) -> ArtefactRef:
        """Record approval of the artefact's digest (G-5); the first approval is kept."""
        ref = self.get(artefact_id)
        if ref.approval == "approved":
            return ref
        record = _Approval(
            approved_by=by, role=role, approved_at=datetime.now(UTC), sha256=ref.sha256
        )
        self._first_approval(artefact_id, record)
        return self.get(artefact_id)

    def record_decision(self, artefact_id: str, receipt: DecisionReceipt) -> None:
        """Keep the full approval for the exact digest alongside the first approval."""
        ref = self.get(artefact_id)
        if receipt.decision != "approve" or receipt.scope.artefacts.get(artefact_id) != ref.sha256:
            raise ArtefactError("decision does not approve this artefact digest")
        name = f"decisions/{receipt.decision_id}.json"
        text = receipt.model_dump_json()
        if self.bucket is not None:
            from avk_agents.catalog.object_store import put_once

            put_once(self.bucket, self.key(artefact_id, name), (text + "\n").encode())
        create_exclusive(self.folder(artefact_id) / name, text)
        if ref.approval != "approved":
            self._first_approval(
                artefact_id,
                _Approval(
                    approved_by=receipt.decided_by,
                    role=receipt.role,
                    approved_at=receipt.decided_at,
                    sha256=ref.sha256,
                ),
            )

    def _first_approval(self, artefact_id: str, record: _Approval) -> None:
        text = record.model_dump_json()
        if self.bucket is not None:
            # The bucket decides between replicas: a create-only put keeps the first approval.
            data = (text + "\n").encode("utf-8")
            if not self.bucket.create(self.key(artefact_id, "approval.json"), data):
                return  # approved elsewhere: mirrored by `_approval`
        create_exclusive(self.folder(artefact_id) / "approval.json", text)


def create_exclusive(path: Path, text: str) -> bool:
    """Create `path` holding `text` unless it exists; True if this call created it.

    The content is written to a private file and hard-linked into place, so a reader never
    sees a partial file; without hard links, an exclusive create is used instead."""
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name(f".{uuid.uuid4().hex}.tmp")
    pending.write_text(text + "\n", encoding="utf-8")
    try:
        try:
            os.link(pending, path)
            return True
        except FileExistsError:
            return False
        except OSError:
            try:
                descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                return False
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                stream.write(text + "\n")
            return True
    finally:
        pending.unlink(missing_ok=True)
