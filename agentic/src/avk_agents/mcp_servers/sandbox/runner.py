"""The restricted analysis sandbox behind `run_sandboxed_script` (plan sections 7 and 11, M2).

A script is plain Python that reads `inputs` (evidence values by id: floats, or lists of
floats) and fills `outputs` with named scalars and vectors. It runs in a child process:

- `python -I -S`: isolated mode without `site`, so no environment variables, no user or
  site packages; only the standard library is importable;
- in a fresh temporary folder that is its working directory, deleted afterwards;
- under an audit hook (PEP 578, installed before the script and impossible to remove from
  Python) that refuses sockets, subprocesses, `os.system`/`exec`/`spawn`/`fork`, `ctypes`,
  imports of network, process and FFI modules, any file write or delete outside the
  temporary folder, and reads or directory listings outside it and the Python installation;
- with resource limits: CPU seconds, address space, file size and open files through
  `resource` on POSIX; a job object with a process memory limit, a CPU-time limit, one active
  process and kill-on-close on Windows; and a wall-clock timeout everywhere.

Only `outputs.json` comes back, validated: at most `MAX_OUTPUTS` names matching
`[A-Za-z_][A-Za-z0-9_]*`, each a finite float or a list of at most `MAX_VECTOR` finite floats.
The calling server turns them into derived evidence whose provenance function is
`sandbox:<sha256 of the script>`. Run as `python -I -m avk_agents.mcp_servers.sandbox.runner`
with the request JSON on stdin, it prints the response JSON on stdout.
"""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MAX_OUTPUTS = 100
MAX_VECTOR = 10_000
MAX_SCRIPT = 20_000
NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


@dataclass(frozen=True)
class SandboxLimits:
    wall_seconds: float = 20.0
    cpu_seconds: int = 10
    memory_bytes: int = 512 * 1024 * 1024
    file_bytes: int = 16 * 1024 * 1024
    open_files: int = 64


HARNESS = r"""
import json, math, os, statistics, sys

WORK = os.path.realpath(os.getcwd())
PYTHON = tuple(os.path.realpath(p) for p in {sys.prefix, sys.base_prefix, sys.exec_prefix})
BLOCKED_MODULES = {
    "socket", "_socket", "ssl", "_ssl", "select", "selectors", "asyncio", "urllib", "http",
    "ftplib", "smtplib", "poplib", "imaplib", "telnetlib", "socketserver", "xmlrpc",
    "subprocess", "_posixsubprocess", "multiprocessing", "_multiprocessing", "ctypes",
    "_ctypes", "winreg", "_winapi", "msvcrt", "mmap", "pty", "fcntl", "resource", "signal",
    "_thread", "threading", "concurrent",
}
BLOCKED_PREFIXES = (
    "socket.", "subprocess.", "os.exec", "os.spawn", "os.posix_spawn", "os.fork", "os.system",
    "os.kill", "os.startfile", "ctypes.", "winreg.", "_winapi.", "sys.setprofile",
    "sys.settrace", "sys.addaudithook",
)
PATH_EVENTS = {"os.remove", "os.rmdir", "os.mkdir", "os.rename", "os.chmod", "os.truncate",
               "os.link", "os.symlink", "shutil.rmtree", "shutil.copyfile", "shutil.move",
               "os.utime", "os.chown"}
LIST_EVENTS = {"os.listdir", "os.scandir"}
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC


def inside(path, roots):
    try:
        real = os.path.realpath(os.fsdecode(path))
    except (TypeError, ValueError):
        return False
    return any(real == root or real.startswith(root + os.sep) for root in roots)


def guard(event, args):
    if event.startswith(BLOCKED_PREFIXES):
        raise PermissionError(f"sandbox: {event} is not allowed")
    if event == "import" and args and str(args[0]).split(".")[0] in BLOCKED_MODULES:
        raise PermissionError(f"sandbox: importing {args[0]} is not allowed")
    if event == "open" and args and not isinstance(args[0], int):
        path, mode, flags = args[0], args[1] or "", args[2] or 0
        writing = any(c in str(mode) for c in "wax+") or bool(flags & WRITE_FLAGS)
        if writing and not inside(path, (WORK,)):
            raise PermissionError("sandbox: writes are confined to the working folder")
        if not writing and not inside(path, (WORK, *PYTHON)):
            raise PermissionError("sandbox: reads are confined to the working folder")
    if event in LIST_EVENTS and args and not isinstance(args[0], int):
        if not inside(args[0] if args[0] is not None else ".", (WORK, *PYTHON)):
            raise PermissionError("sandbox: listing is confined to the working folder")
    if event in PATH_EVENTS:
        for value in args:
            if isinstance(value, (str, bytes, os.PathLike)) and not inside(value, (WORK,)):
                raise PermissionError(f"sandbox: {event} outside the working folder")


with open("inputs.json", encoding="utf-8") as stream:
    INPUTS = json.load(stream)
with open("script.py", encoding="utf-8") as stream:
    SOURCE = stream.read()
CODE = compile(SOURCE, "script.py", "exec")
sys.addaudithook(guard)
namespace = {"inputs": INPUTS, "outputs": {}, "math": math, "statistics": statistics,
             "__name__": "sandbox"}
try:
    exec(CODE, namespace)
    result = {"ok": True, "outputs": namespace.get("outputs")}
except BaseException as error:
    result = {"ok": False, "error": f"{type(error).__name__}: {str(error)[:300]}"}
with open("outputs.json", "w", encoding="utf-8") as stream:
    json.dump(result, stream, allow_nan=True)
"""


