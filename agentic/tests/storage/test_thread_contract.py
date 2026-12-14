"""Shared thread and lease contracts (plan sections 8.5 and 12)."""

from __future__ import annotations

import asyncio
import sqlite3
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier

import pytest

from avk_agents.config import Settings
from avk_agents.governance.entitlement import reading_as
from avk_agents.governance.ledger_postgres import PostgresLedger
from avk_agents.schemas.threads import ThreadRecord
from avk_agents.schemas.tools import Principal
from avk_agents.service.threads import ThreadManager
from avk_agents.service.wiring import Wiring
from avk_agents.storage.postgres import loop_factory
from avk_agents.storage.threads import PostgresThreadStore, SQLiteThreadStore, ThreadStorage

from .conftest import POSTGRES, Database
from .test_ledger_contract import event, fill, with_product

T0 = datetime(2026, 12, 1, tzinfo=UTC)


def record(thread_id: str, *, minute: int = 0) -> ThreadRecord:
    return ThreadRecord(
        thread_id=thread_id,
        question="What changed in the invented demo book?",
        status="running",
        created_at=T0,
        updated_at=T0 + timedelta(minutes=minute),
        owner=Principal(user_id="analyst-a", role="requester"),
    )


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=POSTGRES)])
def stores(
    request: pytest.FixtureRequest, tmp_path: Path
) -> Iterator[tuple[ThreadStorage, ThreadStorage]]:
    if request.param == "postgres":
        database: Database = request.getfixturevalue("database")
        first: ThreadStorage = PostgresThreadStore(database.url, schema=database.schema)
        second: ThreadStorage = PostgresThreadStore(database.url, schema=database.schema)
    else:
        path = tmp_path / "threads.sqlite"
        first, second = SQLiteThreadStore(path), SQLiteThreadStore(path)
    try:
        yield first, second
    finally:
        second.close()
        first.close()


def test_summaries_round_trip_and_sort(stores: tuple[ThreadStorage, ThreadStorage]) -> None:
    first, second = stores
    old, new = record("old"), record("new", minute=1)
    assert first.all() == [] and second.get("missing") is None
    assert first.put(new) and first.put(old)
    assert second.all() == [new, old]
    updated = old.model_copy(
        update={"status": "awaiting_human", "updated_at": T0 + timedelta(minutes=2)}
    )
    assert second.put(updated)
    assert first.get(old.thread_id) == updated
    assert first.all() == [updated, new]


def test_sqlite_opens_the_wp8_table(tmp_path: Path) -> None:
    path = tmp_path / "threads.sqlite"
    old = record("legacy")
    with sqlite3.connect(path) as db:
        db.execute(
            "CREATE TABLE threads (thread_id TEXT PRIMARY KEY, updated_at TEXT, record TEXT)"
        )
        db.execute(
            "INSERT INTO threads VALUES (?, ?, ?)",
            [old.thread_id, T0.isoformat(), old.model_dump_json(exclude_defaults=True)],
        )
    db.close()
    store = SQLiteThreadStore(path)
    try:
        assert store.get(old.thread_id) == old
    finally:
        store.close()


def test_two_replicas_claim_each_expired_thread_once(
    stores: tuple[ThreadStorage, ThreadStorage],
) -> None:
    first, second = stores
    expired = [record(f"expired-{i}") for i in range(5)]
    for item in expired:
        first.put(item)
        assert first.acquire(item.thread_id, "crashed", 0)
    first.put(record("paused").model_copy(update={"status": "awaiting_human"}))
    first.put(record("unleased"))
    ready = Barrier(2)

    def claim(store: ThreadStorage, owner: str) -> list[str]:
        ready.wait(timeout=5)
        return [item.thread_id for item in store.claim(owner, 60)]

    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(claim, first, "a")
        b = pool.submit(claim, second, "b")
        claimed = a.result(timeout=15) + b.result(timeout=15)
    # Five expired and one unleased running summary, each claimed once. Paused is excluded.
    assert Counter(claimed) == {item.thread_id: 1 for item in [*expired, record("unleased")]}


def test_a_live_lease_cannot_be_stolen(stores: tuple[ThreadStorage, ThreadStorage]) -> None:
    first, second = stores
    thread = record("running")
    first.put(thread)
    assert first.acquire(thread.thread_id, "a", 60)
    assert not second.acquire(thread.thread_id, "b", 60)
    assert not second.acquire(thread.thread_id, "a", 60)
    assert not second.renew(thread.thread_id, "b", 60)
    second.release(thread.thread_id, "b")
    assert not second.put(thread, owner="b")
    assert second.claim("b", 60) == first.claim("a", 60) == []
    assert first.renew(thread.thread_id, "a", 60)
    held = second.lease(thread.thread_id)
    assert held is not None and held.live and held.owner == "a"
    first.release(thread.thread_id, "a")
    assert second.claim("b", 60) == [thread]
    assert not first.put(thread, owner="a")


def test_a_lost_lease_cancels_the_task_and_fences_its_events(
    stores: tuple[ThreadStorage, ThreadStorage], tmp_path: Path
) -> None:
    first, second = stores
    settings = replace(Settings.from_env(home=tmp_path / "local").ensure(), replica_id="a")
    wiring = Wiring(settings, worker=False)
    if isinstance(first, PostgresThreadStore):
        wiring.ledger.close()
        wiring.ledger = PostgresLedger(first.url, schema=first.schema)
    manager = ThreadManager(wiring, leases=True)
    manager._store = first
    thread = record("lost")

    async def simulate() -> None:
        entered = asyncio.Event()

        async def running() -> None:
            entered.set()
            try:
                await asyncio.Future[None]()
            finally:
                manager._emit(thread.thread_id, "status", "event from cancelled task")

        manager._loop = asyncio.get_running_loop()
        assert first.put(thread) and manager._take(thread.thread_id)
        task = asyncio.create_task(running())
        manager._tasks[thread.thread_id] = task
        await entered.wait()
        manager._emit(thread.thread_id, "status", "event from owner")
        first.release(thread.thread_id, "a")
        assert second.claim("b", 60) == [thread]
        if isinstance(first, PostgresThreadStore):
            # The local clock still allows writes, but the DB lease changed before the heartbeat.
            manager._emit(thread.thread_id, "status", "event from stale owner")
        else:
            manager._upkeep()
        done, _ = await asyncio.wait([task], timeout=3)
        assert task in done and task.cancelled()
        assert [ev.message for ev in wiring.ledger.events(thread.thread_id)] == ["event from owner"]

    try:
        asyncio.run(simulate(), loop_factory=loop_factory(getattr(first, "url", None)))
    finally:
        wiring.ledger.close()


@POSTGRES
def test_evidence_changes_thread_visibility_at_append(database: Database) -> None:
    store = PostgresThreadStore(database.url, schema=database.schema)
    ledger = PostgresLedger(database.url, schema=database.schema)
    item = record("unit")
    store.put(item)
    fill(ledger)
    evidence = next(iter(ledger.items("thread-a").values()))
    ledger.record_event(item.thread_id, event(item.thread_id, 1))
    with reading_as(("TERM",)):
        assert store.get(item.thread_id) == item
        ledger.record(item.thread_id, [with_product(evidence, "UNIT_LINKED")])
        assert store.get(item.thread_id) is None and store.all() == []
        assert ledger.events(item.thread_id) == ()
    with reading_as(("UNIT_LINKED",)):
        assert store.all() == [item] and store.get(item.thread_id) == item
        assert len(ledger.events(item.thread_id)) == 1
