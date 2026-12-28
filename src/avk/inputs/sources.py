"""Resolve names once; load only requested tables and fingerprint their contents."""

import csv
import ctypes
import hashlib
import io
import logging
import mmap
import os
import sys
import tempfile
import warnings
from collections import deque
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO, cast

import numpy as np
import polars as pl

from avk.inputs.registry import BUILTIN_FORMATS, InputSpec, Location
from avk.runtime.errors import Finding, InputError, reader_failure
from avk.runtime.progress import ACTIVE, fingerprint

# Policy identifier columns of policy and companion tables. A CSV table keeps them as
# written text, as a Parquet book with text identifiers does: "0001" is not policy 1.
IDENTIFIER_COLUMNS = frozenset({"Policy Number", "Policy ID"})


def _trimmed(name: str, path: Path, columns: Sequence[str]) -> dict[str, str]:
    """The renaming that trims column names. Two columns of one name are refused: a reader
    would otherwise take one of them without saying which."""
    seen: dict[str, int] = {}
    for column in columns:
        seen[column.strip()] = seen.get(column.strip(), 0) + 1
    repeated = [column for column, count in seen.items() if column and count > 1]
    if repeated:
        message = f"{name}: {path} repeats column(s) {repeated}; names must differ after trimming"
        raise InputError(
            message,
            findings=[
                Finding(
                    "error",
                    message,
                    "policy.repeated_column",
                    table=name,
                    file=str(path),
                    column=", ".join(repeated),
                    accepted="column names used once",
                    action="Rename or remove the repeated column",
                )
            ],
        )
    return {column: column.strip() for column in columns}


def _header(content: bytes) -> list[str]:
    """The names of a CSV table as written; polars renames a repeated one when it reads them."""
    row = pl.read_csv(io.BytesIO(content), has_header=False, n_rows=1, infer_schema=False)
    return [name or "" for name in row.row(0)]


class CsvSource:
    @staticmethod
    def read(source: Path | io.BytesIO, text: Collection[str] = ()) -> pl.DataFrame:
        """Columns named in `text` keep their written text: "0001" is not read as 1."""
        overrides: dict[str, pl.DataType] = {}
        if text:
            header = pl.read_csv(source, n_rows=0).columns
            if isinstance(source, io.BytesIO):
                source.seek(0)
            overrides = {name: pl.String() for name in header if name.strip() in text}
        return pl.read_csv(
            source,
            infer_schema_length=None,
            null_values=["NA", "N/A"],
            schema_overrides=overrides,
        )


class ParquetSource:
    @staticmethod
    def read(source: Path | io.BytesIO) -> pl.DataFrame:
        return pl.read_parquet(source)


class SqlSource:
    @staticmethod
    def read(location: Location) -> pl.DataFrame:
        raise InputError("SQL input is not yet supported")


def _path(base: Path, name: str, listed: dict[Path, list[str]]) -> Path:
    """The absolute path of `name`. `listed` keeps the folder listings read for one table list."""
    requested = Path(name)
    path = (base / requested).absolute()
    # Warn only when the filesystem actually resolves the mismatched spelling.
    if path.exists():
        for part in (path, *path.parents):
            folder = part.parent
            if folder == part:
                break
            if folder not in listed:
                try:
                    listed[folder] = os.listdir(folder)
                except OSError:
                    listed[folder] = []
            if part.name in listed[folder]:
                continue
            written = part.name.casefold()
            match = next((name for name in listed[folder] if name.casefold() == written), None)
            if match is not None:
                warnings.warn(f"Input path case mismatch: {part} (on disk: {match})", stacklevel=2)
    return path.resolve()


def policy_spool() -> BinaryIO:
    """A temporary file for policy rows that the operating system removes itself.

    It has no name on POSIX. On Windows it is deleted with its last handle. Either way no
    policy data stays on disk when the process is stopped or still holds the rows at exit."""
    # Its type is a wrapper of the file on Windows and the file itself elsewhere.
    return cast(BinaryIO, tempfile.TemporaryFile(prefix="avk-policies-"))


def map_spool(spool: BinaryIO) -> mmap.mmap:
    """Map a finished spool and close it. The mapping owns the file from here on: the Arrow
    buffers that read from it keep it, and the last one releases it."""
    with spool:
        spool.flush()
        return mmap.mmap(spool.fileno(), 0, access=mmap.ACCESS_READ)


