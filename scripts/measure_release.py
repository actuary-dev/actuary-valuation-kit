"""Measure multi-path valuations end to end, by stage, for the supported-envelope page.

Each case values a generated book (invented demo data, seed 209) against a supplied
Parquet file of equally weighted paths: path 1 is the product's deterministic scenario and
the others shift it by small fixed-seed amounts. Every run is a fresh child process with
its own temporary folder; the parent samples that folder's size every 20 ms, and the child
reports its own peak resident set (peak working set on Windows, `VmHWM` on Linux). One JSON
object per run goes to standard output.

    uv run python scripts/measure_release.py --product TERM --policies 10000 \\
        --paths 1 10 100 --modes standard aggregate --repeats 3 --cold
    uv run python scripts/measure_release.py --product UNIT_LINKED --policies 1000 \\
        --paths 10 --split

Modes: `standard` writes the aggregate and per-policy summary files; `aggregate` sets
`Output_Request: Aggregate_Only`. Every multi-path case asks for a scenario summary.

Timings come from the run's own record: `stage_validation` (which includes reading and
hashing, reported separately as `read_hash_s`), `stage_compile`, `stage_lowering`,
`stage_projection`, `stage_measurement` and `stage_writing`; `seriatim_write_s` is the part
of writing spent formatting the per-policy summary. `--cold` adds one run against an empty
kernel cache before the warm runs. `--split` projects the lowered book again in the child
to divide projection time into its scenario-independent part, its scenario-dependent part
and the reduction into path totals (see `SPLIT`). `--driver reference` runs the children
with the scalar driver, and `--source` runs them against another checkout's `src` folder
(for example the code before a change), for a before-and-after comparison of the same
workload.
"""

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import replace
from importlib.metadata import version
from pathlib import Path

import numpy as np
import polars as pl
import psutil

from avk.api import check
from avk.demo.generate import generate
from avk.esg.library import write_parquet

SEED = 209
# Shift each path's rates (and, for UNIT_LINKED, its large-cap equity returns) so that the
# paths differ; path 1 keeps the deterministic scenario.
RATE_SHIFT = 0.0002
EQUITY_SHIFT = 0.05 / 12**0.5

CHILD = """
import json, sys, time
from pathlib import Path

driver = sys.argv[2]
if driver != "lanes":
    import avk.model.kernel as kernel_module
    original = kernel_module.compile_product
    def compile_product(*args, **kwargs):
        kwargs.setdefault("driver", driver)
        return original(*args, **kwargs)
    kernel_module.compile_product = compile_product
    import avk.runs.compile as compile_module
    compile_module.compile_product = compile_product

spent = {"read_hash": 0.0, "seriatim": 0.0, "aggregate": 0.0}
depth = {key: 0 for key in spent}  # a reader that calls another is counted once

def timed(owner, name, key, generator=False):
    function = getattr(owner, name)
    def call(step):
        depth[key] += 1
        started = time.perf_counter()
        try:
            return step()
        finally:
            depth[key] -= 1
            if not depth[key]:
                spent[key] += time.perf_counter() - started
    if generator:
        def wrapper(*args, **kwargs):
            iterator = function(*args, **kwargs)
            while True:
                try:
                    item = call(lambda: next(iterator))
                except StopIteration:
                    return
                yield item
    else:
        def wrapper(*args, **kwargs):
            return call(lambda: function(*args, **kwargs))
    setattr(owner, name, wrapper)

import avk.inputs.sources as sources
import avk.esg.supplied as supplied
import avk.runs.valuation as valuation
timed(sources.ResolvedInputs, "read", "read_hash")
timed(sources.ResolvedInputs, "policy_batches", "read_hash", generator=True)
timed(supplied.SuppliedScenarios, "generate", "read_hash")
timed(valuation, "append_seriatim", "seriatim")
timed(valuation, "append_aggregate", "aggregate")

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
    lines = open("/proc/self/status").read().splitlines()
    peak = int(next(l for l in lines if l.startswith("VmHWM:")).split()[1]) * 1024
files = {path.name: path.stat().st_size for path in map(Path, result.files)}
print(json.dumps({"wall": wall, "child_peak_bytes": peak, "notes": list(result.notes),
                  "timings": dict(result.timings), "cache_hits": dict(result.cache_hits),
                  "kernels": dict(result.kernels), "read_hash_s": spent["read_hash"],
                  "seriatim_write_s": spent["seriatim"], "aggregate_write_s": spent["aggregate"],
                  "files": files}))
if len(sys.argv) > 3 and sys.argv[3] == "split":
    print(json.dumps({"split": split(sys.argv[1], driver)}))
"""

