"""Workspace-local, keyed policy pseudonyms for tool errors (plan §§6.0 and 15 R9)."""

from __future__ import annotations

import hmac
import os
import re
import secrets
from pathlib import Path
from tempfile import NamedTemporaryFile

from avk_agents.config import Settings

from .redaction import _find_policy_numbers

_KEY_SIZE = 32
KEY_FILE = "policy-pseudonyms.key"


def _key(settings: Settings) -> bytes:
    directory = settings.keys
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / KEY_FILE
    if not path.exists():
        # Publish a completely written key in one step. Concurrent writers keep the winner.
        pending = None
        try:
            with NamedTemporaryFile(dir=directory, delete=False) as stream:
                pending = Path(stream.name)
                stream.write(secrets.token_bytes(_KEY_SIZE))
            os.link(pending, path)
        except FileExistsError:
            pass
        finally:
            if pending is not None:
                pending.unlink()
    key = path.read_bytes()
    if len(key) != _KEY_SIZE:
        raise ValueError("Invalid policy pseudonym key")
    return key


def pseudonymise_policy_number(policy_number: str, settings: Settings) -> str:
    """Make an opaque identifier stable within a workspace (plan §15 R9)."""
    digest = hmac.digest(_key(settings), policy_number.encode("utf-8"), "sha256")
    return "pn_" + digest.hex()[:10]


def pseudonymise(text: str, settings: Settings) -> str:
    """Replace recognised policy numbers in a message without changing their context."""
    numbers = _find_policy_numbers(text)
    if not numbers:
        return text
    pattern = re.compile(
        r"(?<![\w/-])(?:"
        + "|".join(re.escape(n) for n in sorted(numbers, key=len, reverse=True))
        + r")(?![\w/-])"
    )
    key = _key(settings)
    return pattern.sub(
        lambda match: "pn_" + hmac.digest(key, match[0].encode("utf-8"), "sha256").hex()[:10],
        text,
    )
