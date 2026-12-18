"""Which build of the engine produced a result or a capability answer."""

import hashlib
import platform
from functools import lru_cache
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as package_version
from pathlib import Path

import avk

# Packages whose version can change a number.
NUMERICAL_PACKAGES = ("numpy", "numba", "llvmlite", "polars", "pyarrow")


def source_digest(folder: Path) -> str:
    """SHA-256 over every `.py` file below `folder`: relative path, then content. Line endings
    are read as LF, so a checkout and an installed wheel of the same source agree."""
    digest = hashlib.sha256()
    names = sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*.py"))
    for name in names:
        content = (folder / name).read_bytes().replace(b"\r\n", b"\n")
        digest.update(f"{name}\0{len(content)}\0".encode())
        digest.update(content)
    return digest.hexdigest()


def _version(package: str) -> str:
    try:
        return package_version(package)
    except PackageNotFoundError:
        return "unknown"


@lru_cache(maxsize=1)
def _identity() -> tuple[tuple[str, str], ...]:
    version = _version("actuary-valuation-kit")
    source = source_digest(Path(avk.__file__).parent)
    return (
        ("build_id", f"{version}+{source[:12]}"),
        ("version", version),
        ("source_sha256", source),
        ("python", platform.python_version()),
        ("platform", f"{platform.system()} {platform.machine()}"),
        *((name, _version(name)) for name in NUMERICAL_PACKAGES),
    )


def build_identity() -> dict[str, str]:
    """The engine version, a digest of its source and the versions that decide numbers. It
    names no path, user or host."""
    return dict(_identity())
