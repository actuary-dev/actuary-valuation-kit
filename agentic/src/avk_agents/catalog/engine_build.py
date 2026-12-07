"""Which engine build produced a run (plan gap G11).

`engine_version` in run_record.json comes from package metadata and reads 0.1.0 for the tag,
for main and for PR #5, although PR #5 changes results. The agent layer therefore identifies
the engine by the SHA-256 of its wheel. The engine's wheel build is byte-reproducible, so the
wheel built from a checkout identifies that checkout's engine, and `verify_installed` proves
the imported `avk` is exactly that wheel's content.
"""

from __future__ import annotations

import csv
import hashlib
import io
import shutil
import subprocess
import tempfile
import zipfile
from email.parser import HeaderParser
from importlib.metadata import distribution
from pathlib import Path

from avk.api import version as engine_version

from avk_agents.schemas.provenance import Frozen, Sha256

DISTRIBUTION = "actuary-valuation-kit"


class EngineBaseline(Frozen):
    """The engine source the agent layer is built and tested against (plan section 2.6, D10)."""

    description: str
    branch: str
    commit: str
    wheel_sha256: Sha256  # uv_build is reproducible: the wheel of `commit`'s source tree
    merged_into_main: bool


# PR #5 (fix/known-faults) was open when M0 was built. Its fixes 1, 2, 3 and 8 are
# prerequisites, so M0 builds against its head. Replace this with the first main commit that
# contains PR #5 once it merges (the wheel digest stays the same if main adds nothing else).
BASELINE = EngineBaseline(
    description="PR #5 head (fix/known-faults), not yet merged into main",
    branch="fix/known-faults",
    commit="bbe67af6eb551ee3947b52ca677c66958505c79e",
    wheel_sha256="722d25f05dc0375475549f50edb812955c4853809bb48c5598e839e799b29adf",
    merged_into_main=False,
)


class EngineBuildError(RuntimeError):
    pass


class EngineBuild(Frozen):
    version: str  # the wheel's metadata version, equal to avk.api.version()
    wheel: str  # file name
    wheel_sha256: Sha256  # RunRef.engine_build
    commit: str | None  # RunRef.engine_commit

    @classmethod
    def from_wheel(cls, wheel: Path, commit: str | None = None) -> EngineBuild:
        """Identify the installed engine by this wheel, after proving they match."""
        verify_installed(wheel)
        return cls(
            version=wheel_version(wheel),
            wheel=wheel.name,
            wheel_sha256=hashlib.sha256(wheel.read_bytes()).hexdigest(),
            commit=commit,
        )

    @classmethod
    def from_checkout(cls, source: Path, out_dir: Path) -> EngineBuild:
        """Build the checkout's wheel (as `uv sync` does for the path source) and identify it."""
        return cls.from_wheel(build_wheel(source, out_dir), commit=source_commit(source))


def build_wheel(source: Path, out_dir: Path) -> Path:
    uv = shutil.which("uv")
    if uv is None:
        raise EngineBuildError("uv is required to build the engine wheel")
    with tempfile.TemporaryDirectory() as t:
        subprocess.run(
            [uv, "build", "--wheel", "--out-dir", t, str(source)],
            check=True,
            capture_output=True,
        )
        (built,) = Path(t).glob("*.whl")
        out_dir.mkdir(parents=True, exist_ok=True)
        target = out_dir / built.name
        shutil.copyfile(built, target)
    return target


def source_commit(source: Path) -> str | None:
    """HEAD of a git checkout, marked "+dirty" when packaged engine files differ from it."""
    git = shutil.which("git")
    if git is None:
        return None
    head = subprocess.run(
        [git, "-C", str(source), "rev-parse", "HEAD"], capture_output=True, text=True
    )
    if head.returncode != 0:
        return None
    status = subprocess.run(
        [git, "-C", str(source), "status", "--porcelain", "--", "src", "pyproject.toml"],
        capture_output=True,
        text=True,
        check=True,
    )
    return head.stdout.strip() + ("+dirty" if status.stdout.strip() else "")


def wheel_record(wheel: Path) -> dict[str, str]:
    """File path -> sha256 digest (urlsafe base64, as RECORD writes it) for a wheel."""
    with zipfile.ZipFile(wheel) as archive:
        (name,) = [n for n in archive.namelist() if n.endswith(".dist-info/RECORD")]
        rows = csv.reader(io.StringIO(archive.read(name).decode("utf-8")))
        return {path: digest.split("=", 1)[1] for path, digest, *_ in rows if digest}


def wheel_version(wheel: Path) -> str:
    with zipfile.ZipFile(wheel) as archive:
        (name,) = [n for n in archive.namelist() if n.endswith(".dist-info/METADATA")]
        metadata = HeaderParser().parsestr(archive.read(name).decode("utf-8"))
    return str(metadata["Version"])


def installed_record() -> dict[str, str]:
    files = distribution(DISTRIBUTION).files or []
    return {str(f): f.hash.value for f in files if f.hash is not None}


def verify_installed(wheel: Path) -> None:
    """Every file of the wheel is installed with the same digest, and versions agree.

    Files the installer adds (INSTALLER, REQUESTED, direct_url.json, console scripts) are not
    in the wheel's RECORD and are ignored; nothing from the wheel may be missing or differ.
    """
    expected, installed = wheel_record(wheel), installed_record()
    missing = sorted(set(expected) - set(installed))
    changed = sorted(p for p in expected if p in installed and installed[p] != expected[p])
    if missing or changed:
        raise EngineBuildError(
            f"installed {DISTRIBUTION} is not {wheel.name}: "
            f"{len(missing)} file(s) missing, {len(changed)} differ (first: "
            f"{(missing + changed)[:3]}); re-sync with `uv sync --reinstall-package {DISTRIBUTION}`"
        )
    if wheel_version(wheel) != engine_version():
        raise EngineBuildError("wheel version differs from avk.api.version()")
