"""Sharded jobs: split one Valuation into aligned block and path ranges, compute the shards
in any order and in several processes, recover lost and deleted shards, refuse missing,
overlapping, conflicting and mixed-environment contributions, and combine into the bytes of
the one-process job."""

import json
import random
import shutil
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from avk.api import (
    JobError,
    cancel_job,
    check,
    combine_job,
    job_result,
    job_shards,
    job_status,
    resume_job,
    split_job,
    submit_job,
    work_job,
)
from avk.cli import main
from avk.demo.generate import generate
from avk.esg.library import write_parquet
from avk.runs.jobs import shards
from avk.runs.jobs.records import Claim, Qualification, ShardRange
from avk.runs.jobs.store import Job, job_ids, read, store_folder

SUMMARY = {"Percentiles": [0.9, 0.5], "CTE_Levels": [0.75], "Tail": "upper"}


def path_run(folder: Path, policies: int, paths: int, *, streamed: bool = False) -> Path:
    """A TERM valuation of `policies` over `paths` supplied rate paths with a scenario
    summary; with `streamed`, the policy book is a Parquet file read in chunks."""
    file = generate(folder, "TERM", policies, 209)
    config = json.loads(file.read_text())
    config["Projection_Term"] = 3
    file.write_text(json.dumps(config))
    base = check(file).scenarios
    assert base is not None
    variables = {name: np.repeat(values, paths, axis=0) for name, values in base.variables.items()}
    for path in range(1, paths):
        variables["roi"][path, 1:] *= 1 + 0.25 * path
    path_set = replace(
        base,
        variables=variables,
        ids=tuple(str(10 + path) for path in range(paths)),
        weights=np.full(paths, 1 / paths),
        measure="real_world",
        seeds=tuple(range(paths)),
    )
    source = write_parquet(path_set, folder / "paths.parquet")
    config["Inputs"]["Scenarios"] = {
        "Source": "parquet",
        "Path": str(source),
        "Settings": {"Measure": "real_world"},
    }
    config["Scenario_Summary"] = SUMMARY
    if streamed:
        location = next(v for k, v in config["Inputs"]["Replace"].items() if "polic" in k)
        book = Path(location["Path"])
        target = book.with_suffix(".parquet")
        pl.read_csv(book, infer_schema_length=None).write_parquet(target, row_group_size=300)
        location.update(Path=str(target), Source="parquet")
        config["Batch_Size"] = 1024
    file.write_text(json.dumps(config))
    return file


def same_results(store: Path, one: str, sharded: str) -> None:
    """The sharded job published exactly the one-process job's files, byte for byte."""
    left, right = job_result(one, store=store), job_result(sharded, store=store)
    assert left.names == right.names
    for entry in left.manifest.results:
        other = right.entry(entry.name)
        assert (entry.csv, entry.parquet) == (other.csv, other.parquet), entry.name
        for name in (entry.csv.file, entry.parquet.file):
            assert (left.folder / name).read_bytes() == (right.folder / name).read_bytes()


def states(job_id: str, store: Path) -> dict[str, str]:
    return {shard.shard_id: shard.state for shard in job_shards(job_id, store=store).shards}


@pytest.fixture(scope="module")
def paths_book(tmp_path_factory) -> Path:
    """2,100 TERM policies (three blocks, the last partial) over three paths."""
    return path_run(tmp_path_factory.mktemp("paths"), 2100, 3)


@pytest.fixture(scope="module")
def one_process(paths_book, tmp_path_factory) -> tuple[Path, str]:
    """The one-process job of `paths_book`, in a store the tests share."""
    store = tmp_path_factory.mktemp("store")
    status = submit_job(paths_book, store=store)
    assert status.state == "succeeded", status.error
    return store, status.job_id


def test_split_cuts_aligned_ranges_and_waits_for_every_shard(paths_book, one_process):
    store, _ = one_process
    split = split_job(paths_book, store=store, blocks_per_shard=2, paths_per_shard=2)
    job = Job(store_folder(store), split.job_id)
    plan = shards.read_plan(job)
    assert plan is not None and shards.check_plan(plan) == []
    assert [(s.shard_id, s.paths, s.blocks, s.policies, s.path_ids) for s in plan.shards] == [
        ("s0001", (0, 2), (0, 2), (0, 2048), ("10", "11")),
        ("s0002", (0, 2), (2, 3), (2048, 2100), ("10", "11")),
        ("s0003", (2, 3), (0, 2), (0, 2048), ("12", "12")),
        ("s0004", (2, 3), (2, 3), (2048, 2100), ("12", "12")),
    ]
    product = plan.products["TERM"]
    assert (product.policies, product.paths, product.blocks, product.months) == (2100, 3, 3, 36)
    assert {"run_file", "Scenarios"} <= set(plan.inputs)
    assert product.ratios  # book ratios are recombined from numerators and denominators
    assert set(states(split.job_id, store).values()) == {"pending"}
    # Nothing is combined, or even attempted, while shards are missing.
    with pytest.raises(JobError, match="s0001 .* has no result yet"):
        combine_job(split.job_id, store=store)
    with pytest.raises(JobError, match="has no result yet"):
        resume_job(split.job_id, store=store)
    status = job_status(split.job_id, store=store)
    assert status.state == "queued" and status.attempts == ()


