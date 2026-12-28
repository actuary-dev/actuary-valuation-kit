"""Public seeded product regression configuration."""

import json
import os
import tempfile
from collections import Counter
from pathlib import Path

# Under pytest-xdist (`-n`), share the cores between the worker processes: each worker's
# Numba threads are capped at its share, but never below four, the most any thread-invariance
# test asks for, and its Polars threads at its share. Set before anything imports Numba or
# Polars, so this file imports `avk` only inside functions; explicit settings win.
_WORKERS = os.environ.get("PYTEST_XDIST_WORKER_COUNT")
if _WORKERS:
    _SHARE = (os.cpu_count() or 4) // int(_WORKERS)
    os.environ.setdefault("NUMBA_NUM_THREADS", str(max(4, _SHARE)))
    os.environ.setdefault("POLARS_MAX_THREADS", str(max(1, _SHARE)))

import polars as pl  # noqa: E402
import pytest  # noqa: E402

HEAVY = Path(__file__).with_name("heavy_tests.txt")

# Products that a developer has enabled on this computer never enter the tests. The file does not
# exist. A test that makes it writes to a folder that goes away with the session.
_LISTS = tempfile.TemporaryDirectory(prefix="avk-tests-", ignore_cleanup_errors=True)
os.environ["AVK_EXTENSIONS_FILE"] = str(Path(_LISTS.name) / "none.json")


def _heavy_names() -> set[str]:
    lines = HEAVY.read_text(encoding="utf-8").splitlines()
    return {line.strip() for line in lines if line.strip() and not line.startswith("#")}


def pytest_configure(config: pytest.Config) -> None:
    if hasattr(config.option, "loadscopereorder"):  # pytest-xdist is installed
        config.option.loadscopereorder = False  # hand files out in the order set below


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Mark the tests listed in `heavy_tests.txt` as `heavy` (before `-m` deselects)."""
    names = _heavy_names()
    found = set()
    for item in items:
        name = item.nodeid.split("[")[0]
        if name in names:
            item.add_marker(pytest.mark.heavy)
            found.add(name)
    whole_suite = [Path(arg).as_posix().rstrip("/") for arg in config.args] == ["tests"]
    missing = sorted(names - found)
    if whole_suite and not config.option.keyword and missing:
        raise pytest.UsageError(
            "tests/heavy_tests.txt names tests that no longer exist: " + ", ".join(missing)
        )
    if _WORKERS:  # a long file started last would leave the other workers waiting for it
        size = Counter(item.path for item in items)
        heavy = Counter(item.path for item in items if item.get_closest_marker("heavy"))
        items.sort(key=lambda item: (-heavy[item.path], -size[item.path]))


class Book:
    """One demo book, edited, as a CSV file and as a Parquet text file with small row groups."""

    def __init__(self, folder: Path, product: str, count: int = 8) -> None:
        from avk.demo.generate import generate

        self.folder = folder
        path = generate(folder, product, count, 209)
        self.config = json.loads(path.read_text())
        self.entry = next(
            entry
            for entry in self.config["Inputs"]["Replace"].values()
            if Path(entry["Path"]).name == "policies.csv"
        )
        self.frame = pl.read_csv(self.entry["Path"], infer_schema_length=0)

    def set(self, cells: dict[str, dict[int, str]]) -> "Book":
        """Change cells, by column and row (from 0)."""
        for column, values in cells.items():
            series = self.frame[column].to_list()
            for row, value in values.items():
                series[row] = value
            self.frame = self.frame.with_columns(pl.Series(column, series, dtype=pl.String))
        return self

    def write(self, source: str, batch: int = 8192) -> Path:
        path = self.folder / f"book.{source}"
        if source == "csv":
            self.frame.write_csv(path)
        else:
            self.frame.write_parquet(path, row_group_size=3)
        self.entry.update(Path=str(path), Source=source)
        self.config["Batch_Size"] = batch
        target = self.folder / f"{source}-{batch}.json"
        target.write_text(json.dumps(self.config))
        return target

    def verdict(self, source: str, batch: int = 8192) -> dict:
        from avk.api import diagnose

        result = diagnose(self.write(source, batch)).to_dict(reveal=True)
        for item in result["findings"]:
            item["file"] = None
        return result

    def one_verdict(self, batches: tuple[int, ...] = (1, 3, 8192)) -> list[dict]:
        """The findings, after asserting that storage and batches do not change them."""
        whole = self.verdict("csv")
        for batch in batches:
            assert self.verdict("parquet", batch) == whole
        return [item for item in whole["findings"] if item["severity"] == "error"]


@pytest.fixture
def policy_book() -> type[Book]:
    """`policy_book(folder, product, count)` is an editable demo book."""
    return Book
