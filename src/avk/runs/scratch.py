"""Reusable temporary storage for a tile of float64 values."""

import errno
import math
import mmap
import os
from tempfile import TemporaryFile
from typing import IO, Self

import numpy as np
import numpy.typing as npt

from avk.runtime.errors import OutputError


def _reserve(stream: IO[bytes], size: int) -> None:
    """Reserve space before touching mapped pages so a full disk cannot cause SIGBUS."""
    stream.truncate(size)
    if os.name == "nt":
        return
    reserve = getattr(os, "posix_fallocate", None)
    if reserve is not None:
        try:
            reserve(stream.fileno(), 0, size)
            return
        except OSError as exc:
            if exc.errno not in (errno.ENOSYS, errno.EOPNOTSUPP, errno.EINVAL):
                raise
    zeros = bytes(min(size, 1024 * 1024))
    stream.seek(0)
    for offset in range(0, size, len(zeros)):
        stream.write(zeros[: size - offset])
    stream.flush()


class ScratchArray:
    """Reuse one temporary mapping for successive tiles above a memory limit in bytes.

    Fill the returned array before reading it. Its contents last until the next allocation.
    """

    def __init__(self, memory_limit: int = 0) -> None:
        self.memory_limit = memory_limit
        self._file: IO[bytes] | None = None
        self._mapping: mmap.mmap | None = None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def allocate(self, shape: tuple[int, ...]) -> npt.NDArray[np.float64]:
        """Return a writable C-order array, keeping small or empty tiles in memory."""
        count = math.prod(shape)
        size = count * 8
        if not size or size <= self.memory_limit:
            self.release()
            return np.empty(shape, dtype=np.float64)
        if self._mapping is None or len(self._mapping) < size:
            self.release()
            try:
                if self._file is None:
                    self._file = TemporaryFile()
                _reserve(self._file, size)
                self._mapping = mmap.mmap(self._file.fileno(), size)
            except OSError as exc:
                self.close()
                reason = "not enough disk space" if exc.errno == errno.ENOSPC else "I/O error"
                raise OutputError(f"Cannot allocate scratch file: {reason}") from None
        # frombuffer keeps a buffer export alive for every derived NumPy view.
        return np.frombuffer(self._mapping, dtype=np.float64, count=count).reshape(shape)

    def drop_pages(self) -> None:
        """Let the OS reclaim mapped pages without discarding the stored values."""
        advice = getattr(mmap, "MADV_DONTNEED", None)
        advise = getattr(self._mapping, "madvise", None)
        if advise is not None and advice is not None:
            advise(advice)

    def release(self) -> None:
        """Unmap before resizing, or leave a live view to release its own mapping."""
        if self._mapping is not None:
            mapping, self._mapping = self._mapping, None
            try:
                mapping.close()
            except BufferError:
                # A live view pins the file on Windows. Never truncate it underneath the view.
                self._close_file()

    def _close_file(self) -> None:
        if self._file is not None:
            self._file.close()
            self._file = None

    def close(self) -> None:
        """Release the tile and close the temporary file, if any."""
        self.release()
        self._close_file()
