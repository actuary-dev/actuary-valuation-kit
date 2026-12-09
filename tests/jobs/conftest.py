"""Small invented books shared by the job tests."""

from pathlib import Path

import pytest

from avk.demo.generate import generate


@pytest.fixture
def book(tmp_path: Path) -> Path:
    """An eight-policy TERM valuation run file in its own folder."""
    return generate(tmp_path / "book", "TERM", 8, 209)
