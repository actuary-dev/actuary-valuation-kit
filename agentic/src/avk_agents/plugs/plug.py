"""A plug: one small text file that says how to reach one AI.

The file holds the name of a key and never the key. The services and tools that AVK supplies are
plugs as well, in `supplied.toml`; a person's own file can start from one of them with `uses`.
"""

from __future__ import annotations

import functools
import ipaddress
import json
import re
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from typing import Any, Literal, get_args
from urllib.parse import urlsplit

from avk_agents.plugs.files import fingerprint

Kind = Literal["address", "agent", "command", "python"]
Format = Literal["openai", "anthropic"]
SUPPLIED = Path(__file__).with_name("supplied.toml")
ID = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
MODEL = re.compile(r"[A-Za-z0-9._:/@\[\]-]*")
VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
PINNED = re.compile(r"(@[a-z0-9._-]+/)?[a-z0-9._-]+@\d+\.\d+\.\d+[A-Za-z0-9.-]*")
RUNNERS = ("npx", "uvx", "bunx", "pnpx", "pipx")  # these fetch a program and start it


class PlugError(ValueError):
    """A setting the person can put right."""


@dataclass(frozen=True)
class ModelInfo:
    id: str
    label: str
    tools: bool = True
    free: bool = False
    price: tuple[float, ...] = ()  # US dollars for a million tokens in, out and from the cache


@dataclass(frozen=True)
class Plug:
    id: str
    name: str
    kind: Kind = "address"
    uses: str = ""  # the supplied plug it started from
    model: str = ""
    address: str = ""
    format: Format = "openai"
    anthropic_address: str = ""  # where a service also takes Anthropic's format
    command: tuple[str, ...] = ()
    env: Mapping[str, str] = field(default_factory=dict)  # plain settings of a tool, never a key
    files: Mapping[str, str] = field(default_factory=dict)  # written into its folder at the start
    mode: str = ""  # the session mode asked of an agent, such as read-only
    answer: str = ""  # where a command's JSON holds the answer, and its cost in US dollars
    cost: str = ""
    entry: str = ""  # an entry point of the group `avk_agents.plugs`
    key: str = ""  # the name of the environment variable that may hold the key
    needs_key: bool = False
    price: tuple[float, ...] = ()
    policies: bool = False  # rows of single policies may be sent
    minutes: float = 20.0  # for one answer
    dollars: float = 10.0  # for one job
    models: tuple[ModelInfo, ...] = ()
    help: str = ""
    licence: str = ""

    @property
    def local(self) -> bool:
        """Whether everything stays on this computer."""
        return self.kind == "address" and is_local(self.address)

    @property
    def tool(self) -> bool:
        return self.kind in ("agent", "command")

    @property
    def goes_to(self) -> str:
        """Where a request goes, in words that name no key."""
        if self.kind == "address":
            return origin(self.address) if self.address else ""
        return self.entry if self.kind == "python" else package(self.command)

    @property
    def chosen(self) -> str:
        return self.model or (self.models[0].id if self.models else "")

    def fingerprint(self) -> str:
        """What the person agreed to: where data goes, what is started and what it is given. A new
        model or limit needs no new agreement."""
        told: list[Any] = [self.kind, self.address, self.format, self.command, dict(self.env)]
        told += [dict(self.files), self.mode, self.entry, self.key, self.policies]
        return fingerprint(told)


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
        raise PlugError("Give the full address, for example https://host.example.com/v1.")
    if parts.scheme == "http" and not is_local(url):
        raise PlugError("Use an https address: a key must not cross the network in the clear.")
    return url


def origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc.lower()}"


def speaking(plug: Plug, wanted: Format) -> Plug:
    """The same service in the other of the two formats, at the address it has for it."""
    base = supplied().get(plug.uses, plug)
    address = base.address if wanted == base.format else base.anthropic_address
    if wanted != plug.format and not address:
        raise PlugError(f"{plug.name} is not known to take the {wanted} format.")
    return plug if wanted == plug.format else replace(plug, format=wanted, address=address)


def package(command: tuple[str, ...]) -> str:
    """The program a command starts, or the package that a runner fetches for it."""
    if not command:
        return ""
    if Path(command[0]).stem.lower() not in RUNNERS:
        return command[0]
    return next((part for part in command[1:] if not part.startswith("-")), "")


def notice(plug: Plug) -> list[str]:
    """What a person agrees to when they add a plug: what is started and what is sent to whom."""
    sent = "Your questions, what AVK looks up to answer them and your product descriptions go to"
    if plug.local:
        return ["Everything stays on this computer."]
    if plug.kind == "address":
        return [f"{sent} {plug.goes_to}."]
    started = f"AVK starts the program {plug.goes_to}."
    if plug.kind == "python":
        started = f"AVK runs the Python code of the installed package that offers {plug.entry}."
    elif plug.goes_to != plug.command[0]:
        licence = f" (licence: {plug.licence})" if plug.licence else ""
        started = (
            f"AVK downloads {plug.goes_to}{licence}, this version and no other, and starts it."
        )
    return [
        started,
        "It runs with your own rights, and this is not a sandbox. AVK gives it an empty folder and "
        "no key but its own, and refuses what it asks to do outside that folder. A program that "
        "does not ask cannot always be stopped.",
        f"{sent} the service behind it, under your login there and its terms.",
    ]


# Files ------------------------------------------------------------------------------------

