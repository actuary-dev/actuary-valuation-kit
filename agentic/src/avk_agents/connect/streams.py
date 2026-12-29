"""The lines between a client and the MCP server that loads behind `front`."""

import io
import os
import stat
import sys
from collections.abc import Callable, Iterator
from queue import Queue, ShutDown
from time import sleep
from typing import Any

if sys.platform == "win32":
    import _winapi
    import msvcrt


def stdin_lines(source: Iterator[bytes], loading: Callable[[], bool]) -> Iterator[bytes]:
    """The lines of the standard input. On Windows a read that waits on a pipe holds up the import
    of compiled packages, so while the server is loading only bytes that are there are read."""
    if (
        sys.platform == "win32"
        and isinstance(source, io.BufferedReader)
        and stat.S_ISFIFO(os.fstat(source.fileno()).st_mode)
    ):
        handle, rest = msvcrt.get_osfhandle(source.fileno()), b""
        try:
            while loading():
                if waiting := _winapi.PeekNamedPipe(handle, 0)[-2]:
                    *lines, rest = (rest + source.read1(min(waiting, 8192))).split(b"\n")
                    yield from (line + b"\n" for line in lines)
                else:
                    sleep(0.005)
        except BrokenPipeError:
            pass
        if last := rest + source.readline():
            yield last
    yield from source


class QueuedInput(io.RawIOBase):
    """What the server reads: the lines that `front` did not answer alone."""

    def __init__(self, pending: Queue[tuple[bytes, bool]]) -> None:
        self.pending = pending
        self.rest = b""

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        try:
            data = self.rest or self.pending.get()[0]
        except ShutDown:
            return 0
        size = min(len(data), len(buffer))
        buffer[:size], self.rest = data[:size], data[size:]
        return size


class LineOutput(io.RawIOBase):
    """What the server writes, passed on in whole lines."""

    def __init__(self, forward: Callable[[list[bytes]], None]) -> None:
        self.forward = forward
        self.rest = b""

    def writable(self) -> bool:
        return True

    def write(self, buffer: Any) -> int:
        *lines, self.rest = (self.rest + bytes(buffer)).split(b"\n")
        self.forward(lines)
        return len(buffer)
