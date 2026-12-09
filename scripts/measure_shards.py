"""Measure a sharded job against the one-process job on a generated TERM book.

For each case the script submits the run as one job, then splits it, works the shards in
local worker processes and combines them. It prints one JSON line per case: elapsed seconds
by step, the stored contribution bytes (spill), the bytes the combine read (what a
distributed combine would transfer), and whether every result file is byte-identical.

    uv run python scripts/measure_shards.py --work <folder> --policies 10000 --paths 1 20
"""

import argparse
import json
import shutil
import time
from dataclasses import replace
from pathlib import Path

import numpy as np

from avk.api import (
    check,
    combine_job,
    job_result,
    job_shards,
    split_job,
    submit_job,
    work_job,
)
from avk.demo.generate import generate
from avk.esg.library import write_parquet


def book(folder: Path, policies: int, paths: int) -> Path:
    file = generate(folder, "TERM", policies, 209)
    if paths == 1:
        return file
    config = json.loads(file.read_text())
    base = check(file).scenarios
    assert base is not None
    variables = {name: np.repeat(values, paths, axis=0) for name, values in base.variables.items()}
    shifts = np.random.default_rng(209).normal(0.0, 0.002, size=(paths, 1))
    variables["roi"] = variables["roi"] + shifts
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
    file.write_text(json.dumps(config))
    return file


def measure(
    work: Path, policies: int, paths: int, blocks: int, path_shard: int | None, processes: int
) -> dict[str, object]:
    folder = work / f"p{policies}-s{paths}-b{blocks}-q{path_shard or 0}-w{processes}"
    shutil.rmtree(folder, ignore_errors=True)
    file = book(folder / "book", policies, paths)
    store = folder / "store"
    started = time.perf_counter()
    one = submit_job(file, store=store)
    one_seconds = time.perf_counter() - started
    assert one.state == "succeeded", one.error
    started = time.perf_counter()
    split = split_job(file, store=store, blocks_per_shard=blocks, paths_per_shard=path_shard)
    split_seconds = time.perf_counter() - started
    started = time.perf_counter()
    worked = work_job(split.job_id, store=store, processes=processes)
    work_seconds = time.perf_counter() - started
    assert worked.complete, worked.counts()
    started = time.perf_counter()
    combined = combine_job(split.job_id, store=store)
    combine_seconds = time.perf_counter() - started
    assert combined.state == "succeeded", combined.error
    left, right = job_result(one.job_id, store=store), job_result(split.job_id, store=store)
    identical = (
        all(
            (entry.csv, entry.parquet)
            == (right.entry(entry.name).csv, right.entry(entry.name).parquet)
            for entry in left.manifest.results
        )
        and left.names == right.names
    )
    summary = right.manifest.shards
    assert summary is not None
    shards = job_shards(split.job_id, store=store).shards
    return {
        "policies": policies,
        "paths": paths,
        "months": right.manifest.run.projection_term * 12
        if right.manifest.run.projection_term
        else None,
        "blocks_per_shard": blocks,
        "paths_per_shard": path_shard,
        "processes": processes,
        "shards": len(shards),
        "one_process_seconds": round(one_seconds, 3),
        "split_seconds": round(split_seconds, 3),
        "work_seconds": round(work_seconds, 3),
        "combine_seconds": round(combine_seconds, 3),
        "shard_compute_seconds": round(summary.shard_seconds, 3),
        "combine_reduce_seconds": round(summary.combine_seconds, 3),
        "contribution_bytes": summary.contribution_bytes,
        "bytes_read": summary.bytes_read,
        "result_bytes": sum(
            entry.csv.bytes + entry.parquet.bytes for entry in right.manifest.results
        ),
        "identical": identical,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--policies", type=int, nargs="+", default=[10_000])
    parser.add_argument("--paths", type=int, nargs="+", default=[1])
    parser.add_argument("--blocks-per-shard", type=int, default=2)
    parser.add_argument("--paths-per-shard", type=int)
    parser.add_argument("--processes", type=int, default=2)
    args = parser.parse_args()
    for policies in args.policies:
        for paths in args.paths:
            line = measure(
                args.work.resolve(),
                policies,
                paths,
                args.blocks_per_shard,
                args.paths_per_shard,
                args.processes,
            )
            print(json.dumps(line), flush=True)


if __name__ == "__main__":
    main()
