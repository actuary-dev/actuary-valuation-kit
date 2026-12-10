"""Reproduce the saved demo (tests/saved/demo/<count>) through the agent layer.

Phase `run` regenerates each invented demo book with the engine's CLI and runs every mode that
has saved tables, through `avk.api.run`. Phase `verify` ingests each output folder into a run
store (copying run_record.json, hashing every file, CSV to Parquet with identifier and text
columns as text) and compares every ingested reporting table with its saved table under
`avk.testing.parity`. Results go to a JSON report.

Set AVK_CACHE_DIR to a persistent kernel cache: a cold UNIT_LINKED or PARTICIPATING kernel takes
minutes to compile.

`--lock FILE` serialises engine work across sessions (plan section 11, M0 "kernel warm-up"): the
run phase holds an exclusive lock on byte 0 of FILE around each engine run, never around the
whole batch, so other engine users interleave between runs. On POSIX this is flock(2), the lock
`flock(1)` takes; on Windows it is `msvcrt.locking` on byte 0. Both release when the process
exits, so a crash never leaves a stale lock.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

REPOSITORY = Path(__file__).resolve().parents[2]
SAVED = REPOSITORY / "tests" / "saved" / "demo"
SEED = 209
LOCK_RETRY_SECONDS = 2.0


def saved_modes(count: int, product: str) -> list[str]:
    return sorted(p.name for p in (SAVED / str(count) / product).iterdir() if p.is_dir())


def products(count: int) -> list[str]:
    return sorted(p.name for p in (SAVED / str(count)).iterdir() if p.is_dir())


def avk_cli() -> str:
    return str(Path(sys.executable).with_name("avk"))


if sys.platform == "win32":
    import msvcrt

    def _acquire(handle: BinaryIO) -> None:
        """Lock byte 0, retrying: LK_LOCK gives up after ten one-second tries."""
        while True:
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                return
            except OSError:
                time.sleep(LOCK_RETRY_SECONDS)

    def _release(handle: BinaryIO) -> None:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _acquire(handle: BinaryIO) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)

    def _release(handle: BinaryIO) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


@contextmanager
def engine_lock(path: Path | None) -> Iterator[None]:
    """Hold the machine-wide engine lock, if given: flock(2) on POSIX (what `flock(1)` takes),
    byte 0 through `msvcrt.locking` on Windows. Both interoperate with any process that locks
    the same file the same way."""
    if path is None:
        yield
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(exist_ok=True)
    with path.open("r+b") as handle:
        started = time.monotonic()
        _acquire(handle)
        waited = time.monotonic() - started
        if waited >= 1:
            print(f"[engine-lock] acquired after {waited:.0f}s", file=sys.stderr, flush=True)
        try:
            yield
        finally:
            _release(handle)


def run_phase(work: Path, count: int, selected: list[str], log: Path, lock: Path | None) -> None:
    """Run every saved mode, taking `lock` around each engine run so that other engine users
    can interleave between runs instead of waiting for the whole reproduction."""
    from avk.api import run

    for product in selected:
        book = work / str(count) / product
        if not (book / "valuation.json").is_file():
            command = [avk_cli(), "demo", "generate", str(book), "--product", product]
            command += ["--count", str(count), "--seed", str(SEED)]
            subprocess.run(command, check=True)
        for mode in saved_modes(count, product):
            record = book / "output" / mode / "run_record.json"
            if record.is_file() and json.loads(record.read_text())["status"] == "completed":
                continue
            with engine_lock(lock):
                started = time.perf_counter()
                result = run(book / f"{mode}.json")
                seconds = round(time.perf_counter() - started, 1)
            entry = {
                "product": product,
                "mode": mode,
                "seconds": seconds,
                "kernels": {code: identity[:16] for code, identity in result.kernels.items()},
                "cache_hits": dict(result.cache_hits),
                "timings": dict(result.timings),
            }
            with log.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, default=str) + "\n")
            print(json.dumps(entry, default=str), flush=True)


def verify_phase(work: Path, count: int, selected: list[str], store_root: Path, out: Path) -> int:
    from avk_agents.analytics.parity_bridge import reproduces
    from avk_agents.catalog.engine_build import EngineBuild
    from avk_agents.catalog.ingest import ingest_run
    from avk_agents.catalog.run_store import RunStore

    engine = EngineBuild.from_checkout(REPOSITORY, work / "wheel")
    store = RunStore(store_root)
    report: dict[str, object] = {
        "engine_build": engine.model_dump(),
        "count": count,
        "seed": SEED,
        "runs": [],
    }
    failures = 0
    for product in selected:
        book = work / str(count) / product
        for mode in saved_modes(count, product):
            ref = ingest_run(
                store,
                book / "output" / mode,
                engine,
                purpose=f"M0 reproduction of saved demo {count}/{product}/{mode}",
            )
            saved = SAVED / str(count) / product / mode
            tables = []
            for golden in sorted(saved.rglob("*.parquet")):
                relative = golden.relative_to(saved).as_posix()
                result = reproduces(store.table_path(ref.run_id, relative), golden)
                tables.append(
                    {
                        "table": relative,
                        "verdict": result.verdict,
                        "errors": list(result.errors),
                        "columns_using_tolerance": {
                            c.name: {"max_relative": c.max_relative, "max_scaled": c.max_scaled}
                            for c in result.columns
                            if c.max_relative or c.max_scaled or c.mismatches
                        },
                    }
                )
                failures += result.verdict == "different"
            report["runs"].append(  # type: ignore[attr-defined]
                {
                    "product": product,
                    "mode": mode,
                    "run_id": ref.run_id,
                    "kernel_identities": ref.kernel_identities,
                    "inputs": len(ref.inputs),
                    "tables": tables,
                }
            )
            print(product, mode, ref.run_id, [t["verdict"] for t in tables], flush=True)
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return failures


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["run", "verify"])
    parser.add_argument("work", type=Path, help="scratch folder for books and outputs")
    parser.add_argument("--count", type=int, default=10000)
    parser.add_argument("--products", nargs="+")
    parser.add_argument("--store", type=Path, help="run store root (verify)")
    parser.add_argument("--report", type=Path, help="JSON report path (verify)")
    parser.add_argument(
        "--lock", type=Path, help="engine lock file taken around each engine run (run)"
    )
    args = parser.parse_args()
    if not os.environ.get("AVK_CACHE_DIR"):
        print("warning: AVK_CACHE_DIR is unset; kernels compile into the user cache", flush=True)
    selected = args.products or products(args.count)
    if args.phase == "run":
        run_phase(args.work, args.count, selected, args.work / "timings.jsonl", args.lock)
    else:
        store = args.store or args.work / "runstore"
        report = args.report or args.work / "reproduction.json"
        failures = verify_phase(args.work, args.count, selected, store, report)
        raise SystemExit(1 if failures else 0)


if __name__ == "__main__":
    main()
