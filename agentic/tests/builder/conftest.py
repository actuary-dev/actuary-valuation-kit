"""Every test of the builder has its own list of products in use, never the person's."""

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def own_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AVK_EXTENSIONS_FILE", str(tmp_path / "enabled.json"))
    monkeypatch.delenv("AVK_BUILDER", raising=False)
