"""The service's storage choices: entitled reads, the thread store and the replica id.

**Entitled reads (WP18; plan section 12).** `EntitledReads` is ASGI middleware that names, for
each HTTP request, the products the caller may see (`governance.entitlement.reading_as`); the
Postgres ledger and thread store turn that into the `avk.products` session setting of every
read transaction, which their row-level policies check. Thread tasks started by a request
inherit the scope. Today every caller's products are `Settings.principal.products`
(interfaces.md section 7: the development identity carries no products of its own), so this is
the one place to change when callers bring their own. The file-backed stores ignore the scope.

**Thread store (WP21; plan sections 8.5 and 12).** `open_thread_store` is the one factory of the
thread summaries and leases: `storage.threads.PostgresThreadStore` when
`Settings.database_url` is set, else the WP8 file `<home>/threads.sqlite`.

**Replica id (WP21).** `replica_id` names this process in thread leases and logs:
`Settings.replica_id` (`AVK_AGENTS_REPLICA_ID`, for example a pod name), else one id generated
per process from the host name, the process id and a random suffix.
"""

from __future__ import annotations

import os
import socket
import uuid
from functools import cache
from typing import Any

from avk_agents.config import Settings
from avk_agents.governance.entitlement import reading_as
from avk_agents.storage.threads import SQLiteThreadStore, ThreadStorage

Scope = dict[str, Any]

THREADS_FILE = "threads.sqlite"


@cache
def _process_replica(pid: int) -> str:
    return f"{socket.gethostname()[:40]}-{pid}-{uuid.uuid4().hex[:6]}"


class EntitledReads:
    """Read the ledger as a caller entitled to `products` (None: every product)."""

    def __init__(self, app: Any, products: tuple[str, ...] | None) -> None:
        self.app = app
        self.products = products

    async def __call__(self, scope: Scope, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        with reading_as(self.products):
            await self.app(scope, receive, send)


def open_thread_store(settings: Settings) -> ThreadStorage:
    """Thread summaries and leases: Postgres when `database_url` is set, else the SQLite file."""
    if settings.database_url:
        from avk_agents.storage.threads import PostgresThreadStore

        return PostgresThreadStore(settings.database_url)
    return SQLiteThreadStore(settings.home / THREADS_FILE)


def replica_id(settings: Settings) -> str:
    """This process's replica id: the configured one, else the per-process default."""
    return settings.replica_id or _process_replica(os.getpid())
