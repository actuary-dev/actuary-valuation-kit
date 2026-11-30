"""The seeded 10,000-policy demo books, shared by the regression modules.

Each product's book is generated once per session and each mode is run on it at most once,
so the saved-table comparison (`test_demo_suite`) and the Parquet byte comparison
(`test_parquet`) read the same CSV outputs instead of repeating identical complete runs.
"""

from pathlib import Path

import pytest

from avk.api import run
from avk.demo.generate import generate

COUNT = 10000
SEED = 209


class DemoRuns:
    """Lazily generated books and completed CSV runs, keyed by product and mode."""

    def __init__(self, factory: pytest.TempPathFactory) -> None:
        self._factory = factory
        self._books: dict[str, Path] = {}
        self._done: set[tuple[str, str]] = set()

    def book(self, product: str) -> Path:
        """The folder holding the product's book and one run file per mode."""
        if product not in self._books:
            folder = self._factory.mktemp(f"demo-{product}")
            generate(folder, product, COUNT, SEED)
            self._books[product] = folder
        return self._books[product]

    def output(self, product: str, mode: str) -> Path:
        """The output folder of the book's `mode` run, running it on first use."""
        folder = self.book(product)
        if (product, mode) not in self._done:
            run(folder / f"{mode}.json")
            self._done.add((product, mode))
        return folder / "output" / mode


@pytest.fixture(scope="session")
def demo_runs(tmp_path_factory: pytest.TempPathFactory) -> DemoRuns:
    return DemoRuns(tmp_path_factory)
