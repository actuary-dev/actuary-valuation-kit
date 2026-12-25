"""Which AI provider answers, and where its key is kept.

The catalogue holds only what a person needs to choose: an address, a few models and where to
get a key. A provider that lists its models is asked for them, so the lists here are a start.
Keys go to the operating system's key store, else to a file only this person can read. They are
never returned, logged or written with the settings.
"""

from __future__ import annotations

import asyncio
import functools
import ipaddress
import json
import os
import re
import ssl
import time
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Literal, Protocol
from urllib.parse import urlsplit

import httpx

Kind = Literal["anthropic", "openai_compatible", "local"]
KEY_SERVICE = "AVK assistant"
FOUND_FOR = 15.0  # seconds a look at the local ports or a model list stays valid
LOOK_FOR = 1.0  # seconds the list waits for a program that is there but slow to answer


class ProviderError(ValueError):
    """A setting the person can put right."""


@dataclass(frozen=True)
class ModelInfo:
    id: str
    label: str
    tools: bool = True
    free: bool = False


@dataclass(frozen=True)
class Provider:
    id: str
    label: str
    kind: Kind
    base_url: str
    help_url: str
    models: tuple[ModelInfo, ...] = ()
    key_variable: str = ""

    @property
    def needs_key(self) -> bool:
        return self.kind != "local" and self.id != "custom"


# Anthropic serves these models only where it may keep what is sent and answered for 30 days, so the
# name says so wherever a person picks one, and the first model of the list is one without that.
KEPT = "Anthropic keeps your requests for 30 days"
KEEPS = re.compile(r"claude-(opus-5-6|fable|mythos)")


def _models(*items: tuple[str, str], free: bool = False) -> tuple[ModelInfo, ...]:
    return tuple(ModelInfo(id, label, free=free) for id, label in items)


# Addresses and models as each provider documented them in December 2026.
PROVIDERS: tuple[Provider, ...] = (
    Provider("ollama", "Ollama", "local", "http://127.0.0.1:11434/v1", "https://docs.ollama.com/"),
    Provider(
        "lmstudio", "LM Studio", "local", "http://127.0.0.1:1234/v1", "https://lmstudio.ai/docs"
    ),
    Provider(
        "llamacpp",
        "llama.cpp",
        "local",
        "http://127.0.0.1:8080/v1",
        "https://github.com/ggml-org/llama.cpp/blob/master/docs/function-calling.md",
    ),
    Provider(
        "openrouter",
        "OpenRouter",
        "openai_compatible",
        "https://openrouter.ai/api/v1",
        "https://openrouter.ai/keys",
        _models(("openrouter/free", "Any free model"), free=True),
        "OPENROUTER_API_KEY",
    ),
    Provider(
        "gemini",
        "Google Gemini",
        "openai_compatible",
        "https://generativelanguage.googleapis.com/v1beta/openai",
        "https://aistudio.google.com/apikey",
        _models(("gemini-3.8-flash", "Gemini 3.8 Flash"), free=True),
        "GEMINI_API_KEY",
    ),
    Provider(
        "groq",
        "Groq",
        "openai_compatible",
        "https://api.groq.com/openai/v1",
        "https://console.groq.com/keys",
        _models(
            ("openai/gpt-oss-120b", "GPT-OSS 120B"),
            ("qwen/qwen3.8-27b", "Qwen 3.8 27B"),
            free=True,
        ),
        "GROQ_API_KEY",
    ),
    Provider(
        "anthropic",
        "Anthropic",
        "anthropic",
        "https://api.anthropic.com/v1",
        "https://platform.claude.com/settings/keys",
        _models(
            ("claude-opus-5-5", "Claude Opus 5.5"),
            ("claude-opus-5-6", f"Claude Opus 5.6 ({KEPT})"),
            ("claude-sonnet-5-6", "Claude Sonnet 5.6"),
            ("claude-haiku-5-5", "Claude Haiku 5.5"),
        ),
        "ANTHROPIC_API_KEY",
    ),
    Provider(
        "openai",
        "OpenAI",
        "openai_compatible",
        "https://api.openai.com/v1",
        "https://platform.openai.com/api-keys",
        _models(("gpt-6.3-astra", "GPT-6.3 Astra"), ("gpt-6-luna", "GPT-6 Luna")),
        "OPENAI_API_KEY",
    ),
    Provider(
        "mistral",
        "Mistral",
        "openai_compatible",
        "https://api.mistral.ai/v1",
        "https://console.mistral.ai/api-keys",
        _models(("mistral-large-latest", "Mistral Large"), ("mistral-small-latest", "Small")),
        "MISTRAL_API_KEY",
    ),
    Provider(
        "opencode",
        "OpenCode Zen",
        "openai_compatible",
        "https://opencode.ai/inference/openai/v1",
        "https://opencode.ai/docs/zen",
        _models(("glm-5.3", "GLM 5.3"), ("kimi-k3", "Kimi K3"), ("qwen3.8-max", "Qwen 3.8 Max")),
        "OPENCODE_API_KEY",
    ),
    Provider(
        "azure",
        "Azure OpenAI",
        "openai_compatible",
        "",
        "https://learn.microsoft.com/azure/foundry/openai/api-version-lifecycle",
        (),
        "AZURE_OPENAI_API_KEY",
    ),
    Provider("custom", "Another address", "openai_compatible", "", ""),
)
BY_ID = {item.id: item for item in PROVIDERS}


