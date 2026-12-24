"""One frozen scope from check to comparison: what the person approved is what runs, reruns and
is submitted, and any edit in between makes it stale."""

import json
import shutil
import time
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from avk import api  # noqa: E402
from avk.ui.studio.scopes import copy_frozen, timing, workload  # noqa: E402
from avk.ui.studio.server import create_app  # noqa: E402
from avk.ui.studio.store import RunMeta, read_json  # noqa: E402

pytestmark = pytest.mark.ui


@pytest.fixture(scope="module")
def originals(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("books")
    for code in ("TERM", "CREDIT_LIFE"):
        api.generate_demo(root / code, code, 12, 209)
    return root


@pytest.fixture
def books(originals: Path, tmp_path: Path) -> Path:
    """Copies a test may edit; the demo's absolute paths are pointed at the copy."""
    root = shutil.copytree(originals, tmp_path / "books")
    for path in root.glob("*/*.json"):
        text = path.read_text(encoding="utf-8")
        old, new = (json.dumps(str(folder))[1:-1] for folder in (originals, root))
        path.write_text(text.replace(old, new).replace(originals.as_posix(), root.as_posix()))
    return root


@pytest.fixture
def client(books: Path, tmp_path: Path) -> Iterator[TestClient]:
    with TestClient(create_app(tmp_path / "home")) as client:
        for code in ("TERM", "CREDIT_LIFE"):
            body = {"name": code, "folder": str(books / code)}
            assert client.post("/api/workspaces", json=body).status_code == 200
        client.get("/api/session")
        yield client


def setup(workspace: str = "term", **edits: Any) -> dict[str, Any]:
    return {"workspace": workspace, "run_file": "valuation.json", **edits}


def wait(client: TestClient, url: str, done: Any, seconds: float = 120) -> dict[str, Any]:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        data = client.get(url).json()
        if done(data):
            return dict(data)
        time.sleep(0.2)
    raise AssertionError(f"{url} did not finish: {data}")


def freeze(client: TestClient, body: dict[str, Any]) -> dict[str, Any]:
    response = client.post("/api/scopes", json={"setup": body})
    assert response.status_code == 200, response.text
    scope_id = response.json()["id"]
    return wait(client, f"/api/scopes/{scope_id}", lambda s: s["state"] != "checking")


def approve(
    client: TestClient, scope: dict[str, Any], by: str = "A. Reviewer", **shown: Any
) -> dict[str, Any]:
    response = client.post(
        f"/api/scopes/{scope['id']}/approve", json={"digest": scope["digest"], "by": by, **shown}
    )
    assert response.status_code == 200, response.text
    return dict(response.json())


def finished(client: TestClient, started: Any) -> dict[str, Any]:
    assert started.status_code == 200, started.text
    url = f"/api/runs/{started.json()['run']['id']}"
    return wait(client, url, lambda d: d["run"]["status"] not in ("queued", "running"))


def save_draft(client: TestClient, workspace: str, draft: dict[str, Any], revision: int) -> None:
    saved = client.put(
        f"/api/draft?workspace={workspace}&file=valuation.json",
        json={"draft": draft, "revision": revision},
    )
    assert saved.status_code == 200, saved.text


def test_the_approved_scope_is_what_runs_and_reruns(client: TestClient, books: Path) -> None:
    edited = setup(
        settings={"Currency": "GBP", "Projection_Term": 20}, policies=["DEMO1", "DEMO2", "DEMO3"]
    )
    scope = freeze(client, edited)
    assert scope["state"] == "ready", scope["error"]
    assert len(scope["digest"]) == 64
    assert scope["scope"]["policies"] == {"TERM": 3}
    assert scope["scope"]["currency"] == "GBP"
    assert scope["work"]["policy_months"] == 3 * 20 * 12
    assert scope["timing"] is None  # nothing has been run to time it from
    assert {change["name"] for change in scope["changes"]} >= {"Currency", "Projection_Term"}
    assert "books" not in json.dumps(scope["scope"])

    start = {"scope": scope["id"], "digest": scope["digest"], "setup": edited}
    refused = client.post("/api/runs", json=start)
    assert refused.status_code == 409 and "Approve" in refused.json()["detail"]
    wrong = client.post(f"/api/scopes/{scope['id']}/approve", json={"digest": "0" * 64})
    assert wrong.status_code == 409
    approve(client, scope, setup=edited)
    later = edited | {"settings": {"Currency": "GBP", "Projection_Term": 21}}
    stale = client.post("/api/runs", json=start | {"setup": later})
    assert stale.status_code == 409 and "edited after this check" in stale.json()["detail"]
    assert client.get("/api/runs").json()["runs"] == []

    first = finished(
        client, client.post("/api/runs", json=start | {"setup": edited | {"label": "A"}})
    )
    assert first["run"]["status"] == "completed", first["run"]["error"]
    assert first["run"]["label"] == "A"
    assert first["run"]["digest"] == first["record"]["scope_digest"] == scope["digest"]
    assert first["run"]["approved"]["by"] == "A. Reviewer"
    assert first["run"]["currency"] == "GBP" and first["drift"] == []

    again = finished(client, client.post(f"/api/runs/{first['run']['id']}/rerun"))
    assert again["run"]["status"] == "completed", again["run"]["error"]
    assert again["run"]["digest"] == again["record"]["scope_digest"] == scope["digest"]
    assert again["run"]["rerun_of"] == first["run"]["id"]
    pair = client.get(f"/api/runs/{again['run']['id']}/pair?other={first['run']['id']}").json()
    assert pair["checks"][0]["aspect"] == "Run scope" and pair["checks"][0]["status"] == "same"
    assert len(pair["digest"]) == 64 and pair["blocked"] is False
    assert pair["review"] == 0  # nothing to accept between a run and its rerun

    timed = freeze(client, edited)["timing"]
    assert timed["low"] == timed["high"] and timed["policy_months"] == 3 * 20 * 12

    config = books / "TERM" / "valuation.json"
    table = Path(next(i.path for i in api.describe_run(config).inputs if i.name == "mortality"))
    table.write_bytes(table.read_bytes().replace(b"\n", b"\r\n"))
    drifted = finished(client, client.post(f"/api/runs/{first['run']['id']}/rerun"))
    assert drifted["run"]["status"] == "failed" and "frozen as" in drifted["run"]["error"]
    assert drifted["drift"] == ["Input mortality changed."]
    assert drifted["headline"] == []


def test_edits_then_another_workspace_then_a_governed_submission(
    client: TestClient, books: Path, tmp_path: Path
) -> None:
    """The submitted job is the scope on screen: not the first workspace's file, and not the
    run file without the edits."""
    places = {"store": str(tmp_path / "store"), "register": str(tmp_path / "approvals")}
    blank = {"label": "", "settings": {}, "parameters": {}, "tables": {}, "files": {}}
    term = blank | {"scope": "selected", "selected": ["DEMO1", "DEMO2"]}
    save_draft(client, "term", term, 0)
    first = approve(client, freeze(client, setup(policies=["DEMO2", "DEMO1"])))
    assert first["stale"] == []

    credit = blank | {"settings": {"Projection_Term": 25}, "scope": "all", "selected": []}
    save_draft(client, "credit_life", credit, 0)
    second = approve(client, freeze(client, setup("credit_life", settings=credit["settings"])))
    assert second["digest"] != first["digest"]
    both = [
        client.get(f"/api/scopes?workspace={name}&file=valuation.json").json()["scope"]["id"]
        for name in ("term", "credit_life")
    ]
    assert both == [first["id"], second["id"]]

    def submit(scope: dict[str, Any], **extra: Any) -> Any:
        body = {"digest": scope["digest"], "mode": "governed", "basis": "be", **places, **extra}
        return client.post(f"/api/scopes/{scope['id']}/submit", json=body)

    nameless = submit(approve(client, second, by=" "))
    assert nameless.status_code == 409 and "name" in nameless.json()["detail"]
    approve(client, second)
    swapped = submit(second, setup=setup(policies=["DEMO1", "DEMO2"]))
    assert swapped.status_code == 409
    unapproved = submit(second).json()
    assert unapproved["job_id"] is None and "approved" in unapproved["message"]
    home = Path(client.get("/api/health").json()["home"])
    assert not any((home / "submitted").iterdir())
    for code in ("TERM", "CREDIT_LIFE"):
        api.approve_assumption_set(
            books / code / "valuation.json",
            name="demo-best-estimate",
            by="B. Actuary",
            products=[code],
            bases=["be"],
            effective_from=date(2025, 1, 1),  # before the demo's valuation date
            register=places["register"],
        )
    jobs = {}
    for scope in (second, first):
        launched = submit(scope).json()
        assert launched["job_id"], launched["message"]
        jobs[scope["digest"]] = launched["job_id"]
    save_draft(client, "term", term | {"selected": ["DEMO1", "DEMO2", "DEMO3"]}, 1)
    late = submit(first)
    assert late.status_code == 409 and "edited after this check" in late.json()["detail"]

    for scope, code, policies in ((second, "CREDIT_LIFE", 12), (first, "TERM", 2)):
        job_id = jobs[scope["digest"]]
        url = f"/api/operator/jobs/{job_id}?store={places['store']}"
        done = wait(client, url, lambda d: d["done"])
        assert done["state"] == "succeeded", done["text"]
        record = read_json(next((tmp_path / "store").glob(f"jobs/{job_id}/**/run_record.json")))
        assert record["scope_digest"] == scope["digest"]
        assert record["scope"]["products"] == [code]
        assert record["scope"]["policies"] == {code: policies}


def test_a_changed_file_or_session_ends_a_scope(client: TestClient, books: Path) -> None:
    scope = approve(client, freeze(client, setup()))
    policies = books / "TERM" / "policies.csv"
    policies.write_bytes(policies.read_bytes().replace(b"\n", b"\r\n"))
    seen = client.get(f"/api/scopes/{scope['id']}").json()
    assert seen["stale"] == ["Input files changed after this check: policies.csv."]
    start = {"scope": scope["id"], "digest": scope["digest"]}
    assert client.post("/api/runs", json=start).status_code == 409

    config = books / "TERM" / "valuation.json"
    config.write_text(config.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    seen = client.get("/api/scopes?workspace=term&file=valuation.json").json()["scope"]
    assert "The setup or valuation.json was edited after this check." in seen["stale"]

    failed = freeze(client, setup(settings={"Currency": "EUR", "Projection_Term": 500}))
    assert failed["state"] == "failed" and failed["error"] and failed["digest"] is None
    assert client.get(f"/api/scopes/{scope['id']}").status_code == 404  # replaced
    home = Path(client.get("/api/health").json()["home"])
    assert list(home.glob("drafts/*/scopes/*/run.json"))
    client.delete("/api/session")
    assert client.post("/api/runs", json=start).status_code == 410
    assert not list(home.glob("drafts/*/scopes/*"))


def test_a_changed_file_that_only_a_case_names_ends_a_scope(
    client: TestClient, books: Path
) -> None:
    folder = books / "TERM"
    other = shutil.copyfile(folder / "policies.csv", folder / "other.csv")
    (folder / "cases.csv").write_text(
        f"Name,Overrides.Policy_Data.policies_term\nOther,{other.as_posix()}\n", encoding="utf-8"
    )
    data = read_json(folder / "valuation.json", {})
    data["Cases"] = {"CSV": str(folder / "cases.csv")}
    (folder / "valuation.json").write_text(json.dumps(data), encoding="utf-8")
    scope = approve(client, freeze(client, setup()))
    assert scope["stale"] == []
    assert "books" not in json.dumps(scope["scope"])
    other.write_bytes(other.read_bytes().replace(b"\n", b"\r\n"))
    start = {"scope": scope["id"], "digest": scope["digest"]}
    refused = client.post("/api/runs", json=start)
    assert refused.status_code == 409 and "other.csv" in refused.json()["detail"]


def test_a_run_without_a_recorded_scope_is_not_rerun_blindly(client: TestClient) -> None:
    home = Path(client.get("/api/health").json()["home"])
    run = home / "runs" / "20250101-000000-abcd"
    (run / "output").mkdir(parents=True)
    meta = {
        "id": run.name,
        "label": "Earlier",
        "workspace": "term",
        "run_file": "valuation.json",
        "created": "2025-01-01T00:00:00+00:00",
        "run_type": "Valuation",
        "products": ["TERM"],
        "valuation_date": "2025-12-31",
        "status": "completed",
    }
    (run / "meta.json").write_text(json.dumps(meta))
    (run / "output" / "run_record.json").write_text(json.dumps({"settings": {}}))
    assert client.get(f"/api/runs/{run.name}").json()["drift"] == []
    refused = client.post(f"/api/runs/{run.name}/rerun")
    assert refused.status_code == 409 and "did not record" in refused.json()["detail"]
    assert len(client.get("/api/runs").json()["runs"]) == 1


def test_policy_changes_are_refused_across_currencies_and_for_another_pair(
    client: TestClient,
) -> None:
    home = Path(client.get("/api/health").json()["home"])
    frame = pl.DataFrame({"Policy_Number": ["1"], "reserve": [2.0]})
    for name, currency in (("a", "GBP"), ("b", "USD"), ("c", "GBP")):
        output = home / "runs" / name / "output"
        output.mkdir(parents=True)
        frame.write_csv(output / "TERM_Base_seriatim_output.csv")
        record = {"settings": {}, "scope_digest": name * 64, "currency": currency}
        (output / "run_record.json").write_text(json.dumps(record))
        meta = RunMeta(name, name, "term", "valuation.json", "", "Valuation", ["TERM"], "")
        (home / "runs" / name / "meta.json").write_text(
            json.dumps(vars(meta) | {"status": "completed"})
        )
    ask = {"path": "TERM_Base_seriatim_output.csv", "column": "reserve"}
    blocked = client.get("/api/runs/a/movers", params=ask | {"other": "b"})
    assert blocked.status_code == 409 and "currencies" in blocked.json()["detail"]
    assert client.get("/api/runs/a/pair?other=b").json()["blocked"] is True
    digest = client.get("/api/runs/a/pair?other=c").json()["digest"]
    good = client.get("/api/runs/a/movers", params=ask | {"other": "c", "pair": digest})
    assert good.status_code == 200, good.text
    other = client.get("/api/runs/a/movers", params=ask | {"other": "c", "pair": "0" * 64})
    assert other.status_code == 409


def test_the_size_and_time_of_a_run_come_from_the_scope_and_earlier_runs() -> None:
    scope = {
        "run_type": "StressCapital",
        "products": ["TERM"],
        "projection_term": 10,
        "policies": {"TERM": 100},
        "paths": {"TERM": {"count": 2}},
        "cases": ["Base", "low"],
        "stresses": ["mortality", "lapse", "expense"],
        "outputs": {"per_policy_month": True},
    }
    work = workload(scope)
    assert work["policy_months"] == 100 * 2 * 120 * 2 * 4
    assert work["detail_rows"] == 100 * 2 * 120 * 2
    larger = workload(scope | {"case_inputs": {"low": {"policies": {"TERM": 300}}}})
    assert larger["policy_months"] == (100 + 300) * 2 * 120 * 4
    assert larger["detail_rows"] == (100 + 300) * 2 * 120

    def run(name: str, seconds: float, months: int, **changes: Any) -> RunMeta:
        base = {"run_type": "StressCapital", "products": ["TERM"], "status": "completed"}
        fields = {"workspace": "t", "run_file": "f", "created": "", "valuation_date": ""}
        return RunMeta(
            id=name, label=name, seconds=seconds, policy_months=months, **fields, **(base | changes)
        )

    unlike = [
        run("type", 1, 100, run_type="Valuation"),
        run("failed", 1, 100, status="failed"),
        run("old", 1, 0),
        run("product", 1, 100, products=["TERM", "CREDIT_LIFE"]),
    ]
    assert timing(100, scope, unlike) is None
    found = timing(200, scope, [*unlike, run("far", 90, 100_000), run("near", 10, 100)])
    assert found is not None
    assert (found["run"], found["low"], found["high"]) == ("near", 10, 20)


def test_a_copy_keeps_the_scope_and_holds_its_own_inputs(books: Path, tmp_path: Path) -> None:
    source = tmp_path / "source"
    (source / "inputs").mkdir(parents=True)
    config = books / "TERM" / "valuation.json"
    data = api.read_run_file_content(config).settings
    shutil.copyfile(books / "TERM" / "policies.csv", source / "inputs" / "policies_term.csv")
    data["Inputs"]["Replace"]["policies_term"]["Path"] = str(
        (source / "inputs" / "policies_term.csv").resolve()
    )
    (source / "run.json").write_text(json.dumps(data), encoding="utf-8")
    digest = api.resolve_scope(source / "run.json").digest
    settings = copy_frozen(source, tmp_path / "target", digest)
    shutil.rmtree(source)
    assert settings["Scope_Digest"] == digest
    assert api.resolve_scope(tmp_path / "target" / "run.json").digest == digest


def test_policy_changes_are_in_the_recorded_currency(client: TestClient) -> None:
    home = Path(client.get("/api/health").json()["home"])
    name = "TERM_Base_seriatim_output.csv"
    for run, held in (("a", {"TERM": "INR"}), ("b", {"TERM": "INR"}), ("c", {})):
        output = home / "runs" / run / "output"
        output.mkdir(parents=True)
        (output / name).write_text("Policy_Number,MCEV_PVFP_BE\n001,2\n")
        scope = {"currency": None, "currencies": held}
        record = {"settings": {}, "scope_digest": run * 64, "currency": None, "scope": scope}
        (output / "run_record.json").write_text(json.dumps(record))
        meta = RunMeta(run, run, "term", "valuation.json", "", "Valuation", ["TERM"], "")
        (home / "runs" / run / "meta.json").write_text(
            json.dumps(vars(meta) | {"status": "completed"})
        )

    def units(run: str, other: str) -> str:
        ask = {"path": name, "column": "MCEV_PVFP_BE", "other": other}
        reply = client.get(f"/api/runs/{run}/movers", params=ask)
        assert reply.status_code == 200, reply.text
        return str(reply.json()["measure"]["units"])

    assert units("a", "b") == "INR"
    assert units("a", "c") == "INR (A), $ (B)"