class SandboxError(ValueError):
    pass


def validate_outputs(raw: Any) -> dict[str, float | list[float]]:
    if not isinstance(raw, dict):
        raise SandboxError("outputs must be a dict of names to numbers or lists of numbers")
    if not raw:
        raise SandboxError("the script set no outputs")
    if len(raw) > MAX_OUTPUTS:
        raise SandboxError(f"at most {MAX_OUTPUTS} outputs")
    clean: dict[str, float | list[float]] = {}
    for name, value in raw.items():
        if not isinstance(name, str) or not NAME.match(name):
            raise SandboxError(f"output name {str(name)[:40]!r} is not an identifier")
        if isinstance(value, bool):
            raise SandboxError(f"output {name} is not a number")
        if isinstance(value, (int, float)):
            number = float(value)
            if not math.isfinite(number):
                raise SandboxError(f"output {name} is not finite")
            clean[name] = number
        elif isinstance(value, list):
            if len(value) > MAX_VECTOR:
                raise SandboxError(f"output {name} has more than {MAX_VECTOR} elements")
            vector = []
            for element in value:
                if isinstance(element, bool) or not isinstance(element, (int, float)):
                    raise SandboxError(f"output {name} holds a non-number")
                if not math.isfinite(float(element)):
                    raise SandboxError(f"output {name} holds a non-finite number")
                vector.append(float(element))
            clean[name] = vector
        else:
            raise SandboxError(f"output {name} is not a number or a list of numbers")
    return clean


def validate_inputs(inputs: Any) -> dict[str, float | list[float] | None]:
    if not isinstance(inputs, dict):
        raise SandboxError("inputs must be a mapping")
    clean: dict[str, float | list[float] | None] = {}
    for name, value in inputs.items():
        if value is None:
            clean[str(name)] = None
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            clean[str(name)] = float(value)
        elif isinstance(value, list):
            clean[str(name)] = [float(v) for v in value]
        else:
            raise SandboxError(f"input {name} is not a number or a list of numbers")
    return clean


def _posix_limits(limits: SandboxLimits) -> Any:
    if sys.platform == "win32":
        return None

    def apply() -> None:
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (limits.cpu_seconds, limits.cpu_seconds))
        resource.setrlimit(resource.RLIMIT_AS, (limits.memory_bytes, limits.memory_bytes))
        resource.setrlimit(resource.RLIMIT_FSIZE, (limits.file_bytes, limits.file_bytes))
        resource.setrlimit(resource.RLIMIT_NOFILE, (limits.open_files, limits.open_files))

    return apply


