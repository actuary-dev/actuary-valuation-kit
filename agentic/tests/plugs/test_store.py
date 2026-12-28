"""The person's plugs: files, keys, jobs, consent and the settings of an earlier version."""

from __future__ import annotations

import asyncio
import json
import tomllib
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest

from avk_agents.plugs.keys import FileKeys
from avk_agents.plugs.plug import PlugError, checked_url, read, supplied, written
from avk_agents.plugs.store import Jobs, Plugs

SECRET = "sk-test-0123456789abcdef"


@pytest.fixture
def make(tmp_path: Path) -> Callable[..., Plugs]:
    def plugs(**given: Any) -> Plugs:
        nobody = httpx.MockTransport(lambda r: httpx.Response(404))
        options: dict[str, Any] = {
            "keys": FileKeys(tmp_path / "k.json"),
            "environment": {},
            "transport": nobody,
        }
        return Plugs(tmp_path, **(options | given))

    return plugs


def test_a_choice_is_kept_and_its_key_is_not_in_the_settings(
    make: Callable[..., Plugs], tmp_path: Path
) -> None:
    plugs = make()
    assert plugs.connection() is None
    with pytest.raises(PlugError, match="Paste a key"):
        plugs.save("groq", "openai/gpt-oss-120b")
    plugs.save("groq", "openai/gpt-oss-120b", None, SECRET)
    held = make().connection()
    assert held is not None and held.key == SECRET and SECRET not in repr(held)
    written = [p.read_text(encoding="utf-8") for p in (tmp_path / "plugs").iterdir()]
    assert written and SECRET not in "".join(written)
    assert SECRET not in json.dumps(asyncio.run(plugs.listing()))
    plugs.forget("groq")
    assert plugs.connection() is None
    assert SECRET not in (tmp_path / "k.json").read_text(encoding="utf-8")


def test_a_key_does_not_follow_to_another_address(make: Callable[..., Plugs]) -> None:
    plugs = make(environment={"OPENAI_API_KEY": "from-the-environment"})
    plugs.save("openai", "m", None, SECRET)
    with pytest.raises(PlugError, match="Paste a key"):
        plugs.save("openai", "m", "https://elsewhere.example.com/v1")
    plugs.save("openai", "m", "https://elsewhere.example.com/v1", "another-key")
    held = plugs.connection()
    assert held is not None and held.key == "another-key"


def test_a_key_of_an_earlier_version_goes_on_to_the_provider_only(
    make: Callable[..., Plugs], tmp_path: Path
) -> None:
    plugs = make()
    plugs.save("openai", "m", None, SECRET)
    plugs.keys = FileKeys(tmp_path / "old.json")
    plugs.keys.set("openai", SECRET)  # as it was kept before: without an address
    held = plugs.connection()
    assert held is not None and held.key == SECRET
    assert plugs.keys.get("openai") is None and plugs.missing() == ""


def test_the_settings_of_an_earlier_version_go_on(
    make: Callable[..., Plugs], tmp_path: Path
) -> None:
    gateway = {"model": "m", "base_url": "https://gateway.example.com/v1"}
    chosen = {"openai": gateway, "groq": {"model": "q", "no_tools": ["q"]}}
    chosen["lmstudio"] = {"model": r"C:\Models\My model.gguf"}
    earlier = tmp_path / "providers.json"
    earlier.write_text(json.dumps({"chosen": "openai", "providers": chosen}), encoding="utf-8")
    FileKeys(tmp_path / "k.json").set("openai", SECRET)
    plugs = make()
    assert plugs.connection() is None  # the old key does not say that it is for this address
    assert "needs its key" in plugs.missing() and "gateway.example.com" in plugs.missing()
    plugs.save("openai", "m", None, SECRET)
    held = plugs.connection()
    assert held is not None and held.key == SECRET and plugs.missing() == ""
    assert plugs.jobs() == Jobs(write="openai", explain="openai")
    plugs.save("groq", "q", None, SECRET)
    held = make().connection("groq")
    assert held is not None and not held.tools
    held = make().connection("lmstudio")
    assert held is not None and held.model.endswith("My model.gguf")
    assert earlier.is_file()  # an older AVK still finds its own settings


