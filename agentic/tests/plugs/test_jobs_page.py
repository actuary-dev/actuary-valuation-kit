"""Sharing the jobs out on the settings page."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from avk_agents.assistant.site import create_site
from avk_agents.builder.builds import seconds_of, writer
from avk_agents.plugs.keys import FileKeys
from avk_agents.plugs.store import Plugs

AT = "/api/assistant/jobs"


def test_the_jobs_are_shared_out_and_the_builder_follows(tmp_path: Path) -> None:
    plugs = Plugs(tmp_path / "assistant", keys=FileKeys(tmp_path / "k.json"), environment={})
    client = TestClient(create_site(tmp_path, FastAPI(), plugs=plugs))
    for name in ("groq", "mistral", "openai"):
        plugs.save(name, "m", None, "an-invented-key")
    held = client.get(AT).json()
    assert held["write"] == "openai" and held["second"] == "fresh"
    assert [item["id"] for item in held["choices"]] == ["groq", "mistral", "openai"]
    assert [one.label for one in seconds_of(plugs)] == [writer(plugs).label] == ["OpenAI (m)"]

    asked = {"write": "groq", "explain": "openai", "second": "none"}
    assert client.put(AT, json=asked).json()["second"] == "none"
    assert seconds_of(plugs) == [] and writer(plugs).label == "Groq (m)"
    client.put(AT, json=asked | {"second": "others", "check": ["mistral", "openai"]})
    assert [one.label for one in seconds_of(plugs)] == ["Mistral (m)", "OpenAI (m)"]
    builder = client.get("/api/assistant/status").json()["builder"]
    assert builder["who"] == (
        "Groq (m) writes it. Mistral (m) and OpenAI (m) work the figures out again."
    )
    wrong = client.put(AT, json=asked | {"write": "nobody"})
    assert wrong.status_code == 422 and "no plug called nobody" in wrong.json()["detail"]
