"""Logical input names, scrubbed messages, the verified result inventory and the manifest."""

import hashlib
import json
import ntpath
import os
import platform
import re
from collections.abc import Iterable, Mapping
from datetime import datetime
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as package_version
from pathlib import Path
from typing import Any

from avk.outputs.typed import TypedResults
from avk.runs.build import build_identity
from avk.runs.jobs.records import (
    Column,
    Engine,
    FileDigest,
    Governance,
    InputEntry,
    Manifest,
    ProductIdentity,
    ResultEntry,
    RunSummary,
    Source,
    TerminalState,
)
from avk.runs.jobs.store import AUDIT_FILES, JobError

LIBRARIES = ("numpy", "numba", "polars", "pyarrow", "pydantic")

# Credentials in a connection URL (scheme://user:secret@host) and key=value secrets.
_URL_CREDENTIALS = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^\s/@:]+(?::[^\s/@]*)?@")
_SECRET_VALUES = re.compile(
    r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key)(\s*[=:]\s*)([^\s,;'\"]+)"
)
# Absolute paths left after the known locations are replaced: drive, UNC and POSIX forms.
_WINDOWS_PATH = re.compile(
    r"(?<![A-Za-z0-9])[A-Za-z]:(?:\\\\|\\|/)(?:[^\\/\r\n\"'<>|:*?]+(?:\\\\|\\|/))*"
    r"[^\\/\r\n\"'<>|:*?\s,;)]*"
)
_UNC_PATH = re.compile(r"(?:\\\\){1,2}[^\s\\/\"']+(?:\\\\|\\)[^\s\"'<>|,;)]*")
# A path of at least one folder, or a file at the root: `/month` alone is not a path.
_POSIX_PATH = re.compile(
    r"(?<![\w.~:<>/])/(?:(?:[^/\s\"'<>|:;,]+/)+[^/\s\"'<>|:;,)]*"
    r"|[^/\s\"'<>|:;,)]+\.[A-Za-z]\w{0,7}\b)"
)


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _key(path: str | Path) -> str:
    return os.path.normcase(os.path.realpath(path))


class Scrubber:
    """Removes local paths and credentials from text that leaves the store.

    Known locations become their logical names (`<input:mortality>`, `<attempt>`); any other
    absolute path becomes `<path>`.
    """

    def __init__(self, known: Mapping[str, str] | None = None) -> None:
        self.known: dict[str, str] = {}
        for path, token in (known or {}).items():
            self.add(path, token)

    def add(self, path: str | Path, token: str) -> None:
        raw = os.fspath(path)
        # A Windows path scrubbed on another system keeps its drive form: made absolute
        # there it would become a relative path under the current folder and never match.
        windows_elsewhere = ntpath.isabs(raw) and not os.path.isabs(raw)
        text = ntpath.normpath(raw) if windows_elsewhere else os.path.abspath(raw)
        for variant in {text, text.replace("\\", "/"), text.replace("\\", "\\\\")}:
            self.known.setdefault(variant, token)

    def __call__(self, text: str) -> str:
        for path in sorted(self.known, key=len, reverse=True):
            replacement = self.known[path].replace("\\", "\\\\")
            text = re.sub(re.escape(path), replacement, text, flags=re.I)
        text = _URL_CREDENTIALS.sub(r"\1***@", text)
        text = _SECRET_VALUES.sub(r"\1\2***", text)
        text = _UNC_PATH.sub("<path>", text)
        text = _WINDOWS_PATH.sub("<path>", text)
        return _POSIX_PATH.sub("<path>", text)


def engine() -> Engine:
    libraries = {}
    for name in LIBRARIES:
        try:
            libraries[name] = package_version(name)
        except PackageNotFoundError:
            continue
    return Engine(
        name="actuary-valuation-kit",
        version=package_version("actuary-valuation-kit"),
        python=platform.python_version(),
        libraries=libraries,
        source_sha256=build_identity()["source_sha256"],
    )


def input_names(
    config: Any, run_file: Path, base: Path, aliases: Mapping[str, str] | None = None
) -> dict[str, tuple[str, str]]:
    """Local path key to (logical name, role) for the inputs a run file declares.

    Tables are named by their logical table name, the table list `Tables` and the scenario
    index `Scenarios` by their keys. `aliases` (a replay) names copies after the originals.
    """
    from avk.inputs.sources import Sources

    names: dict[str, tuple[str, str]] = {_key(run_file): ("run_file", "run_file")}
    for path, name in (aliases or {}).items():
        role = "table" if not name.startswith("file:") else "file"
        names[_key(path)] = (name, role if name not in ("Tables", "Scenarios") else "locator")
    inputs = getattr(config, "inputs", None)
    if inputs is None:
        return names
    if inputs.tables is not None:
        names.setdefault(_key(base / inputs.tables), ("Tables", "locator"))
    if inputs.scenarios is not None and inputs.scenarios.path:
        names.setdefault(_key(base / inputs.scenarios.path), ("Scenarios", "locator"))
    try:
        resolved = Sources.resolve(inputs, base=base)
    except Exception:  # a broken table list is reported by the run itself
        return names
    for name, location in resolved.locations.items():
        if location.path:
            names.setdefault(_key(location.path), (name, "table"))
    return names


def logical_inputs(
    recorded: Mapping[str, Mapping[str, Any]],
    names: Mapping[str, tuple[str, str]],
    base: Path,
) -> dict[str, Source]:
    """The run record's inputs (by local path) under logical names."""
    result: dict[str, Source] = {}
    for path, entry in sorted(recorded.items()):
        sha = entry.get("sha256")
        if not isinstance(sha, str):
            continue
        name, role = names.get(_key(path), ("", "file"))
        if not name:
            location = Path(path)
            try:
                name = "file:" + location.resolve().relative_to(base.resolve()).as_posix()
            except ValueError:
                name = "file:" + location.name
        unique, count = name, 1
        while unique in result and result[unique].path != str(path):
            count += 1
            unique = f"{name}#{count}"
        result[unique] = Source(path=str(path), sha256=sha, role=role)  # type: ignore[arg-type]
    return result


def _file(
    folder: Path, path: Path, sha256: str | None = None, written: int | None = None
) -> FileDigest:
    size = path.stat().st_size
    return FileDigest(
        file=path.relative_to(folder).as_posix(),
        bytes=size,
        sha256=sha256 if sha256 is not None and size == written else digest(path),
    )


def scenario_of(name: str, products: Iterable[str], scenarios: Iterable[str]) -> tuple[Any, Any]:
    for product in sorted(products, key=len, reverse=True):
        if name.startswith(product + "_"):
            rest = name[len(product) + 1 :]
            for scenario in sorted(scenarios, key=len, reverse=True):
                if rest.startswith(scenario + "_"):
                    return product, scenario
            return product, None
    return None, None


def inventory(
    staging: Path,
    files: Iterable[Path],
    typed: TypedResults,
    products: Iterable[str],
    scenarios: Iterable[str],
) -> list[ResultEntry]:
    """Verify and describe every result the run reported.

    Each reported file must exist inside the staging folder and have a typed copy; nothing
    else may be there apart from the run's audit files. A table written outside the sink is
    typed here from its CSV.
    """
    import pyarrow.parquet as pq  # type: ignore[import-untyped]

    staging = staging.resolve()
    products, scenarios = list(products), list(scenarios)
    entries: list[ResultEntry] = []
    expected: set[Path] = set()
    for reported in files:
        path = Path(reported).resolve()
        if not path.is_relative_to(staging):
            raise JobError(f"The run reported a result outside its output folder: {path.name}")
        if not path.is_file():
            raise JobError(f"Result {path.relative_to(staging).as_posix()} is missing")
        table = typed.tables.get(path) or typed.type_csv(path)
        if not table.parquet.is_file():
            missing = table.parquet.relative_to(staging).as_posix()
            raise JobError(f"Typed result {missing} is missing")
        with pq.ParquetFile(table.parquet) as parquet:
            schema = parquet.schema_arrow
            rows = parquet.metadata.num_rows
        columns = []
        for field in schema:
            nulls, nans = table.counts.get(field.name, (None, None))
            columns.append(Column(name=field.name, type=str(field.type), nulls=nulls, nans=nans))
        if rows != table.rows:
            raise JobError(f"Typed result {table.name} holds {rows} rows, {table.rows} written")
        product, scenario = scenario_of(table.name, products, scenarios)
        entries.append(
            ResultEntry(
                name=table.name,
                scenario=scenario,
                product=product,
                csv=_file(staging, path, table.csv_digest, table.csv_bytes),
                parquet=_file(staging, table.parquet, table.parquet_digest, table.parquet_bytes),
                rows=rows,
                columns=columns,
                typed_from=table.labels.get("typed_from", "frames"),
            )
        )
        expected.update((path, table.parquet))
    for path in staging.rglob("*"):
        if path.is_file() and path.resolve() not in expected and path.name not in AUDIT_FILES:
            raise JobError(
                f"Unreported file {path.relative_to(staging).as_posix()} in the attempt output"
            )
    return entries


def summary(config: Any, record: Mapping[str, Any]) -> RunSummary:
    if config is None:
        return RunSummary()
    return RunSummary(
        run_type=config.run_type,
        valuation_date=config.valuation_date.isoformat(),
        projection_term=config.projection_term,
        products=list(config.products_to_run),
        scenarios=[str(s) for s in record.get("cases", [])],
    )


def build(
    *,
    job_id: str,
    attempt_id: str | None,
    state: TerminalState,
    replay_of: str | None,
    config: Any,
    record: Mapping[str, Any],
    sources: Mapping[str, Source],
    results: list[ResultEntry],
    submitted_at: datetime,
    started_at: datetime | None,
    finished_at: datetime,
    error: str | None,
    governance: Governance | None = None,
) -> Manifest:
    summaries = {str(s).split(":", 1)[0]: str(s) for s in record.get("product_summaries", [])}
    paths: dict[str, list[str]] = {}
    for entry in results:
        files = paths.setdefault(entry.scenario or "run", [])
        files += [entry.csv.file, entry.parquet.file]
    timings = {k: float(v) for k, v in record.get("timings", {}).items()}
    return Manifest(
        job_id=job_id,
        attempt_id=attempt_id,
        state=state,
        replay_of=replay_of,
        engine=engine(),
        run=summary(config, record),
        products={
            code: ProductIdentity(kernel_identity=identity, summary=summaries.get(code))
            for code, identity in sorted(record.get("kernel_identities", {}).items())
        },
        inputs={
            name: InputEntry(sha256=source.sha256, role=source.role)
            for name, source in sorted(sources.items())
        },
        paths=paths,
        results=results,
        timings=timings,
        submitted_at=submitted_at,
        started_at=started_at,
        finished_at=finished_at,
        error=error,
        governance=governance,
    )


def read_record(staging: Path) -> dict[str, Any]:
    try:
        value = json.loads((staging / "run_record.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def check_results(folder: Path, manifest: Manifest) -> list[str]:
    """Problems with a published inventory: missing, changed or unexpected files."""
    problems: list[str] = []
    listed: set[str] = {"manifest.json"}
    for entry in manifest.results:
        for item in (entry.csv, entry.parquet):
            listed.add(item.file)
            path = folder / item.file
            if not path.is_file():
                problems.append(f"result {item.file} is missing")
            elif path.stat().st_size != item.bytes or digest(path) != item.sha256:
                problems.append(f"result {item.file} has changed since publication")
    if folder.is_dir():
        for path in sorted(folder.rglob("*")):
            relative = path.relative_to(folder).as_posix()
            if path.is_file() and relative not in listed and path.name not in AUDIT_FILES:
                problems.append(f"result folder holds an unlisted file {relative}")
    return problems


def check_inputs(sources: Mapping[str, Source], job_id: str) -> list[str]:
    """Problems with the inputs a job read: each names the logical source, never its path."""
    problems = []
    for name, source in sorted(sources.items()):
        path = Path(source.path)
        if not path.is_file():
            problems.append(f"input {name} is missing")
        elif digest(path) != source.sha256:
            problems.append(f"input {name} has changed since job {job_id} read it")
    return problems
