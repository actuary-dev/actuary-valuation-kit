"""`avk-agents db copy`: a local workspace's ledger and job history into Postgres (plan 12).

The ledger moves row for row: every table in `ledger._TABLES` keeps its sequence numbers,
links and hashes, so the Postgres chains equal the DuckDB chains and are verified after the
copy, end to end and against the source. A table may already hold a prefix of the source
(an interrupted or repeated copy); a table holding anything else is refused, because merging
two chains would renumber one of them. The job history (jobs, their runs, requests and approval
records) is inserted where its keys are missing; job ids derive from the spec hash and the
attempt, so a job already in Postgres is the same job and is left as it is.

The thread summaries (`threads.sqlite`) and the review records (`reviews.duckdb`) follow (WP21):

- a summary is inserted where its thread id is missing and left alone where it is present (a
  thread id names one thread); then every source summary must read back from Postgres equal to
  the source (`threads_identical`). Leases are not copied: a lease belongs to a running replica;
- the review chain moves like a ledger table: verified in the source, copied row for row onto
  a prefix of itself, verified again from its genesis and compared with the source.

The checkpoints stay behind: a thread paused or running in the workspace cannot resume from
Postgres, so finish or abandon such threads before copying (they are listed in
`unfinished_threads`). Released answers, their evidence and their events move with the ledger.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from avk_agents.governance.ledger import _TABLES, _Table
from avk_agents.governance.ledger_postgres import PostgresLedger
from avk_agents.governance.ledger_store import ChainRow, DuckDBLedger, LedgerStore
from avk_agents.governance.reviews import DuckDBReviewStore
from avk_agents.governance.reviews_postgres import PostgresReviewStore
from avk_agents.jobs.queue import ACTIVE
from avk_agents.jobs.queue_postgres import TABLES as QUEUE_TABLES
from avk_agents.schemas.threads import ThreadRecord

from .postgres import SCHEMA, describe, identifier, pooled
from .threads import PostgresThreadStore, thread_rows

BATCH = 500


class CopyRefused(Exception):
    """The source fails its chain, or Postgres already holds a different chain."""


@dataclass(frozen=True)
class TableCopy:
    table: str
    source_rows: int
    already_present: int
    copied: int


@dataclass(frozen=True)
class CopyReport:
    database: str  # `describe(url)`: never the password
    ledger: tuple[TableCopy, ...]
    jobs: tuple[TableCopy, ...]
    active_jobs: tuple[str, ...]  # copied as they stand; no worker owns them any more
    chains_verified: bool  # every Postgres chain is valid from its genesis
    hashes_identical: bool  # every source row is in Postgres with the same seq and hash
    jobs_present: bool  # every source job id is in Postgres
    checkpoints: str = "not copied: paused threads cannot resume from Postgres"
    threads: TableCopy | None = None  # WP21: the thread summaries
    threads_identical: bool = True  # every source summary reads back equal from Postgres
    unfinished_threads: tuple[str, ...] = ()  # running or paused: their checkpoints stay behind
    reviews: TableCopy | None = None  # WP21: the review records, hashes unchanged
    reviews_verified: bool = True  # the Postgres review chain is valid from its genesis
    reviews_identical: bool = True  # every source review row is in Postgres unchanged

    @property
    def verified(self) -> bool:
        """Whether every check of the copy passed (the command's exit status)."""
        return (
            self.chains_verified
            and self.hashes_identical
            and self.jobs_present
            and self.threads_identical
            and self.reviews_verified
            and self.reviews_identical
        )


def _copy_table(source: LedgerStore, target: PostgresLedger, table: _Table) -> TableCopy:
    rows = source.chain_rows(table)
    present = target.chain_rows(table)
    if present != rows[: len(present)]:
        raise CopyRefused(
            f"Postgres table {table} holds {len(present)} rows that are not a prefix of this "
            "workspace's chain; copy into an empty schema"
        )
    copied = 0
    for start in range(len(present), len(rows), BATCH):
        copied += target.import_rows(table, rows[start : start + BATCH])
    return TableCopy(table, len(rows), len(present), copied)


def _rows(source: sqlite3.Connection, table: str) -> tuple[list[str], list[tuple[Any, ...]]]:
    """A queue table's columns and rows; none for a table newer than this workspace."""
    known = source.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", [table]
    ).fetchone()
    if known is None:
        return [], []
    cursor = source.execute(f"SELECT * FROM {table}")
    return [column[0] for column in cursor.description], cursor.fetchall()


