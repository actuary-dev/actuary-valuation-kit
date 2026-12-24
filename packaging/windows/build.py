"""Build the offline Windows package of Valuation Studio.

    uv run --no-sync python packaging/windows/build.py --out dist/windows

The package holds a private Python, the locked dependencies, the AVK wheel and the per-user
install scripts. It needs no Python, uv, administrator right or internet access on the target
computer. Nothing is signed here: see `packaging/README.md`.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
from collections.abc import Iterable, Iterator
from email.parser import HeaderParser
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
PRODUCT = "AVKValuationStudio"
SCHEMA = "avk.windows-payload/1"
PYTHON = "3.14"
SCRIPTS = ("Install.cmd", "install.ps1", "uninstall.ps1", "rollback.ps1", "common.ps1")
# Plotly (with Narwhals, which only Plotly needs) draws notebook charts; the Studio never
# imports it.
NOTEBOOK_ONLY = ("plotly", "narwhals")
EPOCH = (2020, 1, 1, 0, 0, 0)  # one time stamp for every file: equal content, equal bytes

# Parts of the standalone Python that a running Studio never reads. tkinter stays: the
# launcher's window uses it.
_UNUSED_FOLDERS = frozenset(
    {
        "include",
        "libs",
        "Scripts",
        "Lib/ensurepip",
        "Lib/idlelib",
        "Lib/site-packages",
        "Lib/test",
        "Lib/turtledemo",
        "Lib/venv",
    }
)
_UNUSED_FILES = re.compile(r"^(DLLs/_(test|ctypes_test)[^/]*\.pyd|Lib/EXTERNALLY-MANAGED)$")
# Test suites and headers inside installed packages, by the package that owns them.
_PACKAGE_EXTRAS = re.compile(
    r"^(bin|numba/tests|llvmlite/tests|pyarrow/(tests|include)|numpy/(.+/)?tests|"
    r"numpy/_core/include|psutil/tests)(/|$)"
)
# Records of where the build ran; they would name a folder on the maintainer's computer.
_BUILD_RECORDS = frozenset({"direct_url.json", "uv_cache.json", "REQUESTED", ".lock"})


def python_file_kept(relative: str) -> bool:
    """Whether a file of the standalone Python (a `/` path) belongs in the package."""
    path = PurePosixPath(relative)
    if "__pycache__" in path.parts or _UNUSED_FILES.match(relative):
        return False
    return not any(str(parent) in _UNUSED_FOLDERS for parent in path.parents)


def package_file_kept(relative: str) -> bool:
    """Whether a file under `site-packages` (a `/` path) belongs in the package."""
    path = PurePosixPath(relative)
    return (
        "__pycache__" not in path.parts
        and path.name not in _BUILD_RECORDS
        and _PACKAGE_EXTRAS.match(relative) is None
    )


def files_under(folder: Path) -> Iterator[tuple[str, Path]]:
    for path in sorted(folder.rglob("*"), key=lambda p: p.relative_to(folder).as_posix()):
        if path.is_file():
            yield path.relative_to(folder).as_posix(), path


def copy_windows_text(source: Path, target: Path) -> None:
    """Windows line ends, whatever Git wrote on the build computer."""
    target.write_bytes(b"\r\n".join(source.read_bytes().splitlines()) + b"\r\n")


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def file_list(folder: Path) -> str:
    """`SHA-256 size path` for every file, in path order; what the installer checks."""
    return "".join(
        f"{digest(path)} {path.stat().st_size} {name}\n" for name, path in files_under(folder)
    )


def write_zip(target: Path, members: Iterable[tuple[str, Path]], *, compress: bool) -> None:
    """A zip whose bytes depend only on the members' names and content."""
    temporary = target.with_suffix(".partial")
    with ZipFile(temporary, "w") as archive:
        for name, path in sorted(members):
            info = ZipInfo(name, EPOCH)
            # An empty file is stored: .NET Framework damages an empty compressed entry when it
            # rewrites the archive.
            packed = compress and path.stat().st_size > 0
            info.compress_type = ZIP_DEFLATED if packed else ZIP_STORED
            info.external_attr = 0o644 << 16
            info.create_system = 3  # the same on every build computer
            info.file_size = path.stat().st_size
            with path.open("rb") as source, archive.open(info, "w") as sink:
                shutil.copyfileobj(source, sink, 1024 * 1024)
    temporary.replace(target)


def requirement_names(text: str) -> list[str]:
    """The pinned package names of a `requirements.txt` export; every one must have a hash."""
    names = []
    for entry in re.sub(r"\\\r?\n", " ", text).splitlines():
        entry = entry.strip()
        if not entry or entry.startswith("#"):
            continue
        match = re.match(r"([A-Za-z0-9._-]+)==\S+", entry)
        if match is None or "--hash=sha256:" not in entry:
            raise SystemExit(f"Requirement is not pinned with a hash: {entry.split()[0]}")
        names.append(match[1].lower())
    return names


