"""Whole-run planning and the boundaries between planning and projection."""

import json
from pathlib import Path

import polars as pl
import pytest

import avk.runs.valuation as valuation
from avk.api import ConfigError, run
from avk.demo.generate import generate


def stream(location):
    source = Path(location["Path"])
    target = source.with_suffix(".parquet")
    pl.read_csv(source, infer_schema_length=None).write_parquet(target)
    location.update(Path=str(target), Source="parquet")


@pytest.fixture
def projections(monkeypatch):
    called = []
    original = valuation.project

    def counted(*args, **kwargs):
        called.append(args[1].policies)
        return original(*args, **kwargs)

    monkeypatch.setattr(valuation, "project", counted)
    return called


@pytest.mark.parametrize("cases", [False, True])
def test_later_product_stops_the_whole_run(tmp_path, projections, cases):
    file = generate(tmp_path / "term", "TERM", 1, 209)
    other = generate(tmp_path / "credit", "CREDIT_LIFE", 128, 209)
    cfg = json.loads(file.read_text())
    cfg["Products_to_run"] = ["TERM", "CREDIT_LIFE"]
    for name, location in json.loads(other.read_text())["Inputs"]["Replace"].items():
        if "polic" in name:
            cfg["Inputs"]["Replace"][name] = location
    cfg["Output_Request"] = {"Memory_Budget_MiB": 550}
    cfg["Output_seriatim_cf_flag"] = 1
    if cases:
        path = tmp_path / "cases.csv"
        path.write_text("Name,mortality.Multiplicative\nHigher,1.1\n")
        cfg["Cases"] = {"CSV": str(path)}
    file.write_text(json.dumps(cfg))
    folder = tmp_path / "result"
    with pytest.raises(ConfigError, match="CREDIT_LIFE.*Memory_Budget_MiB"):
        run(file, output=folder)
    assert not list(folder.rglob("*.csv"))
    assert not projections


def book(folder, policies=32, *, streamed=False, detail=False):
    file = generate(folder, "TERM", policies, 209)
    cfg = json.loads(file.read_text())
    cfg["Projection_Term"] = 1
    cfg["Output_seriatim_cf_flag"] = int(detail)
    if streamed:
        stream(next(v for k, v in cfg["Inputs"]["Replace"].items() if "polic" in k))
    file.write_text(json.dumps(cfg))
    return file, cfg


@pytest.mark.parametrize(
    ("probe", "budget", "reason"),
    [
        ("total_memory", {}, "total memory"),
        ("available_memory", {"Memory_Budget_MiB": 1}, "Memory_Budget_MiB is 1"),
        ("free_disk", {}, "free disk"),
        ("open_file_limit", {}, "open files"),
        ("available_memory", {"Disk_Budget_MiB": 0}, "temporary disk"),
    ],
)
def test_refusal(tmp_path, projections, monkeypatch, probe, budget, reason):
    from avk.runs import machine

    file, cfg = book(tmp_path, streamed="Disk_Budget_MiB" in budget)
    file.write_text(json.dumps({**cfg, "Output_Request": budget}))
    monkeypatch.setattr(machine, probe, lambda *args: 1)
    with pytest.raises(ConfigError, match=reason) as error:
        run(file, output=tmp_path / "output")
    message = str(error.value)
    assert "TERM" in message and str(tmp_path) not in message
    assert any(name in message for name in ("validation", "projection", "writing"))
    assert not projections


def test_probes(tmp_path, monkeypatch):
    from avk.runs import machine

    for probe in (
        machine.total_memory,
        machine.available_memory,
        machine.open_file_limit,
        machine.peak_working_set,
    ):
        value = probe()
        assert value is None or value >= 0
    assert machine.free_disk(tmp_path / "missing" / "folder") > 0
    files = {
        "meminfo": "MemTotal: 1000 kB\nMemAvailable: 500 kB",
        "memory.max": "15000",
        "memory.current": "10000",
        "memory.limit_in_bytes": "12000",
        "memory.usage_in_bytes": "4000",
    }
    monkeypatch.setattr(machine.platform, "system", lambda: "Linux")
    monkeypatch.setattr(machine, "_read", lambda path: files.get(path.name))
    assert machine.total_memory() == 12000
    assert machine.available_memory() == 5000
    files.clear()
    assert machine.total_memory() is machine.available_memory() is None