# Keys -------------------------------------------------------------------------------------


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
            raise ProviderError(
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


# Addresses --------------------------------------------------------------------------------


def is_local(url: str) -> bool:
    host = urlsplit(url).hostname or ""
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def checked_url(text: str) -> str:
    """An address without a trailing slash or endpoint; plain http only on this computer."""
    url = re.sub(r"/(chat/completions|messages|models)/?$", "", text.strip()).rstrip("/")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username:
        raise ProviderError("Give the full address, for example https://host.example.com/v1.")
    if parts.scheme == "http" and not is_local(url):
        raise ProviderError("Use an https address: a key must not cross the network in the clear.")
    return url


# Settings ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Choice:
    """What a person saved for one provider. The key is held elsewhere."""

    model: str = ""
    base_url: str = ""
    no_tools: tuple[str, ...] = ()  # models found to have no tool calls


@dataclass(frozen=True)
class Connection:
    """Everything a model adapter needs. The key stays out of its printed form."""

    provider: Provider
    base_url: str
    model: str
    tools: bool = True
    key: str | None = field(default=None, repr=False)

    @property
    def local(self) -> bool:
        return is_local(self.base_url)


class Providers:
    """The person's choice of provider and model, kept in `providers.json` under `home`."""

    def __init__(
        self,
        home: Path,
        *,
        keys: Keys | None = None,
        environment: Mapping[str, str] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        protect: Callable[[Path], bool] | None = None,
    ) -> None:
        self.path = home / "providers.json"
        self.keys = keys or SystemKeys(FileKeys(home / "keys" / "keys.json", protect))
        self.environment = os.environ if environment is None else environment
        self.transport = transport
        self._listed: dict[str, tuple[float, tuple[ModelInfo, ...]]] = {}
        self._looking: dict[str, asyncio.Task[tuple[ModelInfo, ...]]] = {}

    # What is saved

    def _read(self) -> tuple[str | None, dict[str, Choice]]:
        try:
            held = json.loads(self.path.read_text(encoding="utf-8"))
            choices = {
                key: Choice(**(value | {"no_tools": tuple(value.get("no_tools", ()))}))
                for key, value in held.get("providers", {}).items()
                if key in BY_ID
            }
        except (OSError, ValueError, TypeError, AttributeError):
            return None, {}
        chosen = held.get("chosen")
        return (chosen if chosen in choices else None), choices

    def _write(self, chosen: str | None, choices: Mapping[str, Choice]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {"chosen": chosen, "providers": {k: asdict(v) for k, v in choices.items()}}
        target = self.path.with_suffix(".new")
        target.write_text(json.dumps(data, indent=2), encoding="utf-8")
        target.replace(self.path)

    def _key(self, provider: Provider, url: str = "") -> str | None:
        """The key to send to `url`: one from the environment goes to the provider's own host."""
        own = not url or not provider.base_url
        own = own or urlsplit(url).netloc == urlsplit(provider.base_url).netloc
        given = self.environment.get(provider.key_variable) if own else None
        held = self.keys.get(provider.id) if provider.id in self._read()[1] else None
        return held or given or None

    def provider(self, provider_id: str) -> Provider:
        if provider_id not in BY_ID:
            raise KeyError("There is no such provider.")
        return BY_ID[provider_id]

    def connection(self, provider_id: str | None = None) -> Connection | None:
        """The chosen provider, or the named one, when it has all it needs to be called."""
        chosen, choices = self._read()
        name = provider_id or chosen
        if name is None:
            return None
        provider = self.provider(name)
        choice = choices.get(name, Choice())
        url = choice.base_url or provider.base_url
        model = choice.model or (provider.models[0].id if provider.models else "")
        key = None if provider.kind == "local" else self._key(provider, url)
        if not url or not model or (provider.needs_key and not key):
            return None
        return Connection(provider, url, model, model not in choice.no_tools, key)

    def save(
        self, provider_id: str, model: str, base_url: str | None = None, key: str | None = None
    ) -> None:
        """Choose a provider. A saved key belongs to its address: another address needs its own."""
        provider = self.provider(provider_id)
        _, choices = self._read()
        before = choices.get(provider_id, Choice())
        url = checked_url(base_url) if base_url and base_url.strip() else before.base_url
        if url == provider.base_url:
            url = ""
        if not url and not provider.base_url:
            raise ProviderError("Give the address of the service.")
        if not model.strip():
            raise ProviderError("Choose a model.")
        old, new = before.base_url or provider.base_url, url or provider.base_url
        moved = urlsplit(old).netloc != urlsplit(new).netloc
        given = (key or "").strip()
        if given and (not given.isascii() or any(c.isspace() for c in given)):
            raise ProviderError("The key has a space or an unusual character. Copy it again.")
        if given:
            self.keys.set(provider_id, given)
        elif moved and self.keys.get(provider_id):
            self.keys.delete(provider_id)
        if provider.needs_key and not given and not self._key(provider, new):
            raise ProviderError(f"Paste a key for {provider.label}.")
        choices[provider_id] = replace(before, model=model.strip(), base_url=url)
        self._again(provider_id)
        self._write(provider_id, choices)

    def forget(self, provider_id: str) -> None:
        provider = self.provider(provider_id)
        self.keys.delete(provider.id)
        chosen, choices = self._read()
        choices.pop(provider_id, None)
        self._again(provider_id)
        self._write(None if chosen == provider_id else chosen, choices)

    def _again(self, provider_id: str) -> None:
        """Forget what a provider listed, and what it is about to answer."""
        self._listed.pop(provider_id, None)
        if provider_id in self._looking:
            self._looking.pop(provider_id).cancel()

    def without_tools(self, connection: Connection) -> None:
        """Remember that a model has no tool calls."""
        chosen, choices = self._read()
        held = choices.get(connection.provider.id)
        if held is not None and connection.model not in held.no_tools:
            choices[connection.provider.id] = replace(
                held, no_tools=(*held.no_tools, connection.model)
            )
            self._write(chosen, choices)

    # What is there

    async def listing(self) -> list[dict[str, Any]]:
        """Every provider for the settings screen, with the models it says it has."""
        _, choices = self._read()
        found = await self._look(choices)
        rows = []
        for provider, models in zip(PROVIDERS, found, strict=True):
            choice = choices.get(provider.id, Choice())
            shown = list(models or provider.models)
            if choice.model and all(item.id != choice.model for item in shown):
                shown.insert(0, ModelInfo(choice.model, choice.model))
            shown.sort(key=lambda item: item.id != choice.model)  # the chosen one first
            rows.append(
                {
                    "id": provider.id,
                    "label": provider.label,
                    "kind": provider.kind,
                    "base_url": choice.base_url or provider.base_url,
                    "models": [
                        asdict(replace(m, tools=m.tools and m.id not in choice.no_tools))
                        for m in shown
                    ],
                    "needs_key": provider.needs_key,
                    "configured": bool(models)
                    if provider.kind == "local"
                    else self.connection(provider.id) is not None,
                    "help_url": provider.help_url,
                }
            )
        return rows

    async def _look(self, choices: Mapping[str, Choice]) -> list[tuple[ModelInfo, ...]]:
        """Ask every provider at once. A slow one is shown as it was last time, and what it
        answers later is there for the next look."""
        for provider in PROVIDERS:
            if provider.id not in self._looking or self._looking[provider.id].done():
                self._looking[provider.id] = asyncio.create_task(
                    self._found(provider, choices.get(provider.id))
                )
        asked = [self._looking[provider.id] for provider in PROVIDERS]
        await asyncio.wait(asked, timeout=LOOK_FOR)
        return [
            task.result() if task.done() else self._listed.get(provider.id, (0.0, ()))[1]
            for provider, task in zip(PROVIDERS, asked, strict=True)
        ]

    async def _found(self, provider: Provider, choice: Choice | None) -> tuple[ModelInfo, ...]:
        url = (choice.base_url if choice else "") or provider.base_url
        # A service on the internet is asked only once the person has chosen it.
        if not url or (provider.kind != "local" and choice is None):
            return ()
        key = None
        if provider.kind != "local":
            key = await asyncio.to_thread(self._key, provider, url)
        if provider.needs_key and not key:
            return ()
        when, held = self._listed.get(provider.id, (0.0, ()))
        if time.monotonic() - when < (FOUND_FOR if provider.kind == "local" else 600):
            return held
        try:
            timeout = httpx.Timeout(6.0, connect=0.15 if provider.kind == "local" else 4.0)
            async with httpx.AsyncClient(
                transport=self.transport, timeout=timeout, verify=await trust(url)
            ) as client:
                models = await _list_models(client, provider, url, key)
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            models = ()
        self._listed[provider.id] = (time.monotonic(), models)
        return models


@functools.cache
def _authorities() -> ssl.SSLContext:
    return httpx.create_ssl_context()


async def trust(url: str) -> ssl.SSLContext:
    """What a connection to `url` trusts. Reading the list of authorities is slow, so it is read
    once, off the event loop, and never for a plain address on this computer."""
    if url.startswith("http://"):
        return ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)  # trusts nobody, should it be redirected
    return await asyncio.to_thread(_authorities)


def headers(provider: Provider, key: str | None) -> dict[str, str]:
    if provider.kind == "anthropic":
        return {"anthropic-version": "2026-10-21", **({"x-api-key": key} if key else {})}
    if provider.id == "azure" and key:
        return {"api-key": key}
    return {"Authorization": f"Bearer {key}"} if key else {}


async def _json(client: httpx.AsyncClient, method: str, url: str, **options: Any) -> Any:
    response = await client.request(method, url, **options)
    response.raise_for_status()
    return response.json()


async def _list_models(
    client: httpx.AsyncClient, provider: Provider, url: str, key: str | None
) -> tuple[ModelInfo, ...]:
    root = url.removesuffix("/v1")
    if provider.id == "ollama":
        names = [m["name"] for m in (await _json(client, "GET", f"{root}/api/tags"))["models"]]

        async def able(name: str) -> bool:
            try:
                shown = await _json(client, "POST", f"{root}/api/show", json={"model": name})
            except (httpx.HTTPError, ValueError):
                return True
            told = shown.get("capabilities")
            return "tools" in told if isinstance(told, list) else True

        tools = await asyncio.gather(*(able(name) for name in names[:30]))
        return tuple(ModelInfo(n, n, t, True) for n, t in zip(names[:30], tools, strict=True))
    if provider.id == "lmstudio":
        try:
            data = (await _json(client, "GET", f"{root}/api/v1/models"))["models"]
        except (httpx.HTTPStatusError, KeyError):
            pass
        else:
            return tuple(
                ModelInfo(
                    m["key"],
                    m.get("display_name") or m["key"],
                    bool((m.get("capabilities") or {}).get("trained_for_tool_use", True)),
                    True,
                )
                for m in data
                if m.get("type", "llm") == "llm"
            )
    data = (await _json(client, "GET", f"{url}/models", headers=headers(provider, key)))["data"]
    if provider.kind == "local":
        # Port 8080 is a common one: another program there is not taken for llama.cpp.
        return tuple(
            ModelInfo(m["id"], Path(m["id"]).name, True, True)
            for m in data
            if provider.id != "llamacpp" or m.get("owned_by") == "llamacpp"
        )
    if provider.id == "openrouter":
        usable = [m for m in data if "tools" in (m.get("supported_parameters") or ())]
        free = {m["id"] for m in usable if float((m.get("pricing") or {}).get("prompt", 1)) == 0}
        usable.sort(key=lambda m: (m["id"] != "openrouter/free", m["id"] not in free, m["name"]))
        return tuple(ModelInfo(m["id"], m["name"], True, m["id"] in free) for m in usable)
    known = {m.id: m for m in provider.models}
    listed = [str(m["id"]).removeprefix("models/") for m in data]
    chat = [
        name
        for name in listed
        if not re.search(r"embed|whisper|tts|image|audio|moderation|realtime|guard|rerank", name)
    ]
    first = [known[name] for name in known if name in chat]
    others = [name for name in sorted(chat) if name not in known]
    kept = provider.kind == "anthropic"
    return tuple(
        first + [ModelInfo(n, f"{n} ({KEPT})" if kept and KEEPS.match(n) else n) for n in others]
    )
