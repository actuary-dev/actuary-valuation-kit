"""`avk-agents db copy`: a local workspace's ledger and job history into Postgres (plan 12).

The ledger moves row for row: every table in `ledger._TABLES` keeps its sequence numbers,
links and hashes, so the Postgres chains equal the DuckDB chains and are verified after the
copy, end to end and against the source. A table may already hold a prefix of the source
(an interrupted or repeated copy); a table holding anything else is refused, because merging
two chains would renumber one of them. The job history (jobs, their runs, requests and approval
records) is inserted where its keys are missing; job ids derive from the spec hash and the
attempt, so a job already in Postgres is the same job and is left as it is.

The checkpoints and the thread summaries stay behind: a thread paused in the workspace cannot
resume from Postgres, so finish or abandon paused threads before copying. Released answers,
their evidence and their events move with the ledger.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from avk_agents.governance.ledger import _TABLES, _Table
from avk_agents.governance.ledger_postgres import PostgresLedger
from avk_agents.governance.ledger_store import ChainRow, DuckDBLedger, LedgerStore
from avk_agents.jobs.queue import ACTIVE
from avk_agents.jobs.queue_postgres import TABLES as QUEUE_TABLES

from .postgres import SCHEMA, describe, identifier, pooled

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


def _copy_jobs(jobs_db: Path, url: str, schema: str) -> tuple[list[TableCopy], list[str], bool]:
    source = sqlite3.connect(f"{jobs_db.resolve().as_uri()}?mode=ro", uri=True)
    try:
        copies: list[TableCopy] = []
        with pooled(url, schema) as target, target.transaction():
            for table in QUEUE_TABLES:
                cursor = source.execute(f"SELECT * FROM {table}")
                columns = [column[0] for column in cursor.description]
                rows = cursor.fetchall()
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


def copy_workspace(ledger_db: Path, jobs_db: Path, url: str, *, schema: str = SCHEMA) -> CopyReport:
    """Copy `ledger_db` (DuckDB) and `jobs_db` (SQLite) into `schema`, then verify the chains."""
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
    return CopyReport(
        database=describe(url),
        ledger=tuple(ledger),
        jobs=tuple(jobs),
        active_jobs=tuple(active),
        chains_verified=target.verify_chain(),
        hashes_identical=identical,
        jobs_present=present,
    )
