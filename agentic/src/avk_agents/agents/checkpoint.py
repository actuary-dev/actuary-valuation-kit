"""Checkpointers for the graph (plan section 8.5).

Local development uses SQLite (`AsyncSqliteSaver` at `Settings.checkpoints_db`); tests may use the
in-memory saver. Both use a serializer whose msgpack allowlist names every Pydantic model the
state holds, so checkpoints round-trip typed values without LangGraph's warning about
unregistered types (and keep working once unregistered types are blocked). Checkpoints are
operational state, not the audit record: the evidence ledger and the AnswerRecord are.
"""

from __future__ import annotations

import importlib
import inspect
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import cache
from pathlib import Path
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from pydantic import BaseModel

STATE_MODULES = (
    "avk_agents.schemas.provenance",
    "avk_agents.schemas.plan",
    "avk_agents.schemas.engine",
    "avk_agents.schemas.docs",
    "avk_agents.schemas.tools",
    "avk_agents.schemas.data",
    "avk_agents.schemas.catalog",
    "avk_agents.schemas.service",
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


def run_config(thread_id: str, **extra: Any) -> dict[str, Any]:
    """The `config` for one thread (thread ids are short UUIDs: plan 8.5)."""
    return {"configurable": {"thread_id": thread_id}, "recursion_limit": 500, **extra}
