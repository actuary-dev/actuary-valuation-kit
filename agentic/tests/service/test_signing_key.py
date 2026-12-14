"""Approval key selection and startup validation (plan sections 8.5 and 12)."""

from __future__ import annotations

import asyncio
import base64
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from avk_agents.config import Settings
from avk_agents.jobs.approvals import ApprovalError, key_path, sign, signing_key, verify
from avk_agents.service.wiring import Wiring

URL = "postgresql://avk@unused.invalid/test"
KEY = bytes(range(32))
SPEC = "a" * 64


@pytest.mark.parametrize("kind", ["unset", "missing", "malformed"])
def test_postgres_startup_refuses_an_unusable_key(tmp_path: Path, kind: str) -> None:
    settings = Settings.from_env(home=tmp_path).ensure()
    wiring = Wiring(replace(settings, database_url=None), worker=False)
    path = tmp_path / "key"
    if kind == "malformed":
        path.write_bytes(b"private-invalid-key-content")
    wiring.settings = replace(
        settings, database_url=URL, signing_key_file=None if kind == "unset" else path
    )
    try:
        with pytest.raises(
            ApprovalError, match="AVK_AGENTS_SIGNING_KEY_FILE|signing key file"
        ) as refused:
            asyncio.run(wiring.start())
        assert "private-invalid-key-content" not in str(refused.value)
        assert not any(settings.keys.iterdir())
    finally:
        asyncio.run(wiring.close())


@pytest.mark.parametrize(
    "encoded", [KEY, KEY.hex().encode() + b"\n", base64.urlsafe_b64encode(KEY)]
)
def test_a_mounted_key_signs_across_homes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, encoded: bytes
) -> None:
    mounted = tmp_path / "key"
    mounted.write_bytes(encoded)
    monkeypatch.setenv("AVK_AGENTS_SIGNING_KEY_FILE", str(mounted))
    monkeypatch.setenv("AVK_AGENTS_DATABASE_URL", URL)
    a = Settings.from_env(home=tmp_path / "a")
    b = Settings.from_env(home=tmp_path / "b")
    assert signing_key(a) == signing_key(b) == KEY and key_path(a) == mounted
    now = datetime(2026, 12, 1, tzinfo=UTC)
    token = sign(
        a, spec_sha256=SPEC, user_id="alice", role="reviewer", expires_at=now + timedelta(minutes=1)
    )
    assert verify(b, token, spec_sha256=SPEC, user_id="alice", required="reviewer", now=now) == (
        True,
        "approved",
    )
    assert not a.keys.exists() and not b.keys.exists()


def test_file_workspace_keeps_its_existing_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AVK_AGENTS_SIGNING_KEY_FILE", raising=False)
    settings = Settings.from_env(home=tmp_path)
    first = signing_key(settings)
    assert len(first) == 32 and key_path(settings).read_bytes() == first
    assert signing_key(settings) == first
