"""Public seeded product regression configuration."""

from pathlib import Path

import pytest

HEAVY = Path(__file__).with_name("heavy_tests.txt")


def _heavy_names() -> set[str]:
    lines = HEAVY.read_text(encoding="utf-8").splitlines()
    return {line.strip() for line in lines if line.strip() and not line.startswith("#")}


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
