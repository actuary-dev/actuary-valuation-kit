"""Which files the chat opens: those in the folder of a book, and those the person allowed.

A run file can name any file on the computer. One from somebody else could name a private file,
which the chat would show and send to a model. So the chat asks before it opens a file from
outside the book's folder. The Studio's own pages open what a run file names, as before.
"""

from __future__ import annotations

import csv
import json
import os
import re
import threading
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

import yaml
from avk import api


class NotOpen(Exception):
    """A request needs files that lie outside the book. `files` are all of them."""

    def __init__(self, book: str, name: str, files: list[str]) -> None:
        self.book, self.name, self.files = book, name, files
        super().__init__(f"{name} uses files outside its book: {', '.join(files)}.")


def same(path: str | Path) -> str:
    """One spelling for each path."""
    return os.path.normcase(os.path.abspath(path))


def _inside(path: str, roots: Iterable[str]) -> bool:
    plain = same(path)
    near = any(Path(plain).is_relative_to(root) for root in roots)
    if not near and plain.startswith("\\\\"):
        return False  # another computer, which is not asked before the person agrees
    real = os.path.normcase(os.path.realpath(path))  # a link can lead out of the folder
    return any(Path(real).is_relative_to(root) for root in roots)


def _texts(node: Any, key: str = "") -> Iterator[tuple[str, str]]:
    """Every text in some settings, with the setting it belongs to."""
    if isinstance(node, dict):
        for name, value in node.items():
            if str(name).lower() != "output_path":  # written, not read
                yield from _texts(value, str(name))
    elif isinstance(node, list):
        for value in node:
            yield from _texts(value, key)
    elif isinstance(node, str) and node:
        yield key, node


def _held(key: str, path: str) -> Any:
    """What a stress set or a table of cases holds: it can name more files."""
    try:
        if path.lower().endswith((".yaml", ".yml", ".json")):
            return yaml.safe_load(Path(path).read_text(encoding="utf-8-sig"))
        if key.lower() == "csv" and path.lower().endswith(".csv"):
            with open(path, encoding="utf-8-sig", newline="") as file:
                return list(csv.reader(file))
    except (OSError, ValueError, yaml.YAMLError, csv.Error):
        pass  # the engine says what is wrong with it
    return None


def _roots(folders: Iterable[str | Path]) -> set[str]:
    return {way for f in folders for way in (same(f), os.path.normcase(os.path.realpath(f)))}


def strangers(files: Iterable[str], folders: Iterable[str | Path]) -> list[str]:
    """The files that lie in none of `folders`."""
    roots = _roots(folders)
    return sorted(os.path.abspath(path) for path in files if not _inside(path, roots))


def outside(run_file: Path, folders: Iterable[str | Path]) -> list[str]:
    """The files that a run file names and that lie in none of `folders`."""
    folders = list(folders)
    roots = _roots(folders)
    seen = api.describe_run(run_file)
    named = [item.path for item in (*seen.inputs, seen.scenarios) if item and item.path]
    found = {same(path): path for path in named}
    waiting: list[tuple[Any, str]] = [(seen.declared, str(run_file.parent))]
    while waiting:
        node, folder = waiting.pop()
        for key, text in _texts(node):
            for base in {str(run_file.parent), folder}:
                path = os.path.join(base, text)
                if same(path) in found or not (os.path.isabs(text) or os.path.exists(path)):
                    continue
                found[same(path)] = path
                if _inside(path, roots) and (held := _held(key, path)) is not None:
                    waiting.append((held, os.path.dirname(path)))
    return strangers(found.values(), folders)


def names(text: str, path: str) -> bool:
    """Whether `text` names this file in full, and not one with a longer or a shorter name.
    A second ending in the same words, as in `rates.csv old.csv`, may belong to one longer name."""
    ends = r"[^\w\s\\~-]*(?:\s|$)(?![^\\:,;\n]*\.\w{2,7}\b)"
    said, whole = (one.replace("/", "\\").lower() for one in (text, same(path)))
    for found in re.finditer(re.escape(whole), said):
        before, after = said[: found.start()], said[found.end() :]
        if before[-1:] in ('"', "`"):
            if after[:1] == before[-1]:
                return True
        elif not re.search(r"[\w\\:.~-]$", before) and re.match(ends, after):
            return True
    return False


class Allowed:
    """The files outside a book that the person let the chat open, kept for each book."""

    def __init__(self, path: Path) -> None:
        self.path, self._lock = path, threading.Lock()

    def _read(self) -> dict[str, list[str]]:
        try:
            return dict(json.loads(self.path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return {}

    def left(self, book: str, files: list[str]) -> list[str]:
        """The files that are not allowed yet."""
        held = {same(path) for path in self._read().get(book, ())}
        return [path for path in files if same(path) not in held]

    def add(self, book: str, files: list[str]) -> None:
        with self._lock:
            held = self._read()
            held[book] = sorted({*held.get(book, ()), *files})
            self.path.parent.mkdir(parents=True, exist_ok=True)
            part = self.path.with_suffix(".part")
            part.write_text(json.dumps(held, indent=1), encoding="utf-8")
            part.replace(self.path)
