"""Checkpointers for the graph (plan section 8.5).

Local development uses SQLite (`AsyncSqliteSaver` at `Settings.checkpoints_db`); production uses
Postgres (`AsyncPostgresSaver`, when `Settings.database_url` is set; plan section 12); tests may
use the in-memory saver. All use a serializer whose msgpack allowlist names every Pydantic model
the state holds, so checkpoints round-trip typed values without LangGraph's warning about
unregistered types (and keep working once unregistered types are blocked). Checkpoints are
operational state, not the audit record: the evidence ledger and the AnswerRecord are.
"""

from __future__ import annotations

import importlib
import inspect
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from pydantic import BaseModel

if TYPE_CHECKING:
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    from avk_agents.config import Settings

STATE_MODULES = (
    "avk_agents.schemas.provenance",
    "avk_agents.schemas.plan",
    "avk_agents.schemas.decisions",
    "avk_agents.schemas.engine",
    "avk_agents.schemas.docs",
    "avk_agents.schemas.tools",
    "avk_agents.schemas.data",
    "avk_agents.schemas.catalog",
    "avk_agents.schemas.service",
    "avk_agents.schemas.selection",
    "avk_agents.agents.state",
)


@cache
def allowed_types() -> tuple[tuple[str, str], ...]:
    found: set[tuple[str, str]] = set()
    for name in STATE_MODULES:
        module = importlib.import_module(name)
        for _, value in inspect.getmembers(module, inspect.isclass):
            if issubclass(value, BaseModel) and value.__module__ == name:
                found.add((name, value.__name__))
    return tuple(sorted(found))


def serializer() -> JsonPlusSerializer:
    return JsonPlusSerializer(allowed_msgpack_modules=list(allowed_types()))


def memory_checkpointer() -> InMemorySaver:
    """For tests only: state is lost when the process ends."""
    return InMemorySaver(serde=serializer())


@asynccontextmanager
async def sqlite_checkpointer(path: Path | str) -> AsyncIterator[AsyncSqliteSaver]:
    """An `AsyncSqliteSaver` on `path` (normally `Settings.checkpoints_db`)."""
    import aiosqlite

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(str(target)) as connection:
        saver = AsyncSqliteSaver(connection, serde=serializer())
        await saver.setup()
        yield saver


@asynccontextmanager
async def postgres_checkpointer(
    url: str, *, schema: str | None = None
) -> AsyncIterator[AsyncPostgresSaver]:
    """An `AsyncPostgresSaver` over a connection pool, its tables in `schema`, set up on start.

    It connects as the URL's own user (`setup()` creates or migrates the tables); `avk-agents
    db init` creates the schema. On Windows it needs the selector event loop
    (`storage.postgres.loop_factory`).
    """
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    from psycopg.rows import dict_row
    from psycopg_pool import AsyncConnectionPool

    from avk_agents.storage.postgres import SCHEMA, identifier

    options = f"-c search_path={identifier(schema or SCHEMA)}"
    async with AsyncConnectionPool(
        url,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            "options": options,
        },
        min_size=1,
        max_size=8,
        open=False,
        name="avk-checkpoints",
    ) as pool:
        saver = AsyncPostgresSaver(pool, serde=serializer())  # type: ignore[arg-type]
        await saver.setup()
        yield saver


def checkpointer_for(settings: Settings) -> AbstractAsyncContextManager[BaseCheckpointSaver[Any]]:
    """The service's checkpointer: Postgres when `database_url` is set, else SQLite."""
    if settings.database_url:
        return postgres_checkpointer(settings.database_url)
    return sqlite_checkpointer(settings.checkpoints_db)


def run_config(thread_id: str, **extra: Any) -> dict[str, Any]:
    """The `config` for one thread (thread ids are short UUIDs: plan 8.5)."""
    return {"configurable": {"thread_id": thread_id}, "recursion_limit": 500, **extra}
