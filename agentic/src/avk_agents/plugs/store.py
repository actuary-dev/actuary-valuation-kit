"""The plugs of one person: their files, their keys, their jobs, and what was agreed to.

    <home>/plugs/<id>.toml    one plug, as the person sees and edits it
    <home>/plugs/state.json   what AVK notes: what was agreed to, and models without tool calls
    <home>/plugs/sent.jsonl   one line for each request: when, to whom, for which job, how large
    <home>/jobs.toml          who writes, checks and explains

A plug is used only as the person agreed to it. When its file changes, for example because another
one was copied over it, it stays off until they look at it again. A key is kept for one plug, one
address and one folder of settings, so settings from elsewhere cannot send it to another address.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import threading
import time
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Literal, get_args
from urllib.parse import urlsplit

import httpx

from avk_agents.plugs.address import headers, trust
from avk_agents.plugs.keys import FileKeys, Keys, SystemKeys, anthropic_login
from avk_agents.plugs.plug import (
    ModelInfo,
    Plug,
    PlugError,
    as_toml,
    checked,
    checked_url,
    notice,
    origin,
    package,
    read,
    supplied,
    written,
)
from avk_agents.plugs.talk import Connection

FOUND_FOR = 15.0  # seconds a look at the local ports or a model list stays valid
LOOK_FOR = 1.0  # seconds the list waits for a program that is there but slow to answer
KEPT = "Anthropic keeps your requests for 30 days"
KEEPS = re.compile(r"claude-(opus-5-6|fable|mythos)")
# Azure has an address for each customer. The one in this variable is trusted as well.
AZURE_ENDPOINT = "AZURE_OPENAI_ENDPOINT"
AZURE_HOSTS = tuple(
    f".{name}"
    for name in (
        "openai.azure.com",
        "services.ai.azure.com",
        "cognitiveservices.azure.com",
        "openai.azure.us",
        "openai.azure.cn",
    )
)
# How the builder was told its model before there were plugs. It still works.
BUILDER, BUILDER_MODEL = "AVK_BUILDER", "AVK_BUILDER_MODEL"
EARLIER = {  # the plug and its model, when none is named
    "anthropic": ("anthropic", "claude-opus-5-6"),
    "claude": ("claude-code", "claude-opus-5-6"),
    "opencode": ("opencode-cli", ""),
}

Job = Literal["write", "check", "explain"]
Second = Literal["none", "fresh", "others"]


@dataclass(frozen=True)
class Jobs:
    """Who does what. One plug may have every job, and that is the usual case."""

    write: str = ""
    explain: str = ""
    check: tuple[str, ...] = ()  # for a second check by other AIs
    second: Second = "fresh"


class Plugs:
    def __init__(
        self,
        home: Path,
        *,
        keys: Keys | None = None,
        environment: Mapping[str, str] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        protect: Callable[[Path], bool] | None = None,
    ) -> None:
        self.home, self.folder = home, home / "plugs"
        self.keys = keys or SystemKeys(FileKeys(home / "keys" / "keys.json", protect))
        self.environment = os.environ if environment is None else environment
        self.transport = transport
        self._listed: dict[str, tuple[float, tuple[ModelInfo, ...]]] = {}
        self._looking: dict[str, asyncio.Task[tuple[ModelInfo, ...]]] = {}
        self._lock = threading.RLock()
        self._bring_in()

    # Files

    def _bring_in(self) -> None:
        """The settings of an earlier version, once. Their keys stay where they are."""
        earlier = self.home / "providers.json"
        if self.folder.exists() or not earlier.is_file():
            return
        held = _json(earlier)
        chosen = held.get("chosen")
        for name, value in _table(held.get("providers")).items():
            if name not in supplied() or not isinstance(value, dict):
                continue
            given = {"model": value.get("model") or "", "address": value.get("base_url") or ""}
            try:
                plug = read({"uses": name} | {k: v for k, v in given.items() if v}, name)
            except PlugError:
                continue
            self._write(plug)
            for model in value.get("no_tools") or ():
                self._note("no_tools", name, [*self._noted("no_tools").get(name, []), str(model)])
        if chosen in self.held():
            self.give(Jobs(write=chosen, explain=chosen))

    def _file(self, plug_id: str) -> Path:
        return self.folder / f"{plug_id}.toml"

    def _write(self, plug: Plug) -> None:
        _replace(self._file(plug.id), written(plug))
        self._note("agreed", plug.id, plug.fingerprint())

    def _noted(self, name: str) -> dict[str, Any]:
        return _table(_json(self.folder / "state.json").get(name))

    def _note(self, name: str, plug_id: str, value: object) -> None:
        with self._lock:
            path = self.folder / "state.json"
            state = _json(path)
            held = _table(state.get(name)) | {plug_id: value}
            state[name] = {k: v for k, v in held.items() if v is not None}
            _replace(path, json.dumps(state, indent=1) + "\n")

    def read(self) -> tuple[dict[str, Plug], dict[str, str]]:
        """The person's plugs, and what is wrong with the files that are none."""
        found, wrong = {}, {}
        for path in sorted(self.folder.glob("*.toml")):
            try:
                found[path.stem] = read(tomllib.loads(path.read_text(encoding="utf-8")), path.stem)
            except (OSError, ValueError) as error:  # a PlugError and faults of TOML are both
                wrong[path.stem] = str(error)
        return found, wrong

    def held(self) -> dict[str, Plug]:
        return self.read()[0]

    def plug(self, plug_id: str) -> Plug:
        """The person's plug of that name, else the supplied one."""
        found = self.held().get(plug_id) or supplied().get(plug_id)
        if found is None:
            raise PlugError(f"There is no plug called {plug_id}.")
        return found

    def agreed(self, plug: Plug) -> bool:
        return bool(self._noted("agreed").get(plug.id) == plug.fingerprint())

    # Jobs

    def jobs(self) -> Jobs:
        try:
            told = tomllib.loads((self.home / "jobs.toml").read_text(encoding="utf-8"))
            second = told.get("second", "fresh")
            return Jobs(
                str(told.get("write", "")),
                str(told.get("explain", "")),
                tuple(map(str, told.get("check", ()))),
                second if second in get_args(Second) else "fresh",
            )
        except (OSError, ValueError, TypeError):
            return Jobs()

    def has(self, job: Job) -> str:
        """The plug that has a job. A second check in a fresh conversation is by the writer."""
        jobs = self.jobs()
        return jobs.explain if job == "explain" else jobs.write

    def give(self, jobs: Jobs) -> None:
        """Say who does what. Each name must be a plug the person has."""
        named = {jobs.write, jobs.explain, *jobs.check} - {""}
        if unknown := sorted(named - self.held().keys()):
            raise PlugError(f"There is no plug called {', '.join(unknown)}. Add it first.")
        if jobs.second not in get_args(Second):
            raise PlugError("The second check is none, fresh or others.")
        if jobs.second == "others" and not jobs.check:
            raise PlugError("Choose at least one other AI for the second check.")
        _replace(self.home / "jobs.toml", as_toml(asdict(jobs)))

    # Keys

    def _place(self, plug: Plug) -> str:
        """The name a key is kept under: it holds where the key goes and the settings' folder."""
        folder = os.path.normcase(self.home.resolve())
        return f"{plug.id} at {re.sub(r'(?<=.)@[0-9].*', '', plug.goes_to)} for {folder}"

    def _own(self, plug: Plug) -> bool:
        """Whether a plug is the service itself that AVK supplies, at its own address."""
        base = supplied().get(plug.uses)
        if base is None or plug.kind != "address" or plug.key != base.key:
            return False
        if plug.uses != "azure":
            return origin(plug.address) == origin(base.address)
        named = self.environment.get(AZURE_ENDPOINT)
        host = urlsplit(plug.address).hostname or ""
        return host.endswith(AZURE_HOSTS) or bool(named and plug.goes_to == origin(named))

    def key(self, plug: Plug) -> str | None:
        """The key to send: the one saved for exactly this use, else the environment's for the
        service itself. A tool never gets one from the environment: it would change who pays."""
        own, held = self._own(plug), None
        if plug.id in self.held():
            place = self._place(plug)
            with self._lock:
                held = self.keys.get(place)
                # A key of an earlier version names no address, so only the service gets it.
                if not held and own and (held := self.keys.get(plug.id)):
                    self.keys.set(place, held)
                    self.keys.delete(plug.id)
        return held or (self.environment.get(plug.key) if own else None) or None

    def _elsewhere(self, plug: Plug) -> str:
        """Why the key of the environment is not used, where there is one."""
        if self._own(plug) or not plug.key or not self.environment.get(plug.key):
            return ""
        name = supplied()[plug.uses].name if plug.uses else plug.name
        also = f", or to the address in {AZURE_ENDPOINT}" if plug.uses == "azure" else ""
        return f" The key in {plug.key} goes only to {name} itself{also}."

    # What is used

    def connection(self, plug_id: str | None = None, *, job: Job = "explain") -> Connection | None:
        """The named plug, or the one that has the job, when it has all it needs."""
        if plug_id is None and job == "write" and self.environment.get(BUILDER):
            return self._earlier()
        plug = self.held().get(plug_id or self.has(job))
        return self._connection(plug) if plug and not self._lacking(plug) else None

    def _connection(self, plug: Plug) -> Connection:
        without = self._noted("no_tools").get(plug.id, [])
        journal = self.folder / "sent.jsonl" if self.folder.is_dir() else None
        key = None if plug.local else self.key(plug)
        tools = plug.chosen not in without
        return Connection(plug, plug.chosen, tools, key, journal=journal, transport=self.transport)

    def _earlier(self) -> Connection:
        named = self.environment[BUILDER]
        if named not in EARLIER:
            raise PlugError(f"{BUILDER} must be {', '.join(EARLIER)}.")
        name, usual = EARLIER[named]
        plug = replace(supplied()[name], model=self.environment.get(BUILDER_MODEL) or usual)
        held = self._connection(checked(plug))
        if not plug.needs_key or held.key:
            return held
        login = anthropic_login()
        if login is None:
            raise PlugError(
                f"The builder needs a model. Add an Anthropic key in {plug.key}, or set "
                f"{BUILDER}=claude to use Claude Code under your own login."
            )
        return replace(held, login=login)

    def _lacking(self, plug: Plug) -> str:
        """Why a plug cannot be used, or nothing."""
        if plug.id in self.held() and not self.agreed(plug):
            return (
                f"The file of {plug.name} has changed since you agreed to it. Look at it on the AI "
                "settings page, then save it again."
            )
        if plug.kind != "address":
            return ""
        if not plug.address:
            return f"{plug.name} needs the address of the service."
        if not plug.chosen:
            return f"{plug.name} needs the name of a model."
        if plug.local:
            return ""
        key = self.key(plug)
        # A key of an earlier version is not known to be for this address.
        unclear = plug.id == "custom" and not key and self.keys.get(plug.id)
        if key or not (plug.needs_key or unclear):
            return ""
        return (
            f"{plug.name} needs its key: there is none for {urlsplit(plug.address).netloc} with "
            "these settings. A saved key is used only for the address and the folder it was saved "
            f"for.{self._elsewhere(plug)} Paste the key on the AI settings page."
        )

    def missing(self, plug_id: str | None = None, *, job: Job = "explain") -> str:
        """Why the named plug, or the one that has the job, cannot be used, or nothing."""
        name = plug_id or self.has(job)
        if not name:
            return ""
        held, wrong = self.read()
        if name in wrong:
            return f"The file {self._file(name)} cannot be read: {wrong[name]}"
        if name not in held:
            return f"The file {self._file(name)} is gone. Choose an AI on the AI settings page."
        return self._lacking(held[name])

    # Changes

    def save(
        self,
        plug_id: str,
        model: str,
        base_url: str | None = None,
        key: str | None = None,
        **more: Any,
    ) -> None:
        """Choose a plug on the settings page, with its limits and whether it gets rows of single
        policies. A saved key belongs to its address: another address needs its own."""
        before = self.plug(plug_id)
        url = checked_url(base_url) if base_url and base_url.strip() else before.address
        if before.kind == "address" and not url:
            raise PlugError("Give the address of the service.")
        if before.kind == "address" and not model.strip():
            raise PlugError("Choose a model.")
        self.add(replace(before, model=model.strip(), address=url, **more), key)

    def add(self, plug: Plug, key: str | None = None) -> None:
        """Keep a plug, as the person agreed to it now. It gets the jobs that nobody has."""
        plug = checked(plug)
        given = (key or "").strip()
        if given and (not given.isascii() or any(c.isspace() for c in given)):
            raise PlugError("The key has a space or an unusual character. Copy it again.")
        before = self.held().get(plug.id)
        if not plug.local:
            if given:
                self.keys.set(self._place(plug), given)
            elif plug.needs_key and not self.key(plug):
                why = self._elsewhere(plug)
                raise PlugError(f"Paste a key for {plug.name}.{why}")
            if before is not None and self._place(before) != self._place(plug):
                self.keys.delete(self._place(before))
            if before is not None:
                self.keys.delete(plug.id)
        self._again(plug.id)
        self._write(plug)
        jobs = self.jobs()
        if jobs.write == jobs.explain:  # nobody has divided the jobs: the plug saved last has them
            self.give(replace(jobs, write=plug.id, explain=plug.id))

    def forget(self, plug_id: str) -> None:
        plug = self.plug(plug_id)
        if plug_id in self.held():
            self.keys.delete(plug_id)
            self._file(plug_id).unlink(missing_ok=True)
            for name in ("agreed", "no_tools"):
                self._note(name, plug_id, None)
        if plug.goes_to:
            self.keys.delete(self._place(plug))
        self._again(plug_id)
        jobs = self.jobs()
        others = tuple(name for name in jobs.check if name != plug_id)
        self.give(
            Jobs(
                "" if jobs.write == plug_id else jobs.write,
                "" if jobs.explain == plug_id else jobs.explain,
                others,
                "fresh" if jobs.second == "others" and not others else jobs.second,
            )
        )

    def without_tools(self, connection: Connection) -> None:
        """Remember that a model has no tool calls."""
        name = connection.plug.id
        before = self._noted("no_tools").get(name, [])
        if name in self.held() and connection.model not in before:
            self._note("no_tools", name, [*before, connection.model])

    def _again(self, plug_id: str) -> None:
        """Forget what a service listed, and what it is about to answer."""
        self._listed.pop(plug_id, None)
        if plug_id in self._looking:
            self._looking.pop(plug_id).cancel()

    # What is there

    async def listing(self) -> list[dict[str, Any]]:
        """Every plug for the settings screen, with the models it says it has."""
        held, without = self.held(), self._noted("no_tools")
        shown = [held.get(name, plug) for name, plug in supplied().items()]
        shown += [plug for name, plug in held.items() if name not in supplied()]
        found = await self._look(shown, held)
        rows = []
        for plug, models in zip(shown, found, strict=True):
            lacking = self._lacking(plug)
            offered = list(models or plug.models)
            if plug.model and all(item.id != plug.model for item in offered):
                offered.insert(0, ModelInfo(plug.model, plug.model))
            offered.sort(key=lambda item: item.id != plug.model)  # the chosen one first
            no_tools = without.get(plug.id, [])
            rows.append(
                {
                    "id": plug.id,
                    "label": plug.name,
                    "kind": _kind(plug),
                    "base_url": plug.address,
                    "models": [
                        {
                            "id": m.id,
                            "label": m.label,
                            "tools": m.tools and m.id not in no_tools,
                            "free": m.free,
                        }
                        for m in offered
                    ],
                    "needs_key": plug.needs_key,
                    "configured": bool(models)
                    if plug.local
                    else not lacking and (plug.id in held or plug.kind == "address"),
                    "key_saved": not plug.local and bool(self.key(plug)),  # whether, never which
                    "help_url": plug.help,
                    "problem": lacking if plug.id in held else "",
                    "notice": notice(plug),
                    "policies": plug.policies,
                    "minutes": plug.minutes,
                    "dollars": plug.dollars,
                    "tool": _tool(plug) if plug.tool else None,
                }
            )
        return rows

    async def _look(
        self, plugs: Sequence[Plug], held: Mapping[str, Plug]
    ) -> list[tuple[ModelInfo, ...]]:
        """Ask every service at once. A slow one is shown as it was last time, and what it
        answers later is there for the next look."""
        for plug in plugs:
            if plug.id not in self._looking or self._looking[plug.id].done():
                self._looking[plug.id] = asyncio.create_task(self._found(plug, plug.id in held))
        asked = [self._looking[plug.id] for plug in plugs]
        await asyncio.wait(asked, timeout=LOOK_FOR)
        return [
            task.result() if task.done() else self._listed.get(plug.id, (0.0, ()))[1]
            for plug, task in zip(plugs, asked, strict=True)
        ]

    async def _found(self, plug: Plug, chosen: bool) -> tuple[ModelInfo, ...]:
        # A service on the internet is asked only once the person has chosen it.
        if plug.kind != "address" or not plug.address or not (plug.local or chosen):
            return ()
        key = None
        if not plug.local:
            if not self.agreed(plug):
                return ()
            key = await asyncio.to_thread(self.key, plug)
        if plug.needs_key and not key:
            return ()
        when, held = self._listed.get(plug.id, (0.0, ()))
        if time.monotonic() - when < (FOUND_FOR if plug.local else 600):
            return held
        try:
            timeout = httpx.Timeout(6.0, connect=0.15 if plug.local else 4.0)
            async with httpx.AsyncClient(
                transport=self.transport, timeout=timeout, verify=await trust(plug.address)
            ) as client:
                models = await _list_models(client, plug, key)
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            models = ()
        self._listed[plug.id] = (time.monotonic(), models)
        return models