def test_a_changed_file_is_off_until_the_person_looks_at_it(
    make: Callable[..., Plugs], tmp_path: Path
) -> None:
    plugs = make()
    plugs.save("custom", "m", "https://gateway.example.com/v1")
    path = tmp_path / "plugs" / "custom.toml"
    path.write_text(path.read_text(encoding="utf-8").replace('"m"', '"n"'), encoding="utf-8")
    held = plugs.connection()
    assert held is not None and held.model == "n"  # another model needs no new consent
    path.write_text(path.read_text(encoding="utf-8").replace("gateway", "other"), encoding="utf-8")
    assert plugs.connection() is None and "has changed since you agreed" in plugs.missing()
    path.write_text("kind = ", encoding="utf-8")
    assert plugs.connection() is None and "cannot be read" in plugs.missing()
    path.unlink()
    assert plugs.connection() is None and "is gone" in plugs.missing()


def test_jobs_are_shared_out(make: Callable[..., Plugs]) -> None:
    plugs = make()
    plugs.save("ollama", "small")
    assert plugs.jobs() == Jobs(write="ollama", explain="ollama", second="fresh")
    plugs.save("groq", "large", None, SECRET)  # one AI has every job until they are shared out
    assert plugs.jobs().write == plugs.jobs().explain == "groq"
    plugs.give(Jobs(write="groq", explain="ollama", check=("ollama",), second="others"))
    writes, explains = plugs.connection(job="write"), plugs.connection()
    assert writes is not None and explains is not None
    assert (writes.plug.id, explains.plug.id) == ("groq", "ollama")
    plugs.save("mistral", "m", None, SECRET)
    assert plugs.jobs().write == "groq"
    plugs.forget("ollama")
    assert plugs.jobs() == Jobs(write="groq", second="fresh")
    for wrong in (Jobs(write="nobody"), Jobs(second="others")):
        with pytest.raises(PlugError):
            plugs.give(wrong)


@pytest.mark.parametrize("name", sorted(supplied()))
def test_every_supplied_plug_survives_its_file(name: str) -> None:
    plug = supplied()[name]
    changed = replace(plug, model="another", dollars=2.5)
    for held in (plug, changed):
        assert read(tomllib.loads(written(held)), name) == held


@pytest.mark.parametrize(
    ("wrong", "told"),
    [
        ({"kind": "address", "adress": "x"}, "no setting called adress"),
        ({"kind": "robot"}, "The kind is"),
        ({"key": "sk-0123 456"}, "never the key"),
        ({"kind": "agent", "command": ["x"], "model": "--allow-all"}, "not a model name"),
        ({"model": "a\nb"}, "not a model name"),
        ({"price": [1]}, "does not have the form"),
        ({"price": [1, {}]}, "does not have the form"),
        ({"price": [1, float("nan")]}, "does not have the form"),
        ({"kind": "agent", "command": ["x", 1]}, "does not have the form"),
        ({"kind": "agent"}, "Give the command"),
        ({"kind": "agent", "command": ["npx", "tool"]}, "exact version"),
        ({"kind": "agent", "command": ["npx", "tool@latest"]}, "exact version"),
        ({"kind": "agent", "command": ["uvx", "tool"]}, "Only npx"),
        ({"kind": "agent", "command": ["x"], "files": {"../a": ""}}, "outside the tool's folder"),
        ({"limits": {"minutes": -1}}, "does not have the form"),
        ({"uses": "nobody"}, "supplies no plug"),
    ],
)
def test_a_wrong_file_says_what_is_wrong(wrong: dict[str, Any], told: str) -> None:
    with pytest.raises(PlugError, match=told):
        read(wrong, "mine")


def test_a_service_can_be_asked_in_its_other_format() -> None:
    held = read({"uses": "deepseek", "format": "anthropic"}, "deep")
    assert held.format == "anthropic" and held.address != supplied()["deepseek"].address
    with pytest.raises(PlugError, match="not known to take"):
        read({"uses": "groq", "format": "anthropic"}, "g")


def test_a_tool_gets_no_key_from_the_environment(make: Callable[..., Plugs]) -> None:
    plugs = make(environment={"OPENAI_API_KEY": SECRET})
    plugs.add(supplied()["codex"])
    held = plugs.connection("codex")
    assert held is not None and held.key is None
    plugs.add(supplied()["codex"], "their-own-key")
    held = plugs.connection("codex")
    assert held is not None and held.key == "their-own-key"