def shape(**changes):
    from dataclasses import replace

    from avk.runs.resources import ValuationShape

    return replace(ValuationShape(3, 64, 12, 20, 3, 4, 0, 0, 32, 64, 2, 1, False, False), **changes)


def test_whole_plan():
    from avk.runs.resources import MIB, Machine, plan_run

    def plan(*items, **limits):
        return plan_run(items, Machine(**limits))

    base = shape()
    one = plan(base)
    assert one.memory == max(stage.memory for stage in one.stages)
    assert plan(base, base).memory == one.memory
    assert plan(base, base).output == 2 * one.output
    for change in (dict(policies=128), dict(paths=4), dict(months=24), dict(aggregate=30)):
        assert plan(shape(**change)).memory > one.memory
    tiles = [
        plan(shape(paths=1000, months=120), total_memory=n * MIB).products[0].path_tile
        for n in (520, 540, 600)
    ]
    assert tiles == sorted(tiles)
    assert plan(base, available_memory=1).warnings
    assert plan_run([base], Machine(total_memory=1), memory_budget=600 * MIB)


def test_output_estimates(tmp_path):
    file, _ = book(tmp_path, 64, detail=True)
    folder = tmp_path / "output"
    run(file, output=folder)
    from avk.runs.resources import csv_bytes

    for name in ("aggregate_output", "seriatim_output", "output"):
        path = folder / f"TERM_Base_{name}.csv"
        frame = pl.read_csv(path)
        actual = path.stat().st_size
        assert actual <= csv_bytes(frame.height, frame.width) <= 2 * actual, (
            name,
            actual / frame.width / frame.height,
        )


def test_available_memory_only_warns_in_record(tmp_path, monkeypatch):
    from avk.runs import machine

    file, _ = book(tmp_path, streamed=True)
    folder = tmp_path / "result"
    monkeypatch.setattr(machine, "available_memory", lambda: 1)
    monkeypatch.setattr(machine, "peak_working_set", lambda: 2**31)
    result = run(file, output=folder)
    record = json.loads((folder / "run_record.json").read_text())["resources"]
    assert record["warnings"] and not set(record["warnings"]).intersection(result.notes)
    assert record["limits"]["available_memory"] == 1
    assert record["peak_working_set"] == 2**31
    assert record["excess"] == 2**31 - record["memory"] > 0
    assert record["products"][0]["path_tile"] == 1
    assert record["stages"][0]["disk"] > 0


def test_split_checks_combine_before_publishing(tmp_path, projections):
    from avk.runs.jobs.shards import split

    file, cfg = book(tmp_path)
    cfg["Output_Request"] = {"Memory_Budget_MiB": 520}
    file.write_text(json.dumps(cfg))
    store = tmp_path / "store"
    with pytest.raises(ConfigError, match="TERM.*combine"):
        split(file, store=store)
    assert not list((store / "jobs").iterdir())
    assert not projections


def test_shard_sizes_and_concurrency(tmp_path, projections, monkeypatch):
    from avk.runs import machine
    from avk.runs.jobs import shards
    from avk.runs.resources import MIB

    file, _ = book(tmp_path, 1025)
    store = tmp_path / "store"
    job = shards.split(file, store=store, blocks_per_shard=1)
    record = next(store.rglob("run_record.json"))
    resources = json.loads(record.read_text())["resources"]
    names = [stage["name"] for stage in resources["stages"]]
    assert "worker" in names and "combine" in names and "projection" not in names
    assert resources["workers"][0]["chunk"] == 1024
    monkeypatch.setattr(machine, "total_memory", lambda: 800 * MIB)
    monkeypatch.setattr(shards, "_spawn_worker", lambda *args: pytest.fail("spawned"))
    with pytest.raises(ConfigError, match="workers"):
        shards.work(job.job_id, store=store, processes=2)
    assert not projections


