"""The run-store contract on every backend (WP22; plan sections 6.1 P6 and 12).

Parametrised over the local folder, an in-process bucket and a real one (`objectstore` marker). A
second `RunStore` over the same bucket with another root is a second replica with its own
mirror. The run is the invented TERM output of `conftest.engine_output`: aggregate reserves
100.0 at step 0 and 90.5 at step 1, so a catalogue query summing them returns 190.5.
"""

from __future__ import annotations

import shutil
import threading
from pathlib import Path

import obstore
import pytest

from avk_agents.catalog.duckdb_catalog import Catalog, CatalogError
from avk_agents.catalog.ingest import ingest_run
from avk_agents.catalog.object_store import RUNS, Bucket
from avk_agents.catalog.remote_runs import RemoteRuns
from avk_agents.catalog.run_store import RunStore, RunStoreConflict, RunStoreError

from .conftest import FAKE_BUILD, Backend, engine_output, staged_copy


def reserves(catalog: Catalog, run_id: str) -> float:
    view = catalog.view(run_id, "TERM_Base_aggregate_output")
    frame = catalog.query(f'SELECT sum(cashflows_gross_reserve_reserving) AS total FROM "{view}"')
    return float(frame["total"][0])


def test_a_run_without_its_commit_marker_does_not_exist(
    backend: Backend, tmp_path: Path, output: Path
) -> None:
    staged, ref = staged_copy(tmp_path, output)
    writer = backend.store(tmp_path / "writer")
    marker = staged / "run_ref.json"
    if backend.bucket is None:
        # An interrupted local commit: the folder without its marker (a commit renames the
        # complete folder into place, so this only arises by hand).
        partial = writer.run_dir(ref.run_id)
        shutil.copytree(staged, partial)
        (partial / "run_ref.json").unlink()
        reader = writer
    else:
        # An interrupted upload: every object but the marker.
        for path in sorted(p for p in staged.rglob("*") if p.is_file() and p != marker):
            relative = path.relative_to(staged).as_posix()
            assert backend.bucket.create(f"{RUNS}/{ref.run_id}/{relative}", path)
        reader = backend.store(tmp_path / "reader")
    assert not reader.exists(ref.run_id)
    assert reader.run_ids() == [] and reader.sync() == []
    with pytest.raises(RunStoreError, match="unknown run"):
        reader.ref(ref.run_id)
    catalog = Catalog(reader)
    assert catalog.refresh() == []
    # The commit marker makes the run visible, complete.
    if backend.bucket is None:
        shutil.copyfile(marker, reader.run_dir(ref.run_id) / "run_ref.json")
    else:
        assert backend.bucket.create(f"{RUNS}/{ref.run_id}/run_ref.json", marker)
    assert reader.exists(ref.run_id) and reader.ref(ref.run_id) == ref
    assert reader.verify(ref.run_id) == []


def test_ingesting_the_same_run_again_is_a_no_op(
    backend: Backend, tmp_path: Path, output: Path
) -> None:
    store = backend.store(tmp_path / "store")
    first = ingest_run(store, output, FAKE_BUILD, purpose="contract test")
    again = ingest_run(store, output, FAKE_BUILD, purpose="contract test")
    assert again == first
    # The same digests committed a second time, as by a retried ingest: no-op, nothing changes.
    staged, ref = staged_copy(tmp_path, output)
    assert ref.run_id == first.run_id
    assert store.commit(staged, ref.run_id) is False
    assert store.run_ids() == [first.run_id] and store.verify(first.run_id) == []
    if backend.bucket is not None:
        replica = Catalog(backend.store(tmp_path / "replica"))
        assert replica.refresh() == [first.run_id]
        assert replica.store.ref(first.run_id) == first
        assert reserves(replica, first.run_id) == 190.5  # 100.0 + 90.5


def test_a_changed_payload_under_a_stored_run_id_is_refused(
    backend: Backend, tmp_path: Path, output: Path
) -> None:
    store = backend.store(tmp_path / "store")
    stored = ingest_run(store, output, FAKE_BUILD, purpose="contract test")
    other = engine_output(tmp_path / "run-b", seriatim=(41.0, 60.0))
    staged, ref = staged_copy(tmp_path, other)
    assert ref.run_id == stored.run_id  # same computation id, different stored files
    with pytest.raises(RunStoreConflict, match="already stored with other content"):
        store.commit(staged, ref.run_id)
    assert store.verify(stored.run_id) == []
    if backend.bucket is not None:
        # Another replica sees only the first payload.
        replica = backend.store(tmp_path / "replica")
        assert replica.files(stored.run_id) == store.files(stored.run_id)
        with pytest.raises(RunStoreConflict):
            replica.commit(staged, ref.run_id)