def test_shuffled_completion_reproduces_the_one_process_bytes(paths_book, one_process):
    store, one = one_process
    split = split_job(paths_book, store=store, blocks_per_shard=2, paths_per_shard=2)
    order = [shard.shard_id for shard in split.shards]
    random.Random(7).shuffle(order)
    assert order != sorted(order)
    for shard_id in order:  # one worker run per shard, in shuffled order
        work_job(split.job_id, store=store, shards=[shard_id])
    assert set(states(split.job_id, store).values()) == {"succeeded"}
    assert work_job(split.job_id, store=store).complete  # a second pass changes nothing
    combined = combine_job(split.job_id, store=store)
    assert combined.state == "succeeded", combined.error
    same_results(store, one, split.job_id)
    summary = job_result(split.job_id, store=store).manifest.shards
    assert summary is not None and summary.shards == 4 and not summary.qualified
    assert 0 < summary.bytes_read <= summary.contribution_bytes
    # Idempotent: combining a finished job returns its outcome.
    again = combine_job(split.job_id, store=store)
    assert [(a.attempt_id, a.state) for a in again.attempts] == [("a001", "succeeded")]


def test_streamed_book_shards_match_the_one_process_bytes(tmp_path):
    file = path_run(tmp_path / "book", 2100, 2, streamed=True)
    store = tmp_path / "store"
    one = submit_job(file, store=store)
    assert one.state == "succeeded", one.error
    split = split_job(file, store=store, blocks_per_shard=1, paths_per_shard=1)
    assert len(split.shards) == 6
    work_job(split.job_id, store=store, shards=["s0006", "s0002", "s0004"])
    work_job(split.job_id, store=store)
    assert combine_job(split.job_id, store=store).state == "succeeded"
    same_results(store, one.job_id, split.job_id)


def test_deleted_and_changed_results_are_restored_only_from_identical_bytes(
    paths_book, one_process
):
    store, one = one_process
    split = split_job(paths_book, store=store, blocks_per_shard=2)
    job = Job(store_folder(store), split.job_id)
    work_job(split.job_id, store=store)
    first = shards.Shard(job, "s0001")
    shutil.rmtree(first.result)  # a deleted shard
    assert states(split.job_id, store)["s0001"] == "lost"
    with pytest.raises(JobError, match="s0001: its result is missing"):
        combine_job(split.job_id, store=store)
    partials = shards.Shard(job, "s0002").result / shards.PARTIALS
    content = bytearray(partials.read_bytes())
    content[-1] ^= 1  # a changed shard of the same size
    partials.write_bytes(bytes(content))
    with pytest.raises(JobError, match=r"s0002: its partials\.npy has changed"):
        combine_job(split.job_id, store=store)
    assert job_status(split.job_id, store=store).attempts == ()
    shutil.rmtree(shards.Shard(job, "s0002").result)
    work_job(split.job_id, store=store)  # recomputes both; keeps byte-identical duplicates
    restored = job_shards(split.job_id, store=store)
    assert restored.complete
    for shard in restored.shards:
        assert [(a.attempt_id, a.state) for a in shard.attempts] == [
            ("a001", "succeeded"),
            ("a002", "superseded"),
        ]
    outcome = first.outcome()
    assert outcome is not None and outcome.attempt_id == "a001"  # the committed record stays
    log = job.log_path.read_text(encoding="utf-8")
    assert "shard s0001 attempt a002 is a byte-identical duplicate of attempt a001" in log
    assert "shard s0002 result restored from attempt a002" in log
    assert combine_job(split.job_id, store=store).state == "succeeded"
    same_results(store, one, split.job_id)


