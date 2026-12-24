"""The machine-wide engine lock (plan section 11, M0 kernel warm-up; work-package rule 5).

Engine runs are serialised across every process on the machine by an exclusive lock on byte 0
of one lock file: `fcntl.flock` on POSIX (what `flock(1)` takes) and `msvcrt.locking` on
Windows, retried until free. Both are released by the operating system when the process exits,
so a crash never leaves a stale lock. `scripts/reproduce_demo.py --lock` takes the same lock.
"""

from __future__ import annotations

import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

if sys.platform == "win32":
    import msvcrt

    def _acquire(handle: BinaryIO) -> None:
        while True:
            try:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                return
            except OSError:
                time.sleep(1.0)

    def _release(handle: BinaryIO) -> None:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _acquire(handle: BinaryIO) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)

    def _release(handle: BinaryIO) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


@contextmanager
def engine_lock(
    path: Path | None, *, acquired: Callable[[float], None] | None = None
) -> Iterator[None]:
    """Hold the engine lock while the block runs; no lock when `path` is None.

    `acquired` receives the seconds spent waiting, once the lock is held."""
    started = time.monotonic()
    if path is None:
        if acquired is not None:
            acquired(0.0)
        yield
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        with open(path, "ab"):
            pass
    with open(path, "r+b") as handle:
        _acquire(handle)
        try:
            if acquired is not None:
                acquired(time.monotonic() - started)
            yield
        finally:
            _release(handle)
