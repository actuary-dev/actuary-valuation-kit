"""Invented books for the analyses: a two-block TERM book with a finished case run, and
helpers to edit a generated book."""

import json
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from avk.api import run
from avk.demo.generate import generate

CASE = "mortality increase"
POLICIES = 1100  # one full logical block of 1,024 policies and part of a second


def settings(run_file: Path, name: str, **changes: Any) -> Path:
    """A copy of a run file beside it with some settings replaced."""
    values = json.loads(run_file.read_text(encoding="utf-8")) | changes
    target = run_file.with_name(name)
    target.write_text(json.dumps(values), encoding="utf-8")
    return target


@pytest.fixture(scope="session")
def term_book(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The cases run file of a TERM book whose text policy numbers have leading zeros, with
    its outputs already written under `output/cases`."""
    folder = tmp_path_factory.mktemp("term-book")
    generate(folder, "TERM", POLICIES, 209)
    policies = folder / "policies.csv"
    pl.read_csv(policies, infer_schema=False).with_columns(
        pl.Series("Policy Number", [f"{i:06d}" for i in range(POLICIES)])
    ).write_csv(policies)
    run(folder / "cases.json")
    return folder / "cases.json"