def test_a_duplicate_with_other_bytes_is_a_conflict(paths_book, one_process, monkeypatch):
    store, _ = one_process
    split = split_job(paths_book, store=store, blocks_per_shard=2)
    job = Job(store_folder(store), split.job_id)
    work_job(split.job_id, store=store)
    shutil.rmtree(shards.Shard(job, "s0002").result)
    real_save = np.save

    def drifted(file, array, *args, **kwargs):  # a worker whose slices differ in a last bit
        return real_save(file, np.nextafter(array, np.inf), *args, **kwargs)

    monkeypatch.setattr(np, "save", drifted)
    work_job(split.job_id, store=store, shards=["s0002"])
    monkeypatch.setattr(np, "save", real_save)
    current = job_shards(split.job_id, store=store)
    assert {s.shard_id: s.state for s in current.shards} == {
        "s0001": "succeeded",
        "s0002": "conflict",
    }
    assert not shards.Shard(job, "s0002").result.exists()  # never published
    with pytest.raises(JobError, match=r"s0002: attempt a002 computed different slices\.npy"):
        combine_job(split.job_id, store=store)
    assert job_status(split.job_id, store=store).state == "queued"


def test_misplaced_and_foreign_contributions_are_rejected(paths_book, one_process):
    store, _ = one_process
    first = split_job(paths_book, store=store, blocks_per_shard=2)
    second = split_job(paths_book, store=store, blocks_per_shard=2)
    for split in (first, second):
        work_job(split.job_id, store=store)
    job = Job(store_folder(store), second.job_id)
    other = Job(store_folder(store), first.job_id)
    # The other job's equivalent shard: identical arrays, but another plan's record.
    target = shards.Shard(job, "s0001").result
    shutil.rmtree(target)
    shutil.copytree(shards.Shard(other, "s0001").result, target)
    with pytest.raises(JobError, match="s0001: its contribution record differs"):
        combine_job(second.job_id, store=store)
    shutil.rmtree(target)
    # A shard's result moved into another shard's place.
    shutil.copytree(shards.Shard(job, "s0002").result, target)
    with pytest.raises(JobError, match="s0001: its contribution record differs"):
        combine_job(second.job_id, store=store)


def test_plans_with_missing_or_overlapping_ranges_are_rejected(paths_book, one_process):
    store, _ = one_process
    split = split_job(paths_book, store=store, blocks_per_shard=1, paths_per_shard=3)
    plan = shards.read_plan(Job(store_folder(store), split.job_id))
    assert plan is not None
    ranges = list(plan.shards)
    gap = plan.model_copy(update={"shards": ranges[:1] + ranges[2:]})
    assert any("covered" not in p and "missing" in p for p in shards.check_plan(gap))
    wide = ranges[0].model_copy(update={"blocks": (0, 2), "policies": (0, 2048)})
    overlap = plan.model_copy(update={"shards": [wide, *ranges[1:]]})
    problems = shards.check_plan(overlap)
    assert problems == ["TERM: 3 path-block cell(s) covered more than once, first path 0 block 1"]
    unaligned = ranges[0].model_copy(update={"policies": (0, 1000)})
    assert shards.check_plan(plan.model_copy(update={"shards": [unaligned, *ranges[1:]]})) == [
        "shard s0001: its policies are not its blocks' policies"
    ]
    stray = ShardRange(
        shard_id="s0004",
        product="TERM",
        paths=(0, 4),
        path_ids=("10", "13"),
        blocks=(0, 1),
        policies=(0, 1024),
    )
    assert "shard s0004: its range lies outside TERM" in shards.check_plan(
        plan.model_copy(update={"shards": [*ranges, stray]})
    )


def test_unqualified_mixed_environments_are_rejected(
    paths_book, one_process, monkeypatch, tmp_path
):
    store, one = one_process
    split = split_job(paths_book, store=store, blocks_per_shard=2)
    work_job(split.job_id, store=store, shards=["s0001"])
    real = shards.environment

    def elsewhere(backend: str):
        return real(backend).model_copy(update={"numba": "0.0.1", "cpu": "another"})

    monkeypatch.setattr(shards, "environment", elsewhere)
    work_job(split.job_id, store=store, shards=["s0002"])
    monkeypatch.setattr(shards, "environment", real)
    with pytest.raises(JobError, match="2 different environments; a mixed combine needs"):
        combine_job(split.job_id, store=store)
    _, here = shards.describe_environment()
    there = shards.fingerprint(elsewhere("cpu"))
    partial = Qualification(environments=[here], reference="one-machine float64 run")
    (tmp_path / "partial.json").write_text(partial.model_dump_json(by_alias=True))
    with pytest.raises(JobError, match="not covered by the qualification"):
        combine_job(split.job_id, store=store, qualification=tmp_path / "partial.json")
    # The first record stays with the job; a different one is refused.
    full = Qualification(environments=[here, there], reference="one-machine float64 run")
    (tmp_path / "full.json").write_text(full.model_dump_json(by_alias=True))
    with pytest.raises(JobError, match="already holds a different qualification"):
        combine_job(split.job_id, store=store, qualification=tmp_path / "full.json")
    job = Job(store_folder(store), split.job_id)
    shards._qualification_path(job).unlink()
    combined = combine_job(split.job_id, store=store, qualification=tmp_path / "full.json")
    assert combined.state == "succeeded", combined.error
    summary = job_result(split.job_id, store=store).manifest.shards
    assert (
        summary is not None and summary.qualified and summary.environments == sorted([here, there])
    )
    same_results(store, one, split.job_id)