def test_claude_code_takes_an_api_key_and_nothing_else(make: Callable[..., Plugs]) -> None:
    plugs, claude = make(environment={"ANTHROPIC_API_KEY": SECRET}), supplied()["claude-code"]
    assert "--bare" in claude.command  # in this mode it reads no other login
    with pytest.raises(PlugError, match="Paste a key for Claude Code"):
        plugs.add(claude)
    plugs.add(claude, "their-own-key")
    held = plugs.connection("claude-code")
    assert held is not None and held.key == "their-own-key"
    plugs.keys.delete(plugs._place(held.plug))
    assert "needs its key" in plugs.missing("claude-code")


def test_the_builder_can_be_chosen_in_the_environment(make: Callable[..., Plugs]) -> None:
    def label(**given: str) -> str:
        held = make(environment=given).connection(job="write")
        assert held is not None
        return f"{held.plug.id} {held.model}"

    given = {"AVK_BUILDER": "claude", "ANTHROPIC_API_KEY": SECRET}
    assert label(**given) == "claude-code claude-opus-5-6"
    with pytest.raises(PlugError, match="Claude Code needs an API key in ANTHROPIC_API_KEY"):
        label(AVK_BUILDER="claude")
    assert label(AVK_BUILDER="opencode").startswith("opencode-cli")
    given = {"AVK_BUILDER": "anthropic", "ANTHROPIC_API_KEY": SECRET}
    assert label(**given) == "anthropic claude-opus-5-6"
    assert label(AVK_BUILDER="anthropic", ANTHROPIC_API_KEY=SECRET, AVK_BUILDER_MODEL="m") == (
        "anthropic m"
    )
    with pytest.raises(PlugError, match="not a model name"):
        label(AVK_BUILDER="claude", AVK_BUILDER_MODEL="x & del")
    with pytest.raises(PlugError, match="must be anthropic, claude, opencode"):
        label(AVK_BUILDER="other")


def test_an_address_without_a_key_does_not_get_the_one_of_an_earlier_version(
    make: Callable[..., Plugs],
) -> None:
    plugs = make()
    plugs.save("custom", "m", "https://gateway.example.com/v1")
    assert plugs.connection() is not None
    plugs.keys.set("custom", SECRET)
    assert plugs.connection() is None and "needs its key" in plugs.missing()
    plugs.save("custom", "m", None, SECRET)
    held = plugs.connection()
    assert held is not None and held.key == SECRET


def test_the_list_says_whether_a_key_is_saved_for_the_address_in_use(
    make: Callable[..., Plugs],
) -> None:
    plugs = make()

    def saved() -> tuple[bool, bool]:
        rows = asyncio.run(plugs.listing())
        assert SECRET not in json.dumps(rows)
        row = next(item for item in rows if item["id"] == "custom")
        return row["configured"], row["key_saved"]

    assert saved() == (False, False)
    plugs.save("custom", "m", "https://gateway.example.com/v1", SECRET)
    assert saved() == (True, True)
    plugs.save("custom", "m", "https://other.example.com/v1")
    assert saved() == (True, False)
    plugs.save("custom", "m", None, SECRET)
    plugs.forget("custom")
    assert saved() == (False, False)


def test_two_folders_of_settings_do_not_share_a_key(tmp_path: Path) -> None:
    keys = FileKeys(tmp_path / "k.json")
    one, two = (Plugs(tmp_path / name, keys=keys, environment={}) for name in ("one", "two"))
    one.save("openai", "m", None, SECRET)
    with pytest.raises(PlugError, match="Paste a key"):
        two.save("openai", "m")
    two.save("openai", "m", None, "another-key")
    two.forget("openai")
    held = one.connection()
    assert held is not None and held.key == SECRET


@pytest.mark.parametrize(
    ("address", "endpoint", "sent"),
    [
        ("https://mine.openai.azure.com/openai/v1", "", True),
        ("https://gateway.example.com/v1", "https://gateway.example.com/", True),
        ("https://gateway.example.com/v1", "", False),
        ("https://openai.azure.com.example.com/v1", "", False),
    ],
)
def test_the_azure_key_of_the_environment(
    address: str, endpoint: str, sent: bool, make: Callable[..., Plugs]
) -> None:
    plugs = make(environment={"AZURE_OPENAI_API_KEY": SECRET, "AZURE_OPENAI_ENDPOINT": endpoint})
    if sent:
        plugs.save("azure", "m", address)
        held = plugs.connection()
        assert held is not None and held.key == SECRET
        return
    with pytest.raises(PlugError, match="AZURE_OPENAI_ENDPOINT"):
        plugs.save("azure", "m", address)
    assert plugs.connection() is None


