"""Stored runs in object storage: written once, read through a verified mirror (WP22).

Plan section 12, production column: "Object storage with object lock (write once); Parquet
plus the original CSV and run_record.json", and a catalogue "per MCP replica over a read-only
Parquet mirror; refreshed on ingest". A run folder (`catalog.run_store`) is uploaded under its
content-addressed id (P6) as:

    runstore/runs/<run_id>/original/...    every output file listed in files.json
    runstore/runs/<run_id>/tables/...      every Parquet table listed in files.json
    runstore/runs/<run_id>/files.json      the digests
    runstore/runs/<run_id>/lineage.json    when the run has one (jobs.ingest)
    runstore/runs/<run_id>/run_ref.json    the commit marker, written last

Every object is a create-only put. A run without its marker does not exist to readers. When the
marker is already there, the stored `files.json` decides: the same digests make the upload a
no-op (a retried, re-ingested or concurrent identical run; the first `run_ref.json` and
`lineage.json` stand), and any other digest is refused with `RunStoreConflict`.

Readers fetch a committed run into their mirror (`fetch`): every file is downloaded into a
staging folder and checked against `files.json` (and the metadata objects against the run
manifest's digests, when Postgres records them) before the folder is renamed into place; a
corrupted download is retried and finally refused. A mirror is a cache: deleting it is safe.
"""

from __future__ import annotations

import logging
import os
import shutil
import uuid
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import ValidationError

from avk_agents.schemas.catalog import RunFiles
from avk_agents.schemas.provenance import RunRef

from .object_store import (
    INPUTS,
    RUNS,
    Bucket,
    ObjectConflict,
    ObjectStoreError,
    is_run_id,
    put_addressed,
    put_once,
    safe_relative,
    sha256_of,
)

if TYPE_CHECKING:
    from avk_agents.storage.run_manifest import RunManifest

    from .run_store import AnyRunRef

MARKER = "run_ref.json"
FILES = "files.json"
LINEAGE = "lineage.json"
METADATA = (FILES, LINEAGE)  # uploaded after the data files, before the marker
log = logging.getLogger(__name__)


class RemoteRunError(RuntimeError):
    """A stored run is refused: changed content, a failed verification, or a bad folder."""


class Corrupted(RemoteRunError):
    """A download did not match its recorded digest."""


def payload(files: RunFiles) -> tuple[object, ...]:
    """What a run's identity check compares: its kind and every stored file's digest."""
    return (
        files.run_id,
        files.kind,
        tuple(sorted((f.path, f.sha256) for f in files.files)),
        tuple(sorted((t.parquet, t.parquet_sha256) for t in files.tables)),
    )


def data_files(files: RunFiles) -> list[tuple[str, str]]:
    """(relative path in the run folder, SHA-256) of every data file `files.json` lists."""
    listed = [(f"original/{safe_relative(f.path)}", f.sha256) for f in files.files]
    listed += [(safe_relative(t.parquet), t.parquet_sha256) for t in files.tables]
    return listed


