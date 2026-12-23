"""Resource bounds and byte equality for sharded valuation."""

import errno
import os
import shutil
from collections import Counter
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from avk.api import JobError, cancel_job, combine_job, split_job, submit_job, work_job
from avk.model.emit.common import BLOCK
from avk.model.executor import PathTile
from avk.runs.jobs import shards
from avk.runs.jobs.store import Job

from .test_job_shards import path_run, same_results


@pytest.fixture(scope="module")
def reference(tmp_path_factory):
    store = tmp_path_factory.mktemp("jobs")
    file = path_run(tmp_path_factory.mktemp("paths"), BLOCK + 1, 3)
    one = submit_job(file, store=store)
    assert one.state == "succeeded", one.error
    return file, store, one.job_id


def _finished(file, store, blocks=2, paths=None):
    split = split_job(file, store=store, blocks_per_shard=blocks, paths_per_shard=paths)
    assert work_job(split.job_id, store=store).complete
    return Job(store, split.job_id)


@pytest.fixture(scope="module")
def contributions(reference):
    file, store, _ = reference
    return _finished(file, store, 1, 1)


@pytest.fixture
def unpublished(contributions, tmp_path):
    job = Job(tmp_path, contributions.id)
    shutil.copytree(contributions.folder, job.folder)
    return job


def test_plan_check_does_not_allocate_path_by_block_grid(contributions, monkeypatch):
    plan = shards.read_plan(contributions)
    zeros = np.zeros

    def bounded(shape, *args, **kwargs):
        assert shape != (3, 2)
        return zeros(shape, *args, **kwargs)

    monkeypatch.setattr(np, "zeros", bounded)
    assert shards.check_plan(plan) == []


def test_contribution_handles_and_hashes(reference, unpublished, monkeypatch):
    _, store, one = reference
    job = unpublished
    original = Job(store, one)
    shutil.copytree(original.folder, Job(job.store, one).folder)
    store = job.store
    handles = []
    peak = 0
    hashed = Counter()
    original_open = Path.open
    digest = shards.digest

    def track(path, *args, **kwargs):
        nonlocal peak
        stream = original_open(path, *args, **kwargs)
        if path.suffix == ".npy" and path.parent.name == "result":
            handles.append(stream)
            peak = max(peak, sum(not handle.closed for handle in handles))
        return stream

    def count(path):
        if path.suffix == ".npy":
            hashed[path] += 1
        return digest(path)

    monkeypatch.setattr(Path, "open", track)
    monkeypatch.setattr(shards, "open", track, raising=False)
    monkeypatch.setattr(shards, "digest", count)
    status = combine_job(job.id, store=store)
    assert status.state == "succeeded", status.error
    assert all(handle.closed for handle in handles)
    assert len(hashed) == 12 and set(hashed.values()) == {1}
    assert 0 < peak <= shards.OPEN_FILES <= 16
    same_results(store, one, job.id)


@pytest.fixture(scope="module")
def whole_files(reference):
    file, store, _ = reference
    job = _finished(file, store)
    folder = shards.Shard(job, "s0001").result
    return {name: (folder / name).read_bytes() for name in (shards.PARTIALS, shards.SLICES)}


@pytest.mark.parametrize("tile,limit", [(1, 8), (2, None), (None, 2**34)])
@pytest.mark.parametrize("memory", [0, 2**34])
def test_worker_and_combine_bytes(reference, whole_files, monkeypatch, tile, limit, memory):
    file, store, one = reference
    calls = []
    product = shards._Worker.product

    def tiled(self, layout, projector, digester):
        def project(paths, *args):
            calls.append((paths.start, paths.stop))
            return projector(paths, *args)

        return product(self, replace(layout, path_tile=tile), project, digester)

    monkeypatch.setattr(shards._Worker, "product", tiled)
    job = _finished(file, store)
    step = tile or 3
    assert calls == [(i, min(3, i + step)) for i in range(0, 3, step)]
    folder = shards.Shard(job, "s0001").result
    for name, content in whole_files.items():
        assert (folder / name).read_bytes() == content

    sizes = Counter()

    class Reader:
        def __init__(self, *args, **kwargs):
            self.stream = open(*args, **kwargs)

        def __getattr__(self, name):
            return getattr(self.stream, name)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.stream.close()

        def readinto(self, buffer):
            sizes[memoryview(buffer).nbytes] += 1
            return self.stream.readinto(buffer)

    if limit is not None:
        monkeypatch.setattr(shards, "READ_BYTES", limit, raising=False)
    monkeypatch.setattr(shards, "SLICE_MEMORY", memory, raising=False)
    monkeypatch.setattr(shards, "open", Reader, raising=False)
    status = combine_job(job.id, store=store)
    assert status.state == "succeeded", status.error
    assert sizes and max(sizes) <= shards.READ_BYTES
    expected = sum(np.load(folder / name).nbytes for name in whole_files)
    assert sum(n * count for n, count in sizes.items()) == expected
    if limit != 8:
        assert np.load(folder / shards.PARTIALS).nbytes in sizes
    same_results(store, one, job.id)


