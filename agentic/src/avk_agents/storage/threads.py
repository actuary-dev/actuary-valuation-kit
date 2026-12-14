"""Thread summaries and thread leases, in SQLite or in Postgres (plan sections 8.1, 8.5 and 12).

`ThreadStorage` is the interface the service's `ThreadManager` uses; `service.storage.
open_thread_store` picks the backend. Two stores implement it with the same rules:

- `SQLiteThreadStore`: `<home>/threads.sqlite`, the table of WP8 unchanged (`threads`: thread id,
  `updated_at`, the record as JSON) plus `thread_leases`. Only one process serves a workspace's
  files, so it is not `shared`.
- `PostgresThreadStore`: the same rows in the schema of `AVK_AGENTS_DATABASE_URL`, for several
  service replicas. The thread row also stores, outside the record, its `status` (to find running
  threads) and `products`: the products of every evidence item recorded for the thread and of
  what those derive from (`governance.ledger_postgres.evidence_scope`, the answers' rule, WP18).
  Policy `threads_entitled` shows a row to the application role only when the transaction's
  `avk.products` setting is `*` or holds all of them, so a reader never lists, opens, streams
  or decides a thread whose evidence they may not see. Writes and lease work run as `*`.

**Leases** (one replica runs a thread's graph at a time). A lease row holds the replica id that
runs the thread and an expiry on the store's clock:

- `acquire` takes the lease when there is none or it expired;
- `renew` extends a live lease the caller holds; an expired lease is lost, even if no one took it;
- `claim` takes, in one statement, every `running` thread whose lease expired or is missing.
  Postgres locks the candidate
  thread rows `FOR UPDATE SKIP LOCKED` and inserts the leases with an upsert that only replaces
  an expired lease, so two replicas claiming together get each thread exactly once and a live
  lease is never stolen;
- `put(record, owner=...)` writes only while `owner` holds a live lease (it share-locks the lease
  row in Postgres), so a replica that lost its lease cannot overwrite its successor's record.

SQLite takes `BEGIN IMMEDIATE` for the same steps, which serialises every writer of the file.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, Protocol

from avk_agents.governance.entitlement import EVERY_PRODUCT, reader_products, setting_value
from avk_agents.governance.ledger_postgres import evidence_scope
from avk_agents.schemas.threads import Lease, ThreadRecord

from .postgres import APP_ROLE, PRODUCTS_SETTING, SCHEMA, ensure_ready, identifier, pooled

if TYPE_CHECKING:
    from psycopg import Connection

TABLES: tuple[str, ...] = ("threads", "thread_leases")


class ThreadStorage(Protocol):
    """What the thread manager needs of a thread store (see the module docstring)."""

    shared: ClassVar[bool]  # several processes may use the store at once (Postgres)

    def put(self, record: ThreadRecord, *, owner: str | None = None) -> bool: ...
    def get(self, thread_id: str) -> ThreadRecord | None: ...
    def all(self) -> list[ThreadRecord]: ...
    def acquire(self, thread_id: str, owner: str, seconds: float) -> bool: ...
    def renew(self, thread_id: str, owner: str, seconds: float) -> bool: ...
    def release(self, thread_id: str, owner: str) -> None: ...
    def claim(
        self, owner: str, seconds: float, *, exclude: tuple[str, ...] = ()
    ) -> list[ThreadRecord]: ...
    def lease(self, thread_id: str) -> Lease | None: ...
    def close(self) -> None: ...


# SQLite ---------------------------------------------------------------------------------------


class SQLiteThreadStore:
    """Thread summaries in SQLite (`<home>/threads.sqlite`), one JSON record per thread."""

    shared: ClassVar[bool] = False

    def __init__(self, path: Path) -> None:
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        with self._lock, self._db:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS threads ("
                "thread_id TEXT PRIMARY KEY, updated_at TEXT NOT NULL, record TEXT NOT NULL)"
            )
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS thread_leases ("
                "thread_id TEXT PRIMARY KEY, owner TEXT NOT NULL, expires_at REAL NOT NULL)"
            )

    @contextmanager
    def _immediate(self) -> Iterator[sqlite3.Connection]:
        """One write transaction that holds the file's write lock from its first statement."""
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield self._db
            except BaseException:
                self._db.rollback()
                raise
            self._db.commit()

    @staticmethod
    def _holds(db: sqlite3.Connection, thread_id: str, owner: str, now: float) -> bool:
        row = db.execute(
            "SELECT 1 FROM thread_leases WHERE thread_id = ? AND owner = ? AND expires_at > ?",
            [thread_id, owner, now],
        ).fetchone()
        return row is not None

    @staticmethod
    def _upsert(db: sqlite3.Connection, record: ThreadRecord) -> None:
        db.execute(
            "INSERT INTO threads VALUES (?, ?, ?) ON CONFLICT(thread_id) DO UPDATE SET "
            "updated_at = excluded.updated_at, record = excluded.record",
            [record.thread_id, record.updated_at.isoformat(), record.model_dump_json()],
        )

    def put(self, record: ThreadRecord, *, owner: str | None = None) -> bool:
        if owner is None:
            with self._lock, self._db:
                self._upsert(self._db, record)
            return True
        with self._immediate() as db:
            if not self._holds(db, record.thread_id, owner, time.time()):
                return False
            self._upsert(db, record)
        return True

    def get(self, thread_id: str) -> ThreadRecord | None:
        with self._lock:
            row = self._db.execute(
                "SELECT record FROM threads WHERE thread_id = ?", [thread_id]
            ).fetchone()
        return ThreadRecord.model_validate_json(row[0]) if row else None

    def all(self) -> list[ThreadRecord]:
        with self._lock:
            rows = self._db.execute(
                "SELECT record FROM threads ORDER BY updated_at DESC"
            ).fetchall()
        return [ThreadRecord.model_validate_json(row[0]) for row in rows]

    def acquire(self, thread_id: str, owner: str, seconds: float) -> bool:
        with self._immediate() as db:
            now = time.time()
            row = db.execute(
                "SELECT expires_at FROM thread_leases WHERE thread_id = ?", [thread_id]
            ).fetchone()
            if row is not None and row[0] > now:
                return False
            db.execute(
                "INSERT INTO thread_leases VALUES (?, ?, ?) ON CONFLICT(thread_id) DO UPDATE SET "
                "owner = excluded.owner, expires_at = excluded.expires_at",
                [thread_id, owner, now + seconds],
            )
        return True

    def renew(self, thread_id: str, owner: str, seconds: float) -> bool:
        with self._immediate() as db:
            now = time.time()
            changed = db.execute(
                "UPDATE thread_leases SET expires_at = ? "
                "WHERE thread_id = ? AND owner = ? AND expires_at > ?",
                [now + seconds, thread_id, owner, now],
            ).rowcount
        return changed == 1

    def release(self, thread_id: str, owner: str) -> None:
        with self._immediate() as db:
            db.execute(
                "DELETE FROM thread_leases WHERE thread_id = ? AND owner = ?", [thread_id, owner]
            )

    def claim(
        self, owner: str, seconds: float, *, exclude: tuple[str, ...] = ()
    ) -> list[ThreadRecord]:
        with self._immediate() as db:
            now = time.time()
            rows = db.execute(
                "SELECT t.record FROM threads t "
                "LEFT JOIN thread_leases l ON l.thread_id = t.thread_id "
                "WHERE json_extract(t.record, '$.status') = 'running' "
                "AND (l.thread_id IS NULL OR l.expires_at <= ?) "
                "AND t.thread_id NOT IN (SELECT value FROM json_each(?)) "
                "ORDER BY t.updated_at",
                [now, json.dumps(exclude)],
            ).fetchall()
            records = [ThreadRecord.model_validate_json(row[0]) for row in rows]
            db.executemany(
                "INSERT INTO thread_leases VALUES (?, ?, ?) ON CONFLICT(thread_id) DO UPDATE SET "
                "owner = excluded.owner, expires_at = excluded.expires_at",
                [(record.thread_id, owner, now + seconds) for record in records],
            )
        return records

    def lease(self, thread_id: str) -> Lease | None:
        with self._lock:
            row = self._db.execute(
                "SELECT owner, expires_at FROM thread_leases WHERE thread_id = ?", [thread_id]
            ).fetchone()
        if row is None:
            return None
        return Lease(
            thread_id=thread_id,
            owner=row[0],
            expires_at=datetime.fromtimestamp(row[1], UTC),
            live=row[1] > time.time(),
        )

    def close(self) -> None:
        with self._lock:
            self._db.close()