def test_worker_can_tile_a_single_tile_report():
    from avk.runs.resources import MIB, Machine, Sharding, plan_run

    s = shape(paths=100, policies=8192, chunk=8192, single_tile=True, slices=40)
    plan = plan_run([s], Machine(), memory_budget=520 * MIB, sharding=Sharding(1))
    tile = plan.workers[0].path_tile
    assert 1 < tile < 100
    assert plan.workers[0].chunk == 1024


def test_compute_chunk_respects_threads_and_budget():
    from types import SimpleNamespace

    from avk.runs.batching import compute_chunk
    from avk.runs.resources import MIB, Machine, plan_run

    assert compute_chunk(SimpleNamespace(batch_size=700), 8192, 4) == 4096
    assert compute_chunk(SimpleNamespace(batch_size=8192), 9000, 1) == 8192
    assert compute_chunk(SimpleNamespace(batch_size=700), 31, 4) == 31
    s = shape(policies=8192, streamed=True, chunk=8192, fields=100, batch=700)
    plan = plan_run([s], Machine(), memory_budget=515 * MIB)
    assert plan.products[0].chunk == 1024


@pytest.mark.parametrize("paths", [1, 3])
@pytest.mark.parametrize("detail", [False, True])
def test_chunk_bytes(tmp_path, monkeypatch, paths, detail):
    import hashlib
    from tempfile import TemporaryDirectory

    from numba import get_num_threads, set_num_threads

    file, cfg = book(tmp_path, 8192, detail=detail)
    if paths > 1:
        cfg["Inputs"]["Scenarios"] = {
            "Source": "generator",
            "Generator": "HullWhiteRatesESG",
            "Settings": {
                "Scenarios": paths,
                "First_Scenario": 21,
                "Seed": 2026,
                "Measure": "risk_neutral",
                "Mean_Reversion": 0.05,
                "Volatility": 0.01,
            },
        }
    previous = get_num_threads()
    expected = None
    # (streamed, threads, reporting batch, compute chunk)
    trials = (
        (False, 1, 8192, 8192),
        (False, 4, 700, 8192),
        (True, 1, 700, 1024),
        (True, 4, 700, 8192),
        (True, 4, 1024, 2048),
        (True, 4, 8192, 1024),
        (True, 1, 8192, 8192),
    )
    converted = False
    try:
        for trial in trials:
            streamed, threads, batch, chunk = trial
            if streamed and not converted:
                stream(next(v for k, v in cfg["Inputs"]["Replace"].items() if "polic" in k))
                converted = True
            set_num_threads(threads)
            file.write_text(json.dumps({**cfg, "Batch_Size": batch}))
            monkeypatch.setattr(valuation, "compute_chunk", lambda *_, chunk=chunk: chunk)
            with TemporaryDirectory(dir=tmp_path) as directory:
                folder = Path(directory)
                run(file, output=folder)
                record = json.loads((folder / "run_record.json").read_text())
                assert record["resources"]["products"][0]["chunk"] == chunk
                files = {}
                for path in folder.glob("*.csv"):
                    with path.open("rb") as handle:
                        files[path.name] = hashlib.file_digest(handle, "sha256").digest()
                assert len(files) == 2 + detail
                expected = expected or files
                assert files == expected, trial
    finally:
        set_num_threads(previous)


