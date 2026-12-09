"""Measure the peak memory and temporary disk of multi-path Term valuations.

Each case values a generated Term book (invented demo data) against a supplied scenario
file of equally weighted, slightly shifted rate paths, in a fresh child process with its
own temporary folder. The parent samples the child's resident set and the size of that
folder every 20 ms (the resident set of the child's process tree); the child also reports
its own peak (peak working set on Windows, `VmHWM` on Linux), which is the figure to quote.
One JSON object per case goes to standard output.

    uv run python scripts/measure_path_memory.py --policies 10000 --paths 1 10 100
    uv run python scripts/measure_path_memory.py --policies 1000 10000 --paths 10 \\
        --modes aggregate seriatim --book parquet

Modes: `aggregate` (Output_Request Aggregate_Only), `seriatim` (aggregate and per-policy
summary files) and `detail` (also the per-policy-month file). Every multi-path case asks
for a scenario summary. `--source` runs the children against another checkout's `src`
folder, for a before-and-after comparison of the same workload.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import replace
from pathlib import Path

import numpy as np
import polars as pl
import psutil

from avk.api import check
from avk.demo.generate import generate
from avk.esg.library import write_parquet

CHILD = """
import json, sys, time
from avk.api import run
started = time.perf_counter()
result = run(sys.argv[1])
wall = time.perf_counter() - started
try:
    import psutil
    info = psutil.Process().memory_info()
    peak = getattr(info, "peak_wset", None)
except ImportError:
    peak = None
if peak is None:
    try:
        lines = open("/proc/self/status").read().splitlines()
        peak = int(next(l for l in lines if l.startswith("VmHWM:")).split()[1]) * 1024
    except OSError:
        peak = None
print(json.dumps({"wall": wall, "child_peak_bytes": peak, "notes": list(result.notes),
                  "timings": dict(result.timings), "cache_hits": dict(result.cache_hits)}))