# Postgres -------------------------------------------------------------------------------------


def ddl(schema: str = SCHEMA) -> list[str]:
    """Idempotent statements creating the thread and lease tables, their grants and policy."""
    s, role = identifier(schema), identifier(APP_ROLE)
    threads, leases = f"{s}.{identifier('threads')}", f"{s}.{identifier('thread_leases')}"
    setting = f"current_setting('{PRODUCTS_SETTING}', true)"
    return [
        f"""
        CREATE TABLE IF NOT EXISTS {threads} (
            thread_id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL,
            record TEXT NOT NULL,
            products TEXT[] NOT NULL DEFAULT '{{}}'
        )
        """,
        f"CREATE INDEX IF NOT EXISTS {identifier('threads_updated')} ON {threads} (updated_at)",
        f"""
        CREATE INDEX IF NOT EXISTS {identifier("threads_running")} ON {threads} (updated_at)
        WHERE status = 'running'
        """,
        f"""
        CREATE TABLE IF NOT EXISTS {leases} (
            thread_id TEXT PRIMARY KEY,
            owner TEXT NOT NULL,
            expires_at TIMESTAMPTZ NOT NULL
        )
        """,
        f"REVOKE ALL ON {threads} FROM {role}",
        f"GRANT SELECT, INSERT, UPDATE ON {threads} TO {role}",
        f"REVOKE ALL ON {leases} FROM {role}",
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON {leases} TO {role}",
        f"ALTER TABLE {threads} ENABLE ROW LEVEL SECURITY",
        f"DROP POLICY IF EXISTS {identifier('threads_write')} ON {threads}",
        f"CREATE POLICY {identifier('threads_write')} ON {threads} "
        f"FOR INSERT TO {role} WITH CHECK (true)",
        f"DROP POLICY IF EXISTS {identifier('threads_update')} ON {threads}",
        f"CREATE POLICY {identifier('threads_update')} ON {threads} "
        f"FOR UPDATE TO {role} USING (true) WITH CHECK (true)",
        f"DROP POLICY IF EXISTS {identifier('threads_entitled')} ON {threads}",
        f"""
        CREATE POLICY {identifier("threads_entitled")} ON {threads}
        FOR SELECT TO {role} USING (
            CASE coalesce({setting}, '')
                WHEN '' THEN false
                WHEN '{EVERY_PRODUCT}' THEN true
                ELSE products <@ {setting}::text[]
            END
        )
        """,
    ]


