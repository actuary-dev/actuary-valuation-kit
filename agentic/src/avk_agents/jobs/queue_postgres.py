"""The job queue as Postgres tables, claimed with `FOR UPDATE SKIP LOCKED` (plan section 12).

`PostgresJobQueue` is `JobQueue` over a Postgres connection: the same SQL, job ids, idempotency
rules and state machine, with no broker beside the database. It differs from SQLite in four
places only:

- connections come from the process's pool and act as the application role;
- a write transaction is a plain `BEGIN` (SQLite's `BEGIN IMMEDIATE` locks the whole file);
- `create` takes a transaction-scoped advisory lock on the spec hash, so two submissions of one
  spec from different processes still yield one job (SQLite gets this from `BEGIN IMMEDIATE`);
- `claim_next` selects the oldest queued job `FOR UPDATE SKIP LOCKED`: a worker skips a row
  another worker is claiming instead of waiting for it, and never claims it twice.

The tables are `queue.SCHEMA` with SQLite's `REAL` read as `DOUBLE PRECISION`. The application
role may `SELECT`, `INSERT` and `UPDATE` them; approval records are `SELECT` and `INSERT` only.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from avk_agents.storage.postgres import APP_ROLE, SCHEMA, ensure_ready, identifier, pooled

from .queue import SCHEMA as SQLITE_SCHEMA
from .queue import Connection, JobQueue

if TYPE_CHECKING:
    import psycopg

TABLES: tuple[str, ...] = tuple(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", SQLITE_SCHEMA))
INSERT_ONLY = frozenset({"approval_records", "decisions", "decision_runs", "decision_uses"})


def ddl(schema: str = SCHEMA) -> list[str]:
    """Idempotent statements creating the queue's tables, indexes and grants in `schema`."""
    s, role = identifier(schema), identifier(APP_ROLE)
    body = SQLITE_SCHEMA.replace(" REAL", " DOUBLE PRECISION")
    body = re.sub(r"(CREATE TABLE IF NOT EXISTS) (\w+)", rf"\1 {s}.\2", body)
    body = re.sub(r"(CREATE INDEX IF NOT EXISTS \w+ ON) (\w+)", rf"\1 {s}.\2", body)
    statements = [part.strip() for part in body.split(";") if part.strip()]
    for table in TABLES:
        privileges = "SELECT, INSERT" if table in INSERT_ONLY else "SELECT, INSERT, UPDATE"
        statements += [
            f"REVOKE ALL ON {s}.{identifier(table)} FROM {role}",
            f"GRANT {privileges} ON {s}.{identifier(table)} TO {role}",
        ]
    return statements


def _dialect(sql: str) -> str:
    """The queue's SQLite placeholders (`?`) as psycopg's (`%s`)."""
    if "%" in sql:
        raise ValueError("queue SQL must not contain '%'")
    return sql.replace("?", "%s")


class _Adapter:
    """`sqlite3.Connection`'s `execute` and `executemany` over a psycopg connection."""

    def __init__(self, connection: psycopg.Connection[Any]) -> None:
        self._connection = connection

    def execute(self, sql: str, parameters: Sequence[Any] = (), /) -> psycopg.Cursor[Any]:
        return self._connection.execute(_dialect(sql), list(parameters))

    def executemany(self, sql: str, parameters: Sequence[Sequence[Any]], /) -> None:
        with self._connection.cursor() as cursor:
            cursor.executemany(_dialect(sql), [list(row) for row in parameters])


class PostgresJobQueue(JobQueue):
    """The queue in schema `schema` of the database at `url` (see the module docstring)."""

    _BEGIN = "BEGIN"
    _CLAIM_LOCK = " FOR UPDATE SKIP LOCKED"

    def __init__(self, url: str, *, schema: str = SCHEMA) -> None:
        self.url = url
        self.schema = schema
        ensure_ready(url, schema, TABLES)

    def _lock_spec(self, connection: Connection, spec_sha256: str) -> None:
        connection.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(?, 0))",
            [f"avk-job-spec:{self.schema}:{spec_sha256}"],
        )

    @contextmanager
    def _connect(self) -> Iterator[Connection]:
        with pooled(self.url, self.schema) as connection:
            yield _Adapter(connection)
