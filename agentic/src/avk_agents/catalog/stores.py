"""The run store, catalogue, artefacts and run specs a process should use (WP22; plan 12).

Use these factories, never the constructors, in runtime code. With `AVK_AGENTS_OBJECT_STORE_URL`
unset they return today's workspace stores, unchanged. Set, they return the same classes over
the bucket, each with this replica's mirror under its own home: the run store mirrors
`runstore/`, the artefact store `artefacts/`, the spec store `run-specs/`. With
`AVK_AGENTS_DATABASE_URL` also set, committed runs are announced in the Postgres run manifest,
and `open_catalog` starts the process's refresher, which listens for those announcements.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from avk_agents.config import Settings

from .artefacts import ArtefactStore
from .duckdb_catalog import Catalog
from .object_store import open_bucket
from .run_specs import RunSpecStore
from .run_store import RunStore

if TYPE_CHECKING:
    from avk_agents.storage.run_manifest import RunManifest


def open_manifest(settings: Settings) -> RunManifest | None:
    """The run manifest, when both the bucket and the database are configured."""
    if not (settings.object_store_url and settings.database_url):
        return None
    from avk_agents.storage.run_manifest import RunManifest

    return RunManifest(settings.database_url)


def open_run_store(settings: Settings) -> RunStore:
    bucket = open_bucket(settings)
    if bucket is None:
        return RunStore(settings.runstore)
    from .remote_runs import RemoteRuns

    return RunStore(settings.runstore, RemoteRuns(bucket, open_manifest(settings)))


def open_catalog(
    settings: Settings, store: RunStore | None = None, *, refresh: bool = True
) -> Catalog:
    """The catalogue over this replica's run store; with a bucket and `refresh`, the process's
    refresher is started once (`catalog.refresh`)."""
    catalog = Catalog(store or open_run_store(settings))
    if refresh and catalog.store.remote is not None:
        from .refresh import start_refresher

        start_refresher(
            catalog,
            manifest=catalog.store.remote.manifest,
            interval=settings.object_store_refresh_seconds,
        )
    return catalog


def open_artefact_store(settings: Settings) -> ArtefactStore:
    return ArtefactStore(settings.artefacts, open_bucket(settings))


def open_spec_store(settings: Settings) -> RunSpecStore:
    return RunSpecStore(settings.home / "run-specs", open_bucket(settings))