# Defined in the child before CHILD's run.
SPLIT = '''
"""Divide a valuation's projection time by ablation, in the measuring child.

`full`: the valuation's aggregate request. `no_reduction`: the same projection with no
aggregate columns, so nothing is added into path totals; the difference is the reduction.
`independent`: a kernel restricted to the scenario-independent columns, projected with the
full kernel's scenario tiles, so it repeats that work once per tile over the same work
items. The rest of `no_reduction` is the scenario-dependent cost. Best of two.
"""
import time

from avk.api import check
from avk.assumptions.lowering import lower
from avk.model.executor import OutputRequest, default_scenario_tile, project
from avk.model.kernel import compile_product
from avk.runs.cases import case_parameters
from avk.runs.check import run_factory
from avk.runs.valuation import Valuation
from avk.runs.valuation import kernel_label as _label


def split(config, driver):
    report = check(config)
    factory = run_factory(report.config)
    definition = factory.definition()
    bases = tuple(getattr(definition, "BASES", ()))
    kernel = compile_product(definition, bases=bases, driver=driver)
    schema = factory.valuation_output_schema(report.config.run_type, report.points.frame)
    labels = [_label(kernel, column, basis) for _, column, basis in schema.entries]
    for num, den, basis, _ in factory.aggregate_ratios(schema).values():
        labels += [_label(kernel, num, basis), _label(kernel, den, basis)]
    aggregate = tuple(dict.fromkeys(labels))
    months = report.config.projection_term * 12
    parameters = {
        **Valuation.parameters,
        **case_parameters(None, months, dynamic_lapse=report.config.dynamic_lapse),
    }
    inputs = lower(report.contexts, report.points, report.scenarios, kernel, parameters)
    independent = list(kernel.layout.keys[: kernel.layout.independent])
    restricted = compile_product(definition, bases=bases, outputs=independent, driver=driver)
    restricted_inputs = lower(
        report.contexts, report.points, report.scenarios, restricted, parameters
    )
    batch = report.config.batch_size

    def best(kernel, inputs, request, **options):
        times = []
        for _ in range(2):
            started = time.perf_counter()
            project(kernel, inputs, request, **options)
            times.append(time.perf_counter() - started)
        return min(times)

    paths = inputs.paths
    tile = default_scenario_tile(kernel, paths, len(aggregate), months)
    tiles = -(-paths // tile)
    full = best(kernel, inputs, OutputRequest(aggregate=aggregate, batch_size=batch))
    bare = best(kernel, inputs, OutputRequest(batch_size=batch))
    independent_s = best(
        restricted, restricted_inputs, OutputRequest(batch_size=batch), scenario_tile=tile
    )
    return {
        "full_s": full,
        "no_reduction_s": bare,
        "scenario_tile": tile,
        "scenario_tiles": tiles,
        "independent_s": independent_s,
        "dependent_s": bare - independent_s,
        "reduction_s": full - bare,
        "aggregate_columns": len(aggregate),
        "independent_aggregate_columns": sum(
            kernel.columns.index(label) < kernel.layout.independent for label in aggregate
        ),
        "columns": len(kernel.columns),
        "independent_columns": kernel.layout.independent,
    }
'''


def folder_bytes(folder: Path) -> int:
    total = 0
    for root, _, names in os.walk(folder):
        for name in names:
            try:
                total += (Path(root) / name).stat().st_size
            except OSError:
                pass
    return total


