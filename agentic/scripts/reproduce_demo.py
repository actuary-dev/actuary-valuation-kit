"""Reproduce the saved demo (tests/saved/demo/<count>) through the agent layer.

Phase `run` regenerates each invented demo book with the engine's CLI and runs every mode that
has saved tables, through `avk.api.run`. Phase `verify` ingests each output folder into a run
store (copying run_record.json, hashing every file, CSV to Parquet with identifier and text
columns as text) and compares every ingested reporting table with its saved table under
`avk.testing.parity`. It also closes every IFRS 17 roll-forward and every identity of the
semantic layer through the measure resolver, on the reproduced runs and on the saved demo.
Results go to a JSON report. Phase `report` renders that report as the reproduction section
of docs/m0-evidence.md (`--evidence`), so the evidence table is never typed by hand.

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
from typing import TYPE_CHECKING, Any, BinaryIO

if TYPE_CHECKING:
    from avk_agents.catalog.run_store import RunStore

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
    runs: list[dict[str, Any]] = []
    report: dict[str, Any] = {
        "engine_build": engine.model_dump(),
        "count": count,
        "seed": SEED,
        "runs": runs,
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
            runs.append(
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
    checks_by_source = {
        "reproduced": semantic_checks(store, [r["run_id"] for r in runs]),
        "saved": saved_checks(work / "saved-store", count, selected),
    }
    report["checks"] = checks_by_source
    for source, checks in checks_by_source.items():
        failures += sum(not c["closes"] for c in checks["rollforward"])
        failures += sum(not c["holds"] for c in checks["identities"])
        print(source, "checks:", {k: len(v) for k, v in checks.items()}, flush=True)
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return failures


BALANCES = ("csm", "loss_component", "ri_csm", "loss_recovery_component")


def semantic_checks(store: RunStore, run_ids: list[str]) -> dict[str, list[dict[str, object]]]:
    """Every roll-forward balance and every applicable identity, on the Base case of each run,
    through the measure resolver (the M0 exit criteria)."""
    from avk_agents.catalog.duckdb_catalog import Catalog
    from avk_agents.catalog.measures import Resolver
    from avk_agents.semantic.registry import load

    resolver = Resolver(Catalog(store))
    rollforwards: list[dict[str, object]] = []
    identities: list[dict[str, object]] = []
    for run_id in run_ids:
        ref = store.ref(run_id)
        (product,) = ref.products
        names = {table.name for table in store.files(run_id).tables}
        if "IFRS17_rollforward" in names:
            for balance in BALANCES:
                waterfall = resolver.get_rollforward(run_id, balance)
                rollforwards.append(
                    {
                        "product": product,
                        "balance": balance,
                        "rows": waterfall.rows,
                        "max_row_residual": waterfall.max_row_residual,
                        "max_residual": waterfall.max_residual,
                        "allowed": max(g.allowed for g in waterfall.groups),
                        "closes": waterfall.closes,
                        "release_sign_holds": waterfall.release_sign_holds,
                    }
                )
        for key, measure in sorted(load().measures.items()):
            if not measure.identity or not measure.applies_to(product):
                continue
            if ref.run_type not in measure.run_types or "IFRS17_rollforward" in names:
                continue
            result = resolver.check_identity(run_id, key)
            identities.append(
                {
                    "product": product,
                    "run_id": run_id,
                    "measure": key,
                    "step": result.total.step,
                    "residual": result.residual,
                    "allowed": result.allowed,
                    "holds": result.holds,
                }
            )
    return {"rollforward": rollforwards, "identities": identities}


def saved_checks(root: Path, count: int, selected: list[str]) -> dict[str, list[dict[str, object]]]:
    """The same checks on the saved demo tables, catalogued as saved references."""
    from avk_agents.catalog.ingest import ingest_saved
    from avk_agents.catalog.run_store import RunStore

    store = RunStore(root)
    manifest = SAVED / "MANIFEST.json"
    refs = [
        ingest_saved(store, SAVED / str(count) / product / mode, manifest, REPOSITORY)
        for product in selected
        for mode in saved_modes(count, product)
    ]
    return semantic_checks(store, [ref.run_id for ref in refs])


# Report --------------------------------------------------------------------------------------

EVIDENCE_BEGIN = "<!-- BEGIN REPRODUCTION (scripts/reproduce_demo.py report; do not edit) -->"
EVIDENCE_END = "<!-- END REPRODUCTION -->"


def _seconds(work: Path) -> dict[tuple[str, str], float]:
    """Engine seconds of each run, from the run phase's log (its last entry per run)."""
    log = work / "timings.jsonl"
    seconds: dict[tuple[str, str], float] = {}
    if log.is_file():
        for line in log.read_text(encoding="utf-8").splitlines():
            entry = json.loads(line)
            seconds[(entry["product"], entry["mode"])] = float(entry["seconds"])
    return seconds


