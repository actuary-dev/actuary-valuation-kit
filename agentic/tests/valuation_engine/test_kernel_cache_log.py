"""The worker's kernel cache log (plan sections 2.4 and 11, M2 cold compiles): the cache state
of a product's valuation kernel, read from the cache folder, and one JSON line per run start."""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from avk_agents.config import Settings
from avk_agents.jobs import warmup
from avk_agents.schemas.tools import Principal

IDENTITY = "0123456789abcdef" + "f" * 48
VERSION = f"py{sys.version_info.major}{sys.version_info.minor}"


def write_module(cache: Path, product: str = "UNIT_LINKED") -> Path:
    """The generated module, as the engine writes it before Numba compiles it."""
    folder = cache / "kernels" / f"{product}-{IDENTITY[:16]}"
    folder.mkdir(parents=True)
    (folder / "kernel.py").write_text("# generated\n", encoding="utf-8")
    return folder


def write_machine_code(numba: Path, product: str = "UNIT_LINKED") -> None:
    """Numba's saved code for the module's driver, in its folder for that module."""
    folder = numba / f"{product}-{IDENTITY[:16]}_0123abcd"
    folder.mkdir(parents=True)
    (folder / f"kernel.run_rows-812.{VERSION}.nbi").write_bytes(b"")
    (folder / f"kernel.run_rows-812.{VERSION}.1.nbc").write_bytes(b"")


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setattr(warmup, "valuation_identity", lambda product: IDENTITY)
    monkeypatch.delenv("NUMBA_CACHE_DIR", raising=False)
    return Settings(
        tmp_path / "home", tmp_path, Principal(user_id="worker"), "offline",
        kernel_cache=tmp_path / "cache",
    )  # fmt: skip


def test_the_cache_state_is_read_from_the_kernel_folder(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert warmup.kernel_cache_state(settings, "UNIT_LINKED") == "miss"
    # The engine keeps a kernel's module under <cache>/kernels/<code>-<first 16 of the identity>
    # and writes it before Numba compiles; a module alone is still a cold compile.
    assert settings.kernel_cache is not None
    write_module(settings.kernel_cache)
    assert warmup.kernel_cache_state(settings, "UNIT_LINKED") == "miss"
    write_machine_code(settings.kernel_cache / "numba")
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
    write_module(settings.kernel_cache)
    write_machine_code(settings.kernel_cache / "numba")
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


def test_numba_cache_dir_is_where_the_machine_code_is_looked_for(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert settings.kernel_cache is not None
    write_module(settings.kernel_cache)
    monkeypatch.setenv("NUMBA_CACHE_DIR", str(tmp_path / "elsewhere"))
    assert not warmup.is_warm(settings, "UNIT_LINKED", IDENTITY)
    write_machine_code(tmp_path / "elsewhere")
    assert warmup.is_warm(settings, "UNIT_LINKED", IDENTITY)
    assert warmup.cold_products(settings, ["UNIT_LINKED", "TERM"]) == ["TERM"]


def test_machine_code_for_another_python_is_not_warm(settings: Settings) -> None:
    assert settings.kernel_cache is not None
    write_module(settings.kernel_cache)
    folder = settings.kernel_cache / "numba" / f"UNIT_LINKED-{IDENTITY[:16]}_0123abcd"
    folder.mkdir(parents=True)
    (folder / "kernel.run_rows-812.py27.1.nbc").write_bytes(b"")
    assert warmup.kernel_cache_state(settings, "UNIT_LINKED") == "miss"
