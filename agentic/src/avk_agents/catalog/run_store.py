"""Immutable, content-addressed run store (plan sections 3 P6, 6.1 and 12).

Layout under the store root::

    runs/<run_id>/run_ref.json     RunRef or SavedRunRef
    runs/<run_id>/files.json       RunFiles: every stored file and table with digests
    runs/<run_id>/original/...     output files copied byte for byte (CSV, logs, run_record.json)
    runs/<run_id>/tables/...       Parquet conversions of the tabular outputs
    artefacts/<sha256>/<name>      fingerprinted run inputs, captured once per digest

A run folder appears only complete: ingestion builds it under .staging and renames it into
place. Nothing in runs/ is modified afterwards; the same run identity ingested again returns
the stored run. Committing a run that is already stored is a no-op when every digest in
files.json is the same, and is refused with `RunStoreConflict` otherwise.

With object storage (WP22, `catalog.remote_runs`), the bucket is the store and this folder is
the replica's mirror of it: `commit` uploads the run write-once before it appears here, and a
run committed by another replica is fetched, verified, on first use (`exists`, `ref`,
`files`) or by `sync`. `run_ids` lists the mirror.
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import TypeAdapter

from avk_agents.schemas.catalog import RunFiles, StoredTable
from avk_agents.schemas.provenance import RunRef, SavedRunRef

if TYPE_CHECKING:
    from avk_agents.catalog.remote_runs import RemoteRuns

AnyRunRef = RunRef | SavedRunRef
_REF: TypeAdapter[AnyRunRef] = TypeAdapter(AnyRunRef)
CHUNK = 1 << 20
_log = logging.getLogger(__name__)


class RunStoreError(RuntimeError):
    pass


class RunStoreConflict(RunStoreError):
    """A run id is stored with other content: a stored run never changes (WP22)."""


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


class RunStore:
    def __init__(self, root: Path, remote: RemoteRuns | None = None) -> None:
        self.root = root.resolve()
        self.runs = self.root / "runs"
        self.artefacts = self.root / "artefacts"
        self.catalog_path = self.root / "catalog.duckdb"
        self.remote = remote  # WP22: the bucket this folder mirrors; None for a local store

    # Reading -------------------------------------------------------------------------------

    def run_dir(self, run_id: str) -> Path:
        return self.runs / run_id

    def exists(self, run_id: str) -> bool:
        if (self.run_dir(run_id) / "run_ref.json").is_file():
            return True
        return self._fetch(run_id)

    def _fetch(self, run_id: str) -> bool:
        """Mirror a run committed to the bucket (verified); False when it is not committed."""
        from avk_agents.catalog.object_store import is_run_id
        from avk_agents.catalog.remote_runs import RemoteRunError

        if self.remote is None or not is_run_id(run_id):
            return False
        try:
            return self.remote.fetch(run_id, self.runs)
        except RemoteRunError as error:
            raise RunStoreError(str(error)) from error

    def ref(self, run_id: str) -> AnyRunRef:
        path = self.run_dir(run_id) / "run_ref.json"
        if not path.is_file() and not self._fetch(run_id):
            raise RunStoreError(f"unknown run {run_id}")
        return _REF.validate_json(path.read_bytes())

    def files(self, run_id: str) -> RunFiles:
        path = self.run_dir(run_id) / "files.json"
        if not path.is_file():
            self._fetch(run_id)
        return RunFiles.model_validate_json(path.read_bytes())

    def sync(self) -> list[str]:
        """Mirror every run committed to the bucket and missing here; the runs fetched.

        A run that fails verification is logged and skipped (it stays invisible here)."""
        if self.remote is None:
            return []
        fetched = []
        for run_id in self.remote.run_ids(known=self.run_ids()):
            try:
                if self._fetch(run_id):
                    fetched.append(run_id)
            except RunStoreError as error:
                _log.warning("run %s is not mirrored: %s", run_id, error)
        return fetched

    def run_ids(self) -> list[str]:
        if not self.runs.is_dir():
            return []
        return sorted(p.name for p in self.runs.iterdir() if (p / "run_ref.json").is_file())

    def table(self, run_id: str, name: str) -> StoredTable:
        """A stored table by name, with or without a .csv or .parquet suffix."""
        key = name.removesuffix(".parquet").removesuffix(".csv")
        for table in self.files(run_id).tables:
            if table.name == key:
                return table
        raise RunStoreError(f"run {run_id} has no table {key!r}")

    def table_path(self, run_id: str, name: str) -> Path:
        return self.run_dir(run_id) / self.table(run_id, name).parquet

    def verify(self, run_id: str) -> list[str]:
        """Problems found re-hashing a stored run against its files.json (empty when intact)."""
        stored = self.files(run_id)
        folder = self.run_dir(run_id)
        problems = []
        for item in stored.files:
            path = folder / "original" / item.path
            if not path.is_file() or file_sha256(path) != item.sha256:
                problems.append(f"original/{item.path} changed or missing")
        for table in stored.tables:
            path = folder / table.parquet
            if not path.is_file() or file_sha256(path) != table.parquet_sha256:
                problems.append(f"{table.parquet} changed or missing")
        return problems

    # Writing -------------------------------------------------------------------------------

    def capture(self, source: Path, sha256: str) -> str:
        """Copy an input into the artefact store once per digest; return its store path."""
        relative = f"artefacts/{sha256}/{source.name}"
        target = self.root / relative
        if not target.is_file():
            if file_sha256(source) != sha256:
                raise RunStoreError(f"{source.name} no longer matches its recorded SHA-256")
            target.parent.mkdir(parents=True, exist_ok=True)
            partial = target.with_name(f".{uuid.uuid4().hex}.partial")
            shutil.copyfile(source, partial)
            try:
                os.replace(partial, target)
            except OSError:
                # Windows refuses to replace a file another worker holds open; that worker
                # captured the same digest first, so the stored copy is the same content.
                if not target.is_file():
                    raise
            finally:
                partial.unlink(missing_ok=True)
        if self.remote is not None:
            self.remote.put_input(relative, target)
        return relative

    @contextmanager
    def staging(self) -> Iterator[Path]:
        folder = self.root / ".staging" / uuid.uuid4().hex
        folder.mkdir(parents=True)
        try:
            yield folder
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def commit(self, staged: Path, run_id: str) -> bool:
        """Move a complete staged run into place; True if this call stored it.

        An existing run is never replaced: the same digests make the commit a no-op (the
        staged copy is discarded), other digests raise `RunStoreConflict`. With a bucket the
        run is uploaded write-once first (its marker last), then mirrored here."""
        target = self.run_dir(run_id)
        if self.remote is not None:
            from avk_agents.catalog.remote_runs import RemoteRunError

            try:
                committed = self.remote.commit(staged, run_id)
            except RemoteRunError as error:
                raise RunStoreConflict(str(error)) from error
            if not committed:
                self._fetch(run_id)  # the mirror holds what the bucket holds
                return False
        elif (target / "run_ref.json").is_file():
            return self._unchanged(staged, run_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.replace(staged, target)
        except OSError:
            if not (target / "run_ref.json").is_file():
                raise
            if self.remote is None:  # a concurrent local commit of the same run won
                return self._unchanged(staged, run_id)
            # Committed to the bucket by this call; a reader mirrored it first.
        return True

    def _unchanged(self, staged: Path, run_id: str) -> bool:
        from avk_agents.catalog.remote_runs import payload

        mine = RunFiles.model_validate_json((staged / "files.json").read_bytes())
        if payload(self.files(run_id)) != payload(mine):
            raise RunStoreConflict(
                f"run {run_id} is already stored with other content; refused (a stored run "
                "never changes)"
            )
        return False
