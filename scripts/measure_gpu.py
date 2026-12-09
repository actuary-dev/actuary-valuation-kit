"""Compare complete seeded TERM valuations and optional UNIVERSAL_LIFE guarantee jobs."""

import argparse
import ctypes
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections import defaultdict
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
from unittest.mock import patch

import numpy as np
import polars as pl

import avk.runs.valuation as valuation
from avk.api import check, guarantee_cost, run
from avk.assumptions.lowering import lower
from avk.demo.generate import generate
from avk.model.emit.numba_cuda import CudaProjector, CudaTimings, CudaUnavailable, cuda_runtime
from avk.model.executor import OutputRequest, project
from avk.model.kernel import KernelBuildError
from avk.testing import parity

LOCK_RETRY = 75
ROOT = Path(__file__).resolve().parents[1]
LEVELS = {"Percentiles": [0.5, 0.995], "CTE_Levels": [0.995], "Tail": "upper"}


def create_run(work, product, policies, paths, years, batch):
    source = generate(work / "book", product, policies, 209)
    config = json.loads(source.read_text())
    config.update(
        Projection_Term=years,
        Batch_Size=batch,
        Output_seriatim_cf_flag=0,
        Output_Request={"Aggregate_Only": True, "Memory_Budget_MiB": 1024},
        Scenario_Summary=LEVELS,
    )
    config["Inputs"]["Scenarios"] = {
        "Source": "generator",
        "Generator": "HullWhiteRatesESG",
        "Settings": {
            "Scenarios": paths,
            "Seed": 2026,
            "Measure": "risk_neutral",
            "Mean_Reversion": 0.05,
            "Volatility": 0.01,
        },
    }
    source.write_text(json.dumps(config, indent=2), encoding="utf-8")
    return source


def working_set():
    if sys.platform == "win32":

        class Counters(ctypes.Structure):
            _fields_ = [
                ("size", ctypes.c_uint32),
                ("faults", ctypes.c_uint32),
                ("peak", ctypes.c_size_t),
                ("rss", ctypes.c_size_t),
                ("others", ctypes.c_size_t * 6),
            ]

        counters = Counters()
        counters.size = ctypes.sizeof(counters)
        handle = ctypes.c_void_p(-1)
        if ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.size):
            return counters.rss
    elif sys.platform == "linux":
        pages = int(Path("/proc/self/statm").read_text().split()[1])
        return pages * os.sysconf("SC_PAGE_SIZE")
    return None


def wait_for_lock(lock):
    if lock is None:
        return
    deadline = time.monotonic() + 7200
    while lock.exists():
        if time.monotonic() >= deadline:
            raise SystemExit(f"Timing lock remained busy for two hours: {lock}")
        print(f"Waiting for {lock}", file=sys.stderr, flush=True)
        time.sleep(30)


def measure(job, lock):
    wait_for_lock(lock)
    done = threading.Event()
    peak = working_set()
    overlapped = lock is not None and lock.exists()

    def monitor():
        nonlocal peak, overlapped
        while not done.wait(0.05):
            overlapped |= lock is not None and lock.exists()
            if peak is not None:
                peak = max(peak, working_set() or 0)

    sampler = threading.Thread(target=monitor, daemon=True)
    sampler.start()
    started = time.perf_counter()
    try:
        job()
        wall = time.perf_counter() - started
    finally:
        overlapped |= lock is not None and lock.exists()
        done.set()
        sampler.join()
    if overlapped:
        print("Shared timing lock appeared. Discarding the series and retrying.", file=sys.stderr)
        raise SystemExit(LOCK_RETRY)
    return {"end_to_end_seconds": wall, "peak_rss_bytes": peak, "lock_free": True}


def parity_classes(file):
    columns = pl.read_csv(file, n_rows=0).columns
    exact = {"Scenario", "Projection_Step", "Output_Column", "Floor_Binding_Months"}
    rates = {"Weight", "Share_Of_Cost", "Cumulative_Share", "roi_average_10y", "roi_lowest_12m"}
    return {
        name: "identifier"
        if name in exact
        else "rate"
        if name in rates
        else "decrement"
        if name.startswith("decrements_")
        else "value"
        for name in columns
    }


