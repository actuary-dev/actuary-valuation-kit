"""Immutable, content-addressed run store (plan sections 3 P6, 6.1 and 12).

Layout under the store root::

    runs/<run_id>/run_ref.json     RunRef or SavedRunRef
    runs/<run_id>/files.json       RunFiles: every stored file and table with digests
    runs/<run_id>/original/...     output files copied byte for byte (CSV, logs, run_record.json)
    runs/<run_id>/tables/...       Parquet conversions of the tabular outputs
    artefacts/<sha256>/<name>      fingerprinted run inputs, captured once per digest

A run folder appears only complete: ingestion builds it under .staging and renames it into
place. Nothing in runs/ is modified afterwards; the same run identity ingested again returns
the stored run.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from pydantic import TypeAdapter

from avk_agents.schemas.catalog import RunFiles, StoredTable
from avk_agents.schemas.provenance import RunRef, SavedRunRef

AnyRunRef = RunRef | SavedRunRef
_REF: TypeAdapter[AnyRunRef] = TypeAdapter(AnyRunRef)
CHUNK = 1 << 20


class RunStoreError(RuntimeError):
    pass


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


class RunStore:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.runs = self.root / "runs"
        self.artefacts = self.root / "artefacts"
        self.catalog_path = self.root / "catalog.duckdb"

    # Reading -------------------------------------------------------------------------------

    def run_dir(self, run_id: str) -> Path:
        return self.runs / run_id

    def exists(self, run_id: str) -> bool:
        return (self.run_dir(run_id) / "run_ref.json").is_file()

    def ref(self, run_id: str) -> AnyRunRef:
        path = self.run_dir(run_id) / "run_ref.json"
        if not path.is_file():
            raise RunStoreError(f"unknown run {run_id}")
        return _REF.validate_json(path.read_bytes())

    def files(self, run_id: str) -> RunFiles:
        return RunFiles.model_validate_json((self.run_dir(run_id) / "files.json").read_bytes())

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
            os.replace(partial, target)
        return relative

    @contextmanager
    def staging(self) -> Iterator[Path]:
        folder = self.root / ".staging" / uuid.uuid4().hex
        folder.mkdir(parents=True)
        try:
            yield folder
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def commit(self, staged: Path, run_id: str) -> None:
        """Move a complete staged run into place; an existing run is never replaced."""
        target = self.run_dir(run_id)
        if target.exists():
            raise RunStoreError(f"run {run_id} already exists")
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(staged, target)