def _interval(seconds: float) -> str:
    return f"{float(seconds):.3f} seconds"


class PostgresThreadStore:
    """The thread store in schema `schema` of the database at `url` (module docstring)."""

    shared: ClassVar[bool] = True

    def __init__(self, url: str, *, schema: str = SCHEMA) -> None:
        self.url = url
        self.schema = schema
        ensure_ready(url, schema, TABLES)

    @contextmanager
    def _transaction(self, products: str = EVERY_PRODUCT) -> Iterator[Connection[Any]]:
        with pooled(self.url, self.schema) as connection, connection.transaction():
            connection.execute("SELECT set_config(%s, %s, true)", [PRODUCTS_SETTING, products])
            yield connection

    @staticmethod
    def _record(row: dict[str, Any] | None) -> ThreadRecord | None:
        return ThreadRecord.model_validate_json(row["record"]) if row else None

    def _write(
        self, record: ThreadRecord, *, owner: str | None = None, insert_only: bool = False
    ) -> bool:
        with self._transaction() as db:
            if owner is not None:
                # Match claim's lock order, thread row then lease row.
                db.execute(
                    "SELECT 1 FROM threads WHERE thread_id = %s FOR UPDATE", [record.thread_id]
                )
                held = db.execute(
                    "SELECT 1 FROM thread_leases WHERE thread_id = %s AND owner = %s "
                    "AND expires_at > clock_timestamp() FOR SHARE",
                    [record.thread_id, owner],
                ).fetchone()
                if held is None:
                    return False
            conflict = (
                "DO NOTHING"
                if insert_only
                else "DO UPDATE SET status = excluded.status, updated_at = excluded.updated_at, "
                "record = excluded.record, products = excluded.products"
            )
            result = db.execute(
                "INSERT INTO threads (thread_id, status, updated_at, record, products) "
                f"VALUES (%s, %s, %s, %s, %s) ON CONFLICT (thread_id) {conflict}",
                [
                    record.thread_id,
                    record.status,
                    record.updated_at,
                    record.model_dump_json(),
                    evidence_scope(db, record.thread_id),
                ],
            )
        return result.rowcount == 1

    def put(self, record: ThreadRecord, *, owner: str | None = None) -> bool:
        return self._write(record, owner=owner)

    def insert_missing(self, record: ThreadRecord) -> bool:
        """Import a summary without overwriting a concurrent insert or an existing record."""
        return self._write(record, insert_only=True)

    def get(self, thread_id: str) -> ThreadRecord | None:
        with self._transaction(setting_value(reader_products())) as db:
            row = db.execute(
                "SELECT record FROM threads WHERE thread_id = %s", [thread_id]
            ).fetchone()
        return self._record(row)

    def all(self) -> list[ThreadRecord]:
        with self._transaction(setting_value(reader_products())) as db:
            rows = db.execute(
                "SELECT record FROM threads ORDER BY updated_at DESC, thread_id"
            ).fetchall()
        return [ThreadRecord.model_validate_json(row["record"]) for row in rows]

    def acquire(self, thread_id: str, owner: str, seconds: float) -> bool:
        with self._transaction() as db:
            row = db.execute(
                "INSERT INTO thread_leases (thread_id, owner, expires_at) "
                "VALUES (%s, %s, clock_timestamp() + %s::interval) "
                "ON CONFLICT (thread_id) DO UPDATE SET "
                "owner = excluded.owner, expires_at = excluded.expires_at "
                "WHERE thread_leases.expires_at <= clock_timestamp() "
                "RETURNING thread_id",
                [thread_id, owner, _interval(seconds)],
            ).fetchone()
        return row is not None

    def renew(self, thread_id: str, owner: str, seconds: float) -> bool:
        with self._transaction() as db:
            row = db.execute(
                "UPDATE thread_leases SET expires_at = clock_timestamp() + %s::interval "
                "WHERE thread_id = %s AND owner = %s AND expires_at > clock_timestamp() "
                "RETURNING thread_id",
                [_interval(seconds), thread_id, owner],
            ).fetchone()
        return row is not None

    def release(self, thread_id: str, owner: str) -> None:
        with self._transaction() as db:
            db.execute(
                "DELETE FROM thread_leases WHERE thread_id = %s AND owner = %s", [thread_id, owner]
            )

    def claim(
        self, owner: str, seconds: float, *, exclude: tuple[str, ...] = ()
    ) -> list[ThreadRecord]:
        with self._transaction() as db:
            rows = db.execute(
                """
                WITH candidates AS (
                    SELECT t.thread_id, t.record, t.updated_at FROM threads t
                    LEFT JOIN thread_leases l ON l.thread_id = t.thread_id
                    WHERE t.status = 'running'
                      AND (l.thread_id IS NULL OR l.expires_at <= clock_timestamp())
                      AND t.thread_id <> ALL(%(exclude)s::text[])
                    FOR UPDATE OF t SKIP LOCKED
                ), taken AS (
                    INSERT INTO thread_leases (thread_id, owner, expires_at)
                    SELECT thread_id, %(owner)s, clock_timestamp() + %(ttl)s::interval
                    FROM candidates
                    ON CONFLICT (thread_id) DO UPDATE SET
                        owner = excluded.owner, expires_at = excluded.expires_at
                    WHERE thread_leases.expires_at <= clock_timestamp()
                    RETURNING thread_id
                )
                SELECT candidates.record FROM candidates JOIN taken USING (thread_id)
                ORDER BY candidates.updated_at, candidates.thread_id
                """,
                {"owner": owner, "ttl": _interval(seconds), "exclude": list(exclude)},
            ).fetchall()
        return [ThreadRecord.model_validate_json(row["record"]) for row in rows]

    def lease(self, thread_id: str) -> Lease | None:
        with self._transaction() as db:
            row = db.execute(
                "SELECT owner, expires_at, expires_at > clock_timestamp() AS live "
                "FROM thread_leases WHERE thread_id = %s",
                [thread_id],
            ).fetchone()
        if row is None:
            return None
        return Lease(
            thread_id=thread_id, owner=row["owner"], expires_at=row["expires_at"], live=row["live"]
        )

    def close(self) -> None:
        """Nothing to release: connections belong to the process's pool (`storage.postgres`)."""


def thread_rows(store: PostgresThreadStore) -> dict[str, str]:
    """Every thread's record JSON by thread id, read as `*` (copies and their checks)."""
    with store._transaction() as db:
        rows = db.execute("SELECT thread_id, record FROM threads").fetchall()
    return {row["thread_id"]: row["record"] for row in rows}