"""


def folder_bytes(folder: Path) -> int:
    total = 0
    for root, _, names in os.walk(folder):
        for name in names:
            try:
                total += (Path(root) / name).stat().st_size
            except OSError:
                pass
    return total


def book(work: Path, policies: int, term: int, kind: str) -> tuple[Path, dict]:
    folder = work / f"book-{policies}-{term}-{kind}"
    file = folder / "valuation.json"
    if not file.exists():
        generated = generate(folder, "TERM", policies, 209)
        config = json.loads(generated.read_text())
        config["Projection_Term"] = term
        if kind == "parquet":
            for name, location in config["Inputs"]["Replace"].items():
                if "polic" in name:
                    source = Path(location["Path"])
                    target = source.with_suffix(".parquet")
                    pl.read_csv(source, infer_schema_length=None).write_parquet(target)
                    config["Inputs"]["Replace"][name] = {
                        **location,
                        "Path": str(target),
                        "Source": "parquet",
                    }
        file.write_text(json.dumps(config))
    return file, json.loads(file.read_text())


def paths_file(work: Path, file: Path, paths: int) -> Path:
    target = file.parent / f"paths-{paths}.parquet"
    if not target.exists():
        base = check(file).scenarios
        assert base is not None
        variables = {name: np.repeat(v, paths, axis=0) for name, v in base.variables.items()}
        shifts = np.random.default_rng(7).normal(0.0, 0.0002, size=(paths, 1))
        shifts[0] = 0.0
        variables["roi"] = variables["roi"] + shifts
        scenarios = replace(
            base,
            variables=variables,
            ids=tuple(str(path + 1) for path in range(paths)),
            weights=np.full(paths, 1 / paths),
            measure="real_world",
            seeds=tuple(range(paths)),
        )
        write_parquet(scenarios, target)
    return target


def measure(config: Path, temp: Path, source: str | None, threads: int | None) -> dict:
    env = {**os.environ, "TMP": str(temp), "TEMP": str(temp), "TMPDIR": str(temp)}
    if source is not None:
        env["PYTHONPATH"] = source
    if threads is not None:
        env["NUMBA_NUM_THREADS"] = str(threads)
    child = subprocess.Popen(
        [sys.executable, "-c", CHILD, str(config)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    peaks = {"rss": 0, "disk": 0}
    done = threading.Event()

    def sample() -> None:
        # A virtual environment's launcher may start the interpreter as its own child, so
        # the resident set is summed over the process tree.
        process = psutil.Process(child.pid)
        while not done.is_set():
            try:
                tree = [process, *process.children(recursive=True)]
                peaks["rss"] = max(peaks["rss"], sum(p.memory_info().rss for p in tree))
            except psutil.Error:
                pass
            peaks["disk"] = max(peaks["disk"], folder_bytes(temp))
            time.sleep(0.02)

    sampler = threading.Thread(target=sample, daemon=True)
    sampler.start()
    out, err = child.communicate(timeout=3600)
    done.set()
    sampler.join()
    if child.returncode:
        raise SystemExit(f"case failed: {config}\n{out}\n{err}")
    report = json.loads(out.strip().splitlines()[-1])
    return {**report, "sampled_peak_rss_bytes": peaks["rss"], "temp_disk_bytes": peaks["disk"]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--policies", type=int, nargs="+", default=[10_000])
    parser.add_argument("--paths", type=int, nargs="+", default=[1, 10, 100])
    parser.add_argument("--term", type=int, default=31, help="projection years")
    parser.add_argument("--modes", nargs="+", default=["aggregate", "seriatim"])
    parser.add_argument("--book", choices=("csv", "parquet"), default="csv")
    parser.add_argument("--batch", type=int, default=8192)
    parser.add_argument("--threads", type=int)
    parser.add_argument("--memory-budget", type=int, help="Memory_Budget_MiB for every case")
    parser.add_argument("--source", help="a checkout's src folder for the children")
    parser.add_argument("--work", type=Path, help="keep books here (default: temporary)")
    args = parser.parse_args()
    work = args.work or Path(tempfile.mkdtemp(prefix="avk-measure-"))
    work.mkdir(parents=True, exist_ok=True)
    for policies in args.policies:
        file, base = book(work, policies, args.term, args.book)
        for paths in args.paths:
            scenarios = paths_file(work, file, paths)
            for mode in args.modes:
                config = {
                    **base,
                    "Batch_Size": args.batch,
                    "Output_seriatim_cf_flag": 1 if mode == "detail" else 0,
                    "Output_path": str(work / "out" / f"{policies}-{paths}-{mode}"),
                }
                config["Inputs"] = {
                    **base["Inputs"],
                    "Scenarios": {
                        "Source": "parquet",
                        "Path": str(scenarios),
                        "Settings": {"Measure": "real_world"},
                    },
                }
                if paths > 1:
                    config["Scenario_Summary"] = {
                        "Percentiles": [0.5, 0.995],
                        "CTE_Levels": [0.9],
                        "Tail": "upper",
                    }
                request: dict[str, object] = {}
                if mode == "aggregate":
                    request["Aggregate_Only"] = True
                if args.memory_budget is not None:
                    request["Memory_Budget_MiB"] = args.memory_budget
                if request:
                    config["Output_Request"] = request
                run_file = file.parent / f"run-{paths}-{mode}.json"
                run_file.write_text(json.dumps(config))
                temp = work / "tmp" / f"{policies}-{paths}-{mode}"
                temp.mkdir(parents=True, exist_ok=True)
                result = measure(run_file, temp, args.source, args.threads)
                output = Path(config["Output_path"])
                emitted = sum(path.stat().st_size for path in output.glob("*.csv"))
                print(
                    json.dumps(
                        {
                            "policies": policies,
                            "paths": paths,
                            "months": args.term * 12,
                            "mode": mode,
                            "book": args.book,
                            "batch": args.batch,
                            "source": args.source or "installed",
                            "memory_budget_mib": args.memory_budget,
                            "report_bytes": emitted,
                            **result,
                        }
                    ),
                    flush=True,
                )
                shutil.rmtree(output, ignore_errors=True)
                shutil.rmtree(temp, ignore_errors=True)


if __name__ == "__main__":
    main()
