"""Typed Parquet copies of the tables a run writes, labelled with schema metadata.

While `typed_results(folder)` is active, every table a `CsvSink` writes under `folder` is
also written as Parquet beside its CSV (`name.parquet`), from the same typed frames: floats
keep every bit (and NaN), identifiers stay text and integer keys stay integers. The CSV
bytes do not change. Both files are hashed as they are written. Each Parquet schema carries
the metadata key `avk` holding a JSON object of labels: the schema version, the table name
and whatever the caller adds (for a job: the run type, product and scenario).

A table written outside the sink (a plain CSV) is typed afterwards by `type_csv`, which
infers column types from the CSV text in bounded batches and labels the copy
`"typed_from": "csv"`.
"""

import csv as csv_format
import hashlib
import io
import json
from collections.abc import Buffer, Callable, Collection, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from itertools import islice
from pathlib import Path
from typing import Any, BinaryIO

import polars as pl

from avk.runtime.errors import OutputError

SCHEMA_VERSION = "1"
METADATA_KEY = b"avk"
CSV_BATCH_ROWS = 65536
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


class DigestWriter(io.RawIOBase):
    """Count and hash the bytes accepted by a binary output handle."""

    def __init__(self, handle: BinaryIO) -> None:
        super().__init__()
        self._handle = handle
        self._hash = hashlib.sha256()
        self.bytes = 0

    def writable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.bytes

    def write(self, data: Buffer) -> int:
        written = self._handle.write(data)
        self._hash.update(memoryview(data).cast("B")[:written])
        self.bytes += written
        return written

    def hexdigest(self) -> str:
        return self._hash.hexdigest()


@dataclass
class TypedTable:
    """One finished typed copy."""

    name: str
    csv: Path
    parquet: Path
    rows: int
    labels: dict[str, Any]
    csv_digest: str | None = None
    csv_bytes: int | None = None
    parquet_digest: str | None = None
    parquet_bytes: int | None = None
    counts: dict[str, tuple[int, int]] = field(default_factory=dict)


class ParquetStream:
    """Appends frames to one Parquet file; the first frame fixes the schema. Counts each
    column's nulls and NaNs, and hashes the file as it is written."""

    def __init__(self, path: Path, labels: Mapping[str, Any], checkpoint: Callable[[], None]):
        self.path = path
        self.labels = dict(labels)
        self.checkpoint = checkpoint
        self.rows = 0
        self.counts: dict[str, tuple[int, int]] = {}
        self._writer: Any = None
        self._schema: Any = None
        self._handle: BinaryIO | None = None
        self.output: DigestWriter | None = None

    def _open(self, schema: Any) -> Any:
        import pyarrow.parquet as pq

        self._schema = schema.with_metadata(_metadata(self.labels))
        self._handle = self.path.open("wb")
        self.output = DigestWriter(self._handle)
        self._writer = pq.ParquetWriter(self.output, self._schema)
        return self._writer

    def append(self, frame: pl.DataFrame) -> None:
        import pyarrow as pa
        import pyarrow.compute as pc  # type: ignore[import-untyped]

        table = frame.to_arrow()
        try:
            if self._writer is None:
                self._open(table.schema)
            elif not table.schema.equals(self._schema, check_metadata=False):
                table = table.cast(self._schema)
            self._writer.write_table(table.replace_schema_metadata(self._schema.metadata))
            for column, name in zip(table.columns, table.column_names, strict=True):
                nulls, nans = self.counts.get(name, (0, 0))
                nan_count = (
                    pc.sum(pc.is_nan(column), min_count=0).as_py()
                    if pa.types.is_floating(column.type)
                    else 0
                )
                self.counts[name] = (nulls + column.null_count, nans + nan_count)
        except (OSError, pa.ArrowException, ValueError, TypeError) as exc:
            raise OutputError(f"Cannot write {self.path}: {type(exc).__name__}") from exc
        self.rows += frame.height
        self.checkpoint()

    def close(self) -> None:
        import pyarrow as pa

        try:
            writer = self._writer
            if writer is None:
                writer = self._open(pa.schema([]))
                writer.write_table(pa.Table.from_batches([], schema=self._schema))
            writer.close()
        except (OSError, pa.ArrowException) as exc:
            raise OutputError(f"Cannot write {self.path}: {type(exc).__name__}") from exc
        finally:
            if self._handle is not None:
                self._handle.close()

    def abandon(self) -> None:
        """Release the file after a failure; the partial copy is never reported."""
        try:
            if self._writer is not None:
                self._writer.close()
        except Exception:  # the original error is the one reported
            pass
        finally:
            if self._handle is not None:
                self._handle.close()

    def finished(self, name: str, csv: Path) -> TypedTable:
        assert self.output is not None
        return TypedTable(
            name,
            csv,
            self.path,
            self.rows,
            self.labels,
            parquet_digest=self.output.hexdigest(),
            parquet_bytes=self.output.bytes,
            counts=self.counts,
        )


