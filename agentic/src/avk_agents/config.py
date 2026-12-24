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

import yaml
from pydantic import TypeAdapter

from .schemas.experiments import OPTIONS, Override, OverrideValue
from .schemas.tools import Principal, Role

ModelProvider = Literal["anthropic", "offline"]
TUNING_FILE = Path("agentic/tuning.yaml")


def tuning_defaults(repo: Path) -> tuple[Override, ...]:
    """Read the promoted settings from the checkout (plan sections 14 and 15 R11)."""
    path = repo / TUNING_FILE
    if not path.is_file():
        return ()
    items = TypeAdapter(tuple[Override, ...]).validate_python(yaml.safe_load(path.read_bytes()))
    if any(OPTIONS[item.setting].kind == "prompt" for item in items):
        raise ValueError("Promote prompts in the versioned Markdown files")
    if len({item.setting for item in items}) != len(items):
        raise ValueError("Promoted tuning settings must be unique")
    return items


# Used unless `AVK_AGENTS_MODEL_STRONG`, `_MID` or `_SMALL` names another. Anthropic keeps requests
# to Claude Opus 5.6 for 30 days; an organisation that may not store data names claude-opus-5-5.
DEFAULT_MODELS: dict[str, str] = {
    "strong": "claude-opus-5-6",  # planner, synthesiser, cross-basis agent, critic
    "mid": "claude-sonnet-5-6",  # AoC, sensitivity and data-analyst agents
    "small": "claude-haiku-5-5",  # intake classification, methodology researcher
}


@dataclass(frozen=True)
class RemoteMCP:
    """The tool servers over Streamable HTTP with OAuth 2.1 (WP19; plan sections 6.0 and 12).

    Server side (`--transport http`): `AVK_AGENTS_AUTH_ISSUER`, `AVK_AGENTS_AUTH_JWKS` (a JWKS URL
    or a local file), `AVK_AGENTS_AUTH_AUDIENCE_<DATA|ENGINE|DOCS>`, optionally
    `AVK_AGENTS_AUTH_RESOURCE_<...>` (the public resource URL) and the claim names
    `AVK_AGENTS_AUTH_{ROLE,PRODUCTS,LEGAL_ENTITIES}_CLAIM`. Agent side:
    `AVK_AGENTS_MCP_<DATA|ENGINE|DOCS>_URL`, and either `AVK_AGENTS_MCP_TOKEN_ENDPOINT` with
    `AVK_AGENTS_MCP_CLIENT_CREDENTIALS_FILE` or, in development, `AVK_AGENTS_MCP_TOKEN_FILE`.
    Holds locations only, never a credential. Server keys: "data", "engine", "docs".
    """

    urls: dict[str, str] = field(default_factory=dict)
    audiences: dict[str, str] = field(default_factory=dict)
    resources: dict[str, str] = field(default_factory=dict)
    issuer: str | None = None
    jwks: str | None = None
    role_claim: str = "role"
    products_claim: str = "products"
    legal_entities_claim: str = "legal_entities"
    token_endpoint: str | None = None
    credentials_file: Path | None = None
    token_file: Path | None = None

    @classmethod
    def from_env(cls) -> RemoteMCP:
        env = os.environ

        def servers(pattern: str) -> dict[str, str]:
            return {
                name: value
                for name in ("data", "engine", "docs")
                if (value := env.get(pattern.format(name.upper())))
            }

        credentials = env.get("AVK_AGENTS_MCP_CLIENT_CREDENTIALS_FILE")
        tokens = env.get("AVK_AGENTS_MCP_TOKEN_FILE")
        return cls(
            urls=servers("AVK_AGENTS_MCP_{}_URL"),
            audiences=servers("AVK_AGENTS_AUTH_AUDIENCE_{}"),
            resources=servers("AVK_AGENTS_AUTH_RESOURCE_{}"),
            issuer=env.get("AVK_AGENTS_AUTH_ISSUER"),
            jwks=env.get("AVK_AGENTS_AUTH_JWKS"),
            role_claim=env.get("AVK_AGENTS_AUTH_ROLE_CLAIM", "role"),
            products_claim=env.get("AVK_AGENTS_AUTH_PRODUCTS_CLAIM", "products"),
            legal_entities_claim=env.get("AVK_AGENTS_AUTH_LEGAL_ENTITIES_CLAIM", "legal_entities"),
            token_endpoint=env.get("AVK_AGENTS_MCP_TOKEN_ENDPOINT"),
            credentials_file=Path(credentials) if credentials else None,
            token_file=Path(tokens) if tokens else None,
        )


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


def _lease_seconds(name: str, default: float) -> float:
    try:
        seconds = float(os.environ.get(name, default))
        if seconds >= 1:
            return seconds
    except ValueError:
        pass
    raise ValueError(f"{name} must be a number of seconds, at least 1")


