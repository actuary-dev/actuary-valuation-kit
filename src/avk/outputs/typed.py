"""Typed Parquet copies of the tables a run writes, labelled with schema metadata.

While `typed_results(folder)` is active, every table a `CsvSink` writes under `folder` is
also written as Parquet beside its CSV (`name.parquet`), from the same typed frames: floats
keep every bit (and NaN), identifiers stay text and integer keys stay integers. The CSV
bytes do not change. Each Parquet schema carries the metadata key `avk` holding a JSON
object of labels: the schema version, the table name and whatever the caller adds (for a
job: the run type, product and scenario).

A table written outside the sink (a plain CSV) is typed afterwards by `type_csv`, which
infers column types from the CSV text and labels the copy `"typed_from": "csv"`.
"""

import json
from collections.abc import Callable, Collection, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import polars as pl

from avk.runtime.errors import OutputError

SCHEMA_VERSION = "1"
METADATA_KEY = b"avk"
# Policy identifiers keep their written text when a CSV is typed afterwards.
TEXT_COLUMNS = frozenset({"Policy Number", "Policy ID", "Policy_Number"})


def _metadata(labels: Mapping[str, Any]) -> dict[bytes, bytes]:
    return {METADATA_KEY: json.dumps(dict(labels), sort_keys=True).encode()}


def read_labels(path: Path) -> dict[str, Any]:
    """The `avk` labels of a typed result file."""
    import pyarrow.parquet as pq  # type: ignore[import-untyped]

    metadata = pq.read_schema(path).metadata or {}
    value = metadata.get(METADATA_KEY)
    return dict(json.loads(value)) if value else {}


@dataclass
class TypedTable:
    """One finished typed copy."""

    name: str
    csv: Path
    parquet: Path
    rows: int
    labels: dict[str, Any]


class ParquetStream:
    """Appends frames to one Parquet file; the first frame fixes the schema."""

    def __init__(self, path: Path, labels: Mapping[str, Any], checkpoint: Callable[[], None]):
        self.path = path
        self.labels = dict(labels)
        self.checkpoint = checkpoint
        self.rows = 0
        self._writer: Any = None
        self._schema: Any = None

    def append(self, frame: pl.DataFrame) -> None:
        import pyarrow as pa
        import pyarrow.parquet as pq

        table = frame.to_arrow()
        try:
            if self._writer is None:
                self._schema = table.schema.with_metadata(_metadata(self.labels))
                self._writer = pq.ParquetWriter(self.path, self._schema)
            elif not table.schema.equals(self._schema, check_metadata=False):
                table = table.cast(self._schema)
            self._writer.write_table(table.replace_schema_metadata(self._schema.metadata))
        except (OSError, pa.ArrowException, ValueError, TypeError) as exc:
            raise OutputError(f"Cannot write {self.path}: {type(exc).__name__}") from exc
        self.rows += frame.height
        self.checkpoint()

    def close(self) -> None:
        import pyarrow as pa
        import pyarrow.parquet as pq

        try:
            if self._writer is None:
                empty = pa.table({}).replace_schema_metadata(_metadata(self.labels))
                pq.write_table(empty, self.path)
            else:
                self._writer.close()
        except (OSError, pa.ArrowException) as exc:
            raise OutputError(f"Cannot write {self.path}: {type(exc).__name__}") from exc

    def abandon(self) -> None:
        """Release the file after a failure; the partial copy is never reported."""
        if self._writer is not None:
            try:
                self._writer.close()
            except Exception:  # the original error is the one reported
                pass


def _nothing() -> None:
    return None


@dataclass
class TypedResults:
    """The typed copies made under one folder.

    `labels(name)` adds labels for a table; `checkpoint()` runs before each table and after
    each batch (a job raises there to stop at the next table or batch); `written(table)`
    reports each finished table.
    """

    folder: Path
    labels: Callable[[str], Mapping[str, Any]] = lambda name: {}
    checkpoint: Callable[[], None] = _nothing
    written: Callable[[TypedTable], None] = lambda table: None
    tables: dict[Path, TypedTable] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.folder = Path(self.folder).resolve()

    def covers(self, path: Path) -> bool:
        return Path(path).resolve().is_relative_to(self.folder)

    def table_labels(self, name: str) -> dict[str, Any]:
        return {"schema_version": SCHEMA_VERSION, "table": name, **self.labels(name)}

    @contextmanager
    def open(self, name: str, csv: Path) -> Iterator[ParquetStream]:
        csv = Path(csv).resolve()
        labels = self.table_labels(name)
        stream = ParquetStream(csv.with_suffix(".parquet"), labels, self.checkpoint)
        try:
            yield stream
        except BaseException:
            stream.abandon()
            raise
        stream.close()
        table = TypedTable(name, csv, stream.path, stream.rows, stream.labels)
        self.tables[csv] = table
        self.written(table)

    def type_csv(self, csv: Path, text: Collection[str] = TEXT_COLUMNS) -> TypedTable:
        """Type a CSV written outside the sink by inference; identifiers stay text."""
        csv = Path(csv).resolve()
        name = csv.stem
        labels = {**self.table_labels(name), "typed_from": "csv"}
        target = csv.with_suffix(".parquet")
        try:
            header = pl.read_csv(csv, n_rows=0).columns if csv.stat().st_size else []
            frame = (
                pl.read_csv(
                    csv,
                    infer_schema_length=None,
                    schema_overrides={c: pl.String for c in header if c.strip() in text},
                )
                if header
                else pl.DataFrame()
            )
            stream = ParquetStream(target, labels, _nothing)
            if frame.width:
                stream.append(frame)
            stream.close()
        except (OSError, pl.exceptions.PolarsError) as exc:
            raise OutputError(f"Cannot type {csv}: {type(exc).__name__}") from exc
        table = TypedTable(name, csv, target, frame.height, labels)
        self.tables[csv] = table
        return table


ACTIVE_TYPED: ContextVar[TypedResults | None] = ContextVar("avk_typed_results", default=None)


def typed_for(path: Path) -> TypedResults | None:
    """The active typed results covering a CSV path, if any."""
    typed = ACTIVE_TYPED.get()
    return typed if typed is not None and typed.covers(path) else None


@contextmanager
def typed_results(results: TypedResults) -> Iterator[TypedResults]:
    """Make typed copies of the tables written under `results.folder` in this context."""
    token = ACTIVE_TYPED.set(results)
    try:
        yield results
    finally:
        ACTIVE_TYPED.reset(token)
