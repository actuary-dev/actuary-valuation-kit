"""Read, verify and copy a job's published Parquet tables."""

import hashlib
import json
import os
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC
from pathlib import Path
from types import MappingProxyType

import polars as pl

from avk.outputs.typed import METADATA_KEY, SCHEMA_VERSION
from avk.runs.jobs.records import Column, ResultEntry
from avk.runs.jobs.store import Job, JobError, job_ids, store_folder


@dataclass(frozen=True)
class JobTable:
    """A published table and its expected properties from the job manifest."""

    name: str
    product: str | None
    scenario: str | None
    rows: int
    columns: tuple[Column, ...]
    sha256: str
    bytes: int
    typed_from: str
    labels: Mapping[str, str | None]
    path: Path


def _job_table(folder: Path, entry: ResultEntry, run_type: str | None) -> JobTable:
    labels = {
        "schema_version": SCHEMA_VERSION,
        "table": entry.name,
        "run_type": run_type,
        "product": entry.product,
        "scenario": entry.scenario,
    }
    if entry.typed_from == "csv":
        labels["typed_from"] = entry.typed_from
    return JobTable(
        name=entry.name,
        product=entry.product,
        scenario=entry.scenario,
        rows=entry.rows,
        columns=tuple(entry.columns),
        sha256=entry.parquet.sha256,
        bytes=entry.parquet.bytes,
        typed_from=entry.typed_from,
        labels=MappingProxyType(labels),
        path=folder / entry.parquet.file,
    )


def _batches(
    table: JobTable, columns: Sequence[str] | None, batch_rows: int
) -> Iterator[pl.DataFrame]:
    import pyarrow as pa  # type: ignore[import-untyped]
    import pyarrow.parquet as pq  # type: ignore[import-untyped]

    selected = list(columns) if columns is not None else None
    if selected is not None and set(selected).difference(c.name for c in table.columns):
        raise JobError(f"Table {table.name}: requested column is not in the manifest")
    if batch_rows < 1:
        raise JobError(f"Table {table.name}: batch_rows must be positive")
    try:
        with pq.ParquetFile(table.path) as parquet:
            for batch in parquet.iter_batches(columns=selected, batch_size=batch_rows):
                frame = pl.from_arrow(batch)
                assert isinstance(frame, pl.DataFrame)
                yield frame
    except (OSError, pa.ArrowException, pl.exceptions.PolarsError) as exc:
        raise JobError(f"Table {table.name}: cannot read Parquet ({type(exc).__name__})") from None


def verify_table(table: JobTable) -> None:
    """Check a table's bytes, footer and labels without decoding any rows."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    prefix = f"Table {table.name}: "
    try:
        with table.path.open("rb") as source:
            if os.fstat(source.fileno()).st_size != table.bytes:
                raise JobError(prefix + "file size differs from the manifest")
            if hashlib.file_digest(source, "sha256").hexdigest() != table.sha256:
                raise JobError(prefix + "SHA-256 differs from the manifest")
            source.seek(0)
            with pq.ParquetFile(source) as parquet:
                if parquet.metadata.num_rows != table.rows:
                    raise JobError(prefix + "row count differs from the manifest")
                schema = parquet.schema_arrow
    except (OSError, pa.ArrowException) as exc:
        raise JobError(prefix + f"cannot read Parquet ({type(exc).__name__})") from None

    if len(schema) != len(table.columns):
        raise JobError(prefix + "column count differs from the manifest")
    for index, (actual, expected) in enumerate(zip(schema, table.columns, strict=True), 1):
        if actual.name != expected.name:
            raise JobError(prefix + f"column {index} name differs from the manifest")
        if str(actual.type) != expected.type:
            raise JobError(prefix + f"column {index} type differs from the manifest")
    encoded = (schema.metadata or {}).get(METADATA_KEY)
    try:
        labels = json.loads(encoded) if encoded is not None else None
    except ValueError:
        labels = None
    if not isinstance(labels, dict):
        raise JobError(prefix + "avk labels are missing or invalid")
    for name, expected_label in table.labels.items():
        if name not in labels or labels[name] != expected_label:
            raise JobError(prefix + f"avk label {name} differs from the manifest")


def copy_table(table: JobTable, destination: str | Path) -> Path:
    """Copy and verify the table's bytes in one pass, creating the destination exclusively."""
    destination = Path(destination)
    checksum = hashlib.sha256()
    copied = 0
    created = False
    prefix = f"Table {table.name}: "
    try:
        with table.path.open("rb") as source, destination.open("xb") as target:
            created = True
            while chunk := source.read(2**20):
                if target.write(chunk) != len(chunk):
                    raise JobError(prefix + "copy destination accepted a partial write")
                checksum.update(chunk)
                copied += len(chunk)
            if checksum.hexdigest() != table.sha256:
                raise JobError(prefix + "SHA-256 differs from the manifest")
            if copied != table.bytes:
                raise JobError(prefix + "file size differs from the manifest")
    except BaseException as exc:
        if created:
            try:
                destination.unlink()
            except OSError:
                raise JobError(prefix + "cannot remove the failed copy") from None
        if isinstance(exc, FileExistsError):
            raise JobError(prefix + "copy destination already exists") from None
        if isinstance(exc, OSError):
            raise JobError(prefix + f"cannot copy Parquet ({type(exc).__name__})") from None
        raise
    return destination


def result_index(store: str | Path | None = None) -> pl.DataFrame:
    """List the store's published tables, with a problem row for each unreadable job."""
    from avk.runs.jobs.service import publish

    folder = store_folder(store)
    rows: list[dict[str, object]] = []
    for job_id in job_ids(folder):
        try:
            job = Job(folder, job_id)
            job.file()
            outcome = job.outcome()
            if outcome is None or outcome.state != "succeeded":
                continue
            if publish(job) is None:
                raise JobError("Result is unavailable")
        except (JobError, OSError, ValueError) as exc:
            problem = f"Cannot read job result ({type(exc).__name__})"
            rows.append({"job_id": job_id, "problem": problem})
            continue
        manifest = outcome.manifest
        for table in manifest.results:
            rows.append(
                {
                    "job_id": job_id,
                    "finished_at": outcome.finished_at.astimezone(UTC).isoformat(
                        timespec="microseconds"
                    ),
                    "run_type": manifest.run.run_type,
                    "valuation_date": manifest.run.valuation_date,
                    "product": table.product,
                    "scenario": table.scenario,
                    "table": table.name,
                    "rows": table.rows,
                    "bytes": table.parquet.bytes,
                    "sha256": table.parquet.sha256,
                    "replay_of": manifest.replay_of,
                }
            )
    schema = pl.Schema(
        {
            "job_id": pl.String,
            "finished_at": pl.String,
            "run_type": pl.String,
            "valuation_date": pl.String,
            "product": pl.String,
            "scenario": pl.String,
            "table": pl.String,
            "rows": pl.Int64,
            "bytes": pl.Int64,
            "sha256": pl.String,
            "replay_of": pl.String,
            "problem": pl.String,
        }
    )
    return pl.DataFrame(rows, schema=schema).sort("finished_at", "job_id", "table", nulls_last=True)
