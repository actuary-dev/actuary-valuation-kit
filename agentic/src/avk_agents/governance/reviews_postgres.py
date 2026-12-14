"""Reviewer records on Postgres, shared by every service replica (plan sections 8.5, 12 and 15 R12).

`PostgresReviewStore` is `reviews.DuckDBReviewStore` in the schema of `AVK_AGENTS_DATABASE_URL`:
the same table, canonical JSON payloads and hash chain, so one sequence of reviews gives the
same `row_hash`es in either store and `avk-agents db copy` moves a workspace's chain verbatim.
The four-eyes and digest rules stay in `reviews.build_review` and the service's `ReviewDesk`,
which use either store through the same methods.

In the database the table is append-only, as the ledger is (WP18): the application role holds
`INSERT` and `SELECT` only, and a statement trigger refuses `UPDATE`, `DELETE` and `TRUNCATE`
for every role. An append takes a transaction-scoped advisory lock on the table, then reads
the chain's tail, so reviews recorded on several replicas at once still form one valid chain.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from types import TracebackType
from typing import TYPE_CHECKING, Any, Self

from avk_agents.schemas.review import ReviewRecord
from avk_agents.storage.postgres import APP_ROLE, SCHEMA, ensure_ready, identifier, pooled

from .reviews import ReviewRow, _check_new, _next_row, review_chain_valid

if TYPE_CHECKING:
    from psycopg import Connection

TABLES: tuple[str, ...] = ("reviews",)
_COLUMNS = "seq, review_id, answer_id, payload, prev_hash, row_hash"


def ddl(schema: str = SCHEMA) -> list[str]:
    """Idempotent statements creating the review table, its trigger and grants in `schema`."""
    s, role = identifier(schema), identifier(APP_ROLE)
    t = f"{s}.{identifier('reviews')}"
    return [
        f"""
        CREATE OR REPLACE FUNCTION {s}.reviews_append_only() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'review records are append-only: % is refused', TG_OP
                USING ERRCODE = 'insufficient_privilege';
        END
        $$
        """,
        f"""
        CREATE TABLE IF NOT EXISTS {t} (
            seq BIGINT PRIMARY KEY,
            review_id TEXT NOT NULL UNIQUE,
            answer_id TEXT NOT NULL,
            payload TEXT NOT NULL,
            prev_hash TEXT NOT NULL,
            row_hash TEXT NOT NULL
        )
        """,
        f"CREATE INDEX IF NOT EXISTS {identifier('reviews_answer')} ON {t} (answer_id)",
        f"""
        CREATE OR REPLACE TRIGGER {identifier("reviews_append_only")}
        BEFORE UPDATE OR DELETE OR TRUNCATE ON {t}
        FOR EACH STATEMENT EXECUTE FUNCTION {s}.reviews_append_only()
        """,
        f"REVOKE ALL ON {t} FROM {role}",
        f"GRANT SELECT, INSERT ON {t} TO {role}",
    ]


class PostgresReviewStore:
    """Hash-chained, append-only review records in schema `schema` of the database at `url`."""

    def __init__(self, url: str, *, schema: str = SCHEMA) -> None:
        self.url = url
        self.schema = schema
        ensure_ready(url, schema, TABLES)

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
        """Nothing to release: connections belong to the process's pool (`storage.postgres`)."""

    @contextmanager
    def _transaction(self, *, snapshot: bool = False) -> Iterator[Connection[Any]]:
        with pooled(self.url, self.schema) as connection, connection.transaction():
            if snapshot:
                connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            yield connection

    def _lock(self, db: Connection[Any]) -> None:
        db.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            [f"avk-reviews:{self.schema}"],
        )

    @staticmethod
    def _tail(db: Connection[Any]) -> tuple[int, str] | None:
        row = db.execute("SELECT seq, row_hash FROM reviews ORDER BY seq DESC LIMIT 1").fetchone()
        return (int(row["seq"]), str(row["row_hash"])) if row else None

    @staticmethod
    def _insert(db: Connection[Any], rows: Sequence[ReviewRow]) -> None:
        with db.cursor() as cursor:
            cursor.executemany(
                f"INSERT INTO reviews ({_COLUMNS}) VALUES (%s, %s, %s, %s, %s, %s)",
                [list(row) for row in rows],
            )

    def record(self, review: ReviewRecord) -> None:
        """Append one review; a retried identical record is a no-op, a changed one an error."""
        with self._transaction() as db:
            self._lock(db)
            found = db.execute(
                "SELECT payload FROM reviews WHERE review_id = %s", [review.review_id]
            ).fetchone()
            existing = ReviewRecord.model_validate_json(found["payload"]) if found else None
            if _check_new(review, existing):
                self._insert(db, [_next_row(self._tail(db), review)])

    def reviews(self, answer_id: str | None = None) -> tuple[ReviewRecord, ...]:
        where, parameters = ("WHERE answer_id = %s ", [answer_id]) if answer_id else ("", [])
        with self._transaction() as db:
            rows = db.execute(
                f"SELECT payload FROM reviews {where}ORDER BY seq", parameters
            ).fetchall()
        return tuple(ReviewRecord.model_validate_json(row["payload"]) for row in rows)

    @staticmethod
    def _rows(db: Connection[Any]) -> list[ReviewRow]:
        rows = db.execute(f"SELECT {_COLUMNS} FROM reviews ORDER BY seq").fetchall()
        return [
            (
                int(row["seq"]),
                row["review_id"],
                row["answer_id"],
                row["payload"],
                row["prev_hash"],
                row["row_hash"],
            )
            for row in rows
        ]

    def chain_rows(self) -> list[ReviewRow]:
        with self._transaction() as db:
            return self._rows(db)

    def verify_chain(self) -> bool:
        """The whole chain from the genesis, in one snapshot."""
        with self._transaction(snapshot=True) as db:
            return review_chain_valid(self._rows(db))

    def import_rows(self, rows: Sequence[ReviewRow]) -> int:
        """Append rows copied from another store with their seq and hashes unchanged.

        The rows must continue this chain: the first row's `prev_hash` is the current tail's
        hash and every row hashes correctly. Returns how many rows were added.
        """
        if not rows:
            return 0
        with self._transaction() as db:
            self._lock(db)
            if not review_chain_valid(rows, self._tail(db)):
                raise ValueError("the review rows do not continue the Postgres chain")
            self._insert(db, rows)
        return len(rows)
