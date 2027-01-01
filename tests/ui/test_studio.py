"""Valuation Studio: the product catalogue, run composition and the server's run and audit
flows on an invented demonstration book."""

import io
import json
import math
import re
import time
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import polars as pl
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from avk import api  # noqa: E402
from avk.runs.workbench import table_category  # noqa: E402
from avk.ui.studio import estimates  # noqa: E402
from avk.ui.studio.compose import ComposeError, Setup, TableEdit, compose, full_paths  # noqa: E402
from avk.ui.studio.server import create_app  # noqa: E402
from avk.ui.studio.store import Store  # noqa: E402

pytestmark = pytest.mark.ui

BOOK_SIZE = 40


@pytest.fixture(scope="module")
def book(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("studio-term")
    api.generate_demo(folder, "TERM", BOOK_SIZE, 209)
    return folder


@pytest.fixture(scope="module")
def client(book: Path, tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestClient]:
    home = tmp_path_factory.mktemp("studio-home")
    with TestClient(create_app(home)) as client:
        response = client.post("/api/workspaces", json={"name": "Term demo", "folder": str(book)})
        assert response.status_code == 200, response.text
        yield client


def _wait(client: TestClient, job_id: str, limit: float = 300.0) -> dict[str, Any]:
    started = time.monotonic()
    while time.monotonic() - started < limit:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] not in ("queued", "running"):
            return job
        time.sleep(0.5)
    raise AssertionError(f"job {job_id} did not finish in {limit} s")


def test_catalog_describes_every_family() -> None:
    products = {info.code: info for info in api.catalog()}
    assert {"TERM", "UNIT_LINKED", "PARTICIPATING"} <= set(products)
    for info in products.values():
        assert info.outputs, info.code
        assert info.headline_step >= 0
    for code in ("UNIT_LINKED", "PARTICIPATING"):
        assert any(table.fields for table in products[code].tables), code
    assert table_category("lapse_rates_term") == "Persistency"
    assert table_category("policies_term") == "Model points"
    assert table_category("something_new") == "Other"


def test_describe_run_and_read_input(book: Path) -> None:
    description = api.describe_run(book / "valuation.json")
    assert description.products == ("TERM",)
    names = {item.name: item for item in description.inputs}
    assert names["policies_term"].category == "Model points"
    assert names["policies_term"].exists
    parameters = api.read_input(book / "valuation.json", "product_parameters")
    assert {"product", "parameter", "value"} <= set(parameters.columns)
    policies = api.read_input(book / "valuation.json", "policies_term")
    assert policies.height == BOOK_SIZE


def test_compose_writes_an_ordinary_run_file(book: Path, tmp_path: Path) -> None:
    store = Store(tmp_path / "home")
    workspace = store.add_workspace("Term", book)
    lapses = api.read_input(book / "valuation.json", "lapse_rates_term")
    numeric = [c for c, t in lapses.schema.items() if t.is_float()]
    scaled = lapses.with_columns(pl.col(numeric[0]) * 1.1)
    edit = TableEdit(columns=scaled.columns, rows=[list(row) for row in scaled.rows()])
    policies = api.read_input(book / "valuation.json", "policies_term")
    chosen = [str(value) for value in policies["Policy Number"].head(3)]
    setup = Setup(
        workspace=workspace.id,
        run_file="valuation.json",
        settings={"Run_Type": "Valuation"},
        parameters={"TERM": {"Inflation": 0.031}},
        tables={"lapse_rates_term": edit},
        policies=chosen,
    )
    run_dir = tmp_path / "run"
    data, changes = compose(store, setup, run_dir)
    replace = data["Inputs"]["Replace"]
    assert {"lapse_rates_term", "product_parameters", "policies_term"} <= set(replace)
    assert data["Output_path"] == str(run_dir / "output")
    kinds = {(change["kind"], change["name"]) for change in changes}
    assert ("table", "lapse_rates_term") in kinds
    assert ("parameter", "TERM.Inflation") in kinds
    assert ("policies", "policies_term") in kinds
    assert json.loads((run_dir / "changes.json").read_text(encoding="utf-8")) == changes
    composed = api.read_input(run_dir / "run.json", "policies_term")
    assert sorted(composed["Policy Number"].cast(pl.String).to_list()) == sorted(chosen)
    stored = api.read_input(run_dir / "run.json", "product_parameters")
    inflation = stored.filter((pl.col("product") == "TERM") & (pl.col("parameter") == "Inflation"))
    assert inflation["value"].to_list() == [0.031]

    with pytest.raises(ComposeError, match="The studio sets"):
        compose(store, setup.model_copy(update={"settings": {"Output_path": "x"}}), tmp_path / "a")
    with pytest.raises(ComposeError, match="has no input named"):
        compose(
            store,
            setup.model_copy(update={"tables": {"nope": TableEdit(columns=[], rows=[])}}),
            tmp_path / "b",
        )
    with pytest.raises(ComposeError, match="None of the selected"):
        compose(store, setup.model_copy(update={"policies": ["NOT-A-POLICY"]}), tmp_path / "c")
    with pytest.raises(ComposeError, match="not a run file"):
        compose(store, setup.model_copy(update={"run_file": "../x.json"}), tmp_path / "d")


