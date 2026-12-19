"""Check that nothing in a review pack changed after it was written.

    python verify_pack.py                  the pack this file sits in
    python verify_pack.py PACK.zip         a zipped pack, or another folder

Needs Python 3.9 or later and nothing else. Exit code 0 means every file is as recorded.
Compare the pack digest it prints with the one you received another way: a person who can
change the pack could change this file too, so use your own copy if you do not trust it.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import sys
import zipfile
from pathlib import Path
from typing import IO, Any

MANIFEST = "manifest.json"
SCHEMA = "avk.review-manifest/1"


def canonical(files: list[dict[str, Any]]) -> bytes:
    """The bytes whose SHA-256 is the pack digest: the file list, in path order."""
    rows = sorted(
        ({key: entry[key] for key in ("path", "sha256", "size")} for entry in files),
        key=lambda entry: entry["path"],
    )
    return json.dumps(rows, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()


def unsafe(name: str) -> bool:
    """Whether a recorded or zipped name could point outside the pack."""
    return (
        not name
        or name.startswith("/")
        or "\\" in name
        or "\0" in name
        or re.match(r"[A-Za-z]:", name) is not None
        or any(part in ("", ".", "..") for part in name.split("/"))
    )


class Folder:
    def __init__(self, path: Path) -> None:
        self.problems: list[str] = []
        self.names: dict[str, Path] = {}
        for folder, folders, files in os.walk(path):
            for name in folders + files:
                item = Path(folder, name)
                relative = item.relative_to(path).as_posix()
                if item.is_symlink() or (hasattr(item, "is_junction") and item.is_junction()):
                    self.problems.append(f"{relative} is a link, not a file of the pack")
                elif name in files:
                    self.names[relative] = item

    def open(self, name: str) -> IO[bytes]:
        return self.names[name].open("rb")


class Archive:
    def __init__(self, path: Path) -> None:
        self.zip = zipfile.ZipFile(path)
        self.problems: list[str] = []
        self.names: dict[str, zipfile.ZipInfo] = {}
        for info in self.zip.infolist():
            if info.is_dir():
                continue
            name = info.orig_filename
            if unsafe(name):
                self.problems.append(f"{name!r} is not a safe name")
            elif stat.S_ISLNK(info.external_attr >> 16):
                self.problems.append(f"{name} is a link, not a file of the pack")
            elif name in self.names:
                self.problems.append(f"{name} is in the zip file twice")
            else:
                self.names[name] = info

    def open(self, name: str) -> IO[bytes]:
        return self.zip.open(self.names[name])


def measure(stream: IO[bytes]) -> tuple[str, int]:
    digest, size = hashlib.sha256(), 0
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(block)
        size += len(block)
    return digest.hexdigest(), size


def recorded_files(manifest: Any) -> list[dict[str, Any]]:
    """The manifest's file list, or a `ValueError` that says what is wrong with it."""
    if not isinstance(manifest, dict) or manifest.get("schema") != SCHEMA:
        raise ValueError(f"{MANIFEST} is not a review pack manifest")
    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        raise ValueError(f"{MANIFEST} lists no files")
    for entry in files:
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("path"), str)
            or not isinstance(entry.get("sha256"), str)
            or not isinstance(entry.get("size"), int)
        ):
            raise ValueError(f"{MANIFEST} has an incomplete entry")
    return files


def check(path: str | Path) -> tuple[str | None, int, list[str]]:
    """`(pack digest or None, number of files, problems)` for a folder or a zip file."""
    path = Path(path)
    try:
        pack: Folder | Archive = Folder(path) if path.is_dir() else Archive(path)
    except (OSError, zipfile.BadZipFile) as error:
        return None, 0, [f"The pack cannot be opened: {type(error).__name__}"]
    problems = list(pack.problems)
    if MANIFEST not in pack.names:
        return None, 0, [*problems, f"{MANIFEST} is missing"]
    try:
        with pack.open(MANIFEST) as stream:
            manifest = json.loads(stream.read().decode("utf-8"))
        files = recorded_files(manifest)
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as error:
        return None, 0, [*problems, f"{MANIFEST} cannot be used: {error}"]
    listed: set[str] = set()
    for entry in files:
        name = entry["path"]
        if unsafe(name) or name == MANIFEST:
            problems.append(f"{MANIFEST} lists an unsafe name: {name!r}")
            continue
        if name in listed:
            problems.append(f"{MANIFEST} lists {name} twice")
        listed.add(name)
        if name not in pack.names:
            problems.append(f"{name} is missing")
            continue
        try:
            with pack.open(name) as stream:
                found = measure(stream)
        except (OSError, RuntimeError, zipfile.BadZipFile):
            problems.append(f"{name} cannot be read")
            continue
        if found != (entry["sha256"], entry["size"]):
            problems.append(f"{name} was changed")
    for name in sorted(set(pack.names) - listed - {MANIFEST}):
        problems.append(f"{name} is not part of the pack")
    digest = hashlib.sha256(canonical(files)).hexdigest()
    if manifest.get("pack_digest") != digest:
        problems.append("The pack digest does not match the list of files")
    return digest, len(files), problems


def main(arguments: list[str]) -> int:
    path = Path(arguments[0]) if arguments else Path(__file__).resolve().parent
    digest, count, problems = check(path)
    for problem in problems:
        print(problem)
    if digest:
        print(f"Pack digest {digest}")
    print(f"{count} files checked: " + ("NOT as recorded" if problems else "all as recorded"))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
