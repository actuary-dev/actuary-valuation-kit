"""The agents read the finished runs of the Studio (`assistant.finished`): invented runs, no
engine."""

from __future__ import annotations

import json
import shutil
import time
from dataclasses import replace
from pathlib import Path

import pytest
from avk.ui.studio.store import RunMeta, Store
from fastapi.testclient import TestClient

from avk_agents.agents.fixtures.world import DemoWorld, WorldGateway
from avk_agents.assistant import finished
from avk_agents.assistant.finished import FinishedRuns
from avk_agents.catalog.engine_build import EngineBuild
from avk_agents.catalog.run_store import RunStore
from avk_agents.config import Settings
from avk_agents.mcp_servers.actuarial_data.service import ActuarialDataService
from avk_agents.schemas.provenance import RunRef
from avk_agents.service.app import create_app
from avk_agents.service.wiring import StaticGateway
from tests.test_catalog import FAKE_BUILD, _engine_folder

SOURCE, EARLIER = "d" * 64, "e" * 64


@pytest.fixture
def reader(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FinishedRuns:
    def build(settings: Settings) -> EngineBuild:
        return FAKE_BUILD

    monkeypatch.setattr(finished, "current_engine_build", build)
    monkeypatch.setattr(
        finished.api, "capability_manifest", lambda _: {"build": {"source_sha256": SOURCE}}
    )
    settings = replace(Settings.from_env(home=tmp_path / "agents"), object_store_url=None)
    return FinishedRuns(settings.ensure(), tmp_path / "studio")


def made(
    studio: Store, key: str, *, source: str | None = SOURCE, batch: int = 1, **meta: object
) -> Path:
    """A finished run in the Studio's folder; the folder of its inputs."""
    run = studio.home / "runs" / key
    book, output = _engine_folder(run)
    output.rename(run / "output")
    record = json.loads((run / "output" / "run_record.json").read_bytes())
    record["settings"]["Batch_Size"] = batch
    if source:
        record["build"] = {"source_sha256": source}
    (run / "output" / "run_record.json").write_text(json.dumps(record), encoding="utf-8")
    fields: dict[str, object] = {
        "id": key,
        "label": f"Run {key}",
        "workspace": "book",
        "run_file": "valuation.json",
        "created": "2026-01-01T00:00:00+00:00",
        "run_type": "Valuation",
        "products": ["TERM"],
        "valuation_date": "2025-12-31",
        "status": "completed",
    }
    studio.save_meta(RunMeta(**(fields | meta)))  # type: ignore[arg-type]
    return book


def runs(reader: FinishedRuns) -> dict[str, RunRef]:
    data = ActuarialDataService(reader.settings, reader.settings.principal)
    listed = data.list_runs(kind="engine_run")
    assert isinstance(listed, list)
    return {ref.purpose: ref for ref in listed if isinstance(ref, RunRef)}


def test_finished_runs_are_read_once_and_can_be_compared(reader: FinishedRuns) -> None:
    made(reader.studio, "a")
    made(reader.studio, "b", batch=2)
    made(reader.studio, "c", status="running")
    before = {path: path.stat().st_mtime_ns for path in reader.studio.home.rglob("*")}
    reader.read()
    assert before == {path: path.stat().st_mtime_ns for path in reader.studio.home.rglob("*")}
    found = runs(reader)
    assert set(found) == {"Run a", "Run b"} and not reader.left
    assert found["Run a"].template_lineage == found["Run b"].template_lineage == "studio-book-TERM"
    assert found["Run a"].engine_build == FAKE_BUILD.wheel_sha256
    # Once it is read, the run stays readable whatever happens to its inputs.
    shutil.rmtree(reader.studio.run_dir("a") / "book")
    again = FinishedRuns(reader.settings, reader.studio.home)
    again.read()
    assert set(runs(again)) == {"Run a", "Run b"} and not again.left


def test_a_run_that_cannot_be_read_says_why(
    reader: FinishedRuns, monkeypatch: pytest.MonkeyPatch
) -> None:
    (made(reader.studio, "edited") / "policies.csv").write_text("Age\n50\n", encoding="utf-8")
    (made(reader.studio, "moved") / "policies.csv").unlink()
    made(reader.studio, "old", source=None)
    made(reader.studio, "earlier", source=EARLIER)
    made(reader.studio, "two", products=["TERM", "CREDIT_LIFE"])
    made(reader.studio, "other", run_type="Guarantee")
    (reader.studio.home / "runs" / "other" / "output" / "run_record.json").unlink()
    reader.read()
    assert not runs(reader)
    changed = "Its input policies.csv has changed since. Run it again to use it here."
    assert {run.name.removeprefix("Run "): run.reason for run in reader.left.values()} == {
        "edited": changed,
        "moved": changed,
        "old": "Another version of AVK made it. Run it again to use it here.",
        "earlier": "Another version of AVK made it. Run it again to use it here.",
        "two": "It values several products together. Run one product alone to use it here.",
        "other": "The agents do not read this kind of run yet.",
    }
    monkeypatch.setattr(finished, "LARGEST", 10)
    made(reader.studio, "large")
    reader.read()
    assert "too large" in reader.left["large"].reason


def test_a_deleted_run_leaves_the_agents_store(reader: FinishedRuns) -> None:
    for key in ("a", "b"):
        made(reader.studio, key, batch=ord(key))
    made(reader.studio, "twin", batch=ord("a"))  # the same valuation, made again
    reader.read()
    store = RunStore(reader.settings.runstore)
    assert len(store.run_ids()) == 2
    shutil.rmtree(reader.studio.run_dir("a"))
    reader.read()
    assert len(store.run_ids()) == 2  # the twin still holds it
    shutil.rmtree(reader.studio.run_dir("twin"))
    reader.read()
    (left,) = store.run_ids()
    assert set(runs(reader)) == {"Run b"}
    # The policies are the same file for both runs, so they stay with the one that is left.
    assert all((store.root / i.path).is_file() for i in runs(reader)["Run b"].inputs)
    shutil.rmtree(reader.studio.run_dir("b"))
    reader.read()
    assert not store.run_ids() and not list(store.root.rglob("policies.csv"))


def test_nothing_is_copied_before_the_agents_are_used(
    reader: FinishedRuns, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(finished, "EVERY", 0.01)
    made(reader.studio, "a")
    store = RunStore(reader.settings.runstore)

    def started() -> TestClient:
        """AVK started again on the same folders."""
        again = FinishedRuns(reader.settings, reader.studio.home)
        tools = StaticGateway(WorldGateway(DemoWorld()))
        return TestClient(create_app(reader.settings, worker=False, tools=tools, finished=again))

    def waited_for(copies: int) -> bool:
        until = time.monotonic() + 20
        while len(store.run_ids()) != copies and time.monotonic() < until:
            time.sleep(0.02)
        return len(store.run_ids()) == copies

    with started() as client:
        assert client.get("/api/info").status_code == 200
        time.sleep(0.3)  # many rounds of the watch
        assert not store.run_ids() and not reader.index.exists()
        client.get("/api/studio-runs")
        assert len(store.run_ids()) == 1
        made(reader.studio, "b", batch=2)  # from now on a new run is copied without being asked for
        assert waited_for(2)
    shutil.rmtree(reader.studio.run_dir("a"))
    with started():
        assert waited_for(1)
    assert set(runs(reader)) == {"Run b"}


def test_the_service_reads_them_before_it_answers(reader: FinishedRuns) -> None:
    made(reader.studio, "two", products=["TERM", "CREDIT_LIFE"])
    made(reader.studio, "a")
    tools = StaticGateway(WorldGateway(DemoWorld()))
    app = create_app(reader.settings, worker=False, tools=tools, finished=reader)
    with TestClient(app) as client:
        found = client.get("/api/studio-runs").json()
        assert found["reading"] is False
        assert [run["name"] for run in found["left_out"]] == ["Run two"]
        assert set(runs(reader)) == {"Run a"}
        made(reader.studio, "b", batch=3)
        assert client.get("/api/runs").status_code == 200
        assert set(runs(reader)) == {"Run a", "Run b"}
