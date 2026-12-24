"""Ingest engine output folders and saved reference results into the run store.

For an engine run the ingester (plan section 6.1):

1. copies run_record.json and every other output file byte for byte;
2. hashes every file, and re-hashes every fingerprinted input against the record, capturing it
   into the artefact store (an input that changed since the run fails ingestion);
3. converts each CSV to Parquet. Identifier and text columns are read as written text, from
   their tolerance classes and never by inference, exactly as `avk.testing.parity` reads them;
   float64 round-trips exactly because AVK writes shortest round-trip floats;
4. records the engine build (wheel SHA-256 and commit, G11) and a content-addressed run id;
5. registers DuckDB views (`catalog.duckdb_catalog`).

Saved reference folders (tests/saved/demo) are Parquet already and carry no run_record.json;
they are catalogued as `SavedRunRef` with the classes from their manifest.
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, cast

import polars as pl
from avk.api import with_column_names

from avk_agents.catalog.duckdb_catalog import Catalog
from avk_agents.catalog.engine_build import EngineBuild
from avk_agents.catalog.run_store import RunStore, file_sha256
from avk_agents.schemas.catalog import RunFiles, StoredFile, StoredTable, ToleranceClassName
from avk_agents.schemas.names import column_name
from avk_agents.schemas.provenance import (
    InputDigest,
    RunId,
    RunRef,
    RunType,
    SavedRunRef,
    canonical_json,
    run_id_for,
    sha256_hex,
)
from avk_agents.semantic.classes import classes_for, is_exact

NULL_VALUES = ["", "NaN", "nan"]  # as avk.testing.parity reads CSV
TABLE_SUFFIXES = (".csv", ".parquet")
# Settings that locate the output, not what the run computes.
LOCATION_SETTINGS = ("Output_path", "root_folder")
DEMO_MODE_RUN_TYPES: dict[str, RunType] = {
    "valuation": "Valuation",
    "cases": "Valuation",  # the demo's cases.json is a Valuation run with Cases
    "capital": "StressCapital",
    "measurement": "IFRS17",
    "rollforward": "IFRS17",
}


class IngestError(RuntimeError):
    pass


@dataclass(frozen=True)
class DeclaredRun:
    """What the requester asked for. Needed for a failed run, whose record keeps an empty
    settings map when the run file was rejected (PR #5 fix 2)."""

    run_type: RunType
    products: tuple[str, ...]
    valuation_date: date


# Tables --------------------------------------------------------------------------------------


def read_table(
    path: Path, reference: Mapping[str, ToleranceClassName] | None = None
) -> tuple[pl.DataFrame, dict[str, ToleranceClassName]]:
    """A CSV or Parquet output as a frame whose exact-class columns hold written text.

    Its columns take their current names: an older file wrote `bel_current` for `BEL_CURRENT`.
    """
    if path.suffix == ".csv":
        header = pl.read_csv(path, n_rows=0).columns
        classes = classes_for(header, reference)
        frame = pl.read_csv(
            path,
            infer_schema_length=None,
            null_values=NULL_VALUES,
            schema_overrides={
                name: pl.String for name in header if is_exact(classes[column_name(name)])
            },
        )
        frame = with_column_names(frame)
    elif path.suffix == ".parquet":
        frame = with_column_names(pl.read_parquet(path))
        classes = classes_for(frame.columns, reference)
        exact = {name for name, cls in classes.items() if is_exact(cls)}
        # A typed identifier reads as its CSV spelling, as avk.testing.parity compares it.
        frame = frame.with_columns(pl.col(name).cast(pl.String) for name in sorted(exact))
    else:
        raise IngestError(f"not a table: {path.name}")
    fixes = []
    for name, dtype in frame.schema.items():
        if is_exact(classes[name]) or dtype.is_numeric():
            continue
        if frame[name].null_count() == frame.height:
            fixes.append(pl.col(name).cast(pl.Float64))  # a column of blanks (undefined ratios)
        else:
            raise IngestError(
                f"{path.name}: column {name!r} is not numeric and has no exact tolerance class; "
                "register it in semantic/column_classes.yaml"
            )
    return (frame.with_columns(fixes) if fixes else frame), classes


def view_name(run_id: str, table: str) -> str:
    stem = re.sub(r"[^a-z0-9]+", "_", table.lower()).strip("_")
    return f"r_{run_id.removeprefix('run_')}__{stem}"


def _store_tables(
    staged: Path,
    run_id: str,
    sources: Sequence[tuple[str, Path]],
    references: Mapping[str, Mapping[str, ToleranceClassName]],
) -> tuple[StoredTable, ...]:
    tables = []
    views: dict[str, str] = {}
    for relative, path in sources:
        name = relative.rsplit(".", 1)[0]
        frame, classes = read_table(path, references.get(name))
        parquet = f"tables/{name}.parquet"
        target = staged / parquet
        target.parent.mkdir(parents=True, exist_ok=True)
        frame.write_parquet(target, compression="zstd", statistics=True)
        view = view_name(run_id, name)
        if view in views:
            raise IngestError(f"tables {views[view]!r} and {name!r} share view name {view}")
        views[view] = name
        tables.append(
            StoredTable(
                name=name,
                source=relative,
                source_sha256=file_sha256(path),
                parquet=parquet,
                parquet_sha256=file_sha256(target),
                rows=frame.height,
                columns=tuple(frame.columns),
                classes=classes,
                view=view,
            )
        )
    return tuple(tables)


def _copy_originals(source: Path, staged: Path) -> tuple[StoredFile, ...]:
    files = []
    for path in sorted(p for p in source.rglob("*") if p.is_file()):
        relative = path.relative_to(source).as_posix()
        target = staged / "original" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        files.append(
            StoredFile(path=relative, sha256=file_sha256(target), bytes=target.stat().st_size)
        )
    return tuple(files)


# Engine runs ---------------------------------------------------------------------------------


def _leaves(node: Any, prefix: str = "") -> Iterator[tuple[str, Any]]:
    if isinstance(node, dict):
        for key in sorted(node):
            yield from _leaves(node[key], f"{prefix}.{key}" if prefix else str(key))
    elif isinstance(node, list):
        for index, item in enumerate(node):
            yield from _leaves(item, f"{prefix}[{index}]")
    else:
        yield prefix, node


def logical_name(location: str) -> str:
    """`Inputs.Replace.mortality.Path` -> `mortality`; other settings keep their path."""
    match = re.fullmatch(r"Inputs\.(?:Replace|Tables)\.([^.\[]+)\.Path", location)
    return match.group(1) if match else location.removesuffix(".Path")


def referenced_input(leaf: str, recorded: Collection[str]) -> str | None:
    """The recorded input a settings value names: the same absolute path, or the one input
    whose path ends with a relative setting such as "basis/PARTICIPATING/stress-source.json"."""
    if leaf in recorded:
        return leaf
    relative = leaf.removeprefix("./")
    if "/" not in relative and "." not in relative:
        return None
    matches = [path for path in recorded if path.endswith("/" + relative)]
    return matches[0] if len(matches) == 1 else None


def _normalised(node: Any, digests: Mapping[str, str | None]) -> Any:
    """Settings with input paths replaced by their digests and output locations removed."""
    if isinstance(node, dict):
        return {k: _normalised(v, digests) for k, v in node.items() if k not in LOCATION_SETTINGS}
    if isinstance(node, list):
        return [_normalised(item, digests) for item in node]
    if isinstance(node, str) and (path := referenced_input(node, digests)) is not None:
        return f"sha256:{digests[path]}"
    return node


def _is_run_file(path: str, settings: Mapping[str, Any]) -> bool:
    """Whether an input is a run file: a JSON object with Run_Type (the settings' own one,
    when the record kept them). Stress-set sources are JSON too, but without Run_Type."""
    try:
        content = json.loads(Path(path).read_bytes())
    except (OSError, ValueError):
        return False
    if not isinstance(content, dict) or "Run_Type" not in content:
        return False
    return not settings or content["Run_Type"] == settings.get("Run_Type")


def _inputs(
    store: RunStore, record: Mapping[str, Any], config: Path | None
) -> tuple[tuple[InputDigest, ...], str, dict[str, str | None]]:
    """Input digests (captured into the store), the run file's path and path -> digest."""
    recorded: dict[str, str | None] = {
        item["path"]: item["sha256"] for item in record["inputs"].values()
    }
    references: dict[str, list[str]] = {}
    for location, leaf in _leaves(record["settings"]):
        if isinstance(leaf, str) and (path := referenced_input(leaf, recorded)) is not None:
            references.setdefault(path, []).append(logical_name(location))
    if config is not None:
        run_file = str(config.resolve())
    else:
        candidates = [p for p in recorded if p not in references and p.endswith(".json")]
        if len(candidates) > 1:
            candidates = [p for p in candidates if _is_run_file(p, record["settings"])]
        if len(candidates) != 1:
            raise IngestError("cannot identify the run file among the inputs; pass config=")
        run_file = candidates[0]
    if run_file not in recorded or recorded[run_file] is None:
        raise IngestError("the run file has no recorded fingerprint")
    digests = []
    for path, sha in sorted(recorded.items()):
        # Inputs no setting names (files a stress-set source lists) are named by file.
        name = None if path == run_file else min(references.get(path, [f"file:{Path(path).name}"]))
        if sha is None:
            stored = f"unreadable/{Path(path).name}"
        else:
            source = Path(path)
            if not source.is_file():
                raise IngestError(f"input {source.name} is no longer available to verify")
            stored = store.capture(source, sha)
        digests.append(InputDigest(logical_name=name, path=stored, sha256=sha))
    return tuple(digests), run_file, recorded


def run_identity(
    record: Mapping[str, Any],
    engine: EngineBuild,
    digests: Mapping[str, str | None],
    run_file: str,
    declared: DeclaredRun | None,
) -> dict[str, Any]:
    """The canonical document a run id hashes: what was computed, by which engine build.

    Input paths become digests and output locations are dropped, so the same book run on the
    same build from another folder gets the same id. The run file's own digest is left out
    for that reason: it embeds the output path; its settings are hashed instead. A rejected
    run file leaves no settings, so it is identified by its digest. M2 replaces this with the
    canonical RunSpec (plan section 6.1).
    """
    inputs = sorted(sha or "" for path, sha in digests.items() if path != run_file)
    if not record["settings"]:
        # A rejected run file leaves no settings to hash, so its own bytes identify the run.
        inputs.append(f"run_file:{digests[run_file]}")
    return {
        "kind": "engine_run",
        "engine_build": engine.wheel_sha256,
        "status": record["status"],
        "settings": _normalised(record["settings"], digests),
        "declared": None
        if declared is None
        else [declared.run_type, list(declared.products), declared.valuation_date.isoformat()],
        "inputs": inputs,
        "kernel_identities": record["kernel_identities"],
        "cases": record["cases"],
        "stresses": record.get("stresses", []),  # absent from a failed run's record
    }


def ingest_run(
    store: RunStore,
    output: Path,
    engine: EngineBuild,
    *,
    purpose: str,
    config: Path | None = None,
    declared: DeclaredRun | None = None,
    parent_run_ids: tuple[RunId, ...] = (),
    references: Mapping[str, Mapping[str, ToleranceClassName]] | None = None,
    catalog: Catalog | None = None,
    template_id: str | None = None,
    template_lineage: str | None = None,
) -> RunRef:
    """Ingest one engine output folder; return the stored run (existing one if identical).

    `references` optionally maps a table name (relative path without suffix) to saved-manifest
    classes; otherwise classes come from `semantic.classes`. `template_id` and
    `template_lineage` record the registered template the run file came from and its series of
    comparable templates (A8 needs the lineage on both sides of a comparison); they are
    metadata, not part of the run's identity.
    """
    output = output.resolve()
    record_path = output / "run_record.json"
    if not record_path.is_file():
        raise IngestError(f"{output} has no run_record.json")
    record = json.loads(record_path.read_bytes())
    status = record.get("status")
    if status not in ("completed", "failed"):
        raise IngestError(f"run status is {status!r}; only finished runs are ingested")
    if record["engine_version"] != engine.version:
        raise IngestError(
            f"run recorded engine {record['engine_version']}, not the build {engine.version}"
        )
    settings = record["settings"]
    if not settings and declared is None:
        raise IngestError("the record has no settings (rejected run file); pass declared=")
    inputs, run_file, digests = _inputs(store, record, config)
    config_sha = cast(str, digests[run_file])
    spec_sha = sha256_hex(canonical_json(run_identity(record, engine, digests, run_file, declared)))
    run_id = run_id_for(spec_sha)
    if store.exists(run_id):
        existing = store.ref(run_id)
        assert isinstance(existing, RunRef)
        return existing
    ref = RunRef(
        run_id=run_id,
        run_type=declared.run_type if declared else settings["Run_Type"],
        products=declared.products if declared else tuple(settings["Products_to_run"]),
        valuation_date=declared.valuation_date if declared else settings["Valuation_Date"],
        status=status,
        engine_version=record["engine_version"],
        engine_build=engine.wheel_sha256,
        engine_commit=engine.commit,
        kernel_identities=record["kernel_identities"],
        spec_sha256=spec_sha,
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
        files = _copy_originals(output, staged)
        sources = [(f.path, staged / "original" / f.path) for f in files if f.path.endswith(".csv")]
        tables = _store_tables(staged, run_id, sources, references or {})
        _write_entry(
            staged, ref, RunFiles(run_id=run_id, kind="engine_run", files=files, tables=tables)
        )
        stored = store.commit(staged, run_id)
    (catalog or Catalog(store)).register(run_id)
    if not stored:  # committed meanwhile with the same digests (WP22): the first ref stands
        existing = store.ref(run_id)
        assert isinstance(existing, RunRef)
        return existing
    return ref


# Saved references ------------------------------------------------------------------------------


def ingest_saved(
    store: RunStore,
    folder: Path,
    manifest_path: Path,
    repository: Path,
    *,
    catalog: Catalog | None = None,
) -> SavedRunRef:
    """Catalogue one saved run folder, e.g. tests/saved/demo/10000/UNIT_LINKED/rollforward."""
    folder, manifest_path = folder.resolve(), manifest_path.resolve()
    manifest = json.loads(manifest_path.read_bytes())
    prefix = folder.relative_to(manifest_path.parent).as_posix()
    count, product, mode = prefix.split("/")
    entries = {
        key.removeprefix(prefix + "/"): value
        for key, value in sorted(manifest["files"].items())
        if key.startswith(prefix + "/")
    }
    if not entries:
        raise IngestError(f"the manifest lists no tables under {prefix}")
    present = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*.parquet"))
    if present != sorted(entries):
        raise IngestError(f"{prefix}: files on disk differ from the manifest")
    digests = {name: file_sha256(folder / name) for name in entries}
    identity = {
        "kind": "saved_reference",
        "source": folder.relative_to(repository.resolve()).as_posix(),
        "manifest": entries,
        "files": digests,
    }
    run_id = run_id_for(sha256_hex(canonical_json(identity)))
    if store.exists(run_id):
        existing = store.ref(run_id)
        assert isinstance(existing, SavedRunRef)
        return existing
    cases = sorted({"Base", *(n.split("/", 1)[0] for n in entries if "/" in n)})
    ref = SavedRunRef(
        run_id=run_id,
        run_type=DEMO_MODE_RUN_TYPES[mode],
        products=(product,),
        mode=mode,
        source=identity["source"],
        reference=manifest["reference"],
        seed=manifest["seed"],
        policies=int(count),
        manifest_sha256=file_sha256(manifest_path),
        files=tuple(InputDigest(logical_name=None, path=n, sha256=s) for n, s in digests.items()),
        cases=tuple(cases),
    )
    references = {
        name.removesuffix(".parquet"): entry["classes"] for name, entry in entries.items()
    }
    with store.staging() as staged:
        files = _copy_originals(folder, staged)
        sources = [(f.path, staged / "original" / f.path) for f in files]
        tables = _store_tables(staged, run_id, sources, references)
        for table in tables:
            if table.rows != entries[table.source]["rows"]:
                raise IngestError(f"{table.source}: row count differs from the manifest")
        _write_entry(
            staged, ref, RunFiles(run_id=run_id, kind="saved_reference", files=files, tables=tables)
        )
        stored = store.commit(staged, run_id)
    (catalog or Catalog(store)).register(run_id)
    if not stored:  # committed meanwhile with the same digests (WP22): the first ref stands
        existing = store.ref(run_id)
        assert isinstance(existing, SavedRunRef)
        return existing
    return ref


def ingest_saved_tree(
    store: RunStore, root: Path, repository: Path, *, catalog: Catalog | None = None
) -> list[SavedRunRef]:
    """Every run folder under a saved count folder such as tests/saved/demo/10000."""
    manifest = root.parent / "MANIFEST.json"
    catalog = catalog or Catalog(store)
    return [
        ingest_saved(store, mode, manifest, repository, catalog=catalog)
        for product in sorted(p for p in root.iterdir() if p.is_dir())
        for mode in sorted(p for p in product.iterdir() if p.is_dir())
    ]


def _write_entry(staged: Path, ref: RunRef | SavedRunRef, files: RunFiles) -> None:
    (staged / "run_ref.json").write_text(ref.model_dump_json(indent=2) + "\n", encoding="utf-8")
    (staged / "files.json").write_text(files.model_dump_json(indent=2) + "\n", encoding="utf-8")
