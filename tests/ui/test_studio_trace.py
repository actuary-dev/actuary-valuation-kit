"""The Studio endpoint that traces one amount of a completed run."""

import json
import shutil

import polars as pl
import pytest
from fastapi.testclient import TestClient

from avk import api
from avk.ui.studio.compose import Setup, compose
from avk.ui.studio.movers import by_policy, heaviest
from avk.ui.studio.server import create_app
from avk.ui.studio.store import RunMeta, Store, now

FLOW = "CASHFLOWS_NET_CASHFLOWS_RESERVING"


@pytest.fixture(scope="module")
def finished(tmp_path_factory):
    root = tmp_path_factory.mktemp("trace-run")
    store = Store(root / "home")
    run_file = api.generate_demo(root / "book", "TERM", 3, 209)
    settings = json.loads(run_file.read_text())
    settings |= {"Output_seriatim_cf_flag": 1, "Projection_Term": 2}
    run_file.write_text(json.dumps(settings))
    workspace = store.add_workspace("Term book", run_file.parent)
    run_id, folder = store.new_run_dir()
    compose(store, Setup(workspace=workspace.id, run_file=run_file.name), folder)
    api.run_config(folder / "run.json")
    facts = {"label": "Year end", "workspace": workspace.id, "run_file": run_file.name}
    facts |= {"created": now(), "run_type": "Valuation", "products": ["TERM"], "changes": 0}
    return folder, RunMeta(id=run_id, valuation_date="2025-12-31", status="completed", **facts)


@pytest.fixture
def studio(finished, tmp_path):
    folder, meta = finished
    store = Store(tmp_path / "home")
    shutil.copytree(folder, store.home / "runs" / meta.id)
    store.save_meta(meta)
    with TestClient(create_app(store.home)) as client:
        yield client, store, f"/api/runs/{meta.id}/trace"


def test_an_amount_is_traced_without_a_local_path(studio):
    client, store, url = studio
    answer = client.get(url, params={"product": "TERM", "measure": FLOW, "top": 2})
    assert answer.status_code == 200
    body = answer.json()
    file = next(store.home.rglob("TERM_Base_aggregate_output.csv"))
    expected = pl.read_csv(file, infer_schema_length=None).filter(Projection_Step=1)[FLOW].item()
    assert body["amount"] == expected
    assert body["evidence"]["policies"] == 3 and len(body["evidence"]["rows"]) == 2
    assert body["evidence"]["unresolved"] == pytest.approx(0, abs=1e-9)
    assert body["terms_gap"] == pytest.approx(0, abs=1e-9)
    assert body["replica"]["run_file"] == "run.json"
    assert store.home.parent.name not in answer.text and ":\\\\" not in answer.text


@pytest.mark.parametrize(
    ("asked", "status", "text"),
    [
        ({"measure": "nothing"}, 422, "TERM has no output NOTHING"),
        ({"case": "up"}, 422, "no case 'up'"),
        ({"step": 99}, 422, "outside the projection"),
        ({"top": 1000}, 422, ""),
    ],
)
def test_a_refusal_says_why(studio, asked, status, text):
    client, _, url = studio
    answer = client.get(url, params={"product": "TERM", "measure": FLOW} | asked)
    assert answer.status_code == status and text in answer.text


def test_only_a_known_completed_run_is_traced(studio):
    client, store, url = studio
    asked = {"product": "TERM", "measure": FLOW}
    assert client.get("/api/runs/20260101-000000-abcd/trace", params=asked).status_code == 404
    store.update_meta(url.split("/")[3], status="failed")
    assert client.get(url, params=asked).status_code == 409


def test_the_studio_setting_hides_policies_whatever_is_asked(studio, monkeypatch):
    _, store, url = studio
    monkeypatch.setenv("AVK_OPERATOR_VISIBILITY", "aggregate")
    asked = {"product": "TERM", "measure": FLOW, "visibility": "policy"}
    with TestClient(create_app(store.home)) as client:
        body = client.get(url, params=asked).json()
        assert body["evidence"]["rows"] == [] and body["evidence"]["policies"] == 3
        assert client.get(url, params=asked | {"policy": "1"}).status_code == 422


def test_the_policies_that_weigh_most(studio, monkeypatch):
    client, store, url = studio
    url = url.replace("/trace", "/weights")
    asked = {"product": "TERM", "measure": "MCEV_BEL_BE", "step": 1, "top": 2}
    body = client.get(url, params=asked).json()
    assert body["policies"] == 3 and len(body["rows"]) == 2
    assert body["total"] == pytest.approx(body["other"] + sum(r["value"] for r in body["rows"]))
    # A run against itself: every policy is there, and none has changed.
    same = client.get(url, params=asked | {"other": url.split("/")[3]}).json()
    assert same["policies"] == 3 and same["total"] == 0
    ratio = client.get(url, params=asked | {"measure": "CASHFLOWS_GROSS_RESERVE_PP_RESERVING"})
    assert "per policy or a ratio" in ratio.json()["reason"]
    monkeypatch.setenv("AVK_OPERATOR_VISIBILITY", "aggregate")
    with TestClient(create_app(store.home)) as closed:
        assert "not shown" in closed.get(url, params=asked).json()["reason"]


def test_a_stress_run_uses_the_policy_values_it_wrote(tmp_path):
    output = tmp_path / "output"
    output.mkdir()
    (output / "TERM_StressCapital_aggregate_output.csv").write_text(
        "Projection_Step,CAPITAL_MORTALITY,TOTAL_CAPITAL\n0,1,1\n1,30.5,40\n"
    )
    (output / "TERM_StressCapital_seriatim_output.csv").write_text(
        "Policy_Number,CAPITAL_MORTALITY\n007,10.5\n008,20\n"
    )
    file = by_policy(tmp_path, "TERM", "StressCapital", "CAPITAL_MORTALITY", 1)
    assert heaviest(file, "CAPITAL_MORTALITY", 1)["rows"] == [{"id": "008", "value": 20.0}]
    with pytest.raises(ValueError, match="Press one of the stresses"):
        by_policy(tmp_path, "TERM", "StressCapital", "TOTAL_CAPITAL", 1)
