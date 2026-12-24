"""Ingest a completed engine job into the shared run store and catalogue (plan 6.1, steps 1-5).

The worker ingests the published result folder of a succeeded engine job (`avk.api.job_result`)
under the run id the spec builder computed before the run (P6), which the M0 ingester
(`catalog.ingest.ingest_run`) cannot take: that one derives an id from the run record. The
steps and helpers are the M0 ingester's own: inputs re-hashed against the record and captured
into the artefact store, originals copied byte for byte, CSV converted to Parquet with
identifier and text columns read as written text, views registered in DuckDB. The engine's own
typed Parquet copies in the result folder are not copied (the ingester makes its own).

Each stored run also gets `lineage.json` beside `run_ref.json`: the template, the job and the
step it came from, which `RunRef` has no field for. It is written before the run folder is
committed, and is not part of `files.json`.

A cancelled, timed-out or failed engine job publishes no result folder, so its partial output
can never reach this function.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Mapping
from datetime import date, datetime
from pathlib import Path
from typing import Any

from avk_agents.catalog.duckdb_catalog import Catalog
from avk_agents.catalog.engine_build import EngineBuild
from avk_agents.catalog.ingest import IngestError, _inputs, _store_tables, _write_entry
from avk_agents.catalog.run_store import RunStore, file_sha256
from avk_agents.schemas.catalog import RunFiles, StoredFile
from avk_agents.schemas.provenance import RunRef, RunType

SKIPPED_SUFFIXES = (".parquet",)


def _copy_outputs(source: Path, staged: Path) -> tuple[StoredFile, ...]:
    files = []
    for path in sorted(p for p in source.rglob("*") if p.is_file()):
        if path.suffix in SKIPPED_SUFFIXES:
            continue
        relative = path.relative_to(source).as_posix()
        target = staged / "original" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        files.append(
            StoredFile(path=relative, sha256=file_sha256(target), bytes=target.stat().st_size)
        )
    return tuple(files)


def ingest_engine_result(
    store: RunStore,
    catalog: Catalog,
    *,
    result: Path,
    run_id: str,
    spec_sha256: str,
    config: Path,
    engine: EngineBuild,
    run_type: RunType,
    product: str,
    valuation_date: date,
    purpose: str,
    parent_run_ids: tuple[str, ...] = (),
    lineage: Mapping[str, Any] | None = None,
    template_id: str | None = None,
    template_lineage: str | None = None,
) -> RunRef:
    """Store one succeeded run under `run_id`; an existing run is returned unchanged."""
    if store.exists(run_id):
        existing = store.ref(run_id)
        assert isinstance(existing, RunRef)
        return existing
    record_path = result / "run_record.json"
    if not record_path.is_file():
        raise IngestError("the engine result has no run_record.json")
    record = json.loads(record_path.read_bytes())
    if record.get("status") != "completed":
        raise IngestError(f"run status is {record.get('status')!r}; only completed runs ingest")
    if record["engine_version"] != engine.version:
        raise IngestError(
            f"run recorded engine {record['engine_version']}, not the build {engine.version}"
        )
    inputs, run_file, digests = _inputs(store, record, config)
    config_sha = digests[run_file]
    if config_sha is None or config_sha != file_sha256(config):
        raise IngestError("the run file changed after the run")
    ref = RunRef(
        run_id=run_id,
        run_type=run_type,
        products=(product,),
        valuation_date=valuation_date,
        status="completed",
        engine_version=record["engine_version"],
        engine_build=engine.wheel_sha256,
        engine_commit=engine.commit,
        kernel_identities=record["kernel_identities"],
        spec_sha256=spec_sha256,
        config_sha256=config_sha,
        assumption_set_id=None,
        inputs=inputs,
        cases=tuple(record["cases"]),
        stresses=tuple(record.get("stresses", [])),
        purpose=purpose,
        parent_run_ids=parent_run_ids,
        created_at=datetime.fromisoformat(record["started_at"]),
        template_id=template_id,
        template_lineage=template_lineage,
    )
    with store.staging() as staged:
        files = _copy_outputs(result, staged)
        sources = [(f.path, staged / "original" / f.path) for f in files if f.path.endswith(".csv")]
        tables = _store_tables(staged, run_id, sources, {})
        _write_entry(
            staged, ref, RunFiles(run_id=run_id, kind="engine_run", files=files, tables=tables)
        )
        (staged / "lineage.json").write_text(
            json.dumps(dict(lineage or {}), indent=2, sort_keys=True, default=str) + "\n",
            encoding="utf-8",
        )
        stored = store.commit(staged, run_id)
    catalog.register(run_id)
    if not stored:  # another worker committed the same digests first (WP22): its ref stands
        existing = store.ref(run_id)
        assert isinstance(existing, RunRef)
        return existing
    return ref


def lineage(store: RunStore, run_id: str) -> dict[str, Any]:
    path = store.run_dir(run_id) / "lineage.json"
    if not path.is_file() and store.remote is not None:
        store.exists(run_id)  # mirror a run stored by another replica (WP22)
    if not path.is_file():
        return {}
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data
