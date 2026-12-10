"""Local, invented Git corpus fixtures for plan sections 6.3 and 15."""

from __future__ import annotations

import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from avk_agents.config import Settings


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo), *args],
        encoding="utf-8",
    ).strip()


@pytest.fixture
def doc_repo(tmp_path: Path) -> Settings:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "wp4@example.invalid")
    git(repo, "config", "user.name", "Invented Docs Fixture")
    git(repo, "config", "core.autocrlf", "false")
    return replace(Settings.from_env(tmp_path / "home"), repo_root=repo)


def snapshot(settings: Settings, files: dict[str, str]) -> str:
    for path, text in files.items():
        target = settings.repo_root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))
    git(settings.repo_root, "add", ".")
    git(settings.repo_root, "commit", "-qm", "Invented documentation snapshot")
    return git(settings.repo_root, "rev-parse", "HEAD")
