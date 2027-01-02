"""The per-user install, upgrade, way back and removal, on a tiny invented payload."""

import hashlib
import importlib.util
import json
import py_compile
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell scripts")

WINDOWS = Path(__file__).resolve().parents[2] / "packaging" / "windows"
POWERSHELL = "powershell.exe"


@pytest.fixture(scope="module")
def build() -> ModuleType:
    spec = importlib.util.spec_from_file_location("avk_package_build", WINDOWS / "build.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def package(build: ModuleType, folder: Path, name: str, version: str = "1.0.0") -> Path:
    """An extracted package whose program is three small text files."""
    payload = folder / f"{name}-payload"
    (payload / "python").mkdir(parents=True)
    (payload / "python" / "pythonw.exe").write_text(f"program {name}", encoding="utf-8")
    (payload / "launcher.pyw").write_text(f"launcher {name}", encoding="utf-8")
    (payload / "python" / "naïve file.txt").write_text("accent and space", encoding="utf-8")
    listing = build.file_list(payload)
    (payload / "files.txt").write_text(listing, encoding="utf-8", newline="\n")
    record = {
        "schema": build.SCHEMA,
        "product": build.PRODUCT,
        "version": version,
        "build": name,
        "bytes": 1000,
        "longest_path": 40,
        "files_sha256": build.digest(payload / "files.txt"),
    }
    (payload / "payload.json").write_text(json.dumps(record), encoding="utf-8")
    bundle = folder / name
    bundle.mkdir()
    build.write_zip(bundle / "payload.zip", build.files_under(payload), compress=True)
    (bundle / "payload.sha256").write_text(f"{build.digest(bundle / 'payload.zip')}  payload.zip")
    shutil.copy(payload / "payload.json", bundle)
    for script in build.SCRIPTS:
        build.copy_windows_text(WINDOWS / script, bundle / script)
    return bundle


def powershell(script: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), *args],
        capture_output=True,
        encoding="utf-8",
        timeout=60,
    )