def summarize_errors(report, group):
    result = defaultdict(lambda: {"mismatches": 0, "max_relative": 0.0, "max_scaled": 0.0})
    for column in report.columns:
        row = result[column.tolerance_class]
        row["mismatches"] += column.mismatches
        for name in ("max_relative", "max_scaled"):
            row[name] = max(row[name], getattr(column, name))
    return {"group": group, "ok": report.ok, "errors": report.errors, "classes": dict(result)}


def report_parity(gpu, cpu):
    reports = []
    files = sorted(cpu.rglob("*.csv"))
    if [path.relative_to(cpu) for path in files] != sorted(
        path.relative_to(gpu) for path in gpu.rglob("*.csv")
    ):
        raise RuntimeError("CPU and GPU job reports have different filenames")
    for file in files:
        candidate = gpu / file.relative_to(cpu)
        classes = parity_classes(file)
        if file.name.endswith("scenario_summary.csv"):
            # A statistic's class belongs to the underlying output, named in each row.
            cpu_summary, gpu_summary = (pl.read_csv(p) for p in (file, candidate))
            keys = ["Output_Column", "Projection_Step"]
            if not cpu_summary.select(keys).equals(gpu_summary.select(keys)):
                raise RuntimeError("CPU and GPU scenario summary row keys differ")
            for numeric_class in ("decrement", "value"):
                is_decrement = pl.col("Output_Column").str.starts_with("decrements_")
                mask = is_decrement if numeric_class == "decrement" else ~is_decrement
                c_rows, g_rows = (df.filter(mask) for df in (gpu_summary, cpu_summary))
                output = g_rows["Output_Column"].to_numpy()
                report = parity.Report()
                for name in (column for column in classes if column not in keys):
                    c, g = (df[name].cast(pl.Float64).to_numpy() for df in (c_rows, g_rows))
                    for label in g_rows["Output_Column"].unique(maintain_order=True):
                        at = output == label
                        record_numbers(report, name, numeric_class, c[at], g[at], label=label)
                reports.append(summarize_errors(report, f"{file.name}/{numeric_class}"))
        else:
            report = parity.compare(candidate, file, classes=classes)
            reports.append(summarize_errors(report, file.relative_to(cpu).as_posix()))
    summary = cpu / "guarantee_cost_summary.json"
    if summary.is_file():
        candidate, reference = (
            json.loads(file.read_text(encoding="utf-8")) for file in (gpu / summary.name, summary)
        )
        report = parity.Report()
        if candidate.keys() != reference.keys():
            report.errors.append("Guarantee summary keys differ")
        for key, value in reference.items():
            actual = candidate.get(key)
            if isinstance(value, float) and isinstance(actual, float):
                cls = "rate" if key == "correlation" else "value"
                record_numbers(report, key, cls, np.array([actual]), np.array([value]))
            elif value != actual:
                report.errors.append(f"Guarantee summary field {key} differs")
        reports.append(summarize_errors(report, summary.name))
    return reports


def record_numbers(report, name, cls, c, g, *, label=None):
    magnitude = np.where(np.isfinite(g), np.abs(g), 0.0)
    # Sample grids have shape (paths, policies, months). Only the same policy/path
    # contributes to the scale of a policy-month value.
    scale = np.max(magnitude, axis=-1, keepdims=True, initial=0)
    floor = (
        parity.VALUE_ABSOLUTE_FLOOR
        if cls == "value" and not parity.is_non_monetary(label or name)
        else 0.0
    )
    result = parity._numbers(c, g, scale, parity.CLASS_RULES[cls], floor)
    report.columns.append(parity.ColumnResult(name, cls, *result))


