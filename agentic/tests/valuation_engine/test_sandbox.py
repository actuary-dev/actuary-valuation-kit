"""The restricted analysis sandbox (plan sections 7 and 11, mitigation M2).

Each refused script is a separate child process; the expected outputs are hand sums.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from avk_agents.mcp_servers.sandbox.runner import SandboxError, SandboxLimits, run_script
from avk_agents.mcp_servers.valuation_engine.service import run_sandbox_process

INPUTS = {"ev_a": [1.0, 2.0, 3.0], "ev_b": 4.0}
SUMS = """
outputs["total"] = sum(inputs["ev_a"]) + inputs["ev_b"]
outputs["mean"] = statistics.fmean(inputs["ev_a"])
outputs["doubled"] = [2 * x for x in inputs["ev_a"]]
"""
OUTSIDE_READ = (
    "import os\n"
    "target = '/etc/passwd'\n"
    "if os.name == 'nt':\n"
    "    target = os.path.join(os.environ['SYSTEMROOT'], 'win.ini')\n"
    "open(target).read()\n"
    "outputs['x'] = 1.0\n"
)


def test_script_outputs() -> None:
    # total = 1 + 2 + 3 + 4 = 10; mean = 6 / 3 = 2; doubled = [2, 4, 6].
    assert run_script(SUMS, INPUTS) == {"total": 10.0, "mean": 2.0, "doubled": [2.0, 4.0, 6.0]}


def test_scripts_work_in_their_own_folder() -> None:
    script = (
        "with open('scratch.txt', 'w') as f:\n    f.write('3.5')\n"
        "with open('scratch.txt') as f:\n    outputs['x'] = float(f.read())\n"
    )
    assert run_script(script, {}) == {"x": 3.5}


@pytest.mark.parametrize(
    ("script", "reason"),
    [
        ("import socket\noutputs['x'] = 1.0", "importing socket"),
        ("import urllib.request\noutputs['x'] = 1.0", "importing urllib"),
        ("import subprocess\noutputs['x'] = 1.0", "importing subprocess"),
        ("__import__('subprocess')\noutputs['x'] = 1.0", "importing subprocess"),
        ("import ctypes\noutputs['x'] = 1.0", "importing ctypes"),
        ("import os\nos.system('echo hi')\noutputs['x'] = 1.0", "os.system"),
        ("import os\nos.listdir(os.path.dirname(os.getcwd()))\noutputs['x'] = 1.0", "listing"),
        (OUTSIDE_READ, "reads are confined"),
    ],
)
def test_refused_operations(script: str, reason: str) -> None:
    with pytest.raises(SandboxError, match=reason):
        run_script(script, {})


def test_a_script_cannot_add_audit_hooks() -> None:
    # CPython drops a new hook silently when an existing hook refuses it: the script's hook
    # never sees the later `open` event, so it counts 0 calls.
    script = (
        "import sys\n"
        "calls = []\n"
        "sys.addaudithook(lambda event, args: calls.append(event))\n"
        "open('scratch.txt', 'w').close()\n"
        "outputs['hooked'] = float(len(calls))\n"
    )
    assert run_script(script, {}) == {"hooked": 0.0}


def test_no_writes_outside_the_folder() -> None:
    target = Path(tempfile.gettempdir()) / "avk-sandbox-escape.txt"
    target.unlink(missing_ok=True)
    script = (
        "import os\n"
        "path = os.path.join(os.path.dirname(os.getcwd()), 'avk-sandbox-escape.txt')\n"
        "open(path, 'w').write('escaped')\n"
        "outputs['x'] = 1.0\n"
    )
    with pytest.raises(SandboxError, match="writes are confined"):
        run_script(script, {})
    assert not target.exists()


@pytest.mark.parametrize(
    ("script", "reason"),
    [
        ("outputs['x'] = float('nan')", "not finite"),
        ("outputs['x'] = [1.0, float('inf')]", "non-finite"),
        ("outputs['not valid'] = 1.0", "not an identifier"),
        ("outputs['x'] = 'text'", "not a number"),
        ("pass", "no outputs"),
        ("outputs = 3", "dict of names"),
    ],
)
def test_outputs_are_validated(script: str, reason: str) -> None:
    with pytest.raises(SandboxError, match=reason):
        run_script(script, {})


def test_inputs_are_validated() -> None:
    with pytest.raises(SandboxError, match="not a number"):
        run_script("outputs['x'] = 1.0", {"ev": "text"})
    with pytest.raises(SandboxError, match="empty"):
        run_script("   ", {})


def test_cpu_and_memory_limits() -> None:
    tight = SandboxLimits(wall_seconds=8.0, cpu_seconds=1, memory_bytes=256 * 1024 * 1024)
    with pytest.raises(SandboxError):
        run_script("while True:\n    pass\n", {}, limits=tight)
    with pytest.raises(SandboxError):
        run_script("x = bytearray(2 * 1024 ** 3)\noutputs['n'] = float(len(x))", {}, limits=tight)


def test_isolated_runner_process() -> None:
    # The server reaches the sandbox only through `python -I -m ...sandbox.runner`.
    answer = run_sandbox_process({"script": SUMS, "inputs": INPUTS})
    assert answer == {
        "ok": True,
        "outputs": {"total": 10.0, "mean": 2.0, "doubled": [2.0, 4.0, 6.0]},
    }
    refused = run_sandbox_process({"script": "import socket", "inputs": {}})
    assert not refused["ok"] and "socket" in refused["error"]