class FlakyBucket(Bucket):
    """Corrupts the first download of each key that ends with `suffix`."""

    def __init__(self, inner: Bucket, suffix: str) -> None:
        super().__init__(inner.store, inner.description)
        self.suffix = suffix
        self.spoiled: set[str] = set()

    def download(self, key: str, target: Path) -> str | None:
        digest = super().download(key, target)
        if key.endswith(self.suffix) and key not in self.spoiled:
            self.spoiled.add(key)
            target.write_bytes(target.read_bytes() + b"\0")
            return "0" * 64
        return digest


def test_every_fetched_file_is_verified_against_its_digest(
    backend: Backend, tmp_path: Path, output: Path
) -> None:
    writer = backend.store(tmp_path / "writer")
    ref = ingest_run(writer, output, FAKE_BUILD, purpose="contract test")
    table = writer.table(ref.run_id, "TERM_Base_aggregate_output").parquet
    if backend.bucket is None:
        # The local store is its own copy: a changed table fails verification and is not
        # registered in the catalogue.
        path = writer.run_dir(ref.run_id) / table
        path.write_bytes(path.read_bytes() + b"\0")
        assert writer.verify(ref.run_id) == [f"{table} changed or missing"]
        with pytest.raises(CatalogError, match="verification"):
            Catalog(writer).register(ref.run_id)
        return
    # A corrupted download is retried; the second, intact download is accepted.
    flaky = FlakyBucket(backend.bucket, table)
    reader = RunStore(tmp_path / "reader", RemoteRuns(flaky))
    assert reader.exists(ref.run_id) and flaky.spoiled
    assert reader.verify(ref.run_id) == []
    # A stored object that no longer matches files.json is refused on every attempt and the run
    # stays invisible (the bucket keeps the original version under object lock; an overwrite
    # only adds a version).
    key = f"{RUNS}/{ref.run_id}/{table}"
    obstore.put(backend.bucket.store, key, b"not the stored table")
    other = backend.store(tmp_path / "other")
    with pytest.raises(RunStoreError, match="failed verification on each of 3 downloads"):
        other.exists(ref.run_id)
    assert other.run_ids() == []
    assert not (other.root / ".staging").exists() or not any((other.root / ".staging").iterdir())
    assert RemoteRuns(backend.bucket).verify(ref.run_id) == [
        f"{ref.run_id}/{table} changed or missing"
    ]


def test_a_mirror_is_a_cache_deleting_it_is_safe(
    bucket_backend: Backend, tmp_path: Path, output: Path
) -> None:
    writer = bucket_backend.store(tmp_path / "writer")
    ref = ingest_run(writer, output, FAKE_BUILD, purpose="contract test")
    root = tmp_path / "replica" / "runstore"
    catalog = Catalog(bucket_backend.store(root))
    assert catalog.refresh() == [ref.run_id]
    assert reserves(catalog, ref.run_id) == 190.5
    shutil.rmtree(root)  # mirror, catalogue and all
    fresh = Catalog(bucket_backend.store(root))
    with pytest.raises(CatalogError, match="has not been built"):
        fresh.query("SELECT 1")
    fresh.ensure(ref.run_id)  # a tool naming the run refetches and re-registers it
    assert fresh.store.verify(ref.run_id) == []
    assert reserves(fresh, ref.run_id) == 190.5


def test_two_workers_ingesting_the_same_run_commit_it_once(
    backend: Backend, tmp_path: Path, output: Path
) -> None:
    # Both workers pass the "already stored?" check before either commits: a barrier holds
    # each commit until both have staged the run.
    barrier = threading.Barrier(2, timeout=30)
    outcomes: list[bool] = []
    results = []
    errors: list[BaseException] = []

    class Racing(RunStore):
        def commit(self, staged: Path, run_id: str) -> bool:
            barrier.wait()
            outcome = super().commit(staged, run_id)
            outcomes.append(outcome)
            return outcome

    def store(name: str) -> RunStore:
        root = tmp_path / ("shared" if backend.bucket is None else name)
        remote = RemoteRuns(backend.bucket) if backend.bucket is not None else None
        return Racing(root, remote)

    def work(name: str) -> None:
        try:
            results.append(ingest_run(store(name), output, FAKE_BUILD, purpose="contract test"))
        except BaseException as error:
            errors.append(error)

    threads = [threading.Thread(target=work, args=(n,)) for n in ("worker-a", "worker-b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert errors == []
    assert sorted(outcomes) == [False, True]  # exactly one commit, the other a no-op
    assert len(results) == 2 and results[0] == results[1]
    run_id = results[0].run_id
    if backend.bucket is not None:
        assert backend.bucket.keys(f"{RUNS}/{run_id}").count(f"{RUNS}/{run_id}/run_ref.json") == 1
        replica = backend.store(tmp_path / "replica")
        assert replica.sync() == [run_id] and replica.verify(run_id) == []