KILLED_WORKER = """
import sys, time
from pathlib import Path
from avk.runs.jobs import shards

def stop_before_commit(self, shard, attempt, contribution):
    Path(sys.argv[3]).write_text(attempt.id)
    time.sleep(600)

shards._Worker._commit = stop_before_commit
shards.work(sys.argv[1], store=sys.argv[2], shards=["s0002"])
"""


def test_a_killed_worker_shard_is_computed_again(paths_book, one_process, tmp_path):
    store, one = one_process
    split = split_job(paths_book, store=store, blocks_per_shard=2)
    signal = tmp_path / "ready"
    worker = subprocess.Popen(
        [sys.executable, "-c", KILLED_WORKER, split.job_id, str(store), str(signal)]
    )
    try:
        deadline = time.monotonic() + 600
        while not signal.exists():
            assert worker.poll() is None, "the worker ended before its commit"
            assert time.monotonic() < deadline, "the worker never reached its commit"
            time.sleep(0.2)
    finally:
        worker.kill()
        worker.wait()
    lost = {s.shard_id: s for s in job_shards(split.job_id, store=store).shards}["s0002"]
    assert lost.state == "abandoned" and lost.detail and "has ended" in lost.detail
    finished = work_job(split.job_id, store=store)
    assert finished.complete
    attempts = {s.shard_id: [(a.attempt_id, a.state) for a in s.attempts] for s in finished.shards}
    assert attempts == {
        "s0001": [("a001", "succeeded")],
        "s0002": [("a001", "abandoned"), ("a002", "succeeded")],
    }
    assert combine_job(split.job_id, store=store).state == "succeeded"
    same_results(store, one, split.job_id)


def test_two_worker_processes_take_shards_through_their_claims(paths_book, one_process):
    store, one = one_process
    split = split_job(paths_book, store=store, blocks_per_shard=1, paths_per_shard=2)
    assert len(split.shards) == 6
    finished = work_job(split.job_id, store=store, processes=2, max_shards=3)
    assert finished.complete
    job = Job(store_folder(store), split.job_id)
    claims = [
        read(shards.Shard(job, s.shard_id).attempt(s.attempts[0].attempt_id).claim_path, Claim)
        for s in finished.shards
    ]
    pids = sorted(claim.pid for claim in claims if claim is not None)
    assert len(set(pids)) == 2 and pids.count(pids[0]) == 3
    assert all(claim is not None and claim.shard_id for claim in claims)
    assert combine_job(split.job_id, store=store).state == "succeeded"
    same_results(store, one, split.job_id)


def test_requests_a_shard_cannot_hold_are_refused_before_a_job_exists(book, tmp_path):
    store = tmp_path / "store"
    config = json.loads(book.read_text())
    for change, message in (
        ({"Output_seriatim_cf_flag": 1}, "per-policy-month files"),
        ({"Run_Type": "StressCapital"}, "Only Valuation run files"),
    ):
        changed = book.parent / "changed.json"
        changed.write_text(json.dumps({**config, **change}))
        with pytest.raises(Exception, match=message):
            split_job(changed, store=store)
    assert list(job_ids(store_folder(store))) == []
    assert [p.name for p in (store / "jobs").iterdir()] == []  # no partial job left


def test_inputs_changed_after_the_split_are_refused(book, tmp_path):
    store = tmp_path / "store"
    split = split_job(book, store=store)
    policies = book.parent / "policies.csv"
    frame = pl.read_csv(policies, infer_schema_length=None)
    frame.with_columns(pl.col("Sum Assured") * 2).write_csv(policies)
    with pytest.raises(JobError, match="no longer matches the shard plan: input .* has changed"):
        work_job(split.job_id, store=store)
    assert set(states(split.job_id, store).values()) == {"pending"}