def policy_parity(source, gpu, paths):
    checked = check(source)
    factory = valuation.run_factory(checked.config)
    definition = factory.definition()
    cpu = valuation.product_kernel(definition)
    points = checked.points
    count = min(points.frame.height, 1027)
    scenarios = checked.scenarios.tile(0, min(paths, 3))
    inputs = lower(
        checked.contexts,
        type(points)(points.frame.head(count), points.fields),
        scenarios,
        cpu,
        {
            **valuation.Valuation.parameters,
            **valuation.case_parameters(None, checked.config.projection_term * 12),
        },
    )
    quantities = (
        ("bel", "value"),
        ("net_reserve_pp", "value"),
        ("q", "rate"),
        ("credited_rate", "rate"),
        ("deaths", "decrement"),
        ("lapses", "decrement"),
    )
    columns = [
        (valuation.kernel_label(cpu, name, "be"), cls)
        for name, cls in quantities
        if (name, "be") in cpu.layout.keys or (name, None) in cpu.layout.keys
    ]
    request = OutputRequest(grids=tuple(label for label, _ in columns), batch_size=607)
    expected = project(cpu, inputs, request).grids
    actual = project(gpu.kernel(definition), inputs, request).grids
    report = parity.Report()
    near_zero = {}
    for i, (label, cls) in enumerate(columns):
        c, g = actual[:, i], expected[:, i]
        record_numbers(report, label, cls, c, g)
        mask = (np.abs(g) <= 1e-5) & np.isfinite(c)
        near_zero[label] = {
            "cells": int(mask.sum()),
            "max_abs_error": float(np.max(np.abs(c[mask] - g[mask]), initial=0)),
        }
    return {
        **summarize_errors(report, "per_policy_month_sample"),
        "policies": count,
        "paths": len(scenarios.ids),
        "near_zero": near_zero,
    }


def run_series(args):
    source, output, backend = args.worker
    source, output = Path(source), Path(output)
    gpu = None
    compute = compilation = 0.0

    def timed_project(*arguments, **options):
        nonlocal compute
        started = time.perf_counter()
        result = project(*arguments, **options)
        compute += time.perf_counter() - started
        return result

    original_kernel = valuation.product_kernel

    def timed_kernel(*arguments, **options):
        nonlocal compilation
        started = time.perf_counter()
        result = (gpu.kernel if gpu is not None else original_kernel)(*arguments, **options)
        compilation += time.perf_counter() - started
        return result

    def job(destination):
        nonlocal gpu
        if backend == "gpu" and gpu is None:
            gpu = CudaProjector(
                policy_tile=args.policy_tile,
                path_tile=args.path_tile,
                memory_limit=args.device_budget,
            )
        with (
            patch.object(valuation, "product_kernel", timed_kernel),
            patch.object(valuation, "project", timed_project),
        ):
            action = guarantee_cost if args.product == "UNIVERSAL_LIFE" else run
            action(source, output=destination)

    measurements = []
    for i in range(args.warm_runs + 1):
        compute = compilation = 0.0
        if gpu is not None:
            gpu.timings = CudaTimings()
        state = "cold" if i == 0 else f"warm-{i}"
        print(f"{backend} {state} {output.parent.name}", file=sys.stderr, flush=True)
        result = measure(lambda state=state: job(output / state), args.lock)
        device = asdict(gpu.timings) if gpu is not None else {}
        seconds = compute - sum(
            device.get(name, 0)
            for name in ("compile_seconds", "upload_seconds", "download_seconds")
        )
        measurements.append(
            {
                **result,
                "state": state,
                "projection_seconds": compute,
                "compute_only_seconds": seconds,
                "kernel_setup_seconds": compilation,
                "device": device,
            }
        )
        print(json.dumps(measurements[-1]), file=sys.stderr, flush=True)
    if gpu is not None and args.backend == "both":
        accuracy = policy_parity(source, gpu, args.paths[0])
    else:
        accuracy = None
    print(json.dumps({"measurements": measurements, "policy_parity": accuracy}))


def child(args, source, output, backend, paths):
    command = [
        sys.executable,
        __file__,
        "--worker",
        str(source),
        str(output),
        backend,
        "--product",
        args.product,
        "--backend",
        args.backend,
        "--paths",
        str(paths),
        "--warm-runs",
        str(args.warm_runs),
        *(("--lock", str(args.lock)) if args.lock is not None else ()),
        "--policy-tile",
        str(args.policy_tile),
        "--path-tile",
        str(args.path_tile),
    ]
    if args.device_budget is not None:
        command.extend(("--device-budget", str(args.device_budget)))
    while True:
        with tempfile.TemporaryDirectory(prefix="cache-", dir=output.parent) as cache:
            env = {
                **os.environ,
                "AVK_CACHE_DIR": cache,
                "NUMBA_CACHE_DIR": cache,
                "NUMBA_NUM_THREADS": str(args.threads),
                "CUDA_CACHE_DISABLE": "1",
            }
            result = subprocess.run(command, env=env, stdout=subprocess.PIPE, text=True)
        if result.returncode != LOCK_RETRY:
            if result.returncode:
                raise SystemExit(result.returncode)
            return json.loads(result.stdout.splitlines()[-1])