def test_reserve_setup(client: TestClient, book: Path) -> None:
    answer = client.get("/api/capabilities").json()
    rows = answer["capabilities"]
    assert "No currency conversion is performed." in answer["limits"]["TERM"]

    def support(product: str, mode: str) -> set[bool | None]:
        return {r["supported"] for r in rows if (r["product"], r["run_mode"]) == (product, mode)}

    assert True in support("TERM", "SolvencyII")
    assert support("US_TERM", "SolvencyII") == {False}
    assert True in support("US_TERM", "USReserves")
    assert True in support("US_FIXED_ANNUITY", "USAnnuityReserves")
    assert support("TERM", "USAnnuityReserves") == {False}
    curve = book / "basis" / "rates.xlsx"
    curve.touch()
    described = client.get("/api/workspaces/term-demo/describe?file=valuation.json").json()
    assert "basis/rates.xlsx" in described["setting_files"]
    assert "valuation.json" not in described["setting_files"]
    settings = {"Solvency_II": {"Curve": {"Path": "basis/rates.xlsx"}}}
    resolved = full_paths(settings, book / "valuation.json")
    assert Path(resolved["Solvency_II"]["Curve"]["Path"]) == curve


def test_catalogue_and_workspace_endpoints(client: TestClient) -> None:
    health = client.get("/api/health").json()
    assert "TERM" in health["demo_products"]
    codes = {item["code"] for item in client.get("/api/catalog").json()["products"]}
    assert {"TERM", "UNIT_LINKED", "PARTICIPATING"} <= codes
    files = client.get("/api/workspaces/term-demo/runfiles").json()["run_files"]
    types = {item["file"]: item["run_type"] for item in files}
    assert types["valuation.json"] == "Valuation"
    assert "StressCapital" in types.values()
    assert "IFRS17" in types.values()
    described = client.get(
        "/api/workspaces/term-demo/describe", params={"file": "valuation.json"}
    ).json()
    assert described["products"] == ["TERM"]
    page = client.get(
        "/api/workspaces/term-demo/table",
        params={"file": "valuation.json", "name": "policies_term", "limit": 5},
    ).json()
    assert page["total"] == BOOK_SIZE
    assert len(page["rows"]) == 5
    assert page["editable"]
    missing = client.get(
        "/api/workspaces/term-demo/table", params={"file": "valuation.json", "name": "nope"}
    )
    assert missing.status_code == 404
    escaped = client.get("/api/workspaces/term-demo/describe", params={"file": "../x.json"})
    assert escaped.status_code == 422


def test_unchanged_run_matches_the_engine(client: TestClient, book: Path, tmp_path: Path) -> None:
    started = client.post(
        "/api/runs", json={"setup": {"workspace": "term-demo", "run_file": "valuation.json"}}
    )
    assert started.status_code == 200, started.text
    run_id = started.json()["run"]["id"]
    job = _wait(client, started.json()["job"]["id"])
    assert job["status"] == "completed", job.get("result")
    detail = client.get(f"/api/runs/{run_id}").json()
    assert detail["run"]["status"] == "completed"
    assert detail["run"]["label"] == "Valuation Term, 31 Dec 2025"
    assert detail["changes"] == []
    assert detail["headline"] and detail["headline"][0]["product"] == "TERM"
    direct = tmp_path / "direct"
    api.run(book / "valuation.json", output=direct)
    studio_output = Path(detail["run_file"]["Output_path"])
    for name in ("TERM_Base_aggregate_output.csv", "TERM_Base_seriatim_output.csv"):
        assert (studio_output / name).read_bytes() == (direct / name).read_bytes(), name
    # The same figures as one Excel workbook, with a sheet for each table.
    export = client.get(f"/api/runs/{run_id}/workbook")
    assert export.status_code == 200, export.text
    with zipfile.ZipFile(io.BytesIO(export.content)) as parts:
        contents = parts.read("xl/workbook.xml").decode()
        summary = parts.read("xl/worksheets/sheet1.xml").decode()
        assert len(re.findall("<row ", parts.read("xl/worksheets/sheet3.xml").decode())) == (
            BOOK_SIZE + 2
        )
    assert re.findall('<sheet name="([^"]+)"', contents) == [
        "Results",
        "Term Base by month",
        "Term Base by policy",
    ]
    written = {float(value) for value in re.findall("<c[^>]*><v>([^<]+)</v>", summary)}
    for value in detail["headline"][0]["values"].values():
        assert any(math.isclose(value, cell, rel_tol=1e-14) for cell in written)