def _csv_batches(
    source: BinaryIO, hash_line: Callable[[bytes], None] | None = None
) -> Iterator[bytes]:
    """Group original CSV bytes by logical row, preserving quoting and line endings."""
    payload = bytearray()

    def lines() -> Iterator[str]:
        for index, line in enumerate(source):
            payload.extend(line)
            if hash_line is not None:
                hash_line(line)
            yield line.decode("utf-8-sig" if index == 0 else "utf-8")

    records = csv_format.reader(lines())
    if next(records, None) is None:
        return
    header = bytes(payload)
    have_rows = False
    while sum(1 for _ in islice(records, CSV_BATCH_ROWS)):
        have_rows = True
        yield bytes(payload)
        payload[:] = header
    if not have_rows:
        yield header


def _csv_schema(source: BinaryIO, text: Collection[str]) -> dict[str, pl.DataType]:
    schema: dict[str, pl.DataType] = {}
    columns: list[str] = []
    numeric = (pl.Int64, pl.Int128, pl.Float64)
    for batch in _csv_batches(source):
        inferred = pl.read_csv(batch, n_rows=0, infer_schema_length=None).schema
        if not columns:
            columns = list(inferred)
            schema.update({name: pl.String() for name in columns if name.strip() in text})
        strings = [
            name
            for name, dtype in inferred.items()
            if dtype == pl.String and schema.get(name) != pl.String
        ]
        # Inference uses String for all-blank columns too. A quoted empty string is a value.
        present = set()
        if strings:
            check = pl.read_csv(batch, columns=strings, infer_schema=False)
            present = {name for name in strings if check[name].null_count() < check.height}
            del check
        for name, dtype in inferred.items():
            previous = schema.get(name)
            if previous == pl.String or (dtype == pl.String and name not in present):
                continue
            if previous is None or previous == dtype:
                schema[name] = dtype
            elif previous in numeric and dtype in numeric:
                schema[name] = max((previous, dtype), key=numeric.index)
            else:
                schema[name] = pl.String()
    return {name: schema.get(name, pl.String()) for name in columns}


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
    def open(
        self, name: str, csv: Path, csv_output: DigestWriter | None = None
    ) -> Iterator[ParquetStream]:
        csv = Path(csv).resolve()
        labels = self.table_labels(name)
        stream = ParquetStream(csv.with_suffix(".parquet"), labels, self.checkpoint)
        try:
            yield stream
        except BaseException:
            stream.abandon()
            raise
        stream.close()
        table = stream.finished(name, csv)
        if csv_output is not None:
            table.csv_digest = csv_output.hexdigest()
            table.csv_bytes = csv_output.bytes
        self.tables[csv] = table
        self.written(table)

    def type_csv(self, csv: Path, text: Collection[str] = TEXT_COLUMNS) -> TypedTable:
        """Infer types over bounded CSV batches, then write batches with the settled schema."""
        csv = Path(csv).resolve()
        name = csv.stem
        labels = {**self.table_labels(name), "typed_from": "csv"}
        stream = ParquetStream(csv.with_suffix(".parquet"), labels, self.checkpoint)
        checksum = hashlib.sha256()
        try:
            with csv.open("rb") as source:
                schema = _csv_schema(source, text)
                source.seek(0)
                for batch in _csv_batches(source, checksum.update):
                    stream.append(pl.read_csv(batch, schema=schema))
                csv_bytes = source.tell()
        except (OSError, pl.exceptions.PolarsError, UnicodeError, csv_format.Error) as exc:
            stream.abandon()
            raise OutputError(f"Cannot type {csv}: {type(exc).__name__}") from exc
        except BaseException:
            stream.abandon()
            raise
        stream.close()
        table = stream.finished(name, csv)
        table.csv_digest = checksum.hexdigest()
        table.csv_bytes = csv_bytes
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
