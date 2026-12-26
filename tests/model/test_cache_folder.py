"""Numba saves compiled code in one folder, whichever of Numba and AVK is imported first."""

import json
import os
import subprocess
import sys

import pytest

SCRIPT = """
import json
{first}
import avk
import numba
before = numba.config.CACHE_DIR
numba.config.reload_config()  # what Numba does at the start of every compilation
print(json.dumps([before, numba.config.CACHE_DIR]))
"""


@pytest.mark.parametrize(
    ("first", "variable", "folder"),
    [
        ("", None, "cache/numba"),
        ("import numba", None, "cache/numba"),
        ("import numba", "own", "own"),
        ("import numba; numba.config.CACHE_DIR = {own!r}", None, "own"),
    ],
)
def test_the_folder_does_not_depend_on_the_order_of_imports(tmp_path, first, variable, folder):
    environment = {name: value for name, value in os.environ.items() if name != "NUMBA_CACHE_DIR"}
    environment["AVK_CACHE_DIR"] = str(tmp_path / "cache")
    if variable:
        environment["NUMBA_CACHE_DIR"] = str(tmp_path / variable)
    code = SCRIPT.format(first=first.format(own=str(tmp_path / "own")))
    done = subprocess.run(
        [sys.executable, "-c", code], env=environment, capture_output=True, text=True, check=True
    )
    assert json.loads(done.stdout) == [str(tmp_path / folder)] * 2
