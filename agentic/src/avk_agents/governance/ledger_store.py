"""Stored ledgers with per-table hash chains (plan §§5, 8.5 and 12).

`DuckDBLedger` keeps the workspace's ledger in one DuckDB file; `ledger_postgres.PostgresLedger`
keeps it in Postgres when `AVK_AGENTS_DATABASE_URL` is set (`open_ledger` chooses). Both chain
the rows of every table in `ledger._TABLES` the same way: row `seq` of table `t` hashes
`[t, seq, thread_id, record_id, payload, node, agent, prev_hash]` as canonical JSON, and its
`prev_hash` is the previous row's hash (`_GENESIS` for the first), so one sequence of entries
gives the same hashes in either store.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable, Sequence
from pathlib import Path
from threading import RLock
from types import TracebackType
from typing import TYPE_CHECKING, Any, Self

import duckdb

from avk_agents.schemas.provenance import canonical_json, sha256_hex

from .ledger import _TABLES, _Entry, _Ledger, _pending, _Table

if TYPE_CHECKING:
    from avk_agents.config import Settings

_GENESIS = "0" * 64

# (seq, thread_id, record_id, payload, node, agent, prev_hash, row_hash)
ChainRow = tuple[int, str, str, str, str | None, str | None, str, str]


def _row_hash(table: _Table, seq: int, entry: _Entry, prev_hash: str) -> str:
    return sha256_hex(canonical_json([table, seq, *entry, prev_hash]))


def _chain(
    table: _Table, tail: tuple[int, str] | None, pending: Sequence[_Entry]
) -> list[ChainRow]:
    """The rows that append `pending` after the chain's last (seq, row_hash)."""
    seq, previous = tail if tail else (0, _GENESIS)
    rows: list[ChainRow] = []
    for entry in pending:
        seq += 1
        digest = _row_hash(table, seq, entry, previous)
        rows.append((seq, *entry, previous, digest))
        previous = digest
    return rows


def _chain_valid(
    table: _Table, rows: Iterable[Sequence[Any]], tail: tuple[int, str] | None = None
) -> bool:
    """Whether `rows` (in seq order) continue the chain from `tail` (the genesis when None)."""
    expected_seq, previous = tail if tail else (0, _GENESIS)
    for row in rows:
        seq, thread_id, key, payload, node, agent, prev_hash, digest = row
        expected_seq += 1
        if seq != expected_seq or prev_hash != previous:
            return False
        entry = _Entry(thread_id, key, payload, node, agent)
        if digest != _row_hash(table, seq, entry, previous):
            return False
        previous = digest
    return True


def selection(mark: str, thread_id: str | None, key: str | None) -> tuple[str, list[str]]:
    """The WHERE clause and its parameters for a thread and a record; `mark` is the driver's."""
    wanted = {"thread_id": thread_id, "record_id": key}
    chosen = {column: value for column, value in wanted.items() if value is not None}
    conditions = " AND ".join(f"{column} = {mark}" for column in chosen)
    return f" WHERE {conditions}" if chosen else "", list(chosen.values())


class ClosingStore(ABC):
    """A store that closes when its `with` block ends."""

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    @abstractmethod
    def close(self) -> None: ...


class LedgerStore(ClosingStore, _Ledger):
    """A stored, hash-chained ledger: closable, verifiable, usable as a context manager."""

    @abstractmethod
    def verify_chain(self) -> bool:
        """Detect inconsistent rows or links. A valid prefix needs an external head (§8.5)."""

    @abstractmethod
    def chain_rows(self, table: _Table) -> list[ChainRow]:
        """Every row of one table in seq order, with its links (copies and audits)."""


class DuckDBLedger(LedgerStore):
    """Serialise appends and reads from all local threads, including separate instances."""

    _lock = RLock()

    def __init__(self, path: str | Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            # Every statement touches a few rows: more threads only wait for each other.
            self._db = duckdb.connect(str(path), config={"threads": 1})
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

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _append(self, table: _Table, entries: Sequence[_Entry]) -> None:
        if not entries:
            return
        with self._lock:
            self._db.begin()
            try:
                if table == "events":  # the same event, or a later one of its thread
                    wanted = "thread_id = ? AND CAST(record_id AS BIGINT) >= ?"
                    given = [entries[0].thread_id, min(int(entry.key) for entry in entries)]
                else:
                    wanted = "record_id IN (SELECT unnest(?))"
                    given = [list({entry.key for entry in entries})]
                prior = self._db.execute(
                    f"SELECT thread_id, record_id, payload, node, agent FROM {table} "
                    f"WHERE {wanted}",
                    given,
                ).fetchall()
                pending = _pending(table, entries, [_Entry(*row) for row in prior])
                if pending:
                    last = self._db.execute(
                        f"SELECT max(seq), arg_max(row_hash, seq) FROM {table}"
                    ).fetchone()
                    tail = last if last and last[0] is not None else None
                    rows = _chain(table, tail, pending)
                    self._db.executemany(
                        f"INSERT INTO {table} VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows
                    )
                self._db.commit()
            except BaseException:
                self._db.rollback()
                raise

    def _read(self, table: _Table, thread_id: str | None, key: str | None = None) -> list[_Entry]:
        where, parameters = selection("?", thread_id, key)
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
                return all(_chain_valid(table, self._rows(table)) for table in _TABLES)
            finally:
                self._db.rollback()  # read-only transaction, including early returns

    def _rows(self, table: _Table) -> list[ChainRow]:
        rows: list[ChainRow] = self._db.execute(
            "SELECT seq, thread_id, record_id, payload, node, agent, prev_hash, row_hash "
            f"FROM {table} ORDER BY seq"
        ).fetchall()
        return rows

    def chain_rows(self, table: _Table) -> list[ChainRow]:
        with self._lock:
            return self._rows(table)


def open_ledger(settings: Settings) -> LedgerStore:
    """The workspace's ledger: Postgres when `Settings.database_url` is set, else `ledger_db`."""
    if settings.database_url:
        from .ledger_postgres import PostgresLedger

        return PostgresLedger(settings.database_url)
    return DuckDBLedger(settings.ledger_db)
