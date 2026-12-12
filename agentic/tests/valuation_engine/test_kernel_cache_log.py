"""The worker's kernel cache log (plan sections 2.4 and 11, M2 cold compiles): the cache state
of a product's valuation kernel, read from the cache folder, and one JSON line per run start."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from avk_agents.config import Settings
from avk_agents.jobs import warmup
from avk_agents.schemas.tools import Principal

IDENTITY = "0123456789abcdef" + "f" * 48


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setattr(warmup, "valuation_identity", lambda product: IDENTITY)
    return Settings(
        tmp_path / "home", tmp_path, Principal(user_id="worker"), "offline",
        kernel_cache=tmp_path / "cache",
    )  # fmt: skip


def test_the_cache_state_is_read_from_the_kernel_folder(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert warmup.kernel_cache_state(settings, "UNIT_LINKED") == "miss"
    # The engine keeps a kernel under <cache>/kernels/<code>-<first 16 of the identity>.
    assert settings.kernel_cache is not None
    (settings.kernel_cache / "kernels" / "UNIT_LINKED-0123456789abcdef").mkdir(parents=True)
    assert warmup.kernel_cache_state(settings, "UNIT_LINKED") == "hit"
    assert warmup.kernel_cache_state(settings, "TERM") == "miss"  # its folder names its code
    monkeypatch.delenv("AVK_CACHE_DIR", raising=False)
    uncached = Settings(settings.home, settings.repo_root, settings.principal, "offline")
    assert warmup.kernel_cache_state(uncached, "UNIT_LINKED") == "unknown"
    monkeypatch.setattr(warmup, "valuation_identity", lambda product: None)
    assert warmup.kernel_cache_state(settings, "UNIT_LINKED") == "unknown"


def test_each_run_start_appends_one_line(settings: Settings) -> None:
    assert warmup.kernel_cache_log(settings.home) == []
    at = datetime(2026, 12, 9, 10, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    first = warmup.log_kernel_cache(
        settings, job_id="job_1", position=0, run_id="run_a", product="UNIT_LINKED", now=at
    )
    assert settings.kernel_cache is not None
    (settings.kernel_cache / "kernels" / "UNIT_LINKED-0123456789abcdef").mkdir(parents=True)
    warmup.log_kernel_cache(
        settings, job_id="job_1", position=1, run_id="run_b", product="UNIT_LINKED", now=at
    )
    assert first == {
        "at": "2026-12-09T10:30:00+05:30",
        "job_id": "job_1",
        "position": 0,
        "run_id": "run_a",
        "product": "UNIT_LINKED",
        "identity": "0123456789abcdef",
        "cache": "miss",
    }
    logged = warmup.kernel_cache_log(settings.home)
    assert [(e["run_id"], e["cache"]) for e in logged] == [("run_a", "miss"), ("run_b", "hit")]
    assert (settings.home / "job-logs" / warmup.KERNEL_LOG).is_file()