def test_shared_drive_and_uncertain_output_margin():
    from avk.runs.resources import Machine, plan_run

    s = shape(streamed=True, paths=1, seriatim_columns=5)
    separate = Machine(output_free=3000, temporary_free=3000, shared_drive=False)
    assert plan_run([s], separate).output > 3000
    with pytest.raises(ConfigError, match="writing.*free disk"):
        plan_run([s], Machine(output_free=3000, temporary_free=3000, shared_drive=True))


def test_combine_spills_and_typed_fragments():
    from avk.runs.resources import Machine, plan_run

    s = shape(streamed=True, detail_columns=10)
    csv = plan_run([s], Machine())
    typed = plan_run([shape(streamed=True, detail_columns=10, typed=True)], Machine())
    assert typed.products[0].disk > csv.products[0].disk
    assert typed.output > csv.output and typed.memory > csv.memory
    combined = plan_run([shape()], Machine(), combine=True, slice_memory=1024)
    assert combined.products[0].disk == 3 * 4 * 64 * 8
    assert combined.products[0].chunk == 0


def test_platform_units_and_unknown_limits(monkeypatch):
    import os
    from types import SimpleNamespace

    from avk.runs import machine

    resource = SimpleNamespace(
        RUSAGE_SELF=1,
        RLIMIT_NOFILE=2,
        RLIM_INFINITY=-1,
        getrusage=lambda _: SimpleNamespace(ru_maxrss=123),
        getrlimit=lambda _: (128, 256),
    )
    modules = {"resource": resource, "os": os}
    monkeypatch.setattr(machine, "import_module", modules.__getitem__)
    monkeypatch.setattr(machine.platform, "system", lambda: "Linux")
    assert machine.peak_working_set() == 123 * 1024
    assert machine.open_file_limit() == 128
    monkeypatch.setattr(machine.platform, "system", lambda: "Darwin")
    assert machine.peak_working_set() == 123
    monkeypatch.setattr(
        os,
        "sysconf",
        {"SC_PAGE_SIZE": 4096, "SC_PHYS_PAGES": 12, "SC_AVPHYS_PAGES": 3}.__getitem__,
        raising=False,
    )
    assert machine.total_memory() == 12 * 4096
    assert machine.available_memory() == 3 * 4096
    monkeypatch.setattr(machine.platform, "system", lambda: "Windows")
    assert machine.open_file_limit() == 8192


def test_streamed_chunk_can_shrink_in_a_shard():
    from avk.runs.resources import MIB, Machine, Sharding, plan_run

    s = shape(streamed=True, paths=1, policies=8192, fields=100, chunk=8192)
    plan = plan_run([s], Machine(), memory_budget=515 * MIB, sharding=Sharding(8))
    assert plan.workers[0].chunk == 1024


def test_later_case_exhausts_output_space(tmp_path, projections, monkeypatch):
    from avk.runs import machine

    file, cfg = book(tmp_path)
    cases = tmp_path / "cases.csv"
    cases.write_text("Name,mortality.Multiplicative\nHigher,1.1\n")
    file.write_text(json.dumps({**cfg, "Cases": {"CSV": str(cases)}}))
    folder = tmp_path / "result"
    monkeypatch.setattr(machine, "free_disk", lambda _: 6000)
    with pytest.raises(ConfigError, match="TERM Higher writing.*free disk"):
        run(file, output=folder)
    assert not list(folder.rglob("*.csv"))
    assert not projections


def test_combined_plan_counts_one_worker_and_combine():
    from avk.runs.resources import Machine, Sharding, plan_run

    plan = plan_run([shape()], Machine(), sharding=Sharding(1, split=True))
    assert [s.name for s in plan.stages] == ["validation", "worker", "combine", "writing"]


def test_worker_packs_supplied_paths_before_selecting_shard():
    from avk.runs.resources import Machine, Sharding, plan_run

    def worker(paths, generated):
        s = shape(paths=paths, generated=generated)
        return plan_run([s], Machine(), sharding=Sharding(1, 1)).workers[0].memory

    assert worker(20, False) > worker(1, False)
    assert worker(20, True) == worker(1, True)
