"""Signed approval tokens (plan sections 3 P5, 6.1 and 8.5, `approve_compute`).

An approval is bound to one job spec hash, one requester, the approver's role and an expiry:

    token = base64url(payload) "." hex(HMAC-SHA256(key, "spec_sha256|user_id|role|expiry"))

where `payload` is the canonical JSON of those four fields. The key is 32 random bytes in
`Settings.keys/approval-signing.key`, created once per workspace, or, when
`AVK_AGENTS_SIGNING_KEY_FILE` names a mounted secret, that file's key, shared by every service
replica so a token signed on one verifies on another (WP21; required with
`AVK_AGENTS_DATABASE_URL`, see `require_shared_key`). The key never leaves this module: it is
not logged, traced, stored in the database or rendered. Verification recomputes the
MAC from the payload and compares it in constant time (`hmac.compare_digest`) before reading
any field, then checks the spec hash, the user, the role and the expiry. A server that checks
tokens itself means a client calling MCP directly cannot skip the approval interrupt.

**Two digests.** A client names what it approves by the *request digest* of interfaces.md
section 5.2, `sha256(canonical_json({"tool": tool, "request": request}))` (`request_digest`),
which it can compute before any job exists. The token binds the *job spec hash*: the digest of
the resolved computation (every run's input digests and the engine build, plan 6.1 `submit_run`:
"the token ... does not match the spec hash"). The queue maps one to the other when a request
is submitted, so a token issued for a request stops working if what the request resolves to
changes before it is used (another engine build, say), and the new job waits for approval again.
"""

from __future__ import annotations

import base64
import binascii
import hmac
import json
import os
import secrets
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from avk_agents.config import Settings
from avk_agents.schemas.provenance import canonical_json, sha256_hex
from avk_agents.schemas.tools import Role

KEY_FILE = "approval-signing.key"
KEY_SIZE = 32
ROLE_RANK: dict[str, int] = {"viewer": 0, "requester": 1, "reviewer": 2, "admin": 3}
Requirement = Literal["none", "requester", "reviewer"]


class ApprovalError(ValueError):
    pass


def request_digest(tool: str, request: Mapping[str, Any]) -> str:
    """The digest a client approves (interfaces.md 5.2): the submit tool and its argument."""
    return sha256_hex(canonical_json({"tool": tool, "request": dict(request)}))


def read_key_file(path: Path) -> bytes:
    """A shared key file: 32 raw bytes, or the same as 64 hex digits or base64 text.

    Surrounding whitespace (a trailing newline from `openssl rand -hex 32 > key`, a secret
    store's template) is ignored. Errors name the file, never its content.
    """
    try:
        data = path.read_bytes()
    except OSError as error:
        raise ApprovalError(f"the approval signing key file {path} cannot be read") from error
    if len(data) == KEY_SIZE:
        return data
    text = data.strip()
    key = b""
    try:
        if len(text) == 2 * KEY_SIZE:
            key = bytes.fromhex(text.decode("ascii"))
        else:
            key = base64.b64decode(text + b"=" * (-len(text) % 4), altchars=b"-_", validate=True)
    except (ValueError, binascii.Error, UnicodeDecodeError):
        key = b""
    if len(key) != KEY_SIZE:
        raise ApprovalError(
            f"the approval signing key file {path} does not hold a {KEY_SIZE}-byte key"
        )
    return key


def _key_file(settings: Settings) -> Path | None:
    if settings.database_url and settings.signing_key_file is None:
        raise ApprovalError(
            "AVK_AGENTS_SIGNING_KEY_FILE must name the approval signing key shared by every "
            "replica when AVK_AGENTS_DATABASE_URL is set"
        )
    return settings.signing_key_file


def require_shared_key(settings: Settings) -> None:
    """Refuse a service on a shared database without one key file for every replica (WP21)."""
    if settings.database_url:
        path = _key_file(settings)
        assert path is not None
        read_key_file(path)


def signing_key(settings: Settings) -> bytes:
    """The shared key file's key when set, else the workspace key (created on first use, never
    replaced)."""
    if (path := _key_file(settings)) is not None:
        return read_key_file(path)
    folder = settings.keys
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / KEY_FILE
    if not path.exists():
        pending = folder / f".{uuid.uuid4().hex}.tmp"
        pending.write_bytes(secrets.token_bytes(KEY_SIZE))
        try:
            os.link(pending, path)
        except FileExistsError:
            pass
        except OSError:
            if not path.exists():
                os.replace(pending, path)
        finally:
            pending.unlink(missing_ok=True)
    key = path.read_bytes()
    if len(key) != KEY_SIZE:
        raise ApprovalError("the approval signing key is damaged")
    return key


def _message(spec_sha256: str, user_id: str, role: str, expiry: int) -> bytes:
    return f"{spec_sha256}|{user_id}|{role}|{expiry}".encode()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


@dataclass(frozen=True)
class TokenClaims:
    spec_sha256: str
    user_id: str
    role: str
    expiry: datetime


def sign(
    settings: Settings, *, spec_sha256: str, user_id: str, role: Role, expires_at: datetime
) -> str:
    expiry = int(expires_at.timestamp())
    payload = {"exp": expiry, "role": role, "spec": spec_sha256, "user": user_id}
    mac = hmac.new(
        signing_key(settings), _message(spec_sha256, user_id, role, expiry), "sha256"
    ).hexdigest()
    return f"{_b64(canonical_json(payload))}.{mac}"


def verify(
    settings: Settings,
    token: str | None,
    *,
    spec_sha256: str,
    user_id: str,
    required: Requirement,
    now: datetime | None = None,
) -> tuple[bool, str]:
    """(valid, reason). Valid means: authentic, for this spec and user, role high enough, and
    not expired. `required == "none"` needs no token."""
    if required == "none":
        return True, "no approval required"
    if not token:
        return False, "approval token missing"
    head, _, mac = token.partition(".")
    try:
        payload = json.loads(_unb64(head))
        claims = TokenClaims(
            spec_sha256=str(payload["spec"]),
            user_id=str(payload["user"]),
            role=str(payload["role"]),
            expiry=datetime.fromtimestamp(int(payload["exp"]), UTC),
        )
    except (ValueError, KeyError, TypeError, binascii.Error, OverflowError):
        return False, "approval token malformed"
    expected = hmac.new(
        signing_key(settings),
        _message(claims.spec_sha256, claims.user_id, claims.role, int(claims.expiry.timestamp())),
        "sha256",
    ).hexdigest()
    if not hmac.compare_digest(expected.encode("ascii"), mac.encode("ascii", "replace")):
        return False, "approval token signature invalid"
    if not hmac.compare_digest(claims.spec_sha256, spec_sha256):
        return False, "approval token is for another spec"
    if not hmac.compare_digest(claims.user_id.encode(), user_id.encode()):
        return False, "approval token is for another user"
    if ROLE_RANK.get(claims.role, -1) < ROLE_RANK[required]:
        return False, f"approval needs role {required}, token carries {claims.role}"
    if (now or datetime.now(UTC)) >= claims.expiry:
        return False, "approval token expired"
    return True, "approved"


def may_approve(approver_role: str, required: Requirement) -> bool:
    return ROLE_RANK.get(approver_role, -1) >= ROLE_RANK[required] and approver_role != "viewer"


def expiry(settings: Settings, now: datetime | None = None) -> datetime:
    return (now or datetime.now(UTC)) + timedelta(seconds=settings.approval_ttl_seconds)


def key_path(settings: Settings) -> Path:
    return settings.signing_key_file or settings.keys / KEY_FILE