def book(work: Path, product: str, policies: int, term: int) -> tuple[Path, dict]:
    folder = work / f"book-{product}-{policies}-{term}"
    file = folder / "valuation.json"
    if not file.exists():
        generated = generate(folder, product, policies, SEED)
        config = json.loads(generated.read_text())
        config["Projection_Term"] = term
        if product == "UNIT_LINKED":
            # Grow the funds with each path's asset returns, as a stochastic run does.
            location = config["Inputs"]["Replace"]["product_parameters"]["Path"]
            parameters = Path(location)
            if not parameters.is_absolute():
                parameters = folder / parameters
            frame = pl.read_csv(parameters)
            frame.with_columns(
                pl.when(
                    (pl.col("product") == "UNIT_LINKED")
                    & (pl.col("parameter") == "mc_fund_return_source")
                )
                .then(1.0)
                .otherwise(pl.col("value"))
                .alias("value")
            ).write_csv(parameters)
        file.write_text(json.dumps(config))
    return file, json.loads(file.read_text())


def paths_file(file: Path, paths: int, pattern: str = "distinct") -> Path:
    suffix = "" if pattern == "distinct" else f"-{pattern}"
    target = file.parent / f"paths-{paths}{suffix}.parquet"
    if not target.exists():
        base = check(file).scenarios
        assert base is not None
        variables = {name: np.repeat(v, paths, axis=0) for name, v in base.variables.items()}
        rng = np.random.default_rng(7)
        for name, scale, shape in (
            ("roi", RATE_SHIFT, (paths, 1)),
            ("reference_forward", RATE_SHIFT, (paths, 1)),
            ("ret_eq_large", EQUITY_SHIFT, (paths, base.variables["roi"].shape[1])),
        ):
            if name in variables:
                shift = rng.normal(0.0, scale, size=shape)
                shift[0] = 0.0
                if pattern == "identical":
                    shift.fill(0)
                elif pattern == "mixed":
                    shift[1::3] = 0.0
                    shift[::3] = 0.0
                variables[name] = variables[name] + shift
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


def host() -> dict:
    cpu = platform.processor()
    if sys.platform == "win32":
        try:
            cpu = subprocess.run(
                ["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor).Name"],
                capture_output=True,
                text=True,
                timeout=60,
            ).stdout.strip()
        except OSError:
            pass
    elif os.path.exists("/proc/cpuinfo"):
        with open("/proc/cpuinfo", encoding="utf-8") as stream:
            models = [row.partition(":")[2].strip() for row in stream if row[:10] == "model name"]
        cpu = models[0] if models else cpu
    battery = psutil.sensors_battery()
    memory = psutil.virtual_memory()
    return {
        "cpu": cpu,
        "logical_cpus": os.cpu_count(),
        "physical_cpus": psutil.cpu_count(logical=False),
        "memory_gib": round(memory.total / 2**30, 1),
        "available_gib": round(memory.available / 2**30, 1),
        "mains_power": None if battery is None else battery.power_plugged,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "packages": {
            name: version(name)
            for name in ("actuary-valuation-kit", "numba", "llvmlite", "numpy", "polars")
        },
    }


