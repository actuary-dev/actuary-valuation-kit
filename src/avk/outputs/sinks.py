"""Sinks write formatted frames.

Floats are written with the shortest representation that reads back to the same double;
NaN is written as an empty field. A stream writes its header once and appends rows per
batch, so a per-policy-month file never sits in memory whole.
"""

import io
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Protocol, cast

import polars as pl

from avk.outputs.typed import DigestWriter, typed_for
from avk.runtime.errors import OutputError


def _csv_ready(frame: pl.DataFrame) -> pl.DataFrame:
    floats = [name for name, dtype in frame.schema.items() if dtype.is_float()]
    return frame.with_columns(pl.col(floats).fill_nan(None)) if floats else frame


class Stream(Protocol):
    def append(self, frame: pl.DataFrame) -> None: ...


class CsvStream:
    def __init__(
        self, handle: IO[bytes] | DigestWriter, path: Path, companion: Stream | None = None
    ) -> None:
        self.handle = handle
        self.path = path
        self.columns: list[str] | None = None
        self.rows = 0
        # A typed copy receiving the same frames (see avk.outputs.typed); CSV bytes are unchanged.
        self.companion = companion

    def append(self, frame: pl.DataFrame) -> None:
        if self.columns is not None and frame.columns != self.columns:
            raise OutputError(f"{self.path}: a batch changed the columns")
        try:
            _csv_ready(frame).write_csv(
                cast(IO[bytes], self.handle), include_header=self.columns is None, null_value=""
            )
        except OSError as exc:
            raise OutputError(f"Cannot write {self.path}: {exc}") from exc
        self.columns = frame.columns
        self.rows += frame.height
        if self.companion is not None:
            self.companion.append(frame)


class PathFragments:
    """A stream whose rows are grouped by path in ascending path order, whatever order the
    paths' rows arrive in.

    Rows of the path being written go straight to `stream`; rows of later paths are held as
    ordered fragments of one temporary file, created only when first needed, and copied in
    path order once `complete` says the earlier paths are finished. The temporary file never
    holds more than the rows of the paths not yet written. When the stream has a typed copy,
    each fragment is held a second time in Arrow form, so the copy receives the same rows in
    the same order.
    """

    def __init__(self, stream: CsvStream) -> None:
        self.stream = stream
        self.current = 0
        self.disk_high_water = 0
        self._file: IO[bytes] | None = None
        # By path, in arrival order: offset, CSV bytes, Arrow bytes and rows of each fragment.
        self._extents: dict[int, list[tuple[int, int, int, int]]] = {}

    def append_path(self, path: int, frame: pl.DataFrame) -> None:
        if path < self.current:
            raise OutputError(
                f"{self.stream.path}: rows of path {path} arrived after it was written"
            )
        if path == self.current:
            self.stream.append(frame)
            return
        columns = self.stream.columns
        if columns is not None and frame.columns != columns:
            raise OutputError(f"{self.stream.path}: a batch changed the columns")
        try:
            if self._file is None:
                self._file = tempfile.TemporaryFile()
            self._file.seek(0, os.SEEK_END)
            offset = self._file.tell()
            _csv_ready(frame).write_csv(self._file, include_header=False, null_value="")
            typed = end = self._file.tell()
            if self.stream.companion is not None:
                frame.write_ipc(self._file)
                self._file.seek(0, os.SEEK_END)
                end = self._file.tell()
        except OSError as exc:
            raise OutputError(f"Cannot hold rows for {self.stream.path}: {exc}") from exc
        self.disk_high_water = max(self.disk_high_water, end)
        extent = (offset, typed - offset, end - typed, frame.height)
        self._extents.setdefault(path, []).append(extent)

    def complete(self, stop: int) -> None:
        """Every row of the paths below `stop` has arrived: write the held ones in order."""
        try:
            for path in range(self.current + 1, stop):
                for offset, length, typed, rows in self._extents.pop(path, ()):
                    if self._file is None or self.stream.columns is None:
                        raise OutputError(f"{self.stream.path}: path {path} has no header row")
                    self._file.seek(offset)
                    while length:
                        chunk = self._file.read(min(length, 2**20))
                        self.stream.handle.write(chunk)
                        length -= len(chunk)
                    self.stream.rows += rows
                    if self.stream.companion is not None:
                        self.stream.companion.append(
                            pl.read_ipc(io.BytesIO(self._file.read(typed)))
                        )
            if self._file is not None and not self._extents:
                self._file.seek(0)
                self._file.truncate()
        except OSError as exc:
            raise OutputError(f"Cannot write {self.stream.path}: {exc}") from exc
        self.current = max(self.current, stop)

    def close(self) -> None:
        if self._file is not None:
            self._file.close()
            self._file = None


class CsvSink:
    """CSV files in one folder."""

    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)

    def path(self, name: str) -> Path:
        return self.folder / f"{name}.csv"

    def write_table(self, name: str, frame: pl.DataFrame) -> Path:
        with self.open_stream(name) as stream:
            stream.append(frame)
        return self.path(name)

    @contextmanager
    def open_stream(self, name: str) -> Iterator[CsvStream]:
        path = self.path(name)
        typed = typed_for(path)
        if typed is not None:
            typed.checkpoint()
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            handle = path.open("wb")
        except OSError as exc:
            raise OutputError(f"Cannot write {path}: {exc}") from exc
        with handle:
            if typed is None:
                yield CsvStream(handle, path)
            else:
                output = DigestWriter(handle)
                with typed.open(name, path, output) as companion:
                    stream = CsvStream(output, path, companion)
                    yield stream
                    if companion.rows != stream.rows:
                        raise OutputError(
                            f"{name}: the typed copy holds {companion.rows} rows, "
                            f"the CSV {stream.rows}"
                        )
