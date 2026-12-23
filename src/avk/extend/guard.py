"""Run a package's code in a limited process: `python -I -m avk.extend.guard <job file>`.

The parent starts a separate interpreter with an environment that holds no key, password or
proxy setting, ends it at a time limit and reads one result file. Inside, once AVK itself is
imported and before any code of the package runs, an audit hook refuses network connections,
new processes, and every file outside the folders the job names. It cannot be removed again in
that process.

This is a second line. The first is `avk.extend.code_rules`, which refuses code that asks for
files or processes at all. Neither replaces reading a product before enabling it.
"""

import json
import os
import subprocess
import sys
import sysconfig
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

from avk.runtime.errors import ConfigError

BUILD = ".build"  # inside the package folder: everything the checks write
JOB, RESULT, LOG = "job.json", "result.json", "log.txt"
# What an interpreter needs to start; nothing else of the person's environment is passed on.
KEPT = ("SYSTEMROOT", "WINDIR", "PATHEXT", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "LANG")
# Audit events that reach the network, other processes, the registry or the user's desktop.
REFUSED = (
    "socket.connect", "socket.bind", "socket.getaddrinfo", "socket.gethostbyname",
    "socket.gethostbyaddr", "socket.sendto", "socket.sendmsg", "urllib.Request", "http.client.",
    "ftplib.", "smtplib.", "poplib.", "imaplib.", "telnetlib.", "webbrowser.", "subprocess.",
    "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.fork", "os.startfile", "os.kill",
    "os.putenv", "os.unsetenv", "pty.", "winreg.", "_winapi.CreateProcess", "_winapi.CreateFile",
    "_winapi.CreateNamedPipe", "ctypes.dlopen", "sys.setprofile", "sys.settrace", "code.",
)  # fmt: skip
# Audit events that change files, by the number of leading arguments that are paths.
CHANGES = {
    "os.remove": 1, "os.rmdir": 1, "os.mkdir": 1, "os.rename": 2, "os.link": 2, "os.symlink": 2,
    "os.truncate": 1, "os.chmod": 1, "os.chown": 1, "os.utime": 1, "os.chflags": 1,
    "os.setxattr": 1, "os.removexattr": 1, "shutil.copyfile": 2, "shutil.copymode": 2,
    "shutil.copystat": 2, "shutil.copytree": 2, "shutil.move": 2, "shutil.rmtree": 1,
    "shutil.chown": 1, "shutil.make_archive": 1, "shutil.unpack_archive": 2,
}  # fmt: skip
LOOKS = ("os.listdir", "os.scandir", "os.walk", "os.fwalk", "glob.glob")
WRITING = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND


def run_limited(
    folder: Path,
    kind: str,
    job: Mapping[str, Any],
    *,
    seconds: float,
    stop: threading.Event | None = None,
) -> dict[str, Any]:
    """Run one job of a package in a limited process and return what it wrote."""
    build = folder / BUILD
    for name in ("cache", "tmp", "output"):
        (build / name).mkdir(parents=True, exist_ok=True)
    result = build / RESULT
    result.unlink(missing_ok=True)
    (build / JOB).write_text(
        json.dumps({**job, "kind": kind, "folder": str(folder)}, default=str), encoding="utf-8"
    )
    environment = {name: os.environ[name] for name in KEPT if name in os.environ} | {
        "PATH": "",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "AVK_CACHE_DIR": str(build / "cache"),
        "NUMBA_CACHE_DIR": str(build / "cache" / "numba"),
        "AVK_EXTENSIONS_FILE": str(build / "none.json"),  # no other package is loaded
        "NUMBA_NUM_THREADS": "2",
        "POLARS_MAX_THREADS": "2",
        **dict.fromkeys(("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA"), str(build)),
        **dict.fromkeys(("TMP", "TEMP", "TMPDIR"), str(build / "tmp")),
    }
    end = time.monotonic() + seconds
    with (build / LOG).open("wb") as log:
        process = subprocess.Popen(
            [sys.executable, "-I", "-m", "avk.extend.guard", str(build / JOB)],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            env=environment,
            cwd=build,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            while True:
                try:
                    process.wait(timeout=0.2)
                    break
                except subprocess.TimeoutExpired:
                    if stop is not None and stop.is_set():
                        raise ConfigError("The checks were stopped") from None
                    if time.monotonic() > end:
                        raise ConfigError(
                            f"The code did not finish within {seconds:.0f} seconds and was stopped"
                        ) from None
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    try:
        content = json.loads(result.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        tail = (build / LOG).read_text(encoding="utf-8", errors="replace").strip()[-600:]
        raise ConfigError(f"The limited process ended without a result: {tail}") from None
    if not isinstance(content, dict):
        raise ConfigError("The limited process wrote a result of the wrong form")
    return content


def confine(write: Iterable[Path], read: Iterable[Path]) -> None:
    """Refuse, for the rest of this process, what a product never needs."""
    real = os.path.realpath
    folded = os.path.normcase
    writable = tuple(folded(real(path)) for path in write)
    python = {sys.prefix, sys.base_prefix, *sysconfig.get_paths().values(), *filter(None, sys.path)}
    engine = Path(__file__).parents[1]
    seen = [*map(str, read), *python, str(engine)]
    readable = (*writable, *(folded(real(path)) for path in seen))

    def inside(path: Any, roots: tuple[str, ...]) -> bool:
        if isinstance(path, int):  # a file that is open already
            return True
        place = folded(real(os.fsdecode(path)))
        return any(
            place == root or place.startswith(root.rstrip(os.sep) + os.sep) for root in roots
        )

    busy = threading.local()

    def hook(event: str, given: tuple[Any, ...]) -> None:
        if getattr(busy, "on", False):
            return
        busy.on = True
        try:
            if event == "open":
                path, mode, flags = given
                writes = (
                    any(letter in mode for letter in "wax+")
                    if isinstance(mode, str)
                    else bool((flags or 0) & WRITING)
                )
                if path is not None and not inside(path, writable if writes else readable):
                    told = "write to" if writes else "read"
                    raise PermissionError(f"A product may not {told} {os.fsdecode(path)}")
            elif event in CHANGES:
                for path in given[: CHANGES[event]]:
                    if path is not None and not inside(path, writable):
                        raise PermissionError(f"A product may not change {path}")
            elif event in LOOKS:
                if given and given[0] is not None and not inside(given[0], readable):
                    raise PermissionError(f"A product may not look into {given[0]}")
            elif event.startswith(REFUSED):
                raise PermissionError(f"A product may not use {event}")
        finally:
            busy.on = False

    sys.addaudithook(hook)


def main(path: str) -> None:
    from avk.extend.child import KINDS

    job = json.loads(Path(path).read_text(encoding="utf-8"))
    folder = Path(job["folder"])
    build = folder / BUILD
    work: Callable[[dict[str, Any]], dict[str, Any]] = KINDS[job["kind"]](job)
    confine([build], [folder, *map(Path, job.get("read", ()))])
    found = work(job)
    (build / RESULT).write_text(json.dumps(found, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1])