def install(bundle: Path, root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return powershell(
        bundle / "install.ps1",
        *("-InstallRoot", str(root), "-NoShortcuts", "-NoRegistry", "-NoSmokeTest", *args),
    )


def state(root: Path) -> tuple[str, str]:
    current = json.loads((root / "current.json").read_text(encoding="utf-8"))
    return current["active"], current["previous"]


def content(folder: Path) -> dict[str, str]:
    return {
        path.relative_to(folder).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in folder.rglob("*")
        if path.is_file()
    }


def test_the_life_of_an_installation(build: ModuleType, tmp_path: Path) -> None:
    root = tmp_path / "Société program"
    first, second, third = (
        package(build, tmp_path, name, version)
        for name, version in (("one", "1.0.0"), ("two", "1.1.0"), ("three", "1.2.0"))
    )
    done = install(first, root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"Installed in {root}" in done.stdout
    assert state(root) == ("one", "")
    assert (root / "versions" / "one" / "python" / "naïve file.txt").is_file()

    # A changed package is refused and the installation stays as it was.
    before = content(root / "versions")
    with (second / "payload.zip").open("ab") as stream:
        stream.write(b"x")
    done = install(second, root)
    assert done.returncode == 1 and "Download it again" in done.stdout
    assert state(root) == ("one", "") and content(root / "versions") == before

    shutil.rmtree(second)
    shutil.rmtree(tmp_path / "two-payload")
    second = package(build, tmp_path, "two", "1.1.0")
    assert install(second, root).returncode == 0
    assert state(root) == ("two", "one")
    done = install(first, root)
    assert done.returncode == 1 and "newer" in done.stdout

    done = powershell(root / "rollback.ps1")
    assert done.returncode == 0, done.stdout + done.stderr
    assert state(root) == ("one", "two")
    assert powershell(root / "rollback.ps1").returncode == 0
    assert state(root) == ("two", "one")

    # A third build keeps the last two. A damaged earlier build cannot become active.
    assert install(third, root).returncode == 0
    assert state(root) == ("three", "two")
    assert sorted(path.name for path in (root / "versions").iterdir()) == ["three", "two"]
    (root / "versions" / "two" / "launcher.pyw").write_text("changed", encoding="utf-8")
    done = powershell(root / "rollback.ps1")
    assert done.returncode == 1 and "launcher.pyw" in done.stdout
    assert state(root) == ("three", "two")

    # Installing the same build again repairs it.
    (root / "versions" / "three" / "launcher.pyw").unlink()
    assert install(third, root).returncode == 0
    assert (root / "versions" / "three" / "launcher.pyw").is_file()
    assert state(root) == ("three", "two")

    # Removal takes the program and names what is not part of it.
    note = root / "versions" / "three" / "my notes.txt"
    note.write_text("mine", encoding="utf-8")
    done = powershell(root / "uninstall.ps1")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "my notes.txt" in done.stdout
    assert list(content(root)) == ["versions/three/my notes.txt"]


def test_folders_that_cannot_be_used_are_refused(build: ModuleType, tmp_path: Path) -> None:
    bundle = package(build, tmp_path, "one")
    other = tmp_path / "other"
    other.mkdir()
    (other / "file.txt").write_text("mine", encoding="utf-8")
    done = install(bundle, other)
    assert done.returncode == 1 and "other files" in done.stdout
    assert list(content(other)) == ["file.txt"]
    shutil.copy(WINDOWS / "uninstall.ps1", tmp_path)
    shutil.copy(WINDOWS / "common.ps1", tmp_path)
    done = powershell(tmp_path / "uninstall.ps1", "-InstallRoot", str(other))
    assert done.returncode == 1 and (other / "file.txt").is_file()
    long = tmp_path / ("a" * 120) / ("b" * 120)
    done = install(bundle, long)
    assert done.returncode == 1 and "too long" in done.stdout and not long.parent.exists()


def test_a_build_with_a_wrong_file_leaves_nothing_behind(build: ModuleType, tmp_path: Path) -> None:
    bundle = package(build, tmp_path, "one")
    payload = tmp_path / "one-payload"
    (payload / "launcher.pyw").write_text("not what the list says", encoding="utf-8")
    build.write_zip(bundle / "payload.zip", build.files_under(payload), compress=True)
    (bundle / "payload.sha256").write_text(f"{build.digest(bundle / 'payload.zip')}  payload.zip")
    root = tmp_path / "program"
    done = install(bundle, root)
    assert done.returncode == 1 and "launcher.pyw" in done.stdout
    assert not root.exists()


def test_the_package_keeps_what_the_studio_needs(build: ModuleType) -> None:
    kept = ("python.exe", "pythonw.exe", "Lib/tkinter/__init__.py", "DLLs/_tkinter.pyd", "tcl/x")
    dropped = (
        "Lib/test/test_os.py",
        "Lib/idlelib/run.py",
        "Lib/__pycache__/os.pyc",
        "DLLs/_testcapi.pyd",
        "include/Python.h",
        "Lib/EXTERNALLY-MANAGED",
    )
    assert all(build.python_file_kept(name) for name in kept)
    assert not any(build.python_file_kept(name) for name in dropped)
    assert build.package_file_kept("avk/ui/studio/static/index.html")
    assert build.package_file_kept("avk/testing/parity.py")
    for name in ("numba/tests/test_x.py", "avk.dist-info/direct_url.json", "bin/avk.exe"):
        assert not build.package_file_kept(name)


def test_equal_content_gives_equal_packages(build: ModuleType, tmp_path: Path) -> None:
    for name in ("a", "b"):
        folder = tmp_path / name
        folder.mkdir()
        for file in ("z.txt", "a.txt") if name == "a" else ("a.txt", "z.txt"):
            (folder / file).write_text(file, encoding="utf-8")
        build.write_zip(tmp_path / f"{name}.zip", build.files_under(folder), compress=True)
    assert (tmp_path / "a.zip").read_bytes() == (tmp_path / "b.zip").read_bytes()


def test_every_requirement_needs_a_hash(build: ModuleType) -> None:
    text = "numpy==2.5.3 \\\n    --hash=sha256:aa \\\n    --hash=sha256:bb\n# note\n"
    assert build.requirement_names(text) == ["numpy"]
    with pytest.raises(SystemExit, match="numpy==2.5.3"):
        build.requirement_names("numpy==2.5.3\n")


def test_only_a_complete_python_is_packaged(build: ModuleType, tmp_path: Path) -> None:
    """The scripts folder of a virtual environment starts, but only on the build computer."""
    scripts = tmp_path / "Scripts"
    scripts.mkdir()
    for name in ("python.exe", "pythonw.exe"):
        (scripts / name).write_bytes(b"")
    assert not build.standalone(scripts)
    for name in ("python3.dll", "Lib/os.py", "DLLs/_tkinter.pyd"):
        (scripts / name).parent.mkdir(exist_ok=True)
        (scripts / name).write_bytes(b"")
    assert build.standalone(scripts)


def test_empty_files_are_stored_not_compressed(build: ModuleType, tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "empty.py").write_bytes(b"")
    (source / "full.py").write_bytes(b"text" * 50)
    build.write_zip(tmp_path / "out.zip", build.files_under(source), compress=True)
    with ZipFile(tmp_path / "out.zip") as archive:
        kinds = {info.filename: info.compress_type for info in archive.infolist()}
    assert kinds == {"empty.py": ZIP_STORED, "full.py": ZIP_DEFLATED}


def test_a_compiled_file_that_running_would_replace_is_found(
    build: ModuleType, tmp_path: Path
) -> None:
    for name, mode in (
        ("fixed", py_compile.PycInvalidationMode.UNCHECKED_HASH),
        ("dated", py_compile.PycInvalidationMode.TIMESTAMP),
    ):
        source = tmp_path / f"{name}.py"
        source.write_text("x = 1", encoding="utf-8")
        py_compile.compile(str(source), str(tmp_path / f"{name}.pyc"), invalidation_mode=mode)
    assert build.rewritable(tmp_path) == ["dated.pyc"]
