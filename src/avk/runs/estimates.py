"""How long a run will take, from recorded runs of the same kind on the same processor.

Every run records its workload and its stage seconds. `estimate_run` finds the records that
differ from the new run only in size, fits seconds = fixed + rate x size, and reports a range
from how well the fit predicts each record when that record is left out. Without such a record
it says so instead of guessing. Compiling is reported apart from running: it happens only
when the kernel is not already compiled here, and its time does not depend on the book. A
processor is matched by name, so records copied from a similar computer count as this one's.
"""

import hashlib
import json
import platform
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from importlib.metadata import version
from pathlib import Path
from statistics import median
from typing import Any

import numpy as np
from numba import get_num_threads
from pydantic import BaseModel

from avk.runs.check import CheckReport, check
from avk.runs.config import RunConfig
from avk.runs.partition import ACTIVE as PARTITION
from avk.runs.readiness import run_kernels
from avk.runtime.progress import ACTIVE

RECORD = "run_record.json"
# The narrowest range ever quoted, and the range when the fit cannot be tested.
LEAST_SPREAD = 0.15
UNTESTED_SPREAD = 0.5


@dataclass(frozen=True)
class Workload:
    """What decides a run's time. Only `policies` and `paths` may differ between runs whose
    times are compared."""

    run_type: str
    products: tuple[str, ...]
    policies: int
    paths: int
    months: int
    cases: int
    stresses: int
    detail: bool  # writes a row per policy and month
    aggregate_only: bool
    summary: bool  # writes a scenario summary
    streamed: bool
    batch_size: int
    options: str  # which options the run file sets, as a digest
    threads: int
    processor: str

    @property
    def size(self) -> int:
        return self.policies * self.paths

    def kind(self, kernels: Mapping[str, str]) -> tuple[object, ...]:
        fixed = {k: v for k, v in asdict(self).items() if k not in ("policies", "paths")}
        return (*fixed.values(), tuple(sorted(kernels.items())))


@dataclass(frozen=True)
class RunEstimate:
    seconds: float | None  # running, without compiling; None without comparable runs
    low: float | None
    high: float | None
    runs: int  # comparable records used
    compiled: bool  # every kernel is compiled here, so the run only loads it
    compile_seconds: float | None  # 0 when compiled; None when no build is on record
    note: str


