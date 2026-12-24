"""Persist sealed evidence and content-addressed Parquet results (plan sections 5 and 6.2)."""

from __future__ import annotations

import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

import duckdb
import polars as pl

from avk_agents.catalog.run_store import file_sha256
from avk_agents.schemas.provenance import EvidenceItem, seal

_LOCK = Lock()


@contextmanager
def database_lock(path: Path) -> Iterator[None]:
    """Serialise short DuckDB/cache writes across service processes (plan section 6.2)."""
    with _LOCK, path.open("a+b") as handle:
        if sys.platform == "win32":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        yield  # Closing the handle releases the lock on both platforms.


class EvidenceCache:
    """The cache lives under Settings.home and contains evidence from all principals.

    The service authorises every read against the evidence's source runs.
    """

    def __init__(self, home: Path) -> None:
        self.home = home
        self.path = home / "evidence-cache.duckdb"

    @contextmanager
    def _connection(self, *, read_only: bool = False) -> Iterator[duckdb.DuckDBPyConnection]:
        self.home.mkdir(parents=True, exist_ok=True)
        with (
            database_lock(self.home / "evidence-cache.lock"),
            duckdb.connect(
                str(self.path), read_only=read_only, config={"threads": 1}
            ) as connection,
        ):
            if not read_only:
                connection.execute(
                    "CREATE TABLE IF NOT EXISTS evidence (id VARCHAR PRIMARY KEY, item VARCHAR)"
                )
            yield connection

    def put(self, item: EvidenceItem) -> EvidenceItem:
        """Insert once and return the stored item, preserving the first computation time."""
        if seal(item).evidence_id != item.evidence_id:
            raise ValueError("Evidence must be sealed before caching")
        with self._connection() as db:
            row = db.execute(
                "SELECT item FROM evidence WHERE id = ?", [item.evidence_id]
            ).fetchone()
            if row is not None:
                existing = EvidenceItem.model_validate_json(row[0])
                if (
                    existing.model_copy(
                        update={
                            "provenance": existing.provenance.model_copy(
                                update={"computed_at": item.provenance.computed_at}
                            )
                        }
                    )
                    != item
                ):
                    raise ValueError("Evidence identifier collision")
                return existing
            db.execute(
                "INSERT INTO evidence VALUES (?, ?)", [item.evidence_id, item.model_dump_json()]
            )
        return item

    def get(self, evidence_id: str) -> EvidenceItem | None:
        """Look up the immutable item by id."""
        if not self.path.is_file():
            return None
        with self._connection(read_only=True) as db:
            row = db.execute("SELECT item FROM evidence WHERE id = ?", [evidence_id]).fetchone()
        if row is None:
            return None
        item = EvidenceItem.model_validate_json(row[0])
        if item.evidence_id != evidence_id or seal(item).evidence_id != evidence_id:
            raise ValueError("Cached evidence no longer matches its identifier")
        return item

    def write_table(self, frame: pl.DataFrame) -> str:
        """Atomically publish Parquet identified by its exact digest."""
        folder = self.home / "evidence-tables"
        folder.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=folder, delete=False) as temporary:
            path = Path(temporary.name)
        try:
            frame.write_parquet(path)
            name = file_sha256(path) + ".parquet"
            target = folder / name
            with database_lock(self.home / "evidence-cache.lock"):
                if not target.is_file():
                    path.replace(target)
            return f"evidence-tables/{name}"
        finally:
            path.unlink(missing_ok=True)

    def table_path(self, item: EvidenceItem) -> Path:
        """Resolve a verified Parquet path solely from a cached EvidenceItem."""
        reference = item.table_ref or ""
        path = self.home / reference
        if (
            path.parent != self.home / "evidence-tables"
            or not path.is_file()
            or file_sha256(path) != path.stem
        ):
            raise ValueError("Evidence table is missing or changed")
        return path

    def read_table(self, item: EvidenceItem) -> pl.DataFrame:
        """Verify the Parquet digest before reading evidence for an analytic."""
        return pl.read_parquet(self.table_path(item))