def render_report(report: dict[str, Any], seconds: dict[tuple[str, str], float]) -> str:
    """The reproduction section of docs/m0-evidence.md, from a verify report."""
    runs = report["runs"]
    tables = [t for r in runs for t in r["tables"]]
    verdicts = {v: sum(t["verdict"] == v for t in tables) for v in VERDICTS}
    engine = report["engine_build"]
    lines = [
        f"Engine build: version `{engine['version']}`, wheel SHA-256 `{engine['wheel_sha256']}`, "
        f"commit `{engine['commit']}`. Books: {report['count']:,} invented policies per "
        f"product, seed {report['seed']}.",
        "",
        f"Across the {len(runs)} runs and {len(tables)} tables: {verdicts['bitwise']} tables "
        f"are bitwise equal, {verdicts['within_tolerance']} are within tolerance and "
        f"{verdicts['different']} differ.",
    ]
    if seconds:
        total = sum(seconds.get((r["product"], r["mode"]), 0.0) for r in runs)
        lines.append(f"The run phase took {total:,.0f} s of engine time for these runs.")
    lines += [
        "",
        "| Product | Mode | Run id | Seconds | Tables | Bitwise | Within tolerance | Different |",
        "|---|---|---|---:|---:|---:|---:|---:|",
    ]
    for run in sorted(runs, key=lambda r: (r["product"], r["mode"])):
        counts = [sum(t["verdict"] == v for t in run["tables"]) for v in VERDICTS]
        took = seconds.get((run["product"], run["mode"]))
        lines.append(
            f"| {run['product']} | {run['mode']} | `{run['run_id']}` | "
            f"{'' if took is None else f'{took:,.1f}'} | {len(run['tables'])} | "
            + " | ".join(str(c) for c in counts)
            + " |"
        )
    widest = sorted(
        (
            (stats["max_relative"], stats["max_scaled"], run["product"], run["mode"], t["table"], c)
            for run in runs
            for t in run["tables"]
            for c, stats in t["columns_using_tolerance"].items()
        ),
        reverse=True,
    )[:5]
    if widest:
        lines += [
            "",
            "Largest differences among the tables within tolerance (relative to the saved value, "
            "and scaled by the column's largest magnitude):",
            "",
            "| Product | Mode | Table | Column | Max relative | Max scaled |",
            "|---|---|---|---|---:|---:|",
        ]
        lines += [
            f"| {p} | {m} | `{table}` | `{column}` | {rel:.3g} | {scaled:.3g} |"
            for rel, scaled, p, m, table, column in widest
        ]
    for source in ("saved", "reproduced"):
        checks = report.get("checks", {}).get(source)
        if not checks:
            continue
        lines += [
            "",
            f"IFRS 17 roll-forwards, {source} runs (opening + movements = closing, per row and "
            "per product, value class):",
            "",
            "| Product | Balance | Rows | Max row residual | Max product residual | Allowed "
            "| Closes | Release sign holds |",
            "|---|---|---:|---:|---:|---:|---|---|",
        ]
        lines += [
            f"| {c['product']} | {c['balance']} | {c['rows']} | {c['max_row_residual']:.3g} | "
            f"{c['max_residual']:.3g} | {c['allowed']:.3g} | {c['closes']} | "
            f"{c['release_sign_holds']} |"
            for c in checks["rollforward"]
        ]
        lines += [
            "",
            f"Identities of the semantic layer, {source} runs (Base case of each run, value "
            "class; the largest residual over the product's runs, and whether all hold):",
            "",
            "| Product | Measure | Step | Runs | Largest residual | Allowed there | Holds |",
            "|---|---|---:|---:|---:|---:|---|",
        ]
        grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for c in checks["identities"]:
            grouped.setdefault((c["product"], c["measure"]), []).append(c)
        for (product, measure), group in sorted(grouped.items()):
            worst = max(group, key=lambda c: abs(c["residual"]))
            lines.append(
                f"| {product} | `{measure}` | {worst['step']} | {len(group)} | "
                f"{worst['residual']:.3g} | {worst['allowed']:.3g} | "
                f"{all(c['holds'] for c in group)} |"
            )
    return "\n".join(lines) + "\n"


