"""Shared fixtures: the repository, the saved demo, and a run store holding it."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from avk_agents.catalog.duckdb_catalog import Catalog
from avk_agents.catalog.ingest import ingest_saved_tree
from avk_agents.catalog.run_store import RunStore
from avk_agents.schemas.provenance import SavedRunRef

REPOSITORY = Path(__file__).resolve().parents[2]
SAVED = REPOSITORY / "tests" / "saved" / "demo" / "10000"
# Their saved tables wait for approval (CLAUDE.md). An engine test reads their results instead.
WITHOUT_SAVED_TABLES = {
    "US_TERM",
    "US_WHOLE_LIFE",
    "US_UNIVERSAL_LIFE",
    "US_FIXED_ANNUITY",
    "US_INCOME_ANNUITY",
}
MANIFEST = SAVED.parent / "MANIFEST.json"


# No test reads or writes the person's own list of products. The file does not exist. A test that
# makes it writes to a folder that goes away with the session, never to the repository.
_LISTS = tempfile.TemporaryDirectory(prefix="avk-tests-", ignore_cleanup_errors=True)
os.environ["AVK_EXTENSIONS_FILE"] = str(Path(_LISTS.name) / "none.json")


@pytest.fixture(autouse=True)
def code_default_tuning(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests run on the code defaults, whatever `agentic/tuning.yaml` the checkout promotes."""
    monkeypatch.setattr("avk_agents.config.tuning_defaults", lambda repo: ())


@pytest.fixture(autouse=True)
def file_storage(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests use the file stores unless they ask for Postgres (`tests/storage`, WP18) or object
    storage (`tests/runstore`, WP22)."""
    monkeypatch.delenv("AVK_AGENTS_DATABASE_URL", raising=False)
    monkeypatch.delenv("AVK_AGENTS_OBJECT_STORE_URL", raising=False)
    monkeypatch.delenv("AVK_AGENTS_OBJECT_STORE_ENDPOINT", raising=False)


@dataclass(frozen=True)
class SavedStore:
    store: RunStore
    catalog: Catalog
    refs: tuple[SavedRunRef, ...]

    def run_id(self, product: str, mode: str) -> str:
        (ref,) = [r for r in self.refs if r.products == (product,) and r.mode == mode]
        return ref.run_id


@pytest.fixture(scope="session")
def saved_store(tmp_path_factory: pytest.TempPathFactory) -> Iterator[SavedStore]:
    """Every saved demo run (tests/saved/demo/10000), ingested once per session."""
    store = RunStore(tmp_path_factory.mktemp("store"))
    catalog = Catalog(store)
    refs = tuple(ingest_saved_tree(store, SAVED, REPOSITORY, catalog=catalog))
    yield SavedStore(store, catalog, refs)
