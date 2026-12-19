"""Best-effort process and machine limits, in bytes unless otherwise stated."""

import ctypes
import platform
import shutil
from importlib import import_module
from pathlib import Path


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return None


def _groups() -> set[tuple[Path, str, str]]:
    root = Path("/sys/fs/cgroup")
    groups = set()
    for controller, limit, usage in (
        ("", "memory.max", "memory.current"),
        ("memory", "memory.limit_in_bytes", "memory.usage_in_bytes"),
    ):
        base = root / controller
        groups.add((base, limit, usage))
        for line in (_read(Path("/proc/self/cgroup")) or "").splitlines():
            parts = line.split(":", 2)
            if len(parts) != 3 or controller not in parts[1].split(","):
                continue
            group = base / parts[2].lstrip("/")
            if ".." not in group.parts:
                while group != base:
                    groups.add((group, limit, usage))
                    group = group.parent
    return groups


def _linux(available: bool) -> int | None:
    candidates = []
    key = "MemAvailable:" if available else "MemTotal:"
    for line in (_read(Path("/proc/meminfo")) or "").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] == key and parts[1].isdigit():
            candidates.append(int(parts[1]) * 1024)
    for folder, limit, usage in _groups():
        raw = _read(folder / limit)
        if not raw or not raw.isdigit() or int(raw) >= 2**60:
            continue
        remaining = int(raw)
        if available:
            used = _read(folder / usage)
            if not used or not used.isdigit():
                continue
            remaining -= int(used)
        candidates.append(max(0, remaining))
    return min(candidates, default=None)


class _Status(ctypes.Structure):
    _fields_ = [
        ("length", ctypes.c_uint32),
        ("load", ctypes.c_uint32),
        ("physical", ctypes.c_uint64),
        ("available", ctypes.c_uint64),
        ("other", ctypes.c_uint64 * 5),
    ]


class _Counters(ctypes.Structure):
    _fields_ = [
        ("size", ctypes.c_uint32),
        ("faults", ctypes.c_uint32),
        ("peak", ctypes.c_size_t),
        ("other", ctypes.c_size_t * 7),
    ]


def _memory(available: bool) -> int | None:
    try:
        system = platform.system()
        if system == "Windows":
            status = _Status(ctypes.sizeof(_Status))
            if import_module("ctypes").windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return int(status.available if available else status.physical)
        if system == "Linux":
            return _linux(available)
        if system == "Darwin":
            sysconf = import_module("os").sysconf
            pages = int(sysconf("SC_AVPHYS_PAGES" if available else "SC_PHYS_PAGES"))
            size = int(sysconf("SC_PAGE_SIZE"))
            if pages >= 0 and size > 0:
                return pages * size
    except (AttributeError, OSError, ValueError):
        pass
    return None


def total_memory() -> int | None:
    return _memory(False)


def available_memory() -> int | None:
    return _memory(True)


def open_file_limit() -> int | None:
    if platform.system() == "Windows":
        return 8192
    try:
        resource = import_module("resource")

        soft, _ = resource.getrlimit(resource.RLIMIT_NOFILE)
        return None if soft == resource.RLIM_INFINITY else int(soft)
    except (ImportError, AttributeError, OSError, ValueError):
        return None


def _parent(folder: Path) -> Path:
    path = folder.absolute()
    while not path.exists() and path != path.parent:
        path = path.parent
    return path


def free_disk(folder: Path) -> int | None:
    try:
        return shutil.disk_usage(_parent(folder)).free
    except OSError:
        return None


def same_drive(first: Path, second: Path) -> bool | None:
    try:
        return _parent(first).stat().st_dev == _parent(second).stat().st_dev
    except OSError:
        return None


def peak_working_set() -> int | None:
    """Process lifetime high water mark, including work before this run."""
    try:
        if platform.system() == "Windows":
            windows = import_module("ctypes").windll
            counters = _Counters(ctypes.sizeof(_Counters))
            process = ctypes.c_void_p(windows.kernel32.GetCurrentProcess())
            if windows.psapi.GetProcessMemoryInfo(process, ctypes.byref(counters), counters.size):
                return int(counters.peak)
            return None
        resource = import_module("resource")

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(peak) * (1 if platform.system() == "Darwin" else 1024)
    except (ImportError, AttributeError, OSError, ValueError):
        return None
