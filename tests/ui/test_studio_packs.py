"""Read and check Studio review packs independently of their runs."""

import shutil
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from avk import api
from avk.ui.studio.compose import Setup, compose
from avk.ui.studio.packs import router
from avk.ui.studio.server import create_app
from avk.ui.studio.store import RunMeta, Store, now, read_json, write_json

BASE = "/api/packs"


@pytest.fixture(scope="module")
def finished(tmp_path_factory):
    root = tmp_path_factory.mktemp("pack-run")
    store = Store(root / "home")
    run_file = api.generate_demo(root / "book", "TERM", 3, 209)
    workspace = store.add_workspace("Term book", run_file.parent)
    run_id, folder = store.new_run_dir()
    data, changes = compose(store, Setup(workspace=workspace.id, run_file=run_file.name), folder)
    api.run_config(folder / "run.json")
    meta = RunMeta(
        id=run_id,
        label="Year end",
        workspace=workspace.id,
        run_file=run_file.name,
        created=now(),
        run_type=data["Run_Type"],
        products=data["Products_to_run"],
        valuation_date=str(data["Valuation_Date"]),
        status="completed",
        changes=len(changes),
    )
    return folder, meta


@pytest.fixture
def studio(tmp_path, finished):
    original, meta = finished
    store = Store(tmp_path / "home")
    for run_id, label, status in (
        ("current", "Year end", "completed"),
        ("reference", "Prior year", "completed"),
        ("waiting", "Pending", "queued"),
    ):
        shutil.copytree(original, store.home / "runs" / run_id)
        store.save_meta(replace(meta, id=run_id, label=label, status=status))
    app = create_app(store.home)
    if not any(getattr(route, "path", None) == BASE + "/" for route in app.routes):
        app.include_router(router(store))
    with TestClient(app) as client:
        yield store, client


def ok(response):
    assert response.is_success, response.text
    return response.json()


def create(client, **changes):
    return client.post(
        BASE + "/",
        json={
            "run": "current",
            "title": "Term book",
            "prepared_by": "A. Actuary",
            "include_basis": False,
        }
        | changes,
    )


def test_pack_remains_after_the_run_is_deleted(studio, tmp_path):
    store, client = studio
    assert ok(client.get(BASE + "/")) == {"packs": [], "damaged": [], "waiting": []}
    response = create(client)
    assert response.status_code == 201, response.text
    pack = response.json()
    url = f"{BASE}/{pack['id']}"
    folder = store.home / "packs" / pack["id"]
    assert pack == ok(client.get(url))
    assert pack["title"] == "Term book"
    assert pack["run_label"] == "Year end" and pack["reference_label"] is None
    assert pack["created"] and len(pack["digest"]) == 64
    assert all(decision["state"] == "open" for decision in pack["decisions"])
    assert pack["controls"] == read_json(folder / "controls.json")
    assert pack["findings"] == read_json(folder / "findings.json")
    assert "report.html" in pack["files"]
    (listed,) = ok(client.get(BASE + "/"))["packs"]
    assert listed["attention"] == sum(f["severity"] != "info" for f in pack["findings"])
    assert listed["open_decisions"] == len(pack["decisions"])
    assert listed["digest"] == pack["digest"]

    assert client.delete("/api/runs/current").is_success
    assert ok(client.get(url)) == pack
    report = client.get(url + "/report")
    assert report.status_code == 200 and "Term book" in report.text
    assert report.headers["content-security-policy"] == (
        "default-src 'none'; style-src 'unsafe-inline'; img-src data:"
    )
    assert report.headers["x-content-type-options"] == "nosniff"
    assert report.headers["content-type"].startswith("text/html")

    download = client.get(url + "/download")
    assert download.status_code == 200
    assert "attachment" in download.headers["content-disposition"]
    archive = tmp_path / "download.zip"
    archive.write_bytes(download.content)
    checked = api.verify_review_pack(archive)
    assert checked.ok and checked.digest == pack["digest"]
    assert ok(client.post(url + "/verify"))["ok"]
    (folder / "report.html").write_text("changed", encoding="utf-8")
    assert not ok(client.post(url + "/verify"))["ok"]
    (folder / "findings.json").write_text("not a list", encoding="utf-8")
    assert ok(client.get(BASE + "/")) == {
        "packs": [],
        "damaged": [pack["id"]],
        "waiting": [],
    }

    assert client.delete(url).status_code == 204
    assert not folder.exists() and not folder.with_suffix(".zip").exists()
    assert ok(client.get(BASE + "/")) == {"packs": [], "damaged": [], "waiting": []}
    assert client.get(url).status_code == 404