def _sample_rate(name: str, default: float) -> float:
    try:
        rate = float(os.environ.get(name, default))
        if 0 <= rate <= 1:
            return rate
    except ValueError:
        pass
    raise ValueError(f"{name} must be a number between 0 and 1")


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
    remote_mcp: RemoteMCP = field(default_factory=RemoteMCP)  # WP19: tool servers over HTTP
    tuning: tuple[Override, ...] = ()
    prompt_text: tuple[tuple[str, str], ...] = ()
    # AVK_AGENTS_DATABASE_URL (WP18, plan sections 8.5 and 12): set, the checkpoints, the evidence
    # ledger and the job queue live in Postgres; unset, in the files below. It may carry a
    # password, so it is left out of repr; show it with `storage.postgres.describe`.
    database_url: str | None = field(default=None, repr=False)
    online_sample_rate: float = 1.0
    online_review_sample_rate: float = 0.0
    # AVK_AGENTS_OBJECT_STORE_URL (WP22, plan sections 6.1 and 12), e.g. `s3://bucket/prefix`: set,
    # the run store, the derived artefacts and the run specs are written once to that bucket and
    # each replica reads a verified mirror under its own home; unset, the workspace folders
    # below. AVK_AGENTS_OBJECT_STORE_ENDPOINT overrides the S3 endpoint; credentials come only
    # from the usual S3 variables and are never held here. Both are left out of repr; show them
    # with `catalog.object_store.describe`.
    object_store_url: str | None = field(default=None, repr=False)
    object_store_endpoint: str | None = field(default=None, repr=False)
    # Seconds between catalogue refreshes when no manifest notification arrives (at least 30).
    object_store_refresh_seconds: float = 60.0
    # Several service replicas on one database (WP21, plan sections 8.5 and 12).
    # AVK_AGENTS_SIGNING_KEY_FILE: the approval signing key as a mounted secret file, shared by
    # every replica (required when `database_url` is set); unset, `<home>/keys` keeps its own.
    signing_key_file: Path | None = None
    # AVK_AGENTS_REPLICA_ID: this process's name in thread leases and logs; None: generated.
    replica_id: str | None = None
    # AVK_AGENTS_THREAD_LEASE_SECONDS: how long a replica's claim on a running thread lasts
    # without a heartbeat (renewed every third of it).
    thread_lease_seconds: float = 30.0
    workspace_id: str | None = None

    def tuning_value(self, setting: str) -> OverrideValue | None:
        return next((item.value for item in self.tuning if item.setting == setting), None)

    def graph_int(self, name: str, default: int) -> int:
        value = self.tuning_value(f"graph.{name}")
        return value if isinstance(value, int) else default

    def graph_number(self, name: str, default: float) -> float:
        value = self.tuning_value(f"graph.{name}")
        return float(value) if isinstance(value, (int, float)) else default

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
    def in_checkout(self) -> bool:
        """Whether `repo_root` is AVK's own source. An installed copy has none, and the folder it
        is started in may be another repository."""
        return (self.repo_root / "src" / "avk").is_dir()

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
        database = env.get("AVK_AGENTS_DATABASE_URL", "").strip()
        signing_key_file = env.get("AVK_AGENTS_SIGNING_KEY_FILE", "").strip()
        replica = env.get("AVK_AGENTS_REPLICA_ID", "").strip()
        repo = (
            Path(env["AVK_AGENTS_REPO"]).resolve() if env.get("AVK_AGENTS_REPO") else _repo_root()
        )
        return cls(
            home=(home or Path(env.get("AVK_AGENTS_HOME", ".avk-agents"))).resolve(),
            repo_root=repo,
            tuning=tuning_defaults(repo),
            principal=principal,
            model_provider=provider,  # type: ignore[arg-type]
            models=models,
            kernel_cache=Path(cache) if cache else None,
            remote_mcp=RemoteMCP.from_env(),
            regulatory_corpus=Path(corpus) if corpus else None,
            governance_store=Path(governance) if governance else None,
            engine_lock=Path(lock) if lock else None,
            database_url=database or None,
            workspace_id=env.get("AVK_AGENTS_WORKSPACE_ID", "").strip() or None,
            online_sample_rate=_sample_rate("AVK_AGENTS_ONLINE_SAMPLE_RATE", 1.0),
            online_review_sample_rate=_sample_rate("AVK_AGENTS_ONLINE_REVIEW_SAMPLE_RATE", 0.0),
            object_store_url=env.get("AVK_AGENTS_OBJECT_STORE_URL", "").strip() or None,
            object_store_endpoint=env.get("AVK_AGENTS_OBJECT_STORE_ENDPOINT", "").strip() or None,
            object_store_refresh_seconds=_refresh_seconds(),
            signing_key_file=Path(signing_key_file) if signing_key_file else None,
            replica_id=replica or None,
            thread_lease_seconds=_lease_seconds("AVK_AGENTS_THREAD_LEASE_SECONDS", 30.0),
        )


def _refresh_seconds() -> float:
    """`AVK_AGENTS_OBJECT_STORE_REFRESH_SECONDS`: no catalogue polling loop shorter than 30 s."""
    name = "AVK_AGENTS_OBJECT_STORE_REFRESH_SECONDS"
    try:
        seconds = float(os.environ.get(name, "60"))
        if seconds >= 30:
            return seconds
    except ValueError:
        pass
    raise ValueError(f"{name} must be a number of seconds, at least 30")