def release_pages(mapping: mmap.mmap) -> None:
    """Take the pages of a mapped file out of memory; the next read brings them back."""
    if sys.platform == "win32":
        # Unlocking pages that are not locked takes them out of the process's working set.
        start = np.frombuffer(mapping, dtype=np.uint8).ctypes.data
        ctypes.windll.kernel32.VirtualUnlock(ctypes.c_void_p(start), ctypes.c_size_t(len(mapping)))
    else:
        mapping.madvise(mmap.MADV_DONTNEED)


@dataclass
class ResolvedInputs:
    locations: dict[str, Location]
    fingerprints: dict[str, str] = field(default_factory=dict)
    _frames: dict[str, pl.DataFrame] = field(default_factory=dict)
    read_log: list[str] = field(default_factory=list)

    def policy_batches(self, name: str, size: int) -> Iterator[pl.DataFrame]:
        """Arrow decodes only bounded batches; the source payload is never read_bytes."""
        import pyarrow as pa  # type: ignore[import-untyped]
        import pyarrow.parquet as pq  # type: ignore[import-untyped]

        location = self.location(name)
        assert location.path is not None
        path = Path(location.path)
        try:
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
                stream.seek(0)
                self.fingerprints[name] = digest
                fingerprint(path, digest)
                self.read_log.append(name)
                counts = {"rows": 0, "batches": 0, "batch_rows": 0}
                audit = ACTIVE.get()
                if audit is not None:
                    audit.record.setdefault("policy_sources", {})[str(path)] = counts
                with pq.ParquetFile(stream) as source:
                    names = _trimmed(name, path, source.schema_arrow.names)
                    for batch in source.iter_batches(batch_size=size, use_threads=False):
                        frame = pl.from_arrow(batch)
                        assert isinstance(frame, pl.DataFrame)
                        # Dictionary-encoded text is the same text: rules must not see another type.
                        encoded = [
                            c for c, t in frame.schema.items() if t in (pl.Categorical, pl.Enum)
                        ]
                        frame = frame.with_columns(pl.col(encoded).cast(pl.String)).rename(names)
                        counts["rows"] += frame.height
                        counts["batches"] += 1
                        counts["batch_rows"] = max(counts["batch_rows"], frame.height)
                        yield frame
                    if not counts["batches"]:
                        # An empty book still has columns to check, like an empty CSV table.
                        empty = pl.from_arrow(source.schema_arrow.empty_table())
                        assert isinstance(empty, pl.DataFrame)
                        yield empty.rename(names)
        except (OSError, pa.ArrowException, pl.exceptions.PolarsError) as exc:
            raise InputError(reader_failure(name, path, exc)) from exc

    def replacing(self, replacements: dict[str, Location]) -> "ResolvedInputs":
        """A case-local registry sharing unchanged, already-read input payloads."""
        unchanged = set(self.locations) - set(replacements)
        return ResolvedInputs(
            {**self.locations, **replacements},
            {name: digest for name, digest in self.fingerprints.items() if name in unchanged},
            {name: frame for name, frame in self._frames.items() if name in unchanged},
        )

    def with_frame(self, name: str, frame: pl.DataFrame) -> None:
        """Install a case-local parameter payload without changing the source frame."""
        self._frames[name] = frame
        self.fingerprints[name] = hashlib.sha256(frame.write_csv().encode()).hexdigest()

    def names(self) -> list[str]:
        return list(self.locations)

    def location(self, name: str) -> Location:
        try:
            return self.locations[name]
        except KeyError as exc:
            raise InputError(f"Input table {name!r} is not registered") from exc

    def format_of(self, name: str) -> str:
        location = self.location(name)
        result = location.format or BUILTIN_FORMATS.get(name)
        if result is None:
            raise InputError(f"{name}: Format must be declared for an unknown table")
        return result

    def read(self, name: str) -> pl.DataFrame:
        """A table; CSV identifier columns (`IDENTIFIER_COLUMNS`) are read as written text."""
        if name in self._frames:
            return self._frames[name].clone()
        location = self.location(name)
        if location.source == "sql":
            return SqlSource.read(location)
        if location.source == "generator":
            raise InputError(f"{name}: generator input is not yet supported by table readers")
        assert location.path is not None
        path = Path(location.path)
        if location.source == "parquet":
            import pyarrow as pa
            import pyarrow.ipc as ipc  # type: ignore[import-untyped]

            with policy_spool() as spool:
                writer = None
                try:
                    for batch in self.policy_batches(name, 8192):
                        if batch.is_empty():
                            continue
                        table = batch.to_arrow()
                        if writer is None:
                            writer = ipc.new_file(spool, table.schema)
                        writer.write_table(table)
                finally:
                    if writer is not None:
                        writer.close()
                if writer is None:
                    raise InputError(f"{name}: has no policies")
                mapping = map_spool(spool)
            with ipc.open_file(pa.BufferReader(mapping)) as reader:
                read = pl.from_arrow(reader.read_all())
            assert isinstance(read, pl.DataFrame)
            frame = read
            self._frames[name] = frame
            return frame.clone()
        try:
            # One disk read serves both the fingerprint and the parse.
            content = path.read_bytes()
            digest = hashlib.sha256(content).hexdigest()
            fingerprint(path, digest)
            if location.source == "csv":
                _trimmed(name, path, _header(content))
                frame = CsvSource.read(io.BytesIO(content), IDENTIFIER_COLUMNS)
            else:
                frame = ParquetSource.read(io.BytesIO(content))
            self.fingerprints[name] = digest
        except (OSError, pl.exceptions.PolarsError) as exc:
            line = None
            if isinstance(exc, pl.exceptions.PolarsError):
                try:
                    reader = csv.reader(io.StringIO(content.decode("utf-8-sig")), strict=True)
                    deque(reader, maxlen=0)  # Error path only; no policy preparation here.
                except csv.Error:
                    line = reader.line_num
                except UnicodeError:
                    pass
            raise InputError(reader_failure(name, path, exc, line)) from exc
        frame = frame.rename(_trimmed(name, path, frame.columns))
        self._frames[name] = frame
        self.read_log.append(name)
        logging.getLogger(__name__).info("Read input table %s (%s)", name, path)
        return frame.clone()