def test_pair_finds_the_import_by_recorded_policy_digest(studio):
    store, client = studio
    audit = read_json(store.run_dir("current") / "output" / "run_record.json")
    inputs = api.describe_run(store.run_dir("current") / "run.json").inputs
    policy = next(item for item in inputs if item.name == "policies_term")
    assert policy.path is not None
    digest = audit["inputs"][str(Path(policy.path).resolve())]["sha256"]
    manifest = {
        "schema": "avk.import/1",
        "product": "TERM",
        "policy_table": "policies_term",
        "source": {"name": "extract.csv", "size": 1, "sha256": "0" * 64},
        "valuation_date": audit["settings"]["Valuation_Date"],
        "currency": "INR",
        "rows": {"source": 3, "blank": 0, "excluded": 0, "rejected": 0, "written": 3},
        "totals": [],
        "findings": [],
        "output": {"file": "policies_term.parquet", "sha256": "1" * 64},
    }
    books = store.home / "books"
    write_json(books / "another" / "import" / "import.json", manifest)
    manifest["output"]["sha256"] = digest
    write_json(books / "matched" / "import" / "import.json", manifest)

    pack = ok(create(client, reference="reference", include_basis=True))
    assert pack["run_label"] == "Year end" and pack["reference_label"] == "Prior year"
    assert {"pair.json", "differences.csv", "import.json"} <= pack["files"].keys()
    assert any(name.startswith("run/inputs/") for name in pack["files"])
    assert any(
        row["name"] == "Import: policy file valued" and row["status"] == "ties"
        for row in pack["controls"]
    )


@pytest.mark.parametrize("field", ["run", "reference"])
def test_refuses_unfinished_runs(studio, field):
    _, client = studio
    response = create(client, **{field: "waiting"})
    assert response.status_code == 422 and "completed run" in response.text
    assert ok(client.get(BASE + "/")) == {"packs": [], "damaged": [], "waiting": []}


@pytest.mark.parametrize("pack_id", ["20991231-235959-ffff", "..%5Cruns", "%2e%2e%2fruns"])
def test_unknown_packs_and_paths_return_404(studio, pack_id):
    store, client = studio
    url = f"{BASE}/{pack_id}"
    for suffix in ("", "/report", "/download"):
        assert client.get(url + suffix).status_code == 404
    assert client.post(url + "/verify").status_code in (404, 405)
    assert client.delete(url).status_code in (404, 405)
    assert create(client, run=r"..\current").status_code == 404
    assert create(client, run="unknown").status_code == 404
    assert store.run_dir("current").exists()


def test_a_reviewer_sees_what_is_new_and_asks_for_a_correction(studio):
    store, client = studio
    first = ok(create(client, run="reference", title="November"))
    second = ok(create(client, title="December"))
    url = f"{BASE}/{second['id']}"
    changes = ok(client.get(url + "/changes", params={"prior": first["id"]}))
    assert (changes["prior_title"], changes["title"], changes["exceptions"]) == (
        "November",
        "December",
        0,
    )
    assert client.get(url + "/changes", params={"prior": "20991231-235959-ffff"}).status_code == 404
    decision = second["decisions"][0]["id"]
    asked = ok(
        client.post(url + "/requests", json={"by": "B. Lee", "text": "Why?", "decision": decision})
    )
    assert client.post(url + "/requests", json={"by": "", "text": "Why?"}).status_code == 422
    listed = ok(client.get(BASE + "/"))
    assert listed["waiting"] == [asked] and listed["packs"][0]["products"] == ["TERM"]
    assert ok(client.get(url))["corrections"] == [asked]
    assert ok(client.get(f"{BASE}/{first['id']}"))["corrections"] == []
    reply = {"by": "A. Actuary", "text": "Corrected.", "corrected": first["id"]}
    answered = ok(client.post(f"{BASE}/requests/{asked['id']}/answer", json=reply))
    assert answered["corrected_digest"] == first["digest"]
    assert ok(client.get(BASE + "/"))["waiting"] == []
    assert ok(client.post(url + "/verify"))["ok"]
    assert (store.home / "packs" / "review-log.json").is_file()
