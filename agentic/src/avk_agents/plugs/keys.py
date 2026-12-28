"""Where keys are kept: the operating system's key store, else a file only this person can read.
They are never returned, logged or written with the settings."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Protocol

from avk_agents.plugs.plug import PlugError

KEY_SERVICE = "AVK assistant"


class Keys(Protocol):
    def get(self, name: str) -> str | None: ...
    def set(self, name: str, value: str) -> None: ...
    def delete(self, name: str) -> None: ...


class FileKeys:
    """Keys in one file that only this person can read, for a machine without a key store."""

    def __init__(self, path: Path, protect: Callable[[Path], bool] | None = None) -> None:
        self.path = path
        self.protect = protect

    def _read(self) -> dict[str, str]:
        try:
            held = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return held if isinstance(held, dict) else {}

    def _write(self, held: Mapping[str, str]) -> None:
        folder = self.path.parent
        if self.protect is not None and not self.protect(folder):
            raise PlugError(
                "This computer has no key store, and the key's folder cannot be made private. "
                "Set the key as an environment variable instead."
            )
        folder.mkdir(parents=True, exist_ok=True)
        target = self.path.with_suffix(".new")
        descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(held, stream)
        target.replace(self.path)

    def get(self, name: str) -> str | None:
        return self._read().get(name)

    def set(self, name: str, value: str) -> None:
        self._write(self._read() | {name: value})

    def delete(self, name: str) -> None:
        held = self._read()
        if held.pop(name, None) is not None:
            self._write(held)


class SystemKeys:
    """The operating system's key store, else the file."""

    def __init__(self, fallback: FileKeys) -> None:
        self.fallback = fallback

    def get(self, name: str) -> str | None:
        import keyring
        from keyring.errors import KeyringError

        try:
            held = keyring.get_password(KEY_SERVICE, name)
        except KeyringError:
            held = None
        return held or self.fallback.get(name)

    def set(self, name: str, value: str) -> None:
        import keyring
        from keyring.errors import KeyringError

        try:
            keyring.set_password(KEY_SERVICE, name, value)
        except KeyringError:
            self.fallback.set(name, value)
        else:
            self.fallback.delete(name)

    def delete(self, name: str) -> None:
        import keyring
        from keyring.errors import KeyringError

        try:
            keyring.delete_password(KEY_SERVICE, name)
        except KeyringError:
            pass  # none was held there
        self.fallback.delete(name)


def anthropic_login() -> Callable[[], str] | None:
    """The token of a person who ran `ant auth login`, found and renewed by Anthropic's package."""
    from anthropic import Anthropic  # the package takes seconds to load

    provider = Anthropic().credentials
    return None if provider is None else lambda: provider().token
