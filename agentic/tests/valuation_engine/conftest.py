"""Workspaces for the valuation-engine tests (WP3; plan sections 6.1, 8.5 and 9).

Templates come from invented demo books only (`avk.api.generate_demo`, 40 policies, seed 209),
registered once per session and copied into each test's workspace. Tests that do not run the
engine use a fixed fake engine build, a passing input gate and warm kernels, so they project
nothing; the tests marked `engine` use the installed engine build and the real input gate.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from pathlib import Path

import avk.api
import pytest

from avk_agents.catalog.engine_build import EngineBuild
from avk_agents.catalog.templates import bootstrap_demo_templates
from avk_agents.config import Settings
from avk_agents.jobs.limits import Limits
from avk_agents.mcp_servers.valuation_engine.service import GateResult, ValuationEngineService
from avk_agents.schemas.tools import Principal, Role

POLICIES = 40
SEED = 209
PRODUCTS = ("TERM", "UNIT_LINKED")
FAKE_BUILD = EngineBuild(
    version=avk.api.version(), wheel="avk.whl", wheel_sha256="c" * 64, commit="abc123"
)


def passing_gate(config: Path) -> GateResult:
    return GateResult(True, ("Input preparation passed",))


def warm(products: Iterable[str]) -> list[str]:
    return []


@dataclass(frozen=True)
class Templates:
    """The registered template ids: {product: {"opening": id, "closing": id}}."""

    ids: dict[str, dict[str, str]]
    templates: Path  # the registry folder to copy
    home: Path  # the session home: demo books and their run files

    def opening(self, product: str) -> str:
        return self.ids[product]["opening"]

    def closing(self, product: str) -> str:
        return self.ids[product]["closing"]


@pytest.fixture(scope="session")
def demo_templates(tmp_path_factory: pytest.TempPathFactory) -> Templates:
    home = tmp_path_factory.mktemp("template-home")
    settings = Settings.from_env(home=home).ensure()
    refs = bootstrap_demo_templates(settings, policies=POLICIES, seed=SEED, products=PRODUCTS)
    ids = {p: {kind: ref.template_id for kind, ref in pair.items()} for p, pair in refs.items()}
    return Templates(ids, settings.templates, home)


def workspace(
    tmp_path: Path, templates: Templates, *, user: str = "alice", role: Role = "requester"
) -> Settings:
    """A fresh agent home holding a copy of the session's templates."""
    home = tmp_path / "home"
    shutil.copytree(templates.templates, home / "templates")
    settings = Settings.from_env(home=home)
    principal = Principal(user_id=user, role=role)
    return replace(settings, principal=principal, engine_lock=None).ensure()


@pytest.fixture
def settings(tmp_path: Path, demo_templates: Templates) -> Settings:
    return workspace(tmp_path, demo_templates)


ServiceFactory = Callable[..., ValuationEngineService]


@pytest.fixture
def make_service(settings: Settings) -> ServiceFactory:
    """`make_service(user=..., role=..., **collaborators)` on the test's workspace; every
    service shares the workspace's queue, stores and keys, as concurrent callers do."""

    def build(
        *,
        user: str = "alice",
        role: Role = "requester",
        engine: EngineBuild = FAKE_BUILD,
        limits: Limits | None = None,
        gate: Callable[[Path], GateResult] = passing_gate,
        cold: Callable[[Iterable[str]], list[str]] = warm,
        products: tuple[str, ...] | None = None,
    ) -> ValuationEngineService:
        principal = Principal(user_id=user, role=role, products=products)
        return ValuationEngineService(
            settings.with_principal(principal),
            principal,
            engine=engine,
            limits=limits,
            gate=gate,
            cold_products=cold,
        )

    return build
