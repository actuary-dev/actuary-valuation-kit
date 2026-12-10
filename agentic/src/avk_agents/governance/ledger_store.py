"""DuckDB append-only ledger with per-table hash chains (plan §§5, 8.5 and 12)."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from threading import RLock
from types import TracebackType
from typing import Self

import duckdb

from avk_agents.schemas.provenance import canonical_json, sha256_hex

from .ledger import _TABLES, _Entry, _Ledger, _pending, _Table

_GENESIS = "0" * 64


def _row_hash(table: _Table, seq: int, entry: _Entry, prev_hash: str) -> str:
    return sha256_hex(canonical_json([table, seq, *entry, prev_hash]))


class DuckDBLedger(_Ledger):
    """Serialise appends and reads from all local threads, including separate instances."""

    _lock = RLock()

    def __init__(self, path: str | Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            self._db = duckdb.connect(str(path))
            try:
                for table in _TABLES:
                    self._db.execute(f"""
                        CREATE TABLE IF NOT EXISTS {table} (
                            seq BIGINT PRIMARY KEY,
                            thread_id VARCHAR NOT NULL,
                            record_id VARCHAR NOT NULL,
                            payload VARCHAR NOT NULL,
                            node VARCHAR,
                            agent VARCHAR,
                            prev_hash VARCHAR NOT NULL,
                            row_hash VARCHAR NOT NULL,
                            UNIQUE (thread_id, record_id)
                        )
                    """)
            except BaseException:
                self._db.close()
                raise

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _append(self, table: _Table, entries: Sequence[_Entry]) -> None:
        if not entries:
            return
        with self._lock:
            self._db.begin()
            try:
                if table == "events":
                    existing = self._read(table, entries[0].thread_id)
                else:
                    prior = self._db.execute(
                        f"SELECT thread_id, record_id, payload, node, agent FROM {table} "
                        "WHERE record_id IN (SELECT unnest(?))",
                        [list({entry.key for entry in entries})],
                    ).fetchall()
                    existing = [_Entry(*row) for row in prior]
                pending = _pending(table, entries, existing)
                if pending:
                    tail = self._db.execute(
                        f"SELECT seq, row_hash FROM {table} ORDER BY seq DESC LIMIT 1"
                    ).fetchone()
                    seq, previous = tail if tail else (0, _GENESIS)
                    rows = []
                    for entry in pending:
                        seq += 1
                        digest = _row_hash(table, seq, entry, previous)
                        rows.append((seq, *entry, previous, digest))
                        previous = digest
                    self._db.executemany(
                        f"INSERT INTO {table} VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows
                    )
                self._db.commit()
            except BaseException:
                self._db.rollback()
                raise

    def _read(self, table: _Table, thread_id: str | None, key: str | None = None) -> list[_Entry]:
        conditions: list[str] = []
        parameters: list[str] = []
        if thread_id is not None:
            conditions.append("thread_id = ?")
            parameters.append(thread_id)
        if key is not None:
            conditions.append("record_id = ?")
            parameters.append(key)
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        with self._lock:
            rows = self._db.execute(
                f"SELECT thread_id, record_id, payload, node, agent "
                f"FROM {table}{where} ORDER BY seq",
                parameters,
            ).fetchall()
            return [_Entry(*row) for row in rows]

    def verify_chain(self) -> bool:
        """Detect inconsistent rows or links. A valid prefix needs an external head (§8.5)."""
        with self._lock:
            self._db.begin()
            try:
                for table in _TABLES:
                    previous = _GENESIS
                    rows = self._db.execute(
                        "SELECT seq, thread_id, record_id, payload, node, agent, "
                        "prev_hash, row_hash "
                        f"FROM {table} ORDER BY seq"
                    ).fetchall()
                    for expected_seq, row in enumerate(rows, start=1):
                        seq, thread_id, key, payload, node, agent, prev_hash, digest = row
                        if seq != expected_seq or prev_hash != previous:
                            return False
                        entry = _Entry(thread_id, key, payload, node, agent)
                        if digest != _row_hash(table, seq, entry, previous):
                            return False
                        previous = digest
                return True
            finally:
                self._db.rollback()  # read-only transaction, including early returns
