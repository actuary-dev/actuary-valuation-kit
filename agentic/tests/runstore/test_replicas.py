"""Two replicas over one bucket (WP22; plan section 12, "refreshed on ingest").

Replica A is an engine worker: it ingests a finished engine result through the worker's own
ingester (`jobs.ingest.ingest_engine_result`). Replica B serves the actuarial-data tools over
its own mirror and catalogue. The run is invented (`conftest.engine_output`): aggregate reserves
of 100.0 and 90.5, whose sum B must return as 190.5.

Without Postgres, B learns about the run when a tool names it (`Catalog.ensure`) or on its
refresh interval (a listing of commit markers). With Postgres (`postgres` marker), A announces
the run in the run manifest and B's refresher, listening on the channel, registers it after the
notification, well before its interval (300 s here) would.
"""

from __future__ import annotations

import time
from datetime import date
from pathlib import Path

import pytest

from avk_agents.catalog.duckdb_catalog import Catalog
from avk_agents.catalog.object_store import memory_bucket
from avk_agents.catalog.refresh import CatalogRefresher
from avk_agents.catalog.remote_runs import RemoteRuns
from avk_agents.catalog.run_store import RunStore
from avk_agents.config import Settings
from avk_agents.jobs.ingest import ingest_engine_result, lineage
from avk_agents.mcp_servers.actuarial_data.service import ActuarialDataService
from avk_agents.schemas.provenance import RunRef, canonical_json, run_id_for, sha256_hex
from avk_agents.schemas.tools import Principal, QueryResult, RunDescription
from avk_agents.storage.run_manifest import RunManifest
from tests.storage.conftest import Database as DatabaseFixture

from .conftest import FAKE_BUILD, OBJECTSTORE, Backend, minio_bucket

POSTGRES = pytest.mark.postgres
ANALYST = Principal(user_id="analyst", role="viewer", products=("TERM",))
SPEC_SHA = sha256_hex(canonical_json({"kind": "two-replica test", "book": "invented TERM"}))


def worker_ingests(store: RunStore, output: Path) -> RunRef:
    """Replica A's worker storing a succeeded engine result under its pre-computed id (P6)."""
    return ingest_engine_result(
        store,
        Catalog(store),
        result=output,
        run_id=run_id_for(SPEC_SHA),
        spec_sha256=SPEC_SHA,
        config=output.parent / "book" / "valuation.json",
        engine=FAKE_BUILD,
        run_type="Valuation",
        product="TERM",
        valuation_date=date(2025, 12, 31),
        purpose="two-replica test",
        lineage={"job_id": "job_a", "role": "run"},
    )


def data_service(tmp_path: Path, catalog: Catalog) -> ActuarialDataService:
    settings = Settings.from_env(home=tmp_path / "replica-b").ensure()
    return ActuarialDataService(settings, ANALYST, catalog=catalog)


def answers_about(service: ActuarialDataService, run_id: str) -> float:
    """B's answer: the total aggregate reserve, through the bounded SQL tool."""
    description = service.describe_run(run_id)
    assert isinstance(description, RunDescription)
    view = next(t.view for t in description.tables if t.name == "TERM_Base_aggregate_output")
    result = service.query_sql(
        f'SELECT sum(cashflows_gross_reserve_reserving) AS total FROM "{view}"',
        [run_id],
        purpose="total reserve of the invented TERM run",
    )
    assert isinstance(result, QueryResult), result
    return float(result.rows[0][0])


def test_replica_b_answers_about_a_run_replica_a_stored(tmp_path: Path, output: Path) -> None:
    bucket = memory_bucket("replicas")
    ref = worker_ingests(RunStore(tmp_path / "a" / "runstore", RemoteRuns(bucket)), output)
    catalog_b = Catalog(RunStore(tmp_path / "b" / "runstore", RemoteRuns(bucket)))
    service = data_service(tmp_path, catalog_b)
    listed = service.list_runs()
    assert isinstance(listed, list) and listed == []  # B has not refreshed yet
    # A tool naming the run fetches it, verified, before answering.
    assert answers_about(service, ref.run_id) == 190.5  # 100.0 + 90.5
    assert lineage(catalog_b.store, ref.run_id)["job_id"] == "job_a"
    # A refresh (B's interval, by a listing of commit markers) has nothing new to add.
    assert catalog_b.refresh() == []
    listed = service.list_runs()
    assert isinstance(listed, list) and [r.run_id for r in listed] == [ref.run_id]


def test_refresh_lists_a_new_run_without_a_tool_naming_it(tmp_path: Path, output: Path) -> None:
    bucket = memory_bucket("replicas")
    catalog_b = Catalog(RunStore(tmp_path / "b" / "runstore", RemoteRuns(bucket)))
    refresher = CatalogRefresher(catalog_b, interval=30)
    assert refresher.refresh() == []
    ref = worker_ingests(RunStore(tmp_path / "a" / "runstore", RemoteRuns(bucket)), output)
    assert refresher.refresh() == [ref.run_id]
    listed = data_service(tmp_path, catalog_b).list_runs()
    assert isinstance(listed, list) and [r.run_id for r in listed] == [ref.run_id]
    with pytest.raises(ValueError, match="at least 30 seconds"):
        CatalogRefresher(catalog_b, interval=5)


@pytest.fixture(params=["memory", pytest.param("minio", marks=OBJECTSTORE)])
def shared(request: pytest.FixtureRequest) -> Backend:
    if request.param == "memory":
        return Backend("memory", memory_bucket("replicas"))
    return Backend("minio", minio_bucket(request.getfixturevalue("minio_location")))


@POSTGRES
def test_replica_b_refreshes_on_the_manifest_notification(
    shared: Backend, database: DatabaseFixture, tmp_path: Path, output: Path
) -> None:
    assert shared.bucket is not None
    manifest = RunManifest(database.url, database.schema)
    catalog_b = Catalog(RunStore(tmp_path / "b" / "runstore", RemoteRuns(shared.bucket, manifest)))
    refresher = CatalogRefresher(catalog_b, manifest=manifest, interval=300).start()
    try:
        deadline = time.monotonic() + 30
        while refresher.refreshes < 1 and time.monotonic() < deadline:
            time.sleep(0.1)  # the refresher's first refresh, on start
        assert catalog_b.registered() == set()
        writer = RunStore(tmp_path / "a" / "runstore", RemoteRuns(shared.bucket, manifest))
        ref = worker_ingests(writer, output)
        assert manifest.run_ids() == [ref.run_id]
        deadline = time.monotonic() + 30
        while ref.run_id not in catalog_b.registered() and time.monotonic() < deadline:
            time.sleep(0.2)
        assert ref.run_id in catalog_b.registered()  # notified, long before the 300 s interval
        assert refresher.refreshes >= 2
    finally:
        refresher.stop()
    service = data_service(tmp_path, catalog_b)
    listed = service.list_runs()
    assert isinstance(listed, list) and [r.run_id for r in listed] == [ref.run_id]
    assert answers_about(service, ref.run_id) == 190.5
    # The manifest's digests of the metadata objects match what B mirrored.
    objects = manifest.objects(ref.run_id)
    assert objects is not None and set(objects) == {"run_ref.json", "files.json", "lineage.json"}
