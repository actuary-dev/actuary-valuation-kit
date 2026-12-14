"""Keep a replica's catalogue current with the bucket (WP22; plan section 12, "refreshed on
ingest").

One daemon thread per process and catalogue file. With a run manifest (Postgres) it holds a
`LISTEN` connection and refreshes as soon as a run is announced, and also every
`Settings.object_store_refresh_seconds` (at least 30 s) in case a notification was lost
during a reconnection. With object storage alone it refreshes from a listing of commit markers
on that interval. A refresh fetches every newly committed run into the mirror, verified, and
registers it (`Catalog.refresh`). Tools also refresh before answering about an unknown run id
(`Catalog.ensure`), so the interval bounds only how soon a run appears in listings.
"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

from .duckdb_catalog import Catalog

if TYPE_CHECKING:
    from avk_agents.storage.run_manifest import RunManifest

MINIMUM_INTERVAL = 30.0
log = logging.getLogger(__name__)


class CatalogRefresher:
    """Refresh one catalogue on manifest notifications and on an interval."""

    def __init__(
        self,
        catalog: Catalog,
        *,
        manifest: RunManifest | None = None,
        interval: float = 60.0,
    ) -> None:
        if interval < MINIMUM_INTERVAL:
            raise ValueError(f"the refresh interval is at least {MINIMUM_INTERVAL:.0f} seconds")
        self.catalog = catalog
        self.manifest = manifest
        self.interval = interval
        self.refreshed = threading.Event()  # set after each refresh (tests wait on it)
        self.refreshes = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def refresh(self) -> list[str]:
        try:
            added = self.catalog.refresh()
        except Exception as error:  # keep serving: the next refresh tries again
            log.warning("catalogue refresh failed: %s", type(error).__name__)
            added = []
        self.refreshes += 1
        self.refreshed.set()
        if added:
            log.info("catalogue refreshed: %d new runs", len(added))
        return added

    def start(self) -> CatalogRefresher:
        if self._thread is None:
            self._thread = threading.Thread(
                target=self._loop, name="avk-catalogue-refresh", daemon=True
            )
            self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10)
            self._thread = None

    def _loop(self) -> None:
        from avk_agents.storage.run_manifest import Listener

        listener = Listener(self.manifest) if self.manifest is not None else None
        try:
            self.refresh()
            due = time.monotonic() + self.interval
            while not self._stop.is_set():
                remaining = max(due - time.monotonic(), 0.0)
                if listener is None:
                    self._stop.wait(remaining)
                    announced: list[str] | None = []
                else:
                    announced = listener.wait(remaining, self._stop)
                    if announced is None:  # connection lost: back off, then catch up
                        self._stop.wait(min(5.0, remaining))
                if self._stop.is_set():
                    break
                if announced or time.monotonic() >= due:
                    self.refresh()
                    due = time.monotonic() + self.interval
        finally:
            if listener is not None:
                listener.close()


_REFRESHERS: dict[Path, CatalogRefresher] = {}
_LOCK = threading.Lock()


def start_refresher(
    catalog: Catalog, *, manifest: RunManifest | None, interval: float
) -> CatalogRefresher:
    """The process's refresher for this catalogue file, started once."""
    with _LOCK:
        found = _REFRESHERS.get(catalog.path)
        if found is None:
            found = _REFRESHERS[catalog.path] = CatalogRefresher(
                catalog, manifest=manifest, interval=interval
            ).start()
        return found


def stop_refreshers() -> None:
    """Stop every refresher of the process (tests, shutdown)."""
    with _LOCK:
        refreshers = list(_REFRESHERS.values())
        _REFRESHERS.clear()
    for refresher in refreshers:
        refresher.stop()