def headline_report(folder, product):
    if product == "UNIVERSAL_LIFE":
        return json.loads((folder / "guarantee_cost_summary.json").read_text(encoding="utf-8"))
    summary = pl.read_csv(folder / "TERM_Base_scenario_summary.csv")
    return summary.filter(
        (pl.col("Output_Column") == "MCEV_bel_BE") & (pl.col("Projection_Step") == 0)
    ).row(0, named=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policies", type=int, default=10_000)
    parser.add_argument("--paths", type=int, nargs="+", default=[100, 1000])
    parser.add_argument("--years", type=int, default=31)
    parser.add_argument("--batch", type=int, default=8192)
    parser.add_argument("--threads", type=int, default=16)
    parser.add_argument("--policy-tile", type=int, default=1024)
    parser.add_argument("--path-tile", type=int, default=8)
    parser.add_argument("--device-budget", type=int, help="cap device bytes for an error probe")
    parser.add_argument("--warm-runs", type=int, default=1)
    parser.add_argument("--backend", choices=("cpu", "gpu", "both"), default="both")
    parser.add_argument("--product", choices=("TERM", "UNIVERSAL_LIFE"), default="TERM")
    parser.add_argument(
        "--lock",
        type=Path,
        default=None,
        help="a folder other jobs hold while they run; wait for it before each timing",
    )
    parser.add_argument("--work", type=Path, default=ROOT / ".tmp" / "gpu-benchmark")
    parser.add_argument("--probe", action="store_true")
    parser.add_argument("--worker", nargs=3, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if min(args.policies, *args.paths, args.years, args.batch, args.threads, args.warm_runs) < 1:
        parser.error("policies, paths, years, batch, threads and warm runs must be positive")
    if args.worker:
        run_series(args)
        return
    hardware = {
        "os": platform.platform(),
        "cpu": platform.processor(),
        "python": sys.version,
        "numba": version("numba"),
        "numpy": np.__version__,
        "polars": pl.__version__,
    }
    if args.backend != "cpu" or args.probe:
        cuda = cuda_runtime()
        context = cuda.current_context()
        name = context.device.name
        device_memory = context.get_memory_info()
        hardware.update(
            gpu=name.decode() if isinstance(name, bytes) else name,
            capability=context.device.compute_capability,
            memory={"free": device_memory.free, "total": device_memory.total},
            mlir=version("numba-cuda-mlir"),
        )
        try:
            smi = subprocess.run(
                [
                    "nvidia-smi",
                    "--query-gpu=name,driver_version,driver_model.current",
                    "--format=csv,noheader",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            hardware["nvidia_smi"] = smi.stdout.splitlines()
        except (OSError, subprocess.CalledProcessError):
            pass
    if args.probe:
        print(json.dumps(hardware))
        return
    args.work.mkdir(parents=True, exist_ok=True)
    for paths in args.paths:
        work = Path(tempfile.mkdtemp(prefix=f"{args.product}-{paths}-", dir=args.work)).resolve()
        source = create_run(work, args.product, args.policies, paths, args.years, args.batch)
        backends = ("cpu", "gpu") if args.backend == "both" else (args.backend,)
        record = {
            "hardware": hardware,
            "work": str(work),
            "product": args.product,
            "paths": paths,
            "policies": args.policies,
            "years": args.years,
            "batch": args.batch,
            "threads": args.threads,
            "policy_tile": args.policy_tile,
            "path_tile": args.path_tile,
        }
        for backend in backends:
            record[backend] = child(args, source, work / backend, backend, paths)
        state = f"warm-{args.warm_runs}"
        record["headline_report"] = {
            backend: headline_report(work / backend / state, args.product) for backend in backends
        }
        if args.backend == "both":
            reports = report_parity(work / "gpu" / state, work / "cpu" / state)
            reports.append(record["gpu"]["policy_parity"])
            record["parity"] = reports
            cpu, gpu = (
                statistics.median(
                    row["end_to_end_seconds"] for row in record[b]["measurements"][1:]
                )
                for b in backends
            )
            record["warm_speedup"] = cpu / gpu
            record["go"] = record["warm_speedup"] >= 2 and all(row["ok"] for row in reports)
        print(json.dumps(record), flush=True)


if __name__ == "__main__":
    try:
        main()
    except (CudaUnavailable, KernelBuildError) as exc:
        raise SystemExit(str(exc)) from exc