def installed_packages(site: Path) -> list[dict[str, str]]:
    """Name, version and licence of each installed package, from its own metadata."""
    found = []
    for metadata in sorted(site.glob("*.dist-info/METADATA")):
        fields = HeaderParser().parsestr(metadata.read_text(encoding="utf-8"))
        licence = fields.get("License-Expression") or fields.get("License") or ""
        if not licence or len(licence) > 100:  # some packages paste the whole text here
            labels = [
                value.rsplit("::", 1)[-1].strip()
                for value in fields.get_all("Classifier", [])
                if value.startswith("License ::")
            ]
            licence = ", ".join(labels) or "see the licence text"
        found.append({"name": fields["Name"], "version": fields["Version"], "licence": licence})
    return found


def licence_texts(site: Path, python: Path) -> str:
    """Every licence file the packaged software ships with, one after the other."""
    parts = ["Third-party software in the AVK Valuation Studio package\n"]
    sources = [("Python", python / "LICENSE.txt")]
    for folder in sorted(site.glob("*.dist-info")):
        name = folder.name.removesuffix(".dist-info")
        sources.extend(
            (f"{name}: {path.relative_to(folder).as_posix()}", path)
            for _, path in files_under(folder)
            if re.search(r"licen[cs]e|copying|notice|copyright", path.name, re.IGNORECASE)
        )
    for title, path in sources:
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace").strip()
            parts.append(f"{'=' * 78}\n{title}\n{'=' * 78}\n{text}\n")
    return "\n".join(parts)


def rewritable(folder: Path) -> list[str]:
    """Compiled files that Python would replace when it runs: an installed build would then no
    longer match its own list, and going back to it would be refused."""
    unchecked = (1).to_bytes(4, "little")
    return [
        name
        for name, path in files_under(folder)
        if path.suffix == ".pyc" and path.read_bytes()[4:8] != unchecked
    ]


class Steps:
    """Prints each step with its time, so a slow or failing step is easy to see."""

    def __init__(self) -> None:
        self.begun = time.perf_counter()

    def done(self, text: str) -> None:
        now = time.perf_counter()
        print(f"{now - self.begun:7.1f} s  {text}", flush=True)
        self.begun = now


def run(*args: str | Path, cwd: Path = ROOT, capture: bool = False) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "VIRTUAL_ENV"))}
    done = subprocess.run(
        [str(arg) for arg in args], cwd=cwd, env=env, text=True, capture_output=capture
    )
    if done.returncode:
        detail = f"\n{done.stderr.strip()}" if capture else ""
        raise SystemExit(f"Failed: {' '.join(map(str, args[:4]))} ...{detail}")
    return done.stdout.strip() if capture else ""


def build_id(allow_dirty: bool) -> tuple[str, str, str]:
    """Version, commit and build id; uncommitted changes need `--allow-dirty`."""
    with (ROOT / "pyproject.toml").open("rb") as stream:
        version = tomllib.load(stream)["project"]["version"]
    commit = run("git", "rev-parse", "HEAD", capture=True)
    dirty = bool(run("git", "status", "--porcelain", capture=True))
    if dirty and not allow_dirty:
        raise SystemExit("The working tree has uncommitted changes. Commit them first.")
    return version, commit, f"{version}-{commit[:7]}{'-dirty' if dirty else ''}"


def standalone(folder: Path) -> bool:
    """Whether `folder` is a complete Python, not the scripts of a virtual environment."""
    needed = ("python.exe", "pythonw.exe", "python3.dll", "Lib/os.py", "DLLs/_tkinter.pyd")
    return all((folder / name).is_file() for name in needed)


def copy_python(target: Path) -> str:
    """The uv-managed standalone Python; returns its full version."""
    # --system: never a virtual environment, not even the one this script runs in.
    find = ("uv", "python", "find", "--managed-python", "--no-project", "--system", PYTHON)
    done = subprocess.run(find, cwd=ROOT, text=True, capture_output=True)
    if done.returncode:
        raise SystemExit(f"No uv-managed Python {PYTHON} here. Run: uv python install {PYTHON}")
    found = done.stdout.strip()
    source = Path(found).resolve().parent
    if not standalone(source):
        raise SystemExit(f"{source} is not a standalone Windows Python managed by uv")
    for name, path in files_under(source):
        if python_file_kept(name):
            copy = target / name
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, copy)
    return run(
        target / "python.exe",
        "-I",
        "-B",
        "-c",
        "import platform as p; print(p.python_version())",
        capture=True,
    )


