"""The offline check of a pack: what it accepts, and every kind of change it reports."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest

from avk.review import verify_pack


def sealed(folder: Path, files: dict[str, bytes]) -> Path:
    """A folder with a true manifest."""
    entries = []
    for name, content in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        digest = hashlib.sha256(content).hexdigest()
        entries.append({"path": name, "size": len(content), "sha256": digest})
    write_manifest(folder, entries)
    return folder


def write_manifest(folder: Path, entries: list[dict[str, object]]) -> None:
    digest = hashlib.sha256(verify_pack.canonical(entries)).hexdigest()
    record = {"schema": verify_pack.SCHEMA, "files": entries, "pack_digest": digest}
    (folder / "manifest.json").write_text(json.dumps(record), encoding="utf-8")


@pytest.fixture
def pack(tmp_path: Path) -> Path:
    return sealed(
        tmp_path / "pack",
        {"report.html": b"<p>report</p>", "tables/naïve table.csv": b"a,b\n1,2\n"},
    )


def test_an_untouched_pack_is_as_recorded(pack: Path) -> None:
    digest, files, problems = verify_pack.check(pack)
    assert (files, problems) == (2, [])
    assert digest is not None and len(digest) == 64


def edit(pack: Path) -> None:
    (pack / "report.html").write_bytes(b"<p>Report</p>")


def drop(pack: Path) -> None:
    (pack / "report.html").unlink()


def add(pack: Path) -> None:
    (pack / "tables" / "extra.csv").write_bytes(b"")


def lose_manifest(pack: Path) -> None:
    (pack / "manifest.json").unlink()


def reseal_one_entry(pack: Path) -> None:
    """The file and its entry changed together, but not the digest of the list."""
    edit(pack)
    path = pack / "manifest.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    record["files"][0]["sha256"] = hashlib.sha256(b"<p>Report</p>").hexdigest()
    path.write_text(json.dumps(record), encoding="utf-8")


def outside(pack: Path) -> None:
    (pack.parent / "outside.txt").write_bytes(b"x")
    entries = [{"path": "../outside.txt", "size": 1, "sha256": hashlib.sha256(b"x").hexdigest()}]
    write_manifest(pack, entries)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (edit, "report.html was changed"),
        (drop, "report.html is missing"),
        (add, "tables/extra.csv is not part of the pack"),
        (lose_manifest, "manifest.json is missing"),
        (reseal_one_entry, "The pack digest does not match the list of files"),
        (outside, "unsafe name: '../outside.txt'"),
    ],
)
def test_each_change_is_named(pack: Path, change: Callable[[Path], None], message: str) -> None:
    change(pack)
    assert any(message in problem for problem in verify_pack.check(pack)[2])


def test_a_manifest_that_is_not_one_is_a_problem_not_a_crash(pack: Path) -> None:
    for text in ("", "[]", "{}", '{"schema": "avk.review-manifest/1", "files": [{}]}', "\xff"):
        (pack / "manifest.json").write_bytes(text.encode("latin-1"))
        assert verify_pack.check(pack)[2], text


def zipped(pack: Path, target: Path, rename: dict[str, str] | None = None) -> Path:
    with zipfile.ZipFile(target, "w") as archive:
        for path in sorted(pack.rglob("*")):
            if path.is_file():
                name = path.relative_to(pack).as_posix()
                archive.writestr((rename or {}).get(name, name), path.read_bytes())
    return target


def test_a_zip_gives_the_same_digest_as_its_folder(pack: Path, tmp_path: Path) -> None:
    found = verify_pack.check(zipped(pack, tmp_path / "pack.zip"))
    assert found == verify_pack.check(pack)


def test_a_zip_with_a_renamed_unsafe_or_repeated_entry_is_reported(
    pack: Path, tmp_path: Path
) -> None:
    renamed = zipped(pack, tmp_path / "renamed.zip", {"report.html": "Report.html"})
    assert verify_pack.check(renamed)[2] == [
        "report.html is missing",
        "Report.html is not part of the pack",
    ]
    for name in ("../report.html", "/report.html", "C:/report.html"):
        unsafe = zipped(pack, tmp_path / "unsafe.zip", {"report.html": name})
        assert any("not a safe name" in problem for problem in verify_pack.check(unsafe)[2]), name
    twice = zipped(pack, tmp_path / "twice.zip")
    with zipfile.ZipFile(twice, "a") as archive, pytest.warns(UserWarning, match="Duplicate"):
        archive.writestr("report.html", b"another")
    assert "report.html is in the zip file twice" in verify_pack.check(twice)[2]
    (tmp_path / "broken.zip").write_bytes(b"PK not a zip")
    assert verify_pack.check(tmp_path / "broken.zip")[2]


def test_the_checker_runs_alone_from_inside_the_pack(pack: Path) -> None:
    script = pack / "verify_pack.py"
    shutil.copyfile(verify_pack.__file__, script)
    content = script.read_bytes()
    entries = json.loads((pack / "manifest.json").read_text(encoding="utf-8"))["files"]
    digest = hashlib.sha256(content).hexdigest()
    write_manifest(pack, [*entries, {"path": script.name, "size": len(content), "sha256": digest}])

    def run() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-I", "-B", str(script)],
            capture_output=True,
            text=True,
            env={"SYSTEMROOT": os.environ.get("SYSTEMROOT", "")},
        )

    good = run()
    assert (good.returncode, "3 files checked: all as recorded" in good.stdout) == (0, True)
    edit(pack)
    bad = run()
    assert bad.returncode == 1
    assert "report.html was changed" in bad.stdout and "NOT as recorded" in bad.stdout