def test_a_cancelled_split_job_computes_nothing(book, tmp_path):
    store = tmp_path / "store"
    split = split_job(book, store=store)
    assert cancel_job(split.job_id, store=store).state == "cancelled"
    assert set(states(split.job_id, store).values()) == {"pending"}
    assert work_job(split.job_id, store=store).state == "cancelled"
    assert set(states(split.job_id, store).values()) == {"pending"}


def test_command_line_split_work_shards_and_combine(book, tmp_path, capsys):
    store = str(tmp_path / "store")
    assert main(["job", "split", str(book), "--store", store, "--blocks-per-shard", "1"]) == 0
    out = capsys.readouterr().out
    job_id = out.split()[1]
    assert "1 shard(s): 1 pending" in out and "s0001 TERM paths 0-0 blocks 0-0 pending" in out
    assert main(["job", "combine", job_id, "--store", store]) == 1
    assert "has no result yet" in capsys.readouterr().err
    assert main(["job", "work", job_id, "--store", store]) == 0
    assert "1 succeeded" in capsys.readouterr().out
    assert main(["job", "shards", job_id, "--store", store, "--json"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed["counts"] == {"succeeded": 1} and listed["shards"][0]["bytes"] > 0
    assert main(["job", "combine", job_id, "--store", store]) == 0
    assert f"job {job_id} succeeded (attempt a001)" in capsys.readouterr().out


def test_path_tiles_and_aggregate_only_combine_identically(paths_book, monkeypatch, tmp_path):
    """The writers' path tiles cut across the shards' path ranges; aggregate-only requests
    store no slices."""
    import avk.model.executor as executor
    import avk.runs.valuation as valuation

    monkeypatch.setattr(
        valuation, "path_tiles", lambda paths, _size=None: executor.path_tiles(paths, 2)
    )
    config = json.loads(paths_book.read_text())
    config["Output_Request"] = {"Aggregate_Only": True}
    file = paths_book.parent / "aggregate_only.json"
    file.write_text(json.dumps(config))
    store = tmp_path / "store"
    one = submit_job(file, store=store)
    assert one.state == "succeeded", one.error
    split = split_job(file, store=store, blocks_per_shard=2, paths_per_shard=1)
    assert len(split.shards) == 6
    assert job_shards(split.job_id, store=store).shards[0].bytes is None
    work_job(split.job_id, store=store)
    job = Job(store_folder(store), split.job_id)
    assert np.load(shards.Shard(job, "s0001").result / shards.SLICES).shape == (1, 0, 2048)
    assert combine_job(split.job_id, store=store).state == "succeeded"
    same_results(store, one.job_id, split.job_id)
    assert job_result(split.job_id, store=store).names == job_result(one.job_id, store=store).names


@pytest.mark.parametrize("streamed", [False, True])
def test_generated_paths_are_generated_per_shard_and_combine_identically(tmp_path, streamed):
    """A generated (Hull-White) set: each shard generates only its own paths."""
    file = generate(tmp_path / "book", "TERM", 2100, 209)
    config = json.loads(file.read_text())
    config["Projection_Term"] = 2
    config["Scenario_Summary"] = SUMMARY
    config["Inputs"]["Scenarios"] = {
        "Source": "generator",
        "Generator": "HullWhiteRatesESG",
        "Settings": {
            "Scenarios": 5,
            "First_Scenario": 21,
            "Seed": 2026,
            "Measure": "risk_neutral",
            "Mean_Reversion": 0.05,
            "Volatility": 0.01,
        },
    }
    if streamed:
        location = next(v for k, v in config["Inputs"]["Replace"].items() if "polic" in k)
        book = Path(location["Path"])
        target = book.with_suffix(".parquet")
        pl.read_csv(book, infer_schema_length=None).write_parquet(target, row_group_size=300)
        location.update(Path=str(target), Source="parquet")
        config["Batch_Size"] = 1024
    file.write_text(json.dumps(config))
    store = tmp_path / "store"
    one = submit_job(file, store=store)
    assert one.state == "succeeded", one.error
    split = split_job(file, store=store, blocks_per_shard=2, paths_per_shard=2)
    assert [s.paths for s in split.shards] == [(0, 2), (0, 2), (2, 4), (2, 4), (4, 5), (4, 5)]
    for shard_id in ("s0006", "s0003", "s0001", "s0004", "s0002", "s0005"):
        work_job(split.job_id, store=store, shards=[shard_id])
    assert combine_job(split.job_id, store=store).state == "succeeded"
    same_results(store, one.job_id, split.job_id)
