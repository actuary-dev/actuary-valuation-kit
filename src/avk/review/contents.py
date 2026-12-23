"""Writes the files of a pack, and refuses any that would show a local path or a policy."""

import csv
import io
import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import polars as pl

from avk.review.finished import POLICY
from avk.runs.operator.report import private_text
from avk.runtime.errors import OutputError

_WORD = re.compile(r"[^\s,;:|\"'()\[\]{}<>]+")
_FORMULA = ("=", "+", "-", "@", "\t", "\r")


def spreadsheet_safe(cell: Any) -> Any:
    """Text a spreadsheet would run as a formula gets a leading apostrophe."""
    if isinstance(cell, str) and cell.startswith(_FORMULA):
        try:
            float(cell)
        except ValueError:
            return "'" + cell
    return cell


def csv_text(header: Sequence[str], rows: Iterable[Sequence[Any]]) -> str:
    stream = io.StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(header)
    writer.writerows([spreadsheet_safe(cell) for cell in row] for row in rows)
    return stream.getvalue()


class Contents:
    """The pack folder under construction, with the one line that describes each file."""

    def __init__(
        self, folder: Path, scrub: Callable[[str], str], identifiers: Iterable[str]
    ) -> None:
        self.folder = folder
        self.scrub = scrub
        # A short number is as likely to be a count or a year as a policy.
        self.identifiers = frozenset(
            name for name in identifiers if not (name.isdigit() and len(name) < 5)
        )
        self.index: dict[str, str] = {}

    def _check(self, name: str, texts: Iterable[str]) -> None:
        for text in texts:
            if private_text(text):
                raise OutputError(f"{name} would show a local path. No pack was written.")
            if text in self.identifiers or any(
                word in self.identifiers or word.strip(".-") in self.identifiers
                for word in _WORD.findall(text)
            ):
                raise OutputError(f"{name} would show a policy number. No pack was written.")

    def clean(self, value: Any) -> Any:
        """The value with local paths and credentials removed from every text."""
        if isinstance(value, str):
            return self.scrub(value)
        if isinstance(value, Mapping):
            return {str(key): self.clean(item) for key, item in value.items()}
        if isinstance(value, list | tuple):
            return [self.clean(item) for item in value]
        return value

    def _texts(self, value: Any) -> Iterable[str]:
        if isinstance(value, str):
            yield value
        elif isinstance(value, Mapping):
            for key, item in value.items():
                yield str(key)
                yield from self._texts(item)
        elif isinstance(value, list | tuple):
            for item in value:
                yield from self._texts(item)

    def path(self, name: str, about: str) -> Path:
        self.index[name] = about
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def text(self, name: str, about: str, content: str) -> None:
        self._check(name, (content,) if private_text(content) else ())
        self.path(name, about).write_text(content, encoding="utf-8", newline="\n")

    def json(self, name: str, about: str, value: Any) -> None:
        value = self.clean(value)
        self._check(name, self._texts(value))
        content = json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        self.path(name, about).write_text(content, encoding="utf-8", newline="\n")

    def csv(
        self, name: str, about: str, header: Sequence[str], rows: Iterable[Sequence[Any]]
    ) -> None:
        cleaned = [[self.clean(cell) for cell in row] for row in rows]
        self._check(name, (cell for row in cleaned for cell in row if isinstance(cell, str)))
        text = csv_text(header, cleaned)
        self.path(name, about).write_text(text, encoding="utf-8", newline="\n")

    def copy(self, name: str, about: str, source: Path) -> None:
        """A file exactly as it was written, after its text columns were checked."""
        content = source.read_bytes()
        if source.suffix.lower() == ".parquet":
            frame = pl.read_parquet(io.BytesIO(content))
        else:
            frame = pl.read_csv(io.BytesIO(content), infer_schema_length=None)
        if POLICY in frame.columns:
            raise OutputError(f"{name} would show policy rows. No pack was written.")
        for column in frame.columns:
            if frame[column].dtype == pl.String:
                self._check(name, frame[column].drop_nulls().unique().to_list())
        self._check(name, frame.columns)
        self.path(name, about).write_bytes(content)