_LISTS = ("command", "price")
_KEPT = ("id", "models", "anthropic_address")  # not for a person's file


def read(held: Mapping[str, Any], plug_id: str) -> Plug:
    """A plug from the values of its file, or `PlugError` with what is wrong."""
    uses = str(held.get("uses", ""))
    if uses and uses not in supplied():
        raise PlugError(f"AVK supplies no plug called {uses}.")
    base = replace(supplied()[uses], id=plug_id) if uses else Plug(plug_id, plug_id)
    if uses and "format" in held and "address" not in held:
        base = speaking(base, held["format"])
    values = dict(held) | dict(values_of(held.get("limits"), "limits"))
    values.pop("limits", None)
    known = {item.name: item for item in fields(Plug) if item.name not in _KEPT}
    for name, value in values.items():
        if name not in known:
            raise PlugError(f"There is no setting called {name}.")
        now = getattr(base, name)
        if name in _LISTS:
            ok = isinstance(value, list | tuple) and _fits(name, value)
        elif name in ("env", "files"):
            ok = isinstance(value, dict) and all(isinstance(v, str) for v in value.values())
        elif isinstance(now, float):
            ok = isinstance(value, int | float) and not isinstance(value, bool) and value > 0
        else:
            ok = isinstance(value, type(now))
        if not ok:
            raise PlugError(f"The setting {name} does not have the form it needs.")
        if name in _LISTS:
            values[name] = tuple(map(float if name == "price" else str, value))
    made = replace(base, **values)
    return checked(made)


def _fits(name: str, value: Sequence[object]) -> bool:
    if name == "command":
        return all(isinstance(word, str) for word in value)
    return len(value) in (0, 2, 3) and all(
        type(amount) in (int, float) and 0 <= amount < 1e6  # type: ignore[operator]
        for amount in value
    )


def values_of(held: object, name: str) -> Mapping[str, Any]:
    if held is None:
        return {}
    if not isinstance(held, Mapping):
        raise PlugError(f"[{name}] must be a table.")
    return held


def checked(plug: Plug) -> Plug:
    if not ID.fullmatch(plug.id):
        raise PlugError("Use small letters, digits and hyphens for the name of the file.")
    if plug.kind not in get_args(Kind) or plug.format not in get_args(Format):
        raise PlugError(
            "The kind is address, agent, command or python, and the format openai or anthropic."
        )
    on_a_command_line = not MODEL.fullmatch(plug.model) or plug.model.startswith("-")
    if on_a_command_line if plug.tool else not plug.model.isprintable():
        raise PlugError(f"{plug.model!r} is not a model name.")
    if plug.key and not VARIABLE.fullmatch(plug.key):
        raise PlugError("`key` is the name of the key, such as MY_SERVICE_KEY, never the key.")
    if plug.kind == "address" and plug.address:
        return replace(plug, address=checked_url(plug.address))
    if plug.tool and not plug.command:
        raise PlugError("Give the command that starts the tool.")
    if plug.tool and Path(plug.command[0]).stem.lower() in RUNNERS:
        if Path(plug.command[0]).stem.lower() != "npx":
            raise PlugError("Only npx can fetch a tool. Install others yourself and name them.")
        if not PINNED.fullmatch(package(plug.command)):
            raise PlugError("Name the exact version of the package, such as tool@1.2.3.")
    for path in plug.files:
        if Path(path).is_absolute() or ".." in Path(path).parts or ":" in path or "\\" in path:
            raise PlugError(f"The file {path} would lie outside the tool's folder.")
    if plug.kind == "python" and not plug.entry:
        raise PlugError("Name the entry point.")
    return plug


@functools.cache
def supplied() -> dict[str, Plug]:
    """What AVK brings along, as each maker documented it in December 2026."""
    found = {}
    for name, held in tomllib.loads(SUPPLIED.read_text(encoding="utf-8")).items():
        models = tuple(
            ModelInfo(**(item | {"price": tuple(item.get("price", ()))}))
            for item in held.pop("models", ())
        )
        for listed in _LISTS:
            held[listed] = tuple(held.get(listed, ()))
        found[name] = checked(Plug(id=name, uses=name, models=models, **held))
    return found


def as_toml(values: Mapping[str, Any]) -> str:
    """Settings as TOML: plain values first, then its tables."""

    def text(value: Any) -> str:
        if isinstance(value, list | tuple):
            return f"[{', '.join(map(text, value))}]"
        return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")

    plain = [f"{k} = {text(v)}" for k, v in values.items() if not isinstance(v, Mapping)]
    for name, held in values.items():
        if isinstance(held, Mapping):
            plain += ["", f"[{name}]", *(f"{json.dumps(k)} = {text(v)}" for k, v in held.items())]
    return "\n".join(plain) + "\n"


def written(plug: Plug) -> str:
    """The file of a plug: what differs from the supplied one it started from."""
    base = supplied()[plug.uses] if plug.uses else Plug(plug.id, "")
    limits = {k: getattr(plug, k) for k in ("minutes", "dollars")}
    values = {
        item.name: getattr(plug, item.name)
        for item in fields(Plug)
        if item.name not in (*_KEPT, *limits, "uses")
        and getattr(plug, item.name) != getattr(base, item.name)
    }
    changed = {k: v for k, v in limits.items() if v != getattr(base, k)}
    start = {"uses": plug.uses} if plug.uses else {}
    return as_toml(start | values | ({"limits": changed} if changed else {}))