def _shape(value: Any) -> Any:
    """What a setting asks for, without numbers, dates and file names that change monthly."""
    if isinstance(value, dict):
        return {key: _shape(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_shape(item) for item in value]
    if (
        value is None
        or isinstance(value, bool)
        or (isinstance(value, str) and value.isidentifier())
    ):
        return value
    return type(value).__name__


def _options(*blocks: Any) -> str:
    text = json.dumps([_shape(block) for block in blocks], sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def workload(report: CheckReport) -> Workload:
    """The checked run's workload on this computer."""
    from avk.runs.solvency_ii import Checked

    config = report.config
    books = [report]
    opening_options: tuple[object, ...] = ()
    if isinstance(report, Checked):
        opening, _ = report.opening
        books.append(opening)
        earlier = opening.config
        opening_options = (
            earlier.solvency_ii,
            earlier.dynamic_lapse,
            earlier.device,
            f"term_{earlier.projection_term}",
            f"batch_{earlier.batch_size}",
        )
    children = [c for book in books for c in (book.products or {"": book}).values()]
    request = config.output_request
    paths = max((len(c.scenarios.ids) for c in children if c.scenarios is not None), default=1)
    if report.reserve_paths:
        paths = sum(len(s.ids) for s in report.reserve_paths.values())
    return Workload(
        run_type=config.run_type,
        products=(
            *config.products_to_run,
            *(f"Opening_Run/{code}" for book in books[1:] for code in book.config.products_to_run),
        ),
        policies=sum(c.points.frame.height for c in children if c.points is not None),
        paths=paths,
        months=config.projection_term * 12,
        cases=len(report.cases),
        stresses=len(report.stresses),
        detail=config.output_seriatim_cf_flag == 1,
        aggregate_only=request is not None and request.aggregate_only,
        summary=config.scenario_summary is not None,
        streamed=any(c.streamed_policies for c in children),
        batch_size=config.batch_size,
        options=_options(
            *(
                block.model_dump(mode="json") if isinstance(block, BaseModel) else block
                for block in (
                    config.ifrs17,
                    config.technical_provisions,
                    config.scenario_summary,
                    request,
                    config.dynamic_lapse,
                    # Older records have no such block: leave it out of their digest.
                    *filter(
                        None,
                        (
                            config.solvency_ii,
                            config.us_reserves,
                            config.us_annuity_reserves,
                            config.us_gaap,
                        ),
                    ),
                    *opening_options,
                )
            )
        ),
        threads=int(get_num_threads()),  # type: ignore[no-untyped-call]
        processor=platform.processor() or platform.machine(),
    )


def record_workload(report: CheckReport) -> None:
    """Keep the checked run's workload in its run record, for later estimates. Planning,
    working on or combining a split job is not a complete run, so it keeps none."""
    audit = ACTIVE.get()
    if audit is not None and PARTITION.get() is None:
        audit.record["workload"] = asdict(workload(report))


def read_history(folders: Iterable[str | Path], *, limit: int = 200) -> list[dict[str, Any]]:
    """The newest completed run records below `folders` that carry a workload."""
    files = {file for folder in folders for file in Path(folder).rglob(RECORD) if file.is_file()}
    found = []
    for file in sorted(files, key=lambda item: item.stat().st_mtime, reverse=True):
        try:
            record = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if record.get("status") == "completed" and isinstance(record.get("workload"), dict):
            found.append(record)
            if len(found) == limit:
                break
    return found


def _past(record: Mapping[str, Any]) -> Workload | None:
    try:
        raw = dict(record["workload"])
        return Workload(**{**raw, "products": tuple(raw["products"])})
    except (KeyError, TypeError):  # written by another version
        return None


def _fit(points: Sequence[tuple[float, float]], size: float) -> float:
    """Seconds at `size` from (size, seconds): a fixed part and a rate, neither negative,
    with every record's relative error weighing the same."""
    x, t = (np.array(column, dtype=np.float64) for column in zip(*points, strict=True))
    if np.unique(x).size == 1:
        # One size says nothing about the fixed part. Scale up, never down.
        return float(np.median(t) * max(1.0, size / x[0]))
    best = (np.inf, 0.0, 0.0)
    for columns in ((1.0 / t, x / t), (None, x / t), (1.0 / t, None)):
        used = [c for c in columns if c is not None]
        solved = np.linalg.lstsq(np.stack(used, axis=1), np.ones_like(t), rcond=None)[0]
        values = iter(solved)
        fixed, rate = (float(next(values)) if c is not None else 0.0 for c in columns)
        if fixed < 0 or rate < 0:
            continue
        error = float(np.sum(((fixed + rate * x) / t - 1.0) ** 2))
        if error < best[0]:
            best = (error, fixed, rate)
    return best[1] + best[2] * size


def predict(
    target: Workload, kernels: Mapping[str, str], history: Iterable[Mapping[str, Any]]
) -> tuple[float, float, float, int, float] | None:
    """Seconds, low, high, the number of records used and the largest size among them, or None
    without a comparable run."""
    kind = target.kind(kernels)
    points = []
    for record in history:
        past = _past(record)
        if past is None or past.kind(record.get("kernel_identities", {})) != kind:
            continue
        timings = record.get("timings", {})
        seconds = timings.get("wall", 0.0) - timings.get("stage_compile", 0.0)
        if seconds > 0 and past.size > 0:
            points.append((float(past.size), float(seconds)))
    if not points:
        return None
    seconds = _fit(points, target.size)
    sizes = {size for size, _ in points}
    spread = UNTESTED_SPREAD
    if len(points) >= 3 and len(sizes) >= 2:
        ratios = [
            _fit([*points[:i], *points[i + 1 :]], size) / actual
            for i, (size, actual) in enumerate(points)
        ]
        spread = max(LEAST_SPREAD, max(max(ratio, 1.0 / ratio) - 1.0 for ratio in ratios))
    if target.size > 4 * max(sizes):
        spread = max(spread, UNTESTED_SPREAD)  # far beyond anything recorded
    return seconds, seconds / (1.0 + spread), seconds * (1.0 + spread), len(points), max(sizes)


def _build_seconds(
    identities: Iterable[str], processor: str, history: Iterable[Mapping[str, Any]]
) -> float | None:
    """The recorded time to compile these kernels here, or None if one was never recorded."""
    builds: dict[str, list[float]] = {}
    for record in history:
        if (record.get("workload") or {}).get("processor") != processor:
            continue
        for build in record.get("kernel_builds", ()):
            if not build.get("cache_hit"):
                builds.setdefault(build["identity"], []).append(build["seconds"])
    total = 0.0
    for identity in identities:
        if identity not in builds:
            return None
        total += median(builds[identity])
    return total


def estimate_run(
    config: str | Path | RunConfig,
    *,
    history: Iterable[str | Path],
    root: str | Path | None = None,
) -> RunEstimate:
    """Check the run file and estimate its time from the run records below `history`."""
    report = check(config, root=root)
    target = workload(report)
    kernels = run_kernels(report.config, root=root)
    identities = {info.code: info.identity or "" for info in kernels}
    engine = version("actuary-valuation-kit")
    records = [
        record
        for record in read_history(history)
        if record.get("engine_version") == engine and not record.get("diagnostics_path")
    ]
    missing = [info.identity or "" for info in kernels if not info.compiled]
    build = _build_seconds(missing, target.processor, records) if missing else 0.0
    found = predict(target, identities, records)
    if found is None:
        note = "No completed run of this kind is on record, so there is no time estimate."
        return RunEstimate(None, None, None, 0, not missing, build, note)
    seconds, low, high, runs, largest = found
    note = (
        f"From {runs} recorded run{'s' if runs != 1 else ''} with the same options and formulas "
        f"on this type of processor with {target.threads} threads."
    )
    if target.size > 4 * largest:
        note += f" This run is {target.size / largest:.0f} times the largest of them."
    if missing:
        note += (
            " The formulas must also be compiled first."
            if build is not None
            else " The formulas must also be compiled first, and that time is not on record."
        )
    return RunEstimate(seconds, low, high, runs, not missing, build, note)