def _windows_job(process: subprocess.Popen[bytes], limits: SandboxLimits) -> Any:
    """A job object holding the child: memory, CPU time, one process, killed on close."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class IoCounters(ctypes.Structure):
        _fields_ = [
            (name, ctypes.c_ulonglong)
            for name in (
                "ReadOperationCount",
                "WriteOperationCount",
                "OtherOperationCount",
                "ReadTransferCount",
                "WriteTransferCount",
                "OtherTransferCount",
            )
        ]

    class BasicLimits(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", BasicLimits),
            ("IoInfo", IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        raise SandboxError("cannot create a job object for the sandbox")
    info = ExtendedLimits()
    info.BasicLimitInformation.LimitFlags = 0x2 | 0x8 | 0x100 | 0x2000
    info.BasicLimitInformation.PerProcessUserTimeLimit = limits.cpu_seconds * 10_000_000
    info.BasicLimitInformation.ActiveProcessLimit = 1
    info.ProcessMemoryLimit = limits.memory_bytes
    if not kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
        kernel32.CloseHandle(job)
        raise SandboxError("cannot limit the sandbox job object")
    handle = int(vars(process)["_handle"])
    if not kernel32.AssignProcessToJobObject(job, handle):
        kernel32.CloseHandle(job)
        raise SandboxError("cannot place the sandbox in its job object")
    return (kernel32, job)


def interpreter() -> str:
    """The base interpreter: a virtual environment's launcher would start a second process,
    which the one-process job limit refuses, and the sandbox needs no site packages."""
    return str(getattr(sys, "_base_executable", None) or sys.executable)


def run_script(
    script: str,
    inputs: dict[str, Any],
    *,
    limits: SandboxLimits | None = None,
) -> dict[str, float | list[float]]:
    """Run `script` in the sandbox; return its validated outputs or raise SandboxError."""
    limits = limits or SandboxLimits()
    if not isinstance(script, str) or not script.strip():
        raise SandboxError("the script is empty")
    if len(script) > MAX_SCRIPT:
        raise SandboxError(f"the script is longer than {MAX_SCRIPT} characters")
    clean = validate_inputs(inputs)
    with tempfile.TemporaryDirectory(prefix="avk-sandbox-") as folder:
        work = Path(folder)
        (work / "inputs.json").write_text(json.dumps(clean), encoding="utf-8")
        (work / "script.py").write_text(script, encoding="utf-8")
        (work / "harness.py").write_text(HARNESS, encoding="utf-8")
        environment = {"PATH": os.environ.get("PATH", ""), "PYTHONHASHSEED": "0"}
        if sys.platform == "win32":
            environment["SYSTEMROOT"] = os.environ.get("SYSTEMROOT", r"C:\Windows")
        options: dict[str, Any] = {}
        if sys.platform == "win32":
            options["creationflags"] = subprocess.CREATE_NO_WINDOW
        else:
            options["preexec_fn"] = _posix_limits(limits)
            options["start_new_session"] = True
        process = subprocess.Popen(
            [interpreter(), "-I", "-S", "harness.py"],
            cwd=work,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **options,
        )
        job = None
        try:
            job = _windows_job(process, limits)
            process.wait(timeout=limits.wall_seconds)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            raise SandboxError(f"the script ran longer than {limits.wall_seconds:g} s") from None
        finally:
            if job is not None:
                kernel32, handle = job
                kernel32.CloseHandle(handle)
        answer_path = work / "outputs.json"
        if not answer_path.is_file():
            raise SandboxError(
                f"the script stopped without a result (exit code {process.returncode}); "
                "it may have exceeded a resource limit"
            )
        answer = json.loads(answer_path.read_text(encoding="utf-8"))
    if not answer.get("ok"):
        raise SandboxError(f"the script failed: {answer.get('error', 'unknown error')}")
    return validate_outputs(answer.get("outputs"))


def main() -> int:
    """Request JSON on stdin ({script, inputs}); response JSON on stdout."""
    try:
        request = json.loads(sys.stdin.read())
        outputs = run_script(request["script"], request.get("inputs", {}))
        response: dict[str, Any] = {"ok": True, "outputs": outputs}
    except (SandboxError, KeyError, TypeError, ValueError) as error:
        response = {"ok": False, "error": str(error)[:500]}
    sys.stdout.write(json.dumps(response))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
