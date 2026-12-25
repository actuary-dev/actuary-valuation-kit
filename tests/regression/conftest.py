"""The seeded 10,000-policy demo books, shared by the regression modules.

Each product's book is generated once per session and each mode is run on it at most once,
so the saved-table comparison (`test_demo_suite`) and the Parquet byte comparison
(`test_parquet`) read the same CSV outputs instead of repeating identical complete runs.
Under pytest-xdist the workers share them too. Nothing changes a shared file: a test that
needs a variant writes it under a name of its own.
"""

import os
from collections.abc import Callable
from pathlib import Path

import pytest

from avk.api import run
from avk.demo.generate import generate
from avk.runs.jobs.store import locked

COUNT = 10000
SEED = 209


class DemoRuns:
    """Lazily generated books and completed CSV runs, keyed by product and mode."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def _once(self, name: str, make: Callable[[], object]) -> None:
        """Call `make` unless some worker of this session has finished it. One that fails
        leaves no mark, so the next test that asks tries again and reports the same fault."""
        done = self._root / f"{name}.done"
        with locked(self._root / f"{name}.lock"):
            if not done.exists():
                make()
                done.touch()

    def book(self, product: str) -> Path:
        """The folder holding the product's book and one run file per mode."""
        folder = self._root / product
        self._once(product, lambda: generate(folder, product, COUNT, SEED))
        return folder

    def output(self, product: str, mode: str) -> Path:
        """The output folder of the book's `mode` run, running it on first use."""
        folder = self.book(product)
        self._once(f"{product}-{mode}", lambda: run(folder / f"{mode}.json"))
        return folder / "output" / mode


@pytest.fixture(scope="session")
def demo_runs(tmp_path_factory: pytest.TempPathFactory) -> DemoRuns:
    root = tmp_path_factory.getbasetemp()
    if "PYTEST_XDIST_WORKER" in os.environ:
        root = root.parent  # the folder of the whole session, which its workers share
    return DemoRuns(root / "demo-runs")
