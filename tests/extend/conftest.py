from pathlib import Path

import pytest

from avk.extend.create import new_package


@pytest.fixture(autouse=True)
def own_list(tmp_path_factory, monkeypatch):
    """The list of enabled products is the test's own, never the developer's."""
    path = tmp_path_factory.mktemp("home") / "extensions.json"
    monkeypatch.setenv("AVK_EXTENSIONS_FILE", str(path))
    return path


@pytest.fixture
def package(tmp_path) -> Path:
    return new_package(tmp_path, "plain-term", "TERM", name="Plain term", policies=2)
