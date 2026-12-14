"""Postgres connections shared by the ledger and the job queue (plan sections 8.5 and 12).

Every store lives in one schema (`avk_agents`). `avk-agents db init` creates it, the tables and
the application role `avk_agents_app`, which may only `INSERT` and `SELECT` on the ledger and
which the connecting user may `SET ROLE` to. The ledger and the queue run every statement as
that role, through one connection pool per process, database and schema; the checkpointer
connects as the URL's own user, because LangGraph's `setup()` creates its tables on start.

The URL's password is never logged or rendered: `describe` shows it as set or not set, as the
tuning view does for credentials. psycopg and psycopg_pool are imported inside functions, so
the default install (without the `postgres` extra) never loads them.
"""

from __future__ import annotations

import asyncio
import atexit
import re
import sys
import threading
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote, urlsplit

if TYPE_CHECKING:
    from psycopg import Connection
    from psycopg_pool import ConnectionPool

SCHEMA = "avk_agents"
APP_ROLE = "avk_agents_app"
PRODUCTS_SETTING = "avk.products"  # read by the answers row-level security policy
NAME = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


class DatabaseNotReady(RuntimeError):
    """The database lacks the schema, the tables or the role: run `avk-agents db init`."""


def identifier(name: str) -> str:
    """A schema, role or table name, quoted after checking it is a plain lowercase name."""
    if not NAME.match(name):
        raise ValueError(f"not a plain lowercase SQL name: {name!r}")
    return f'"{name}"'


def describe(url: str | None) -> str:
    """The URL without its password, for logs and command output: `user@host:port/db`."""
    if not url:
        return "not set"
    if "://" in url:
        parts = urlsplit(url)
        user = unquote(parts.username or "")
        password = parts.password is not None
        where = f"{parts.hostname or 'localhost'}:{parts.port or 5432}{parts.path or '/'}"
    else:  # key=value conninfo
        fields = dict(re.findall(r"(\w+)\s*=\s*('(?:[^'\\]|\\.)*'|\S+)", url))
        user = fields.get("user", "").strip("'")
        password = "password" in fields
        where = (
            f"{fields.get('host', 'localhost').strip(chr(39))}:{fields.get('port', '5432')}"
            f"/{fields.get('dbname', '').strip(chr(39))}"
        )
    owner = f"{user}@" if user else ""
    return f"postgresql://{owner}{where} (password {'set' if password else 'not set'})"


# Event loops ---------------------------------------------------------------------------------


def needs_selector_loop(url: str | None) -> bool:
    """psycopg's async connections cannot run on Windows' default proactor event loop."""
    return bool(url) and sys.platform == "win32"


def loop_factory(url: str | None) -> Callable[[], asyncio.AbstractEventLoop] | None:
    """For `asyncio.run(..., loop_factory=...)`: None keeps the platform default."""
    return asyncio.SelectorEventLoop if needs_selector_loop(url) else None


def uvicorn_loop(url: str | None) -> str:
    """`uvicorn.run(loop=...)` selecting the same loop as `loop_factory` (`auto` otherwise)."""
    return "asyncio:SelectorEventLoop" if needs_selector_loop(url) else "auto"


# Connections ---------------------------------------------------------------------------------


def connect(url: str, *, schema: str | None = None, role: str | None = None) -> Connection[Any]:
    """One autocommit connection with dictionary rows (administration and copies)."""
    import psycopg
    from psycopg.rows import dict_row

    connection = psycopg.connect(url, autocommit=True, row_factory=dict_row)
    try:
        if schema is not None:
            connection.execute(f"SET search_path TO {identifier(schema)}")
        if role is not None:
            connection.execute(f"SET ROLE {identifier(role)}")
    except BaseException:
        connection.close()
        raise
    return connection


_READY: set[tuple[str, str, tuple[str, ...]]] = set()
_POOLS: dict[tuple[str, str], ConnectionPool[Any]] = {}
_LOCK = threading.Lock()


def ensure_ready(url: str, schema: str, tables: Iterable[str]) -> None:
    """Raise `DatabaseNotReady` unless the role can be assumed and every table exists."""
    import psycopg

    key = (url, schema, tuple(sorted(tables)))
    if key in _READY:
        return
    hint = f"Run `avk-agents db init` against {describe(url)} first."
    try:
        with connect(url) as connection:
            try:
                connection.execute(f"SET ROLE {identifier(APP_ROLE)}")
            except psycopg.Error as error:
                raise DatabaseNotReady(f"cannot act as {APP_ROLE}. {hint}") from error
            missing = [
                table
                for table in key[2]
                if connection.execute("SELECT to_regclass(%s) AS found", [f"{schema}.{table}"])
                .fetchone()
                .get("found")  # type: ignore[union-attr]
                is None
            ]
    except psycopg.OperationalError as error:
        raise DatabaseNotReady(f"cannot connect to {describe(url)}: {error.sqlstate}") from error
    if missing:
        raise DatabaseNotReady(f"schema {schema} lacks {', '.join(missing)}. {hint}")
    _READY.add(key)


def pool(url: str, schema: str = SCHEMA) -> ConnectionPool[Any]:
    """The process's pool for this database and schema; connections act as `APP_ROLE`."""
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool

    with _LOCK:
        found = _POOLS.get((url, schema))
        if found is not None and not found.closed:
            return found

        def configure(connection: Connection[Any]) -> None:
            connection.execute(f"SET search_path TO {identifier(schema)}")
            connection.execute(f"SET ROLE {identifier(APP_ROLE)}")

        created: ConnectionPool[Any] = ConnectionPool(
            url,
            kwargs={"autocommit": True, "row_factory": dict_row},
            min_size=1,
            max_size=8,
            open=True,
            configure=configure,
            name=f"avk-{schema}",
        )
        _POOLS[(url, schema)] = created
        return created


@contextmanager
def pooled(url: str, schema: str = SCHEMA) -> Iterator[Connection[Any]]:
    with pool(url, schema).connection() as connection:
        yield connection


def close_pools(url: str | None = None, schema: str | None = None) -> None:
    """Close the pools of a database (and schema), or every pool of the process."""
    with _LOCK:
        for key in list(_POOLS):
            if (url is None or key[0] == url) and (schema is None or key[1] == schema):
                _POOLS.pop(key).close()
        _READY.difference_update(
            {
                ready
                for ready in _READY
                if (url is None or ready[0] == url) and (schema is None or ready[1] == schema)
            }
        )


atexit.register(close_pools)
