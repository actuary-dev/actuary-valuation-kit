"""The evidence ledger and AnswerRecords on Postgres (plan sections 5, 8.5 and 12).

The same interface, canonical JSON and per-table hash chains as `DuckDBLedger`, over every table
in `ledger._TABLES`: a table another package adds there needs no code here, only a rerun of
`avk-agents db init`. In the database:

- **Append-only.** The application role `avk_agents_app` holds `INSERT` and `SELECT` only, and
  a statement trigger on every ledger table rejects `UPDATE`, `DELETE` and `TRUNCATE` for every
  role, the owner and superusers included. (The owner can still drop or disable a trigger, so
  the service must not run with the owner's credential in production.)
- **Ordered appends.** An append takes a transaction-scoped advisory lock on its table, reads
  the chain's tail and inserts the new rows, so appends from several connections, processes or
  replicas serialise per table and every chain stays valid.
- **Row-level security on answers.** Each answer row stores, outside its hash, the products of
  the evidence its text may draw on: every item it cites, every item recorded for its thread
  (an answer that stops for insufficient evidence cites nothing but still reports what was
  found), and the items those derive from (`entitlement.evidence_products`). The policy
  `answers_entitled` lets
  the application role read a row only when the transaction's `avk.products` setting is `*` or
  a text array containing every one of the row's products. An unset or empty setting shows
  nothing. The ledger sets it at the start of every read transaction from
  `entitlement.reader_products()`, which the service sets per request; appends and chain
  verification read as `*`, because a chain is only checked whole.

The setting is chosen by the service, not by the database: the policy stops a read path that
forgets to filter, not a holder of the application credential, who may set any value.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from avk_agents.schemas.service import ThreadEvent
from avk_agents.storage.postgres import (
    APP_ROLE,
    PRODUCTS_SETTING,
    SCHEMA,
    ensure_ready,
    identifier,
    pooled,
)

from .entitlement import (
    EVERY_PRODUCT,
    answer_citations,
    evidence_products,
    reader_products,
    setting_value,
)
from .ledger import _TABLES, _Entry, _payload, _pending, _Table
from .ledger_store import ChainRow, LedgerStore, _chain, _chain_valid

if TYPE_CHECKING:
    from psycopg import Connection

# Tables with row-level security: the column filled at append time and the policy's test.
SCOPED: tuple[_Table, ...] = ("answers",)
_COLUMNS = "seq, thread_id, record_id, payload, node, agent, prev_hash, row_hash"


def ddl(schema: str = SCHEMA) -> list[str]:
    """Idempotent statements creating every ledger table, its trigger, grants and policies."""
    s, role = identifier(schema), identifier(APP_ROLE)
    statements = [
        f"""
        CREATE OR REPLACE FUNCTION {s}.ledger_append_only() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'the % ledger is append-only: % is refused', TG_TABLE_NAME, TG_OP
                USING ERRCODE = 'insufficient_privilege';
        END
        $$
        """
    ]
    for table in _TABLES:
        t = f"{s}.{identifier(table)}"
        products = "products TEXT[] NOT NULL DEFAULT '{}'," if table in SCOPED else ""
        statements += [
            f"""
            CREATE TABLE IF NOT EXISTS {t} (
                seq BIGINT PRIMARY KEY,
                thread_id TEXT NOT NULL,
                record_id TEXT NOT NULL,
                payload TEXT NOT NULL,
                node TEXT,
                agent TEXT,
                prev_hash TEXT NOT NULL,
                row_hash TEXT NOT NULL,
                {products}
                UNIQUE (thread_id, record_id)
            )
            """,
            f"CREATE INDEX IF NOT EXISTS {identifier(table + '_record')} ON {t} (record_id)",
            f"""
            CREATE OR REPLACE TRIGGER {identifier(table + "_append_only")}
            BEFORE UPDATE OR DELETE OR TRUNCATE ON {t}
            FOR EACH STATEMENT EXECUTE FUNCTION {s}.ledger_append_only()
            """,
            f"REVOKE ALL ON {t} FROM {role}",
            f"GRANT SELECT, INSERT ON {t} TO {role}",
        ]
        if table in SCOPED:
            setting = f"current_setting('{PRODUCTS_SETTING}', true)"
            statements += [
                f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY",
                f"DROP POLICY IF EXISTS {identifier(table + '_append')} ON {t}",
                f"""
                CREATE POLICY {identifier(table + "_append")} ON {t}
                FOR INSERT TO {role} WITH CHECK (true)
                """,
                f"DROP POLICY IF EXISTS {identifier(table + '_entitled')} ON {t}",
                f"""
                CREATE POLICY {identifier(table + "_entitled")} ON {t}
                FOR SELECT TO {role} USING (
                    CASE coalesce({setting}, '')
                        WHEN '' THEN false
                        WHEN '{EVERY_PRODUCT}' THEN true
                        ELSE products <@ {setting}::text[]
                    END
                )
                """,
            ]
    return statements


def evidence_scope(db: Connection[Any], thread_id: str, cited: Sequence[str] = ()) -> list[str]:
    """The products of a thread's evidence, of the `cited` ids and of all their parents.

    An answer's row-level scope (`cited` are its citations) and, with nothing cited, a thread's
    scope in the thread store (WP21): every item recorded for the thread and what it derives
    from, read in the caller's transaction.
    """
    rows = db.execute(
        f"SELECT record_id, payload FROM {identifier('evidence')} WHERE thread_id = %s",
        [thread_id],
    ).fetchall()
    lookup: dict[str, dict[str, Any]] = {
        row["record_id"]: json.loads(row["payload"]) for row in rows
    }
    cited = (*cited, *lookup)
    asked: set[str] = set(lookup)
    wanted = set(cited) - asked
    for body in lookup.values():
        wanted |= set((body.get("provenance") or {}).get("parents") or ()) - asked
    while wanted:  # one query per generation of parents
        asked |= wanted
        rows = db.execute(
            f"SELECT DISTINCT ON (record_id) record_id, payload FROM {identifier('evidence')}"
            " WHERE record_id = ANY(%s) ORDER BY record_id, seq",
            [sorted(wanted)],
        ).fetchall()
        found = {row["record_id"]: json.loads(row["payload"]) for row in rows}
        lookup.update(found)
        wanted = {
            parent
            for body in found.values()
            for parent in (body.get("provenance") or {}).get("parents") or ()
        } - asked
    return list(evidence_products(cited, lookup))


class PostgresLedger(LedgerStore):
    """The ledger in schema `schema` of the database at `url` (see the module docstring)."""

    def __init__(self, url: str, *, schema: str = SCHEMA) -> None:
        self.url = url
        self.schema = schema
        ensure_ready(url, schema, _TABLES)

    def close(self) -> None:
        """Nothing to release: connections belong to the process's pool (`storage.postgres`)."""

    @contextmanager
    def _transaction(
        self, products: str, *, read_only: bool = False, snapshot: bool = False
    ) -> Iterator[Connection[Any]]:
        with pooled(self.url, self.schema) as connection, connection.transaction():
            if snapshot:
                connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            if read_only:
                connection.execute("SET TRANSACTION READ ONLY")
            connection.execute("SELECT set_config(%s, %s, true)", [PRODUCTS_SETTING, products])
            yield connection

    @staticmethod
    def _entries(rows: Sequence[dict[str, Any]]) -> list[_Entry]:
        return [
            _Entry(row["thread_id"], row["record_id"], row["payload"], row["node"], row["agent"])
            for row in rows
        ]

    def _select(
        self, db: Connection[Any], table: _Table, thread_id: str | None, key: str | None
    ) -> list[_Entry]:
        conditions: list[str] = []
        parameters: list[str] = []
        if thread_id is not None:
            conditions.append("thread_id = %s")
            parameters.append(thread_id)
        if key is not None:
            conditions.append("record_id = %s")
            parameters.append(key)
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        rows = db.execute(
            f"SELECT thread_id, record_id, payload, node, agent "
            f"FROM {identifier(table)}{where} ORDER BY seq",
            parameters,
        ).fetchall()
        return self._entries(rows)

    def _lock(self, db: Connection[Any], table: _Table) -> None:
        db.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            [f"avk-ledger:{self.schema}.{table}"],
        )

    @staticmethod
    def _tail(db: Connection[Any], table: _Table) -> tuple[int, str] | None:
        row = db.execute(
            f"SELECT seq, row_hash FROM {identifier(table)} ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        return (int(row["seq"]), str(row["row_hash"])) if row else None

    def _products(self, db: Connection[Any], thread_id: str, payload: str) -> list[str]:
        """The products of an answer: of its thread's evidence, its citations and their parents."""
        return evidence_scope(db, thread_id, answer_citations(json.loads(payload)))

    def _insert(self, db: Connection[Any], table: _Table, rows: Sequence[ChainRow]) -> None:
        if not rows:
            return
        columns, marks = _COLUMNS, ", ".join(["%s"] * 8)
        values: list[tuple[Any, ...]] = list(rows)
        if table in SCOPED:
            columns += ", products"
            marks += ", %s"
            values = [(*row, self._products(db, row[1], row[3])) for row in rows]
        with db.cursor() as cursor:
            cursor.executemany(
                f"INSERT INTO {identifier(table)} ({columns}) VALUES ({marks})", values
            )

    def _append(self, table: _Table, entries: Sequence[_Entry]) -> None:
        self._append_entries(table, entries)

    def record_leased_event(self, event: ThreadEvent, owner: str) -> bool:
        """Append a stream event only if the appending replica holds the lease (WP21)."""
        entry = _Entry(event.thread_id, str(event.seq), _payload(event))
        return self._append_entries("events", [entry], owner=owner)

    def _append_entries(
        self, table: _Table, entries: Sequence[_Entry], *, owner: str | None = None
    ) -> bool:
        if not entries:
            return True
        with self._transaction(EVERY_PRODUCT) as db:
            self._lock(db, table)
            if (
                owner is not None
                and db.execute(
                    "SELECT 1 FROM thread_leases WHERE thread_id = %s AND owner = %s "
                    "AND expires_at > clock_timestamp() FOR SHARE",
                    [entries[0].thread_id, owner],
                ).fetchone()
                is None
            ):
                return False
            if table == "events":
                existing = self._select(db, table, entries[0].thread_id, None)
            else:
                prior = db.execute(
                    f"SELECT thread_id, record_id, payload, node, agent FROM {identifier(table)}"
                    " WHERE record_id = ANY(%s) ORDER BY seq",
                    [sorted({entry.key for entry in entries})],
                ).fetchall()
                existing = self._entries(prior)
            pending = _pending(table, entries, existing)
            if pending:
                self._insert(db, table, _chain(table, self._tail(db, table), pending))
                if table == "evidence":
                    # Publish the scope with the evidence so readers cannot observe stale grants.
                    for thread_id in sorted({entry.thread_id for entry in pending}):
                        db.execute(
                            "UPDATE threads SET products = %s WHERE thread_id = %s",
                            [evidence_scope(db, thread_id), thread_id],
                        )
        return True

    def events(self, thread_id: str, after_seq: int = 0) -> tuple[ThreadEvent, ...]:
        """Read the persisted cursor suffix, using the thread policy for scoped readers."""
        products = reader_products()
        visible = (
            "AND EXISTS (SELECT 1 FROM threads WHERE threads.thread_id = events.thread_id) "
            if products is not None
            else ""
        )
        with self._transaction(setting_value(products), read_only=True) as db:
            rows = db.execute(
                "SELECT payload FROM events WHERE thread_id = %s AND record_id::bigint > %s "
                f"{visible}ORDER BY seq",
                [thread_id, after_seq],
            ).fetchall()
        return tuple(ThreadEvent.model_validate_json(row["payload"]) for row in rows)

    def _read(self, table: _Table, thread_id: str | None, key: str | None = None) -> list[_Entry]:
        with self._transaction(setting_value(reader_products()), read_only=True) as db:
            return self._select(db, table, thread_id, key)

    def verify_chain(self) -> bool:
        """Every table's chain from the genesis, in one snapshot and with every row visible."""
        with self._transaction(EVERY_PRODUCT, read_only=True, snapshot=True) as db:
            return all(_chain_valid(table, self._rows(db, table)) for table in _TABLES)

    @staticmethod
    def _rows(db: Connection[Any], table: _Table) -> list[ChainRow]:
        rows = db.execute(f"SELECT {_COLUMNS} FROM {identifier(table)} ORDER BY seq").fetchall()
        return [
            (
                int(row["seq"]),
                row["thread_id"],
                row["record_id"],
                row["payload"],
                row["node"],
                row["agent"],
                row["prev_hash"],
                row["row_hash"],
            )
            for row in rows
        ]

    def chain_rows(self, table: _Table) -> list[ChainRow]:
        with self._transaction(EVERY_PRODUCT, read_only=True) as db:
            return self._rows(db, table)

    def import_rows(self, table: _Table, rows: Sequence[ChainRow]) -> int:
        """Append rows copied from another store with their seq and hashes unchanged.

        The rows must continue this table's chain: the first row's `prev_hash` is the current
        tail's hash and every row hashes correctly. Returns how many rows were added.
        """
        if not rows:
            return 0
        with self._transaction(EVERY_PRODUCT) as db:
            self._lock(db, table)
            tail = self._tail(db, table)
            if not _chain_valid(table, rows, tail):
                raise ValueError(f"the {table} rows do not continue the Postgres chain")
            self._insert(db, table, rows)
        return len(rows)
