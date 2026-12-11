"""Workspace locations and runtime settings, read once from the environment.

Everything the agent layer writes lives under one home folder (`AVK_AGENTS_HOME`, default
`./.avk-agents`), so a test or a demo can use a temporary folder and nothing leaks into the
repository. Paths inside the home are fixed; only the home and a few external locations are
configurable.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal

from .schemas.tools import Principal, Role

ModelProvider = Literal["anthropic", "offline"]

DEFAULT_MODELS: dict[str, str] = {
    "strong": "claude-opus-5-5",  # planner, synthesiser, cross-basis agent, critic
    "mid": "claude-sonnet-5-5",  # AoC, sensitivity and data-analyst agents
    "small": "claude-haiku-5-5",  # intake classification, methodology researcher
}


def _repo_root() -> Path:
    """The engine repository (the parent of `agentic/`), for the documentation corpus."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "agentic").is_dir() and (parent / "src" / "avk").is_dir():
            return parent
    try:
        top = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True
        ).stdout.strip()
        return Path(top)
    except (OSError, subprocess.CalledProcessError):
        return Path.cwd()


@dataclass(frozen=True)
class Settings:
    home: Path
    repo_root: Path
    principal: Principal
    model_provider: ModelProvider
    models: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_MODELS))
    kernel_cache: Path | None = None  # AVK_CACHE_DIR, shared with the engine
    regulatory_corpus: Path | None = None  # licensed regulation text, outside the repository
    governance_store: Path | None = None  # governance records; default <home>/governance
    business_hours: tuple[int, int] = (8, 18)  # local hours in which no cold compile starts
    approval_ttl_seconds: int = 3600
    # Machine-wide engine lock file (WP3): engine workers hold an exclusive lock on its byte 0
    # around each engine run (msvcrt on Windows, flock on POSIX). None: no in-process lock,
    # for a caller that already holds it around the whole process.
    engine_lock: Path | None = None

    # Fixed layout inside the home folder.
    @property
    def runstore(self) -> Path:
        return self.home / "runstore"

    @property
    def artefacts(self) -> Path:
        return self.home / "artefacts"

    @property
    def templates(self) -> Path:
        return self.home / "templates"

    @property
    def engine_jobs(self) -> Path:
        return self.home / "engine-jobs"  # avk.api job store

    @property
    def approval_register(self) -> Path:
        return self.home / "approvals"  # avk.api assumption-set approval register

    @property
    def jobs_db(self) -> Path:
        return self.home / "jobs.sqlite"

    @property
    def ledger_db(self) -> Path:
        return self.home / "ledger.duckdb"

    @property
    def checkpoints_db(self) -> Path:
        return self.home / "checkpoints.sqlite"

    @property
    def docs_index(self) -> Path:
        return self.home / "docs-index.duckdb"

    @property
    def keys(self) -> Path:
        return self.home / "keys"

    @property
    def governance(self) -> Path:
        return self.governance_store or self.home / "governance"

    def ensure(self) -> Settings:
        for path in (self.home, self.runstore, self.artefacts, self.templates, self.keys):
            path.mkdir(parents=True, exist_ok=True)
        return self

    def with_principal(self, principal: Principal) -> Settings:
        return replace(self, principal=principal)

    @classmethod
    def from_env(cls, home: Path | None = None) -> Settings:
        env = os.environ
        role: Role = env.get("AVK_AGENTS_ROLE", "requester")  # type: ignore[assignment]
        products = env.get("AVK_AGENTS_PRODUCTS")
        principal = Principal(
            user_id=env.get("AVK_AGENTS_USER", "local-user"),
            role=role,
            products=tuple(p for p in products.split(",") if p) if products else None,
        )
        provider = env.get("AVK_AGENTS_MODEL_PROVIDER")
        if provider not in ("anthropic", "offline"):
            provider = "anthropic" if env.get("ANTHROPIC_API_KEY") else "offline"
        models = dict(DEFAULT_MODELS)
        for tier in models:
            override = env.get(f"AVK_AGENTS_MODEL_{tier.upper()}")
            if override:
                models[tier] = override
        cache = env.get("AVK_CACHE_DIR")
        corpus = env.get("AVK_AGENTS_REGULATORY_CORPUS")
        governance = env.get("AVK_AGENTS_GOVERNANCE_STORE")
        lock = env.get("AVK_AGENTS_ENGINE_LOCK")
        return cls(
            home=(home or Path(env.get("AVK_AGENTS_HOME", ".avk-agents"))).resolve(),
            repo_root=Path(env["AVK_AGENTS_REPO"]).resolve()
            if env.get("AVK_AGENTS_REPO")
            else _repo_root(),
            principal=principal,
            model_provider=provider,  # type: ignore[arg-type]
            models=models,
            kernel_cache=Path(cache) if cache else None,
            regulatory_corpus=Path(corpus) if corpus else None,
            governance_store=Path(governance) if governance else None,
            engine_lock=Path(lock) if lock else None,
        )