def test_edited_run_and_audit_workbook(client: TestClient) -> None:
    setup = {
        "workspace": "term-demo",
        "run_file": "valuation.json",
        "label": "studio test",
        "parameters": {"TERM": {"Inflation": 0.03}},
        "policies": ["DEMO1", "DEMO2", "DEMO3", "DEMO4"],
    }
    started = client.post("/api/runs", json={"setup": setup})
    assert started.status_code == 200, started.text
    run_id = started.json()["run"]["id"]
    ran = _wait(client, started.json()["job"]["id"])
    assert ran["status"] == "completed", ran.get("result") or ran.get("error")
    detail = client.get(f"/api/runs/{run_id}").json()
    assert {change["kind"] for change in detail["changes"]} == {"parameter", "policies"}
    assert detail["run"]["policies"] == 4
    seriatim = next(f for f in detail["files"] if f["kind"] == "seriatim")
    table = client.get(
        f"/api/runs/{run_id}/output", params={"path": seriatim["path"], "limit": 10}
    ).json()
    assert table["total"] > 0
    traversal = client.get(f"/api/runs/{run_id}/output", params={"path": "../run.json"})
    assert traversal.status_code == 404

    rejected = client.post(f"/api/runs/{run_id}/audit", json={"first": 51})
    assert rejected.status_code == 422
    queued = client.post(f"/api/runs/{run_id}/audit", json={"policies": ["DEMO2", "DEMO4"]})
    assert queued.status_code == 200, queued.text
    job = _wait(client, queued.json()["job"]["id"])
    assert job["status"] == "completed", job.get("result")
    result = job["result"]
    assert result["ok"]
    assert result["tested"] == ["DEMO2", "DEMO4"]
    assert result["reconciled_with"]
    assert result["verification"]["ok"]
    assert result["formulas"] > 0
    audits = client.get(f"/api/runs/{run_id}").json()["audits"]
    assert audits[0]["status"] == "completed"
    download = client.get(f"/api/runs/{run_id}/download", params={"path": audits[0]["file"]})
    assert download.status_code == 200
    assert download.content[:2] == b"PK"


def test_stress_capital_audit_uses_the_valuation_basis(client: TestClient) -> None:
    started = client.post(
        "/api/runs",
        json={
            "setup": {
                "workspace": "term-demo",
                "run_file": "capital.json",
                "policies": ["DEMO1", "DEMO2"],
            }
        },
    )
    assert started.status_code == 200, started.text
    run_id = started.json()["run"]["id"]
    ran = _wait(client, started.json()["job"]["id"])
    assert ran["status"] == "completed", ran.get("result") or ran.get("error")
    detail = client.get(f"/api/runs/{run_id}").json()
    assert "TOTAL_CAPITAL" in detail["headline"][0]["values"]
    queued = client.post(f"/api/runs/{run_id}/audit", json={"first": 1})
    job = _wait(client, queued.json()["job"]["id"])
    assert job["status"] == "completed", job.get("result")
    assert job["result"]["reconciled_with"] is None
    assert job["result"]["verification"]["ok"]
    assert "valuation basis" in client.get(f"/api/runs/{run_id}").json()["audits"][0]["note"]


def test_estimate_values_a_few_policies_and_keeps_no_run(
    client: TestClient, book: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = {"Name": "Deaths 10 percent higher", "Shocks": {"mortality": {"Multiplicative": 1.1}}}
    setup = {"workspace": "term-demo", "run_file": "valuation.json"}
    runs = []
    for settings in ({}, {"Cases": [case]}):
        started = client.post("/api/runs", json={"setup": {**setup, "settings": settings}}).json()
        assert _wait(client, started["job"]["id"])["status"] == "completed"
        runs.append(started["run"]["id"])
    before = len(client.get("/api/runs").json()["runs"])

    # A book this small is valued whole, so the estimate is what the full run finds.
    found = client.post(f"/api/runs/{runs[0]}/estimate", json={"case": case})
    assert found.status_code == 200, found.text
    assert found.json()["policies"] == {"TERM": [BOOK_SIZE, BOOK_SIZE]}
    full = client.get(f"/api/runs/{runs[1]}").json()["headline"]
    values = {item["case"]: item["values"] for item in found.json()["headline"]}
    assert values == {item["case"]: item["values"] for item in full}
    assert values["Base"] != values[case["Name"]]

    monkeypatch.setattr(estimates, "MOST_POLICIES", 10)
    drawn = client.post(f"/api/runs/{runs[1]}/estimate", json={"case": case}).json()
    assert drawn["policies"] == {"TERM": [10, BOOK_SIZE]}
    assert len(client.get("/api/runs").json()["runs"]) == before

    wrong = {"Name": "x", "Shocks": {"weather": {"Multiplicative": 2}}}
    refused = client.post(f"/api/runs/{runs[0]}/estimate", json={"case": wrong})
    assert refused.status_code == 422 and "unknown shock weather" in refused.json()["detail"]
