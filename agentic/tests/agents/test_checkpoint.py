"""Checkpoints (plan 8.5): a thread paused at an approval survives the process, on SQLite."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from langgraph.types import Command

from avk_agents.agents.checkpoint import allowed_types, run_config, sqlite_checkpointer
from avk_agents.agents.fixtures.world import DemoWorld, WorldGateway
from avk_agents.agents.graph import build_graph
from avk_agents.agents.state import initial_state
from avk_agents.schemas.plan import Plan

from . import support

pytestmark = pytest.mark.integration


def test_the_serializer_allows_every_state_model() -> None:
    allowed = set(allowed_types())
    for name in ("Plan", "Finding", "Draft", "AuditReport", "ApprovalRecord", "AnswerRecord"):
        assert ("avk_agents.schemas.plan", name) in allowed
    assert ("avk_agents.schemas.provenance", "EvidenceItem") in allowed
    assert ("avk_agents.agents.state", "ComputeRequest") in allowed


def test_a_paused_thread_resumes_from_sqlite_in_a_new_connection(tmp_path: Path) -> None:
    """Q1 pauses at its compute approval; the connection closes (the process ends). A new
    connection and a new graph read the typed state back and finish the thread, without
    repeating any tool call made before the pause."""
    db = tmp_path / "checkpoints.sqlite"
    gateway = WorldGateway(DemoWorld())
    rt = support.runtime(tmp_path, gateway)
    config = run_config("thread-sqlite")

    async def first() -> list[Any]:
        async with sqlite_checkpointer(db) as saver:
            graph = build_graph(saver)
            start = initial_state(support.Q1, thread_id="thread-sqlite", user=support.REQUESTER)
            result: dict[str, Any] = await graph.ainvoke(start, config, context=rt)
            return list(result["__interrupt__"])

    (pause,) = asyncio.run(first())
    assert pause.value["kind"] == "approve_compute"
    before = len(gateway.recorded)

    async def second() -> tuple[dict[str, Any], dict[str, Any]]:
        async with sqlite_checkpointer(db) as saver:
            graph = build_graph(saver)
            snapshot = await graph.aget_state(config)
            reply = support.approve_everything(pause.value)
            result: dict[str, Any] = await graph.ainvoke(Command(resume=reply), config, context=rt)
            return dict(snapshot.values), result

    paused, result = asyncio.run(second())
    assert isinstance(paused["plan"], Plan)
    assert result["status"] == "answered"
    assert result["audit"].verdict == "pass"
    resumed = [c.tool for c in gateway.recorded[before:]]
    assert resumed.count("list_runs") == 0
    assert resumed.count("submit_aoc") == 1 and resumed.count("issue_approval") == 1
    assert db.stat().st_size > 0
