"""Content-addressed store of derived artefacts (plan section 6.1, guardrail G-5).

A derived artefact is a run input made by a deterministic transform (`transforms/`): a shocked
curve, a filtered policy tape, a table taken from another assumption group. Each one records the
transform, its version, the digests of its inputs and its parameters, so it can be re-derived
and checked. The id hashes all of that together with the content digest, so the same transform
of the same inputs always gives the same id and storing it again is a no-op.

Layout under `Settings.artefacts`::

    <artefact_id>/artefact.json    ArtefactRef without approval
    <artefact_id>/<file_name>      the content, byte for byte
    <artefact_id>/approval.json    created once, when the digest is approved (G-5)

A folder appears only complete: it is built under `.staging` and renamed into place, and
`approval.json` is created exclusively, so of two approvers exactly one is recorded.
"""

from __future__ import annotations

import json
import os
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from avk_agents.schemas.engine import ArtefactKind, ArtefactRef
from avk_agents.schemas.provenance import Frozen, canonical_json, sha256_hex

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


class ArtefactStore:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    # Reading -------------------------------------------------------------------------------

    def folder(self, artefact_id: str) -> Path:
        if not artefact_id.startswith(ID_PREFIX) or "/" in artefact_id or "\\" in artefact_id:
            raise ArtefactError(f"not an artefact id: {artefact_id!r}")
        return self.root / artefact_id

    def exists(self, artefact_id: str) -> bool:
        try:
            return (self.folder(artefact_id) / "artefact.json").is_file()
        except ArtefactError:
            return False

    def get(self, artefact_id: str) -> ArtefactRef:
        path = self.folder(artefact_id) / "artefact.json"
        if not path.is_file():
            raise ArtefactError(f"unknown artefact {artefact_id}")
        ref = ArtefactRef.model_validate_json(path.read_bytes())
        approval = self._approval(artefact_id)
        if approval is not None and approval.sha256 == ref.sha256:
            ref = ref.model_copy(
                update={"approval": "approved", "approved_by": approval.approved_by}
            )
        return ref

    def path(self, artefact_id: str) -> Path:
        """The content file, after checking it still has its recorded digest."""
        ref = self.get(artefact_id)
        path = self.folder(artefact_id) / ref.file_name
        if not path.is_file() or sha256_hex(path.read_bytes()) != ref.sha256:
            raise ArtefactError(f"artefact {artefact_id} content changed or is missing")
        return path

    def list(self, product: str | None = None) -> list[ArtefactRef]:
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
        if not path.is_file():
            return None
        return _Approval.model_validate_json(path.read_bytes())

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
        return self.get(artefact_id)

    def approve(self, artefact_id: str, *, by: str, role: str) -> ArtefactRef:
        """Record approval of the artefact's digest (G-5); the first approval is kept."""
        ref = self.get(artefact_id)
        if ref.approval == "approved":
            return ref
        record = _Approval(
            approved_by=by, role=role, approved_at=datetime.now(UTC), sha256=ref.sha256
        )
        create_exclusive(self.folder(artefact_id) / "approval.json", record.model_dump_json())
        return self.get(artefact_id)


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