def _kind(plug: Plug) -> str:
    """The words the settings screen knows."""
    if plug.kind != "address":
        return "tool"
    if plug.local or plug.uses in ("ollama", "lmstudio", "llamacpp"):
        return "local"
    return "anthropic" if plug.format == "anthropic" else "openai_compatible"


def _tool(plug: Plug) -> dict[str, Any]:
    """What a person has to know before a tool is started on their computer."""
    program, fetched = plug.command[0], package(plug.command)
    return {
        "program": program,
        "installed": shutil.which(program) is not None,
        "download": fetched if fetched != program else "",
        "licence": plug.licence,
    }


def _json(path: Path) -> dict[str, Any]:
    try:
        held = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return held if isinstance(held, dict) else {}


def _table(held: object) -> dict[str, Any]:
    return held if isinstance(held, dict) else {}


def _replace(path: Path, text: str) -> None:
    """Write a file whole: whoever reads it meanwhile sees the old one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(f"{path.name}.new")
    new.write_text(text, encoding="utf-8", newline="\n")
    new.replace(path)


async def _asked(client: httpx.AsyncClient, method: str, url: str, **options: Any) -> Any:
    response = await client.request(method, url, **options)
    response.raise_for_status()
    return response.json()


async def _list_models(
    client: httpx.AsyncClient, plug: Plug, key: str | None
) -> tuple[ModelInfo, ...]:
    url, root = plug.address, plug.address.removesuffix("/v1")
    if plug.uses == "ollama":
        names = [m["name"] for m in (await _asked(client, "GET", f"{root}/api/tags"))["models"]]

        async def able(name: str) -> bool:
            try:
                shown = await _asked(client, "POST", f"{root}/api/show", json={"model": name})
            except (httpx.HTTPError, ValueError):
                return True
            told = shown.get("capabilities")
            return "tools" in told if isinstance(told, list) else True

        tools = await asyncio.gather(*(able(name) for name in names[:30]))
        return tuple(ModelInfo(n, n, t, True) for n, t in zip(names[:30], tools, strict=True))
    if plug.uses == "lmstudio":
        try:
            data = (await _asked(client, "GET", f"{root}/api/v1/models"))["models"]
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
    data = (await _asked(client, "GET", f"{url}/models", headers=headers(plug, key)))["data"]
    if plug.local:
        # Port 8080 is a common one: another program there is not taken for llama.cpp.
        return tuple(
            ModelInfo(m["id"], Path(m["id"]).name, True, True)
            for m in data
            if plug.uses != "llamacpp" or m.get("owned_by") == "llamacpp"
        )
    if plug.uses == "openrouter":
        usable = [m for m in data if "tools" in (m.get("supported_parameters") or ())]
        free = {m["id"] for m in usable if float((m.get("pricing") or {}).get("prompt", 1)) == 0}
        usable.sort(key=lambda m: (m["id"] != "openrouter/free", m["id"] not in free, m["name"]))
        return tuple(ModelInfo(m["id"], m["name"], True, m["id"] in free) for m in usable)
    known = {m.id: m for m in plug.models}
    listed = [str(m["id"]).removeprefix("models/") for m in data]
    chat = [
        name
        for name in listed
        if not re.search(r"embed|whisper|tts|image|audio|moderation|realtime|guard|rerank", name)
    ]
    first = [known[name] for name in known if name in chat]
    others = [name for name in sorted(chat) if name not in known]
    kept = plug.format == "anthropic"
    return tuple(
        first + [ModelInfo(n, f"{n} ({KEPT})" if kept and KEEPS.match(n) else n) for n in others]
    )
