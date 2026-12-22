"""Custodian input snapshots: a relocatable copy of every input a job read.

A snapshot folder `<custodian folder>/<job_id>/` holds `snapshot.json`, the rewritten run
file `run.json` and the copies under `inputs/`. Inputs inside the run file's folder keep
their relative layout (so references between input files still resolve); others go under
`inputs/external/<n>/`. Every path in the run file that named a copied input is rewritten to
the copy, relative to the snapshot folder, so the folder can be moved or handed over whole.
The snapshot holds raw inputs, including policy rows: it is private to its custodian.
"""

import json
import os
import secrets
import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

from avk.runs.jobs.manifest import digest
from avk.runs.jobs.records import Manifest, Snapshot, SnapshotInput, Source
from avk.runs.jobs.store import JobError, write_atomic

RUN_FILE = "run.json"
INDEX = "snapshot.json"


def _key(path: str | Path) -> str:
    return os.path.normcase(os.path.abspath(path))


def _raw(run_file: Path) -> dict[str, Any]:
    text = run_file.read_text(encoding="utf-8-sig")
    data = json.loads(text) if run_file.suffix.lower() == ".json" else yaml.safe_load(text)
    if not isinstance(data, dict):
        raise JobError("The run file is not a mapping")
    return data


def _rewrite(value: Any, copies: Mapping[str, str], bases: tuple[Path, ...]) -> Any:
    if isinstance(value, dict):
        return {k: _rewrite(v, copies, bases) for k, v in value.items()}
    if isinstance(value, list):
        return [_rewrite(v, copies, bases) for v in value]
    if isinstance(value, str) and value and len(value) < 4096 and "\n" not in value:
        candidates = [Path(value)] if Path(value).is_absolute() else [b / value for b in bases]
        for candidate in candidates:
            copy = copies.get(_key(candidate))
            if copy is not None:
                return copy
    return value


def copy_inputs(
    partial: Path,
    job_id: str,
    run_file: Path,
    config: Any,
    sources: Mapping[str, Source],
    roots: tuple[Path, ...],
    *,
    settings: dict[str, Any] | None = None,
) -> dict[str, SnapshotInput]:
    """Copy audited sources and point a portable run file at the copies."""
    base = run_file.parent.resolve()
    entries: dict[str, SnapshotInput] = {}
    external = 0
    for name, source in sorted(sources.items()):
        if source.role == "run_file":
            continue
        path = Path(source.path)
        try:
            relative = "inputs/" + path.resolve().relative_to(base).as_posix()
        except ValueError:
            external += 1
            relative = f"inputs/external/{external}/{path.name}"
        copy = partial / relative
        copy.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copyfile(path, copy)
        except OSError as exc:
            raise JobError(f"input {name} cannot be copied: {type(exc).__name__}") from None
        if digest(copy) != source.sha256:
            raise JobError(f"input {name} changed while job {job_id} ran")
        entries[name] = SnapshotInput(file=relative, sha256=source.sha256, role=source.role)
    (partial / RUN_FILE).write_text(
        _portable_run(run_file, config, sources, entries, roots, settings), encoding="utf-8"
    )
    return entries


def _portable_run(
    run_file: Path,
    config: Any,
    sources: Mapping[str, Source],
    entries: Mapping[str, SnapshotInput],
    roots: tuple[Path, ...],
    settings: dict[str, Any] | None = None,
) -> str:
    from avk.inputs.sources import Sources

    base = run_file.parent.resolve()
    copies = {_key(sources[name].path): entry.file for name, entry in entries.items()}
    raw = _rewrite(settings if settings is not None else _raw(run_file), copies, (base, *roots))
    raw["Output_path"] = "output"
    raw.pop("root_folder", None)
    inputs = raw.get("Inputs")
    if isinstance(inputs, dict) and config is not None and config.inputs is not None:
        # Name every read table's copy explicitly: a table list may point outside the
        # copied layout, and an explicit replacement wins over the list.
        resolved = Sources.resolve(config.inputs, base=base).locations
        replace = dict(inputs.get("Replace") or {})
        for name, entry in entries.items():
            location = resolved.get(name)
            if entry.role != "table" or location is None:
                continue
            spec: dict[str, Any] = {"Source": location.source, "Path": entry.file}
            if location.format:
                spec["Format"] = location.format
            replace[name] = spec
        inputs["Replace"] = replace
    return json.dumps(raw, indent=2) + "\n"


def write_snapshot(
    destination: Path,
    job_id: str,
    run_file: Path,
    config: Any,
    sources: Mapping[str, Source],
    manifest: Manifest,
    roots: tuple[Path, ...],
) -> Path:
    """Publish the job's inputs or validate the snapshot left by an earlier attempt."""
    destination = destination.resolve()
    target = destination / job_id

    def reuse() -> Path:
        try:
            index = read_snapshot(target)
            expected = {name: src for name, src in sources.items() if src.role != "run_file"}
            if (
                index.job_id == job_id
                and index.manifest.job_id == job_id
                and index.manifest.state == "succeeded"
                and index.manifest.inputs == manifest.inputs
                and index.run_file == RUN_FILE
                and index.inputs.keys() == expected.keys()
                and all(
                    entry.role == expected[name].role
                    and entry.sha256 == expected[name].sha256
                    and not Path(entry.file).is_absolute()
                    and (target / entry.file).resolve().is_relative_to(target / "inputs")
                    for name, entry in index.inputs.items()
                )
                and not check_snapshot(target, index)
                and (target / RUN_FILE).read_text(encoding="utf-8")
                == _portable_run(run_file, config, sources, index.inputs, roots)
            ):
                return target
        except (JobError, OSError, ValueError):
            pass
        raise JobError(f"The existing snapshot of job {job_id} does not match its inputs.")

    if target.exists():
        return reuse()
    destination.mkdir(parents=True, exist_ok=True)
    partial = destination / f".{job_id}.{secrets.token_hex(4)}.partial"
    try:
        entries = copy_inputs(partial, job_id, run_file, config, sources, roots)
        write_atomic(
            partial / INDEX,
            Snapshot(job_id=job_id, run_file=RUN_FILE, inputs=entries, manifest=manifest),
        )
        try:
            os.rename(partial, target)
        except OSError:
            if not target.exists():
                raise
            return reuse()
    finally:
        if partial.exists():
            shutil.rmtree(partial, ignore_errors=True)
    return target


def read_snapshot(folder: Path) -> Snapshot:
    from avk.runs.jobs.store import read

    index = read(folder / INDEX, Snapshot)
    if index is None:
        raise JobError("Not a job snapshot folder (no snapshot.json)")
    return index


def check_snapshot(folder: Path, index: Snapshot) -> list[str]:
    """Problems with a snapshot's copies; each names the logical source."""
    problems = []
    recorded = index.manifest.inputs
    for name, entry in sorted(index.inputs.items()):
        path = folder / entry.file
        if name in recorded and recorded[name].sha256 != entry.sha256:
            problems.append(f"input {name} does not match job {index.job_id}'s manifest")
        elif not path.is_file():
            problems.append(f"input {name} is missing from the snapshot")
        elif digest(path) != entry.sha256:
            problems.append(f"input {name} differs from the copy job {index.job_id} read")
    for name, digest_entry in sorted(recorded.items()):
        if digest_entry.role != "run_file" and name not in index.inputs:
            problems.append(f"input {name} is not in the snapshot")
    if not (folder / index.run_file).is_file():
        problems.append("the snapshot run file is missing")
    return problems
