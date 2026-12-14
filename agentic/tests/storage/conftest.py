"""Backends for the storage contract suites (WP18; plan sections 8.5 and 12).

The file backends always run. The Postgres cases carry the `postgres` marker (deselected by
default) and skip unless `AVK_AGENTS_TEST_POSTGRES_URL` names a disposable database whose user
may create roles and schemas, for example a local `postgres:17` container:

    AVK_AGENTS_TEST_POSTGRES_URL=postgresql://postgres:<password>@127.0.0.1:55432/avk_test \
        uv run pytest -m postgres

Each Postgres test gets its own schema (`avk_test_<hex>`), initialised by `db init`'s code and
dropped afterwards. Tests that need the default schema (the service, the command line) use
`default_schema`, which drops `avk_agents` when they finish.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import pytest

POSTGRES = pytest.mark.postgres


@dataclass(frozen=True)
class Database:
    url: str
    schema: str


def _drop(url: str, schema: str) -> None:
    from avk_agents.storage.postgres import close_pools, connect, identifier

    close_pools(url, schema)
    with connect(url) as db:
        db.execute(f"DROP SCHEMA IF EXISTS {identifier(schema)} CASCADE")


@pytest.fixture(scope="session")
def postgres_url() -> str:
    url = os.environ.get("AVK_AGENTS_TEST_POSTGRES_URL", "").strip()
    if not url:
        pytest.skip("AVK_AGENTS_TEST_POSTGRES_URL is not set")
    return url


@pytest.fixture
def database(postgres_url: str) -> Iterator[Database]:
    """A fresh schema with the ledger and queue tables, dropped after the test."""
    from avk_agents.storage.bootstrap import init_database

    schema = f"avk_test_{uuid.uuid4().hex[:12]}"
    init_database(postgres_url, schema=schema)
    try:
        yield Database(postgres_url, schema)
    finally:
        _drop(postgres_url, schema)


@pytest.fixture
def default_schema(postgres_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[Database]:
    """The production schema `avk_agents`, with `AVK_AGENTS_DATABASE_URL` set; dropped after."""
    from avk_agents.storage.postgres import SCHEMA

    _drop(postgres_url, SCHEMA)
    monkeypatch.setenv("AVK_AGENTS_DATABASE_URL", postgres_url)
    try:
        yield Database(postgres_url, SCHEMA)
    finally:
        _drop(postgres_url, SCHEMA)