class Sources:
    @staticmethod
    def resolve(spec: InputSpec, *, base: Path) -> ResolvedInputs:
        locations: dict[str, Location] = {}
        listed: dict[Path, list[str]] = {}
        if spec.tables is not None:
            index = _path(base, spec.tables, listed)
            try:
                content = index.read_bytes()
                fingerprint(index, hashlib.sha256(content).hexdigest())
                frame = CsvSource.read(io.BytesIO(content))
                required = {"TableName", "FolderName", "FileName"}
                if not required.issubset(frame.columns):
                    raise InputError(
                        f"{index}: missing table-list columns "
                        f"{sorted(required - set(frame.columns))}"
                    )
                if frame["TableName"].null_count() or frame["TableName"].n_unique() != frame.height:
                    raise InputError(f"{index}: table names must be nonempty and unique")
                for row in frame.iter_rows(named=True):  # table metadata, never policy rows
                    name = str(row["TableName"])
                    source = row.get("Source") or "csv"
                    args = {"Source": source, "Format": row.get("Format")}
                    if source == "sql":
                        args.update(Connection=row.get("Connection"), Table=row["FileName"])
                    else:
                        if not row["FileName"]:
                            raise InputError(f"{name}: FileName is required")
                        args["Path"] = str(
                            _path(index.parent / (row["FolderName"] or ""), row["FileName"], listed)
                        )
                    locations[name] = Location.model_validate(args)
            except (OSError, pl.exceptions.PolarsError, ValueError) as exc:
                raise InputError(reader_failure("Tables", index, exc)) from exc
        for name, replacement in spec.replace.items():
            location = (
                Location.model_validate({"Path": replacement})
                if isinstance(replacement, str)
                else replacement
            )
            updates: dict[str, object] = {}
            if location.path:
                updates["path"] = str(_path(base, location.path, listed))
            if location.format is None and name in locations:
                updates["format"] = locations[name].format
            locations[name] = location.model_copy(update=updates)
        for name, location in locations.items():
            if location.source == "sql" and location.connection not in spec.connections:
                raise InputError(f"{name}: unknown connection {location.connection!r}")
        return ResolvedInputs(locations)
