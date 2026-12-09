"""Small invented TERM books, their jobs and helpers shared by the operator tests."""

import csv
import json
from pathlib import Path

import pytest

from avk.demo.generate import generate

BOOK_POLICIES = 8


@pytest.fixture
def book(tmp_path: Path) -> Path:
    """An eight-policy TERM valuation run file in its own folder."""
    return generate(tmp_path / "book", "TERM", BOOK_POLICIES, 209)


def with_settings(run_file: Path, name: str, **settings: object) -> Path:
    """A copy of the run file beside it with some settings replaced."""
    config = json.loads(run_file.read_text(encoding="utf-8"))
    config.update(settings)
    target = run_file.with_name(name)
    target.write_text(json.dumps(config, indent=2), encoding="utf-8")
    return target


def cases_book(run_file: Path, *, detail: bool = True) -> Path:
    """The demo cases run file (base and a 15% mortality increase), with policy-month detail."""
    config = json.loads((run_file.parent / "cases.json").read_text(encoding="utf-8"))
    config["Output_seriatim_cf_flag"] = 1 if detail else 0
    target = run_file.with_name("cases_detail.json")
    target.write_text(json.dumps(config, indent=2), encoding="utf-8")
    return target


def change_cell(path: Path, row: int = 1, digits: str = "999") -> bytes:
    """Change the last digits of the first value on one CSV row; returns the old bytes."""
    original = path.read_bytes()
    lines = original.decode("utf-8").splitlines()
    lines[row] = lines[row][: -len(digits)] + digits
    path.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    assert path.read_bytes() != original
    return original


def csv_rows(path: Path) -> list[dict[str, str]]:
    """A result CSV read with the standard library only (an independent reader)."""
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def scale_values(path: Path, factor: float, column: str = "value") -> None:
    """Multiply every value of one column of an invented basis table."""
    rows = csv_rows(path)
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({**row, column: repr(float(row[column]) * factor)})
