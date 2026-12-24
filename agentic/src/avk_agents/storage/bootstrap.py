"""`avk-agents db init`: the schema, the role and the stores' tables (plan sections 8.5 and 12).

Idempotent: every statement creates what is missing or restates a grant or a policy, inside one
transaction serialised by an advisory lock, so two replicas starting together cannot interleave.
Run it with a user that may create roles and schemas (the database owner). It creates:

- the role `avk_agents_app` (no login, no superuser, no row-level-security bypass), which the
  connecting user and every `--grant` login role may `SET ROLE` to;
- the schema `avk_agents`;
- the ledger tables, append-only trigger and answers policy (`governance.ledger_postgres.ddl`),
  one per table in `ledger._TABLES`;
- the job queue tables and grants (`jobs.queue_postgres.ddl`);
- the run manifest table and grants (`storage.run_manifest.ddl`; WP22), which tells replicas
  about runs stored in object storage.
- the thread summaries and leases, with their entitlement policy (`storage.threads.ddl`), the
  notify trigger on the ledger's events (`storage.events.ddl`) and the append-only review
  records (`governance.reviews_postgres.ddl`), so several service replicas share them (WP21).

The command line also sets up the checkpoint tables (`AsyncPostgresSaver.setup`) after this.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from avk_agents.governance.ledger import _TABLES
from avk_agents.governance.ledger_postgres import ddl as ledger_ddl
from avk_agents.governance.reviews_postgres import TABLES as REVIEW_TABLES
from avk_agents.governance.reviews_postgres import ddl as reviews_ddl
from avk_agents.jobs.queue_postgres import TABLES as QUEUE_TABLES
from avk_agents.jobs.queue_postgres import ddl as queue_ddl

from .events import ddl as events_ddl
from .postgres import APP_ROLE, SCHEMA, close_pools, connect, describe, identifier
from .run_manifest import TABLE as MANIFEST_TABLE
from .run_manifest import ddl as manifest_ddl
from .threads import TABLES as THREAD_TABLES
from .threads import ddl as threads_ddl


@dataclass(frozen=True)
class InitReport:
    database: str  # `describe(url)`: never the password
    schema: str
    role: str
    role_created: bool
    ledger_tables: tuple[str, ...]
    queue_tables: tuple[str, ...]
    members: tuple[str, ...]  # login roles that may act as `role`
    manifest_tables: tuple[str, ...] = (MANIFEST_TABLE,)  # WP22: the run manifest
    thread_tables: tuple[str, ...] = THREAD_TABLES  # WP21: shared service state
    review_tables: tuple[str, ...] = REVIEW_TABLES


def init_database(url: str, *, schema: str = SCHEMA, grant: Sequence[str] = ()) -> InitReport:
    """Create or confirm everything the ledger and the queue need in `schema`."""
    from psycopg import sql

    s, role = identifier(schema), identifier(APP_ROLE)
    with connect(url) as db, db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended('avk-agents:db-init', 0))")
        found = db.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [APP_ROLE]).fetchone()
        if found is None:
            db.execute(f"CREATE ROLE {role} NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT")
        db.execute(f"CREATE SCHEMA IF NOT EXISTS {s}")
        db.execute(f"GRANT USAGE ON SCHEMA {s} TO {role}")
        for statement in [
            *ledger_ddl(schema),
            *queue_ddl(schema),
            *manifest_ddl(schema),
            *threads_ddl(schema),
            *events_ddl(schema),
            *reviews_ddl(schema),
        ]:
            db.execute(statement)
        me = db.execute("SELECT current_user AS name").fetchone()
        assert me is not None
        members = tuple(dict.fromkeys([str(me["name"]), *grant]))
        since_16 = db.info.server_version >= 160000
        for member in members:
            allowed = db.execute(
                "SELECT pg_has_role(%s, %s, %s) AS ok",
                [member, APP_ROLE, "SET" if since_16 else "MEMBER"],
            ).fetchone()
            if allowed is not None and allowed["ok"]:
                continue
            options = sql.SQL(" WITH SET TRUE" if since_16 else "")
            db.execute(
                sql.SQL("GRANT {} TO {}{}").format(
                    sql.Identifier(APP_ROLE), sql.Identifier(member), options
                )
            )
    close_pools(url, schema)  # a pool opened before the role existed reconnects
    return InitReport(
        database=describe(url),
        schema=schema,
        role=APP_ROLE,
        role_created=found is None,
        ledger_tables=tuple(_TABLES),
        queue_tables=QUEUE_TABLES,
        members=members,
    )