class RemoteRuns:
    """The runs of one bucket, optionally announced through a Postgres run manifest."""

    def __init__(
        self, bucket: Bucket, manifest: RunManifest | None = None, *, attempts: int = 3
    ) -> None:
        self.bucket = bucket
        self.manifest = manifest
        self.attempts = attempts

    def __repr__(self) -> str:
        return f"RemoteRuns({self.bucket.description})"

    @staticmethod
    def key(run_id: str, relative: str = "") -> str:
        if not is_run_id(run_id):
            raise RemoteRunError(f"not a run id: {run_id!r}")
        return f"{RUNS}/{run_id}/{relative}" if relative else f"{RUNS}/{run_id}"

    # Reading -------------------------------------------------------------------------------

    def committed(self, run_id: str) -> bool:
        return is_run_id(run_id) and self.bucket.exists(self.key(run_id, MARKER))

    def run_ids(self, known: Iterable[str] = ()) -> list[str]:
        """Committed runs not in `known`: from the manifest when there is one, otherwise from a
        listing of the bucket's run folders and their commit markers."""
        seen = set(known)
        if self.manifest is not None:
            return [r for r in self.manifest.run_ids() if r not in seen and is_run_id(r)]
        return [
            run_id
            for run_id in self.bucket.folders(RUNS)
            if run_id not in seen and self.committed(run_id)
        ]

    def stored_files(self, run_id: str) -> RunFiles | None:
        data = self.bucket.read(self.key(run_id, FILES))
        return None if data is None else RunFiles.model_validate_json(data)

    def fetch(self, run_id: str, runs: Path) -> bool:
        """Download a committed run into `runs/<run_id>`, verified; False if not committed."""
        if not self.committed(run_id):
            return False
        expected = self.manifest.objects(run_id) if self.manifest is not None else None
        target = runs / run_id
        problem: Corrupted | None = None
        for _ in range(self.attempts):
            if (target / MARKER).is_file():
                return True  # another reader of this mirror finished first
            staging = runs.parent / ".staging" / uuid.uuid4().hex
            try:
                self._download(run_id, staging, expected)
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.replace(staging, target)
                except OSError:
                    if not (target / MARKER).is_file():
                        raise
                return True
            except Corrupted as error:
                problem = error
                log.warning("run %s: download failed verification, retrying: %s", run_id, error)
            finally:
                shutil.rmtree(staging, ignore_errors=True)
        raise RemoteRunError(
            f"run {run_id} failed verification on each of {self.attempts} downloads and is "
            f"not mirrored: {problem}"
        )

    def _download(self, run_id: str, staging: Path, expected: dict[str, str] | None) -> None:
        staging.mkdir(parents=True)
        metadata: dict[str, bytes] = {}
        for name in (MARKER, *METADATA):
            data = self.bucket.read(self.key(run_id, name))
            if data is None:
                if name == LINEAGE:
                    continue
                raise Corrupted(f"{name} is missing")
            if expected is not None and expected.get(name) not in (None, sha256_of(data)):
                raise Corrupted(f"{name} does not match the run manifest")
            metadata[name] = data
        try:
            files = RunFiles.model_validate_json(metadata[FILES])
            ref = _parse_ref(metadata[MARKER])
        except ValidationError as error:
            raise Corrupted(f"unreadable metadata: {error.error_count()} errors") from error
        if files.run_id != run_id or ref.run_id != run_id:
            raise Corrupted("the metadata names another run")
        for relative, sha in data_files(files):
            got = self.bucket.download(self.key(run_id, relative), staging / relative)
            if got != sha:
                raise Corrupted(f"{relative} {'is missing' if got is None else 'changed'}")
        for name in METADATA:  # the marker last: a staged folder is complete once it is there
            if name in metadata:
                (staging / name).write_bytes(metadata[name])
        (staging / MARKER).write_bytes(metadata[MARKER])

    def verify(self, run_id: str) -> list[str]:
        """Re-hash every stored object of a committed run against its digests ([] if intact)."""
        if not self.committed(run_id):
            return [f"{run_id}: no commit marker"]
        problems = []
        expected = self.manifest.objects(run_id) if self.manifest is not None else None
        if self.manifest is not None and expected is None:
            problems.append(f"{run_id}: committed but not in the run manifest")
        for name in (MARKER, *METADATA):
            digest = self.bucket.digest(self.key(run_id, name))
            if digest is None and name != LINEAGE:
                problems.append(f"{run_id}/{name} is missing")
            elif expected is not None and expected.get(name) not in (None, digest):
                problems.append(f"{run_id}/{name} does not match the run manifest")
        try:
            files = self.stored_files(run_id)
            raw = self.bucket.read(self.key(run_id, MARKER))
            ref = _parse_ref(raw or b"")
        except (ValidationError, ObjectStoreError) as error:
            return [*problems, f"{run_id}: unreadable metadata ({type(error).__name__})"]
        if files is None:
            return problems
        for relative, sha in data_files(files):
            if self.bucket.digest(self.key(run_id, relative)) != sha:
                problems.append(f"{run_id}/{relative} changed or missing")
        if isinstance(ref, RunRef):
            for item in ref.inputs:
                if item.sha256 is None or not item.path.startswith("artefacts/"):
                    continue
                key = f"{INPUTS}/{safe_relative(item.path.removeprefix('artefacts/'))}"
                if self.bucket.digest(key) != item.sha256:
                    problems.append(f"{run_id}: captured input {item.path} changed or missing")
        return problems

    # Writing -------------------------------------------------------------------------------

    def commit(self, folder: Path, run_id: str) -> bool:
        """Upload a complete run folder write-once; True if this call committed the run.

        Raises `RemoteRunError` when the run is stored with other digests, or when an object of
        an uncommitted run is stored with other content (an abandoned upload of another
        payload: refused, never overwritten)."""
        files = _local_files(folder, run_id)
        if self.committed(run_id):
            self._same_payload(run_id, files)
            self.announce(run_id)
            return False
        for relative, sha in data_files(files):
            if sha256_of(folder / relative) != sha:
                raise RemoteRunError(f"run {run_id}: {relative} does not match files.json")
        uploads = [*(rel for rel, _ in data_files(files)), *METADATA]
        for relative in uploads:
            path = folder / relative
            if not path.is_file():
                continue  # lineage.json is optional
            try:
                put_once(self.bucket, self.key(run_id, relative), path)
            except ObjectConflict as error:
                if self.committed(run_id):  # another writer committed meanwhile
                    self._same_payload(run_id, files)
                    self.announce(run_id)
                    return False
                raise RemoteRunError(
                    f"run {run_id} is not stored, but {error}; refused (an earlier upload of "
                    "other content was abandoned: see operations.md)"
                ) from error
        if not self.bucket.create(self.key(run_id, MARKER), folder / MARKER):
            self._same_payload(run_id, files)
            self.announce(run_id)
            return False
        self.announce(run_id, folder)
        return True

    def _same_payload(self, run_id: str, files: RunFiles) -> None:
        stored = self.stored_files(run_id)
        if stored is None or payload(stored) != payload(files):
            raise RemoteRunError(
                f"run {run_id} is already stored with other content; refused (a stored run "
                "never changes; the same computation must give the same files)"
            )

    def announce(self, run_id: str, folder: Path | None = None) -> bool:
        """Record a committed run in the manifest (no-op without one, or when recorded)."""
        if self.manifest is None:
            return False
        objects: dict[str, str] = {}
        for name in (MARKER, *METADATA):
            if folder is not None:
                path = folder / name
                if path.is_file():
                    objects[name] = sha256_of(path)
            else:
                digest = self.bucket.digest(self.key(run_id, name))
                if digest is not None:
                    objects[name] = digest
        kind = "engine_run"
        stored = self.stored_files(run_id) if folder is None else None
        if folder is not None:
            kind = RunFiles.model_validate_json((folder / FILES).read_bytes()).kind
        elif stored is not None:
            kind = stored.kind
        return self.manifest.announce(run_id, kind, objects)

    def put_input(self, relative: str, path: Path) -> None:
        """A captured run input, `artefacts/<sha256>/<name>` relative to the run store."""
        key = f"{INPUTS}/{safe_relative(relative.removeprefix('artefacts/'))}"
        put_addressed(self.bucket, key, path)


def _parse_ref(data: bytes) -> AnyRunRef:
    from .run_store import _REF

    return _REF.validate_json(data)


def _local_files(folder: Path, run_id: str) -> RunFiles:
    """The folder's files.json, after checking the folder holds exactly a run's files."""
    for name in (MARKER, FILES):
        if not (folder / name).is_file():
            raise RemoteRunError(f"{folder.name}: a run folder needs {name}")
    files = RunFiles.model_validate_json((folder / FILES).read_bytes())
    ref = _parse_ref((folder / MARKER).read_bytes())
    if files.run_id != run_id or ref.run_id != run_id:
        raise RemoteRunError(f"{folder.name}: its metadata names another run than {run_id}")
    expected = {rel for rel, _ in data_files(files)} | {MARKER, FILES, LINEAGE}
    present = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
    extra = sorted(present - expected)
    if extra:
        raise RemoteRunError(f"run {run_id}: files not listed in files.json: {extra[:5]}")
    return files