def _copy_jobs(jobs_db: Path, url: str, schema: str) -> tuple[list[TableCopy], list[str], bool]:
    source = sqlite3.connect(f"{jobs_db.resolve().as_uri()}?mode=ro", uri=True)
    try:
        copies: list[TableCopy] = []
        with pooled(url, schema) as target, target.transaction():
            for table in QUEUE_TABLES:
                columns, rows = _rows(source, table)
                names = ", ".join(identifier(column) for column in columns)
                marks = ", ".join(["%s"] * len(columns))
                inserted = 0
                for row in rows:
                    inserted += target.execute(
                        f"INSERT INTO {identifier(table)} ({names}) VALUES ({marks})"
                        " ON CONFLICT DO NOTHING",
                        list(row),
                    ).rowcount
                copies.append(TableCopy(table, len(rows), len(rows) - inserted, inserted))
            ids = [row[0] for row in source.execute("SELECT job_id FROM jobs").fetchall()]
            found = target.execute(
                "SELECT count(*) AS n FROM jobs WHERE job_id = ANY(%s)", [ids]
            ).fetchone()
        marks = ",".join("?" for _ in ACTIVE)
        active = [
            row[0]
            for row in source.execute(
                f"SELECT job_id FROM jobs WHERE state IN ({marks}) ORDER BY job_id", ACTIVE
            ).fetchall()
        ]
    finally:
        source.close()
    return copies, active, found is not None and int(found["n"]) == len(ids)


def _copy_threads(threads_db: Path, url: str, schema: str) -> tuple[TableCopy, bool, list[str]]:
    source = sqlite3.connect(f"{threads_db.resolve().as_uri()}?mode=ro", uri=True)
    try:
        found = source.execute(
            "SELECT count(*) FROM sqlite_master WHERE type = 'table' AND name = 'threads'"
        ).fetchone()
        rows: list[tuple[str, str]] = (
            source.execute("SELECT thread_id, record FROM threads ORDER BY updated_at").fetchall()
            if found and found[0]
            else []
        )
    finally:
        source.close()
    records = {thread_id: ThreadRecord.model_validate_json(raw) for thread_id, raw in rows}
    store = PostgresThreadStore(url, schema=schema)
    if any(thread_id != record.thread_id for thread_id, record in records.items()):
        raise CopyRefused(f"{threads_db} contains a summary with a different thread id")
    copied = sum(store.insert_missing(record) for record in records.values())
    after = thread_rows(store)
    identical = all(
        thread_id in after and ThreadRecord.model_validate_json(after[thread_id]) == record
        for thread_id, record in records.items()
    )
    unfinished = sorted(
        thread_id
        for thread_id, record in records.items()
        if record.status in ("running", "awaiting_human")
    )
    return TableCopy("threads", len(records), len(records) - copied, copied), identical, unfinished


def _copy_reviews(reviews_db: Path, url: str, schema: str) -> tuple[TableCopy, bool, bool]:
    with DuckDBReviewStore(reviews_db, read_only=True) as source:
        if not source.verify_chain():
            raise CopyRefused(f"{reviews_db} fails its hash chain; nothing more was copied")
        rows = source.chain_rows()
    target = PostgresReviewStore(url, schema=schema)
    present = target.chain_rows()
    if present != list(rows[: len(present)]):
        raise CopyRefused(
            f"Postgres holds {len(present)} review rows that are not a prefix of this "
            "workspace's chain; copy into an empty schema"
        )
    copied = 0
    for start in range(len(present), len(rows), BATCH):
        copied += target.import_rows(rows[start : start + BATCH])
    identical = target.chain_rows()[: len(rows)] == list(rows)
    return TableCopy("reviews", len(rows), len(present), copied), target.verify_chain(), identical


def copy_workspace(
    ledger_db: Path,
    jobs_db: Path,
    url: str,
    *,
    schema: str = SCHEMA,
    threads_db: Path | None = None,
    reviews_db: Path | None = None,
) -> CopyReport:
    """Copy `ledger_db` (DuckDB) and `jobs_db` (SQLite) into `schema`, then verify the chains;
    with `threads_db` and `reviews_db`, the thread summaries and review records too (WP21)."""
    target = PostgresLedger(url, schema=schema)
    ledger: list[TableCopy] = []
    identical = True
    if ledger_db.is_file():
        with DuckDBLedger(ledger_db) as source:
            if not source.verify_chain():
                raise CopyRefused(f"{ledger_db} fails its hash chain; nothing was copied")
            sources: dict[_Table, Sequence[ChainRow]] = {}
            for table in _TABLES:
                ledger.append(_copy_table(source, target, table))
                sources[table] = source.chain_rows(table)
        for table, rows in sources.items():
            identical &= target.chain_rows(table)[: len(rows)] == list(rows)
    jobs: list[TableCopy] = []
    active: list[str] = []
    present = True
    if jobs_db.is_file():
        jobs, active, present = _copy_jobs(jobs_db, url, schema)
    threads: TableCopy | None = None
    threads_identical, unfinished = True, list[str]()
    if threads_db is not None and threads_db.is_file():
        threads, threads_identical, unfinished = _copy_threads(threads_db, url, schema)
    reviews: TableCopy | None = None
    reviews_verified = reviews_identical = True
    if reviews_db is not None and reviews_db.is_file():
        reviews, reviews_verified, reviews_identical = _copy_reviews(reviews_db, url, schema)
    return CopyReport(
        database=describe(url),
        ledger=tuple(ledger),
        jobs=tuple(jobs),
        active_jobs=tuple(active),
        chains_verified=target.verify_chain(),
        hashes_identical=identical,
        jobs_present=present,
        threads=threads,
        threads_identical=threads_identical,
        unfinished_threads=tuple(unfinished),
        reviews=reviews,
        reviews_verified=reviews_verified,
        reviews_identical=reviews_identical,
    )
