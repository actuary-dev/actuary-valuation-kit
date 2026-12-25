"""What the code of a package may not do: refused when read, and again when it runs."""

import json
import socket

import polars as pl
import pytest

from avk.extend import child
from avk.extend.code_rules import breaches, package_breaches
from avk.extend.guard import run_limited
from avk.extend.packages import read_package
from avk.runtime.errors import ConfigError

OWN = "avk_ext_x"


@pytest.mark.parametrize(
    "code",
    [
        "import os",
        "from pathlib import Path",
        "import avk.api",
        "from avk.runs.valuation import Path",
        "import polars as pl\nx = pl.read_csv('a')",
        "import polars as pl\npl.DataFrame().write_csv('a')",
        "import numpy as np\nnp.load('a')",
        "import numpy as np\nnp.lib.format",
        "x = open('a')",
        "x = eval('1')",
        "x = getattr(1, 'real')",
        "x = ().__class__.__bases__",
        "from avk.products.registry import entry_points",
        "from avk.products.term.factory import *",
        "from avk.products.term import factory\nfactory.TermFactory = 1",
        "def __getattr__(name):\n    return 1",
        "x = '{0.__class__}'.format(1)",
        "from ..other import x",
        "x = (",
    ],
)
def test_the_factory_rules_refuse(code):
    assert breaches("factory.py", code.encode(), "factory", OWN)


@pytest.mark.parametrize(
    "code",
    [
        "import math",
        "import numpy",
        "from avk.products.term.factory import TermFactory",
        "from avk.model.kernel import compile_product",
        "print(1)",
        "for x in (1, 2):\n    pass",
        f"from {OWN}.factory import F",
    ],
)
def test_the_formula_rules_refuse(code):
    assert breaches("formulas.py", code.encode(), "formulas", OWN)


@pytest.mark.parametrize("code", ["import avk", "from avk.api import run", "import sys"])
def test_the_second_calculation_shares_no_code(code):
    assert breaches("independent.py", code.encode(), "independent")


def test_a_new_package_keeps_the_rules(package):
    assert package_breaches(read_package(package)) == []


HOSTILE = {
    "write outside": "open(r'{outside}', 'w')",
    "read outside": "open(r'{secret}').read()",
    "remove": "__import__('os').remove(r'{secret}')",
    "rename": "__import__('os').rename(r'{secret}', 'here')",
    "low-level open": "__import__('os').open(r'{outside}', 0x101)",
    "list": "__import__('os').listdir(r'{home}')",
    "process": "__import__('subprocess').run(['whoami'])",
    "shell": "__import__('os').system('whoami')",
    "network": "__import__('socket').create_connection(('127.0.0.1', {port}))",
    "name lookup": "__import__('socket').getaddrinfo('localhost', 80)",
    "library": "__import__('ctypes').CDLL('kernel32' if __import__('os').name == 'nt' else None)",
}


@pytest.mark.parametrize("name", HOSTILE)
def test_the_limited_process_refuses_what_the_rules_would_have_caught(name, package, tmp_path):
    """The rules are left out on purpose: the process must hold on its own."""
    secret = tmp_path / "secret.txt"
    secret.write_text("key")
    outside = tmp_path / "outside.txt"
    with socket.create_server(("127.0.0.1", 0)) as server:
        attack = HOSTILE[name].format(
            outside=outside, secret=secret, home=tmp_path, port=server.getsockname()[1]
        )
        answer = independent(package, f"{attack}\n    return []")
    # ctypes itself reports a library it may not load as a missing attribute
    refused = "AttributeError: kernel32" if name == "library" else "PermissionError"
    assert refused in answer["error"] or "PermissionError: A product may not" in answer["error"]
    assert secret.read_text() == "key"
    assert not outside.exists()


def independent(package, body, **options):
    text = f"def calculate(policies, tables, run):\n    {body}\n"
    (package / "checks" / "independent.py").write_text(text)
    job = {"policies": "example/policies.csv", "tables": {}, "run": {}}
    return run_limited(package, "independent", job, seconds=60, **options)


def test_the_limited_process_does_not_see_keys(package, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a-secret")
    body = "raise ValueError(sorted(__import__('os').environ.items()))"
    told = json.dumps(independent(package, body))
    assert "AVK_CACHE_DIR" in told
    assert "a-secret" not in told


def test_code_that_does_not_end_is_stopped(package):
    text = "def calculate(policies, tables, run):\n    while True:\n        pass\n"
    (package / "checks" / "independent.py").write_text(text)
    job = {"policies": "example/policies.csv", "tables": {}, "run": {}}
    with pytest.raises(ConfigError, match="did not finish within 6 seconds"):
        run_limited(package, "independent", job, seconds=6)


def test_the_second_calculation_gets_plain_rows(package):
    body = (
        "return [{'Policy': p['Policy Number'], 'Column': 'x', 'Step': 1, "
        "'Value': p['Sum Assured']} for p in policies]"
    )
    rows = independent(package, body)["rows"]
    assert len(rows) == 2
    assert rows[0][:3] == ["DEMO0", "X", 1]
    assert isinstance(rows[0][3], float)


def test_a_new_result_without_a_second_figure_is_named():
    steps = {"Policy_Number": ["A", "A"], "Projection_Step": [0, 1]}
    mine = pl.DataFrame({**steps, "CASHFLOWS_INCOME_BE": [2.5, 1.0]})
    rows = [("A", "CASHFLOWS_INCOME_BE", 1, 1.0)]
    told = child._second(mine, rows, ["CASHFLOWS_INCOME_BE"], "The second calculation agrees")
    assert told["status"] == "failed" and "the first for policy A at step 0" in told["detail"]
