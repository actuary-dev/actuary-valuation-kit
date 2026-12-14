"""The service's side of row-level security on answers (WP18; plan section 12).

`EntitledReads` is ASGI middleware that names, for each HTTP request, the products the caller
may see (`governance.entitlement.reading_as`); the Postgres ledger turns that into the
`avk.products` session setting of every read transaction, which the answers policy checks.
Thread tasks started by a request inherit the scope. Today every caller's products are
`Settings.principal.products` (interfaces.md section 7: the development identity carries no
products of its own), so this is the one place to change when callers bring their own.
The file-backed ledger ignores the scope.
"""

from __future__ import annotations

from typing import Any

from avk_agents.governance.entitlement import reading_as

Scope = dict[str, Any]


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
