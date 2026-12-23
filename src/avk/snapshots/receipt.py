"""The receipt of a snapshot, checked where it arrives and acknowledged once."""

import hashlib
import json
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from avk.runtime.errors import InputError

SCHEMA = "avk.snapshot/1"
ACKNOWLEDGED = "avk.snapshot-acknowledgement/1"
RECEIPT = "receipt.json"
ACKNOWLEDGEMENT = "acknowledgement.json"
_FILE = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}\.parquet")


@dataclass(frozen=True)
class SnapshotCheck:
    """Whether a snapshot is as its receipt says, and each problem found."""

    ok: bool
    receipt_sha256: str | None
    files: int
    problems: tuple[str, ...]


@dataclass(frozen=True)
class Acknowledgement:
    """Who took delivery of a snapshot, and when. `new` is false when it was already done."""

    receipt_sha256: str
    by: str
    at: str
    new: bool


def digest_of(value: Any) -> str:
    """The SHA-256 of plain data, whatever the order of its names."""
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def file_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def as_json(value: Any) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


def sealed(content: dict[str, Any]) -> dict[str, Any]:
    """The receipt with the digest of everything else in it."""
    return {**content, "receipt_sha256": digest_of(content)}


def _receipt(folder: Path) -> dict[str, Any]:
    try:
        found = json.loads((folder / RECEIPT).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise InputError(f"{folder.name} holds no snapshot receipt that can be read.") from error
    if not isinstance(found, dict) or found.get("schema") != SCHEMA:
        raise InputError(f"The receipt in {folder.name} is not a snapshot receipt.")
    return found


def verify_snapshot(folder: str | Path, *, digest: str | None = None) -> SnapshotCheck:
    """Check every file against the receipt, and the receipt against itself.

    `digest` is the receipt digest you received another way. Without it, the check shows that
    the files belong to this receipt, not that the receipt is the one that was sent.
    """
    folder = Path(folder)
    receipt = _receipt(folder)
    recorded = receipt.pop("receipt_sha256", None)
    problems = []
    if digest_of(receipt) != recorded:
        problems.append(f"{RECEIPT} was changed after it was written")
    if digest is not None and digest != recorded:
        problems.append("the receipt is not the one with the digest you gave")
    expected: dict[str, str] = {}
    try:
        expected = {str(item["file"]): str(item["sha256"]) for item in receipt["tables"]}
    except (KeyError, TypeError):
        problems.append(f"{RECEIPT} does not list its files")
    for name, sha256 in expected.items():
        if not _FILE.fullmatch(name):
            problems.append(f"{RECEIPT} names a file that is no table of this folder")
        elif not (folder / name).is_file():
            problems.append(f"{name} is missing")
        elif file_digest(folder / name) != sha256:
            problems.append(f"{name} was changed")
    known = {*expected, RECEIPT, ACKNOWLEDGEMENT}
    problems += [
        f"{path.name} is not in the receipt"
        for path in sorted(folder.iterdir())
        if path.name not in known and not path.name.startswith(".avk-")
    ]
    return SnapshotCheck(
        not problems, None if recorded is None else str(recorded), len(expected), tuple(problems)
    )


def publish(path: Path, content: str) -> bool:
    """Write a complete new file. False when the name is taken: nothing is replaced."""
    with NamedTemporaryFile(dir=path.parent, prefix=".avk-", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(content.encode("utf-8"))
            stream.close()
            if os.name == "nt":  # a rename never replaces a file on Windows
                temporary.rename(path)
            else:
                os.link(temporary, path)
        except FileExistsError:
            return False
        finally:
            stream.close()
            temporary.unlink(missing_ok=True)
    return True


def _acknowledged(folder: Path) -> dict[str, Any]:
    try:
        found = json.loads((folder / ACKNOWLEDGEMENT).read_text(encoding="utf-8"))
        if found["schema"] != ACKNOWLEDGED:
            raise ValueError("another schema")
        return {name: str(found[name]) for name in ("receipt_sha256", "by", "at")}
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise InputError(f"The acknowledgement in {folder.name} cannot be read.") from error


def acknowledge(folder: str | Path, by: str, *, digest: str | None = None) -> Acknowledgement:
    """Verify a snapshot where it arrived and record that once.

    A second call changes nothing and returns the first record. A snapshot that is not as its
    receipt says is refused, and nothing is written.
    """
    folder = Path(folder)
    if not by.strip():
        raise InputError("Say who acknowledges the snapshot.")
    check = verify_snapshot(folder, digest=digest)
    if not check.ok:
        raise InputError(
            f"{folder.name} is not as the receipt says: {'; '.join(check.problems[:5])}. "
            "Nothing was acknowledged."
        )
    record = {
        "schema": ACKNOWLEDGED,
        "receipt_sha256": check.receipt_sha256,
        "by": by.strip(),
        "at": now(),
        "files_verified": check.files,
    }
    new = publish(folder / ACKNOWLEDGEMENT, as_json(record))
    found = _acknowledged(folder)
    if found["receipt_sha256"] != check.receipt_sha256:
        raise InputError(f"The acknowledgement in {folder.name} is for another receipt.")
    return Acknowledgement(found["receipt_sha256"], found["by"], found["at"], new)
