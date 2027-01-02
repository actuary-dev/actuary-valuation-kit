"""Small settings files: read with care, written whole."""

import hashlib
import json
import time
from pathlib import Path
from typing import Any


def table(held: object) -> dict[str, Any]:
    return held if isinstance(held, dict) else {}


def read_table(path: Path) -> dict[str, Any]:
    """The JSON object in a file, or an empty one."""
    try:
        return table(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}


def replace_text(path: Path, text: str) -> None:
    """Write a file whole: whoever reads it meanwhile sees the old one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(f"{path.name}.new")
    new.write_text(text, encoding="utf-8", newline="\n")
    for wait in (0.02, 0.1, 0.5, 1.0):
        try:
            new.replace(path)
            return
        except PermissionError:  # Windows, while another program reads the file
            time.sleep(wait)
    new.replace(path)


def fingerprint(value: object) -> str:
    """The same for the same settings, in whatever order they were written."""
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
