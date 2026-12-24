"""Wake-ups for thread events appended by any replica: `LISTEN/NOTIFY` (plan sections 8.1 and 12).

A row trigger on the ledger's `events` table calls `pg_notify` on channel `avk_agents_events`
with `{"schema": ..., "thread_id": ...}` as JSON. Postgres delivers a notification when the
appending transaction commits, so by the time a subscriber wakes the event is readable.

`EventNotices` holds one listening connection per service replica and sets, for each
notification, the `asyncio.Event`s of the streams watching that thread. A notification only
says "read again": the stream reads the ledger from its cursor after every wake-up and after a
short timeout, so a notification lost while the connection reconnects delays an event by at
most that timeout and never drops it. After each (re)connection every watcher is woken once.

The trigger is created by `avk-agents db init` (`ddl`). psycopg is imported inside methods.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager, suppress

from .postgres import SCHEMA, describe, identifier

log = logging.getLogger(__name__)

CHANNEL = "avk_agents_events"
RECONNECT_SECONDS = 1.0


def ddl(schema: str = SCHEMA) -> list[str]:
    """Idempotent statements creating the notify trigger on `schema.events`."""
    s = identifier(schema)
    return [
        f"""
        CREATE OR REPLACE FUNCTION {s}.events_notify() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            PERFORM pg_notify(
                '{CHANNEL}',
                json_build_object('schema', TG_TABLE_SCHEMA, 'thread_id', NEW.thread_id)::text
            );
            RETURN NULL;
        END
        $$
        """,
        f"""
        CREATE OR REPLACE TRIGGER {identifier("events_notify")}
        AFTER INSERT ON {s}.{identifier("events")}
        FOR EACH ROW EXECUTE FUNCTION {s}.events_notify()
        """,
    ]


class EventNotices:
    """One replica's subscription to the event notifications of one schema."""

    def __init__(
        self, url: str, *, schema: str = SCHEMA, reconnect_seconds: float = RECONNECT_SECONDS
    ) -> None:
        self.url = url
        self.schema = schema
        self.reconnect_seconds = reconnect_seconds
        self._watchers: dict[str, set[asyncio.Event]] = {}
        self._task: asyncio.Task[None] | None = None
        self.connected = asyncio.Event()

    async def start(self, wait: float = 5.0) -> None:
        """Start listening; wait up to `wait` seconds for the first connection."""
        if self._task is None:
            self._task = asyncio.create_task(self._listen(), name="avk-event-notices")
        with suppress(TimeoutError):
            await asyncio.wait_for(self.connected.wait(), wait)

    async def close(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        self.connected.clear()

    @contextmanager
    def watch(self, thread_id: str) -> Iterator[asyncio.Event]:
        """An event set whenever a replica appends an event to `thread_id` (clear it yourself)."""
        signal = asyncio.Event()
        self._watchers.setdefault(thread_id, set()).add(signal)
        try:
            yield signal
        finally:
            watchers = self._watchers.get(thread_id)
            if watchers is not None:
                watchers.discard(signal)
                if not watchers:
                    del self._watchers[thread_id]

    def _wake(self, thread_id: str | None = None) -> None:
        groups = self._watchers.values() if thread_id is None else [self._watchers.get(thread_id)]
        for watchers in list(groups):
            for signal in tuple(watchers or ()):
                signal.set()

    def dispatch(self, payload: str) -> None:
        """Wake the watchers of the thread named in one notification payload."""
        try:
            body = json.loads(payload)
        except ValueError:
            return
        if isinstance(body, dict) and body.get("schema") == self.schema:
            thread_id = body.get("thread_id")
            if isinstance(thread_id, str):
                self._wake(thread_id)

    async def _listen(self) -> None:
        import psycopg

        while True:
            try:
                async with await psycopg.AsyncConnection.connect(
                    self.url, autocommit=True
                ) as connection:
                    await connection.execute(f"LISTEN {identifier(CHANNEL)}")
                    self.connected.set()
                    self._wake()  # anything appended while we were not listening
                    async for notice in connection.notifies():
                        self.dispatch(notice.payload)
            except asyncio.CancelledError:
                raise
            except Exception as error:  # a driver error can quote its connection string
                log.warning(
                    "event notices from %s interrupted (%s); reconnecting",
                    describe(self.url),
                    type(error).__name__,
                )
            self.connected.clear()
            await asyncio.sleep(self.reconnect_seconds)
