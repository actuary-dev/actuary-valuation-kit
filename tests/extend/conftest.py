import contextlib
from pathlib import Path

import pytest

from avk.extend.create import new_package
from avk.extend.packages import on_trial, read_package


@pytest.fixture(autouse=True)
def own_list(tmp_path_factory, monkeypatch):
    """The list of enabled products is the test's own, never the developer's."""
    path = tmp_path_factory.mktemp("home") / "extensions.json"
    monkeypatch.setenv("AVK_EXTENSIONS_FILE", str(path))
    return path


@pytest.fixture
def package(tmp_path) -> Path:
    return new_package(tmp_path, "plain-term", "TERM", name="Plain term", policies=2)


@pytest.fixture
def trial():
    """Load a package for this test only."""
    with contextlib.ExitStack() as held:
        yield lambda folder: held.enter_context(on_trial(read_package(folder)))
