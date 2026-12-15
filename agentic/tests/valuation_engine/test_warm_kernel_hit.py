"""A kernel that warm-up compiled is a cache hit for the next run in a new process (plan section
6.1, G-10): the run loads the driver's saved machine code and adds no second signature."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.engine

SCRIPT = """
import sys
from pathlib import Path

import avk.api

from avk_agents.config import Settings
from avk_agents.jobs import warmup
from avk_agents.schemas.tools import Principal

step, base = sys.argv[1], Path(sys.argv[2])
settings = Settings(
    base / "home", base, Principal(user_id="worker"), "offline", kernel_cache=base / "cache"
)
if step == "warm":
    assert warmup.kernel_cache_state(settings, "TERM") == "miss"
    warmup.warm_products(settings, ["TERM"])
else:
    result = avk.api.run(avk.api.generate_demo(base / "book", "TERM", 40), output=base / "out")
    assert result.cache_hits == {"TERM": True}, result.cache_hits
print(warmup.kernel_cache_state(settings, "TERM"))
"""


def step(name: str, base: Path) -> str:
    env = {
        **os.environ,
        "AVK_CACHE_DIR": str(base / "cache"),
        "NUMBA_CACHE_DIR": str(base / "cache" / "numba"),
    }
    done = subprocess.run(
        [sys.executable, "-c", SCRIPT, name, str(base)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.strip().splitlines()[-1]


def test_a_warmed_kernel_is_a_hit_for_the_next_run(tmp_path: Path) -> None:
    assert step("warm", tmp_path) == "hit"
    assert step("run", tmp_path) == "hit"
    drivers = list((tmp_path / "cache" / "numba").glob("TERM-*/kernel.run_rows-*.nbc"))
    assert len(drivers) == 1, drivers
