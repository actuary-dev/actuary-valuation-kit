"""Run specs stored with the runs (WP22; plan sections 6.1 and 12, audit check A6).

The valuation-engine service materialises each run's file at `<home>/run-specs/<run_id>/run.json`
(`spec_builder.materialise`; the first file written for a run id stands). With object storage
the same file is also written once to `run-specs/<run_id>/run.json` in the bucket when the run
is validated or submitted, so any replica can execute, reproduce or audit the run: a worker on
another replica fetches it by run id, checked against the digest the job was queued with, and
fetches the derived artefacts it reads (`ensure_inputs`).

A run file names its inputs and its output folder by absolute path, so replicas share one home
path (as the container images do); a replica that materialises the same run under another
path finds the stored file different and is refused loudly rather than replacing it.
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any

from avk_agents.catalog.artefacts import ID_PREFIX, ArtefactStore

if TYPE_CHECKING:
    from avk_agents.catalog.object_store import Bucket


class RunSpecError(RuntimeError):
    pass


class RunSpecStore:
    def __init__(self, root: Path, bucket: Bucket | None = None) -> None:
        self.root = root.resolve()
        self.bucket = bucket

    def path(self, run_id: str) -> Path:
        return self.root / run_id / "run.json"

    @staticmethod
    def key(run_id: str) -> str:
        from avk_agents.catalog.object_store import SPECS, is_run_id

        if not is_run_id(run_id):
            raise RunSpecError(f"not a run id: {run_id!r}")
        return f"{SPECS}/{run_id}/run.json"

    def publish(self, run_id: str, path: Path | None = None) -> None:
        """Write a materialised run file to the bucket once (no-op without a bucket)."""
        if self.bucket is None:
            return
        from avk_agents.catalog.object_store import ObjectConflict, put_once

        try:
            put_once(self.bucket, self.key(run_id), path or self.path(run_id))
        except ObjectConflict as error:
            raise RunSpecError(
                f"the run file of {run_id} is stored with other content ({error}); replicas "
                "must share one home path, because a run file names its inputs by path"
            ) from error

    def fetch(self, run_id: str, sha256: str) -> Path | None:
        """The local run file with this digest, fetched from the bucket when missing here."""
        from avk_agents.catalog.object_store import sha256_of

        path = self.path(run_id)
        if path.is_file():
            return path if sha256_of(path) == sha256 else None
        if self.bucket is None:
            return None
        pending = path.with_name(f".{uuid.uuid4().hex}.partial")
        try:
            if self.bucket.download(self.key(run_id), pending) != sha256:
                return None
            place_once(pending, path)
        finally:
            pending.unlink(missing_ok=True)
        return path if sha256_of(path) == sha256 else None


def place_once(pending: Path, path: Path) -> None:
    """Move a complete file to `path` unless one is there: a concurrent first writer wins."""
    try:
        os.link(pending, path)
    except FileExistsError:
        pass
    except OSError:  # no hard links on this drive
        if not path.exists():
            os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)


def _strings(node: Any) -> Iterator[str]:
    if isinstance(node, dict):
        for value in node.values():
            yield from _strings(value)
    elif isinstance(node, list):
        for item in node:
            yield from _strings(item)
    elif isinstance(node, str):
        yield node


def ensure_inputs(run_file: Path, artefacts: ArtefactStore) -> list[str]:
    """Fetch every derived artefact a run file reads; the artefact ids it names."""
    ids = []
    root = artefacts.root.as_posix().rstrip("/") + "/"
    for text in _strings(json.loads(run_file.read_bytes())):
        candidate = Path(text).as_posix()
        if candidate.startswith(root):
            artefact_id = candidate[len(root) :].split("/", 1)[0]
            if artefact_id.startswith(ID_PREFIX) and artefact_id not in ids:
                if not artefacts.exists(artefact_id):
                    raise RunSpecError(f"the run file reads artefact {artefact_id}, not stored")
                ids.append(artefact_id)
    return ids