def test_addresses() -> None:
    assert checked_url("https://a.example.com/v1/chat/completions/") == "https://a.example.com/v1"
    assert checked_url("http://localhost:9000/v1") == "http://localhost:9000/v1"
    for bad in ("a.example.com", "http://a.example.com/v1", "https://u:p@a.example.com"):
        with pytest.raises(PlugError):
            checked_url(bad)


def test_a_slow_program_does_not_hold_the_list(
    make: Callable[..., Plugs], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("avk_agents.plugs.store.LOOK_FOR", 0.02)
    ready = asyncio.Event()

    async def answer(request: httpx.Request) -> httpx.Response:
        if request.url.port != 11434:
            raise httpx.ConnectError("nothing there")
        await ready.wait()
        return httpx.Response(200, json={"models": [{"name": "a"}]})

    async def look() -> list[bool]:
        plugs = make(transport=httpx.MockTransport(answer))
        first = await plugs.listing()
        ready.set()
        await asyncio.sleep(0.01)
        second = await plugs.listing()
        return [
            row["configured"] for rows in (first, second) for row in rows if row["id"] == "ollama"
        ]

    assert asyncio.run(look()) == [False, True]


def test_a_choice_saved_meanwhile_does_not_break_the_list(make: Callable[..., Plugs]) -> None:
    async def never(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(60)
        raise AssertionError

    async def look() -> int:
        plugs = make(transport=httpx.MockTransport(never))
        listing = asyncio.create_task(plugs.listing())
        await asyncio.sleep(0.1)
        plugs.save("ollama", "m")
        return len(await listing)

    assert asyncio.run(look()) == len(supplied())


def test_local_models_are_found_with_their_tools(make: Callable[..., Plugs]) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.port == 11434 and request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "a"}, {"name": "b"}]})
        if request.url.path == "/api/show":
            able = json.loads(request.content)["model"] == "a"
            return httpx.Response(200, json={"capabilities": ["tools"] if able else ["vision"]})
        if request.url.port == 8080:  # some other program
            return httpx.Response(200, json={"data": [{"id": "x", "owned_by": "someone"}]})
        raise httpx.ConnectError("nothing there")

    rows = asyncio.run(make(transport=httpx.MockTransport(answer)).listing())
    found = {row["id"]: row for row in rows}
    assert [(m["id"], m["tools"]) for m in found["ollama"]["models"]] == [("a", True), ("b", False)]
    assert found["ollama"]["configured"] and not found["llamacpp"]["configured"]
    assert not found["lmstudio"]["configured"] and not found["anthropic"]["configured"]


def test_a_model_whose_requests_are_kept_says_so_and_is_not_the_default(tmp_path: Path) -> None:
    names = ["claude-fable-5-2", "claude-opus-5-6", "claude-opus-5-5", "claude-sonnet-5-6"]

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.host != "api.anthropic.com":
            raise httpx.ConnectError("off")
        return httpx.Response(200, json={"data": [{"id": name} for name in names]})

    held = Plugs(
        tmp_path,
        keys=FileKeys(tmp_path / "k.json"),
        environment={},
        transport=httpx.MockTransport(answer),
    )
    held.save("anthropic", "claude-opus-5-5", None, "sk-invented")
    for _ in range(2):  # the built-in list and the one the service gives
        (shown,) = [p for p in asyncio.run(held.listing()) if p["id"] == "anthropic"]
        labels = {model["id"]: model["label"] for model in shown["models"]}
        assert shown["models"][0]["id"] == "claude-opus-5-5"
        assert "30 days" not in labels["claude-opus-5-5"]
        kept = [name for name in names[:2] if name in labels]
        assert kept and all("30 days" in labels[name] for name in kept)


def test_saving_a_checker_again_does_not_make_it_the_writer(make: Callable[..., Plugs]) -> None:
    plugs = make()
    for name in ("mistral", "groq"):
        plugs.save(name, "m", None, "an-invented-key")
    plugs.give(Jobs("groq", "groq", ("mistral",), "others"))
    plugs.save("mistral", "m", None, None, dollars=3.0)
    assert plugs.jobs() == Jobs("groq", "groq", ("mistral",), "others")
    with pytest.raises(PlugError, match="at least one other"):
        plugs.give(Jobs("groq", "groq", ("groq",), "others"))
