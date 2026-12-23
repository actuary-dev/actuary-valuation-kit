"""The SHA-256 of every table a run wrote, so that a later change to one can be noticed."""

import hashlib
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from avk.outputs.typed import ACTIVE_TYPED

# Reading a table again takes about a second for each GiB. A larger one records its size only.
READ_AGAIN = 2**30


def _read_again(path: Path) -> str | None:
    """The digest of a finished table, or none if another program holds it: the run is complete."""
    try:
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()
    except OSError:
        return None


def output_digests(files: Iterable[Path], folder: Path) -> dict[str, dict[str, Any]]:
    """Each file below `folder` by its place in it. A digest taken while writing is reused."""
    typed = ACTIVE_TYPED.get()
    known: dict[Path, tuple[str | None, int | None]] = {}
    for file in files:
        path = Path(file).resolve()
        table = typed.tables.get(path) if typed is not None else None
        known[path] = (table.csv_digest, table.csv_bytes) if table is not None else (None, None)
        if table is not None:
            known[table.parquet.resolve()] = (table.parquet_digest, table.parquet_bytes)
    folder, found = folder.resolve(), {}
    for path, (digest, written) in known.items():
        if not path.is_relative_to(folder) or not path.is_file():
            continue
        size = path.stat().st_size
        if digest is None or written != size:
            digest = _read_again(path) if size <= READ_AGAIN else None
        found[path.relative_to(folder).as_posix()] = {"bytes": size, "sha256": digest}
    return dict(sorted(found.items()))