def measure(
    config: Path,
    temp: Path,
    *,
    threads: int | None,
    cache: Path | None,
    driver: str,
    split: bool,
    source: str | None,
) -> dict:
    env = {**os.environ, "TMP": str(temp), "TEMP": str(temp), "TMPDIR": str(temp)}
    if source is not None:
        env["PYTHONPATH"] = source
    if threads is not None:
        env["NUMBA_NUM_THREADS"] = str(threads)
    if cache is not None:
        env.pop("NUMBA_CACHE_DIR", None)
        env["AVK_CACHE_DIR"] = str(cache)
    # The split helper needs this checkout's executor; other runs may use another source.
    command = [sys.executable, "-c", SPLIT + CHILD if split else CHILD, str(config), driver]
    if split:
        command.append("split")
    started = time.perf_counter()
    child = subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env
    )
    peaks = {"rss": 0, "disk": 0}
    done = threading.Event()

    def sample() -> None:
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
    out, err = child.communicate(timeout=7200)
    child_wall = time.perf_counter() - started
    done.set()
    sampler.join()
    if child.returncode:
        raise SystemExit(f"case failed: {config}\n{out}\n{err}")
    lines = [json.loads(line) for line in out.strip().splitlines() if line.startswith("{")]
    report = lines[0]
    for extra in lines[1:]:
        report.update(extra)
    return {
        **report,
        "child_wall": child_wall,
        "sampled_peak_rss_bytes": peaks["rss"],
        "temp_disk_bytes": peaks["disk"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--product", default="TERM")
    parser.add_argument("--policies", type=int, nargs="+", default=[10_000])
    parser.add_argument("--paths", type=int, nargs="+", default=[1, 10, 100])
    parser.add_argument("--pattern", choices=("identical", "mixed", "distinct"), default="distinct")
    parser.add_argument("--term", type=int, default=31, help="projection years")
    parser.add_argument("--modes", nargs="+", default=["standard", "aggregate"])
    parser.add_argument("--batch", type=int, default=8192)
    parser.add_argument("--threads", type=int)
    parser.add_argument("--repeats", type=int, default=3, help="warm runs per case")
    parser.add_argument("--cold", action="store_true", help="first run on an empty cache")
    parser.add_argument("--split", action="store_true", help="split projection time")
    parser.add_argument("--driver", choices=("lanes", "reference"), default="lanes")
    parser.add_argument("--source", help="a checkout's src folder for the children")
    parser.add_argument("--work", type=Path, help="keep books here (default: temporary)")
    args = parser.parse_args()
    work = args.work.resolve() if args.work else Path(tempfile.mkdtemp(prefix="avk-release-"))
    work.mkdir(parents=True, exist_ok=True)
    print(json.dumps({"host": host(), "threads": args.threads, "seed": SEED}), flush=True)
    cold_pending = args.cold
    for policies in args.policies:
        file, base = book(work, args.product, policies, args.term)
        for paths in args.paths:
            scenarios = paths_file(file, paths, args.pattern)
            for mode in args.modes:
                config = {
                    **base,
                    "Batch_Size": args.batch,
                    "Output_seriatim_cf_flag": 0,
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
                if mode == "aggregate":
                    config["Output_Request"] = {"Aggregate_Only": True}
                run_file = file.parent / f"run-{paths}-{mode}.json"
                run_file.write_text(json.dumps(config))
                trials = ["cold"] if cold_pending else []
                cold_pending = False
                trials += [f"warm-{n + 1}" for n in range(args.repeats)]
                for trial in trials:
                    temp = work / "tmp" / f"{policies}-{paths}-{mode}-{trial}"
                    temp.mkdir(parents=True, exist_ok=True)
                    cache = work / "tmp" / "cold-cache" if trial == "cold" else None
                    if cache is not None:
                        shutil.rmtree(cache, ignore_errors=True)
                    result = measure(
                        run_file,
                        temp,
                        threads=args.threads,
                        cache=cache,
                        driver=args.driver,
                        split=args.split and trial == trials[-1],
                        source=args.source,
                    )
                    output = Path(config["Output_path"])
                    written = folder_bytes(output)
                    reports = sum(result["files"].values())
                    print(
                        json.dumps(
                            {
                                "product": args.product,
                                "policies": policies,
                                "paths": paths,
                                "pattern": args.pattern,
                                "months": args.term * 12,
                                "mode": mode,
                                "trial": trial,
                                "driver": args.driver,
                                "source": args.source or "installed",
                                "batch": args.batch,
                                "report_bytes": reports,
                                "bytes_written": written,
                                "report_bytes_per_path": reports / paths,
                                **result,
                            }
                        ),
                        flush=True,
                    )
                    shutil.rmtree(output, ignore_errors=True)
                    shutil.rmtree(temp, ignore_errors=True)
                    if cache is not None:
                        shutil.rmtree(cache, ignore_errors=True)


if __name__ == "__main__":
    main()