@pytest.fixture(scope="module")
def synthetic_book(tmp_path_factory):
    return path_run(tmp_path_factory.mktemp("synthetic"), 4 * BLOCK + 1, 3)


@pytest.mark.parametrize("blocks,paths", [(1, 2), (2, 3), (3, 1), (5, 3)])
def test_each_path_adds_individual_blocks(synthetic_book, tmp_path, monkeypatch, blocks, paths):
    values = np.array([1e16, 1.0, -1e16, 1e-8, -1e-12])[:, None] * [1.0, -1.0, 0.5]
    product = shards._Worker.product
    layouts = []

    def synthetic(self, layout, projector, digester):
        layouts.append(layout)

        def project(tile, first, stop, on_block):
            shape = (tile.size, len(layout.aggregate), layout.months)
            for block in range(first, stop):
                partial = values[block, tile.start : tile.stop, None, None]
                on_block(block, np.broadcast_to(partial, shape))
            policies = min(layout.policies, stop * BLOCK) - first * BLOCK
            return np.zeros((tile.size, len(layout.slices), policies))

        return product(self, layout, project, digester)

    monkeypatch.setattr(shards._Worker, "product", synthetic)
    job = _finished(synthetic_book, tmp_path, blocks, paths)
    expected = np.zeros(3)
    for path in range(3):
        for block in range(5):
            expected[path] += values[block, path]
    monkeypatch.setattr(shards, "SLICE_MEMORY", 0, raising=False)
    with shards.combining(job) as combiner:
        for tile in (PathTile(0, 0, 2), PathTile(1, 2, 3)):
            projection = combiner.projection(layouts[0], tile)
            want = expected[tile.start : tile.stop, None, None]
            assert (
                projection.aggregate.tobytes()
                == np.broadcast_to(want, projection.aggregate.shape).tobytes()
            )
            assert not projection.slices.any()
            assert not projection.slices.flags.owndata


def test_changed_after_ready(unpublished):
    job = unpublished
    verified = shards.ready(job)
    path = shards.Shard(job, "s0001").result / shards.PARTIALS
    before = path.stat()
    data = bytearray(path.read_bytes())
    data[-1] ^= 1
    path.write_bytes(data)
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns + 2_000_000_000))
    with pytest.raises(JobError, match="partials.npy has changed"):
        with shards.combining(job, verified):
            pytest.fail("accepted a changed file")


def test_cancel_stops_before_next_source(unpublished, monkeypatch):
    job = unpublished
    store = job.store
    read = shards._Combiner._read
    sources = set()

    def cancelling(self, stream, *args):
        result = read(self, stream, *args)
        if not sources:
            cancel_job(job.id, store=store)
        sources.add(Path(stream.name).parent)
        return result

    monkeypatch.setattr(shards._Combiner, "_read", cancelling)
    assert combine_job(job.id, store=store).state == "cancelled"
    assert len(sources) == 1
    assert not job.result.exists()


def _full(*args, **kwargs):
    raise OSError(errno.ENOSPC, "disk full", "private-location")


def test_contribution_write_failure_can_retry(book, tmp_path, monkeypatch):
    job = Job(tmp_path, split_job(book, store=tmp_path).job_id)
    with monkeypatch.context() as patch:
        patch.setattr(shards, "_header", _full)
        with pytest.raises(JobError, match="contribution.*space") as failed:
            work_job(job.id, store=tmp_path)
    assert "private-location" not in str(failed.value)
    assert job.status().state == "queued"
    assert not shards.Shard(job, "s0001").result.exists()
    done = work_job(job.id, store=tmp_path)
    assert done.complete
    assert [a.state for a in done.shards[0].attempts] == ["failed", "succeeded"]


def test_scratch_failure_does_not_publish(unpublished, monkeypatch):
    from avk.runs import scratch

    job = unpublished
    monkeypatch.setattr(shards, "SLICE_MEMORY", 0)
    monkeypatch.setattr(scratch, "TemporaryFile", _full)
    status = combine_job(job.id, store=job.store)
    assert status.state == "failed"
    assert "scratch" in status.error and "space" in status.error
    assert "private-location" not in status.error
    assert not job.result.exists()


def test_scratch_reuses_storage_and_releases_live_views():
    from avk.runs.scratch import ScratchArray

    with ScratchArray(0) as scratch:
        first = scratch.allocate((2, 3))
        assert first.dtype == np.float64 and not first.flags.owndata
        first.fill(4)
        scratch.drop_pages()
        assert np.all(first == 4)
        second = scratch.allocate((3, 1))
        assert np.shares_memory(first, second)
        second.fill(5)
        view = second[:, 0]
        del first, second
        bigger = scratch.allocate((3, 4))
        bigger.fill(7)
        scratch.release()
    scratch.close()
    assert np.all(view == 5) and np.all(bigger == 7)


def test_scratch_memory_threshold_and_empty():
    from avk.runs.scratch import ScratchArray

    with ScratchArray(16) as scratch:
        assert scratch.allocate((2,)).flags.owndata
        assert not scratch.allocate((3,)).flags.owndata
        assert scratch.allocate((2, 0, 8)).shape == (2, 0, 8)