VERDICTS = ("bitwise", "within_tolerance", "different")


def render_baseline() -> str:
    """The recorded engine baseline (catalog/engine_build.py), as written by rebaseline.py."""
    from avk_agents.catalog.engine_build import BASELINE

    rows = [
        ("Source commit (last change to `src/`)", BASELINE.source_commit),
        ("Source tree (`git rev-parse HEAD:src`)", BASELINE.source_tree),
        ("Engine version", BASELINE.engine_version),
        (f"Wheel SHA-256 ({BASELINE.wheel_recorded_on})", BASELINE.wheel_sha256),
        ("Saved-demo manifest SHA-256", BASELINE.saved_manifest_sha256),
        ("Saved tables SHA-256 (every manifest file)", BASELINE.saved_tables_sha256),
        ("`src/avk/testing/parity.py` SHA-256 (LF)", BASELINE.parity_sha256),
    ]
    lines = ["| Item | Value |", "|---|---|"]
    lines += [f"| {name} | `{value}` |" for name, value in rows]
    for machine, identities in BASELINE.kernel_identities.items():
        lines += ["", f"Valuation kernel identities on `{machine}`:", ""]
        lines += ["| Product | Kernel identity |", "|---|---|"]
        lines += [f"| {code} | `{sha}` |" for code, sha in identities.items()]
    return "\n".join(lines) + "\n"


def report_phase(work: Path, report_path: Path, evidence: Path | None) -> None:
    report = json.loads(report_path.read_text(encoding="utf-8"))
    section = "### Engine baseline\n\n" + render_baseline()
    section += "\n### Reproduction of the saved demo\n\n" + render_report(report, _seconds(work))
    if evidence is None:
        print(section, end="")
        return
    text = evidence.read_text(encoding="utf-8")
    begin, end = text.index(EVIDENCE_BEGIN), text.index(EVIDENCE_END)
    updated = text[: begin + len(EVIDENCE_BEGIN)] + "\n\n" + section + "\n" + text[end:]
    evidence.write_bytes(updated.encode("utf-8"))
    print(f"wrote the reproduction section of {evidence}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["run", "verify", "report"])
    parser.add_argument("work", type=Path, help="scratch folder for books and outputs")
    parser.add_argument("--count", type=int, default=10000)
    parser.add_argument("--products", nargs="+")
    parser.add_argument("--store", type=Path, help="run store root (verify)")
    parser.add_argument("--report", type=Path, help="JSON report path (verify, report)")
    parser.add_argument(
        "--evidence", type=Path, help="markdown file whose reproduction section to rewrite (report)"
    )
    parser.add_argument(
        "--lock", type=Path, help="engine lock file taken around each engine run (run)"
    )
    args = parser.parse_args()
    if args.phase == "run" and not os.environ.get("AVK_CACHE_DIR"):
        print("warning: AVK_CACHE_DIR is unset; kernels compile into the user cache", flush=True)
    selected = args.products or products(args.count)
    report = args.report or args.work / "reproduction.json"
    if args.phase == "run":
        run_phase(args.work, args.count, selected, args.work / "timings.jsonl", args.lock)
    elif args.phase == "verify":
        store = args.store or args.work / "runstore"
        failures = verify_phase(args.work, args.count, selected, store, report)
        raise SystemExit(1 if failures else 0)
    else:
        report_phase(args.work, report, args.evidence)


if __name__ == "__main__":
    main()