def install_packages(work: Path, python: Path, offline: bool) -> Path:
    """The hashed, locked dependencies and the AVK wheel, in the package's own Python."""
    run("uv", "build", "--wheel", "--out-dir", work / "wheel", *(["--offline"] * offline))
    (wheel,) = (work / "wheel").glob("*.whl")
    with ZipFile(wheel) as archive:
        if "avk/ui/studio/static/index.html" not in archive.namelist():
            raise SystemExit("The wheel has no Studio front end. Build `studio/` first.")
    requirements = work / "requirements.txt"
    skipped = [part for name in NOTEBOOK_ONLY for part in ("--no-emit-package", name)]
    requirements.write_text(
        run(
            "uv",
            "export",
            "--locked",
            "--no-dev",
            "--extra",
            "ui",
            "--no-emit-project",
            "--no-header",
            "--no-annotate",
            "--format",
            "requirements.txt",
            *skipped,
            capture=True,
        )
        + "\n",
        encoding="utf-8",
    )
    requirement_names(requirements.read_text(encoding="utf-8"))
    site = work / "site-packages"
    pip = (
        "uv",
        "pip",
        "install",
        "--python",
        python / "python.exe",
        "--target",
        site,
        "--no-deps",
        "--link-mode",
        "copy",
        "--quiet",
        *(["--offline"] * offline),
    )
    run(*pip, "--require-hashes", "--only-binary", ":all:", "-r", requirements)
    run(*pip, wheel)
    for name, path in files_under(site):
        if package_file_kept(name):
            copy = python / "Lib" / "site-packages" / name
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, copy)
    return python / "Lib" / "site-packages"


def build(out: Path, *, allow_dirty: bool, offline: bool) -> Path:
    steps = Steps()
    version, commit, identity = build_id(allow_dirty)
    out = out.resolve()
    work = out / "work"
    if work.exists():
        shutil.rmtree(work)
    payload = work / "payload"
    python = payload / "python"
    python.mkdir(parents=True)
    python_version = copy_python(python)
    steps.done(f"Python {python_version}")
    site = install_packages(work, python, offline)
    steps.done("packages")
    # Compiled files carry no build folder and are never rewritten on the user's computer.
    # -B and -f: a file that starting Python here had compiled would do both.
    run(
        python / "python.exe",
        "-I",
        "-B",
        "-m",
        "compileall",
        "-f",
        "-q",
        "-j",
        "4",
        "--invalidation-mode",
        "unchecked-hash",
        "-s",
        payload,
        "-p",
        "AVK",
        python / "Lib",
    )
    if rewritten := rewritable(python):
        raise SystemExit(f"Running would change {len(rewritten)} files, first {rewritten[0]}")
    steps.done("compiled")
    shutil.copyfile(HERE / "launcher.pyw", payload / "launcher.pyw")
    copy_windows_text(HERE / "avk.cmd", payload / "avk.cmd")
    (payload / "THIRD-PARTY-LICENCES.txt").write_text(
        licence_texts(site, python), encoding="utf-8", newline="\n"
    )
    listing = file_list(payload)
    (payload / "files.txt").write_text(listing, encoding="utf-8", newline="\n")
    lines = listing.splitlines()
    description = {
        "schema": SCHEMA,
        "product": PRODUCT,
        "version": version,
        "build": identity,
        "commit": commit,
        "python": python_version,
        "files": len(lines),
        "bytes": sum(int(line.split(" ", 2)[1]) for line in lines),
        "longest_path": max(len(line.split(" ", 2)[2]) for line in lines),
        "files_sha256": digest(payload / "files.txt"),
        "packages": installed_packages(site),
    }
    (payload / "payload.json").write_text(
        json.dumps(description, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    # The packaged Python must find everything in its own folder.
    code = (
        "import sys, avk.api, fastapi, uvicorn, tkinter; from pathlib import Path; "
        "sys.exit(not Path(sys.prefix).samefile(sys.argv[1]))"
    )
    run(python / "python.exe", "-I", "-B", "-c", code, python)
    steps.done(f"payload: {len(lines):,} files, {description['bytes'] / 1e6:,.0f} MB")
    bundle = work / "bundle"
    bundle.mkdir()
    write_zip(bundle / "payload.zip", files_under(payload), compress=True)
    (bundle / "payload.sha256").write_text(
        f"{digest(bundle / 'payload.zip')}  payload.zip\n", encoding="ascii", newline="\n"
    )
    shutil.copyfile(payload / "payload.json", bundle / "payload.json")
    shutil.copyfile(payload / "THIRD-PARTY-LICENCES.txt", bundle / "THIRD-PARTY-LICENCES.txt")
    for name in (*SCRIPTS, "README.txt"):
        copy_windows_text(HERE / name, bundle / name)
    package = out / f"AVK-Studio-{identity}-windows-x64.zip"
    write_zip(package, files_under(bundle), compress=False)
    package.with_suffix(".zip.sha256").write_text(
        f"{digest(package)}  {package.name}\n", encoding="ascii", newline="\n"
    )
    shutil.rmtree(work)
    steps.done(f"{package.name}: {package.stat().st_size / 1e6:,.0f} MB")
    return package


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the Windows package of Valuation Studio")
    parser.add_argument("--out", type=Path, default=ROOT / "dist" / "windows")
    parser.add_argument("--allow-dirty", action="store_true", help="for a trial build only")
    parser.add_argument("--offline", action="store_true", help="use only uv's cache")
    args = parser.parse_args(argv)
    if sys.platform != "win32":
        raise SystemExit("Build the Windows package on 64-bit Windows.")
    print(build(args.out, allow_dirty=args.allow_dirty, offline=args.offline))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
