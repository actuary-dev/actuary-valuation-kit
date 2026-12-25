"""A reserving basis asked for in the chat: approved, built without a model, and shown beside the
bases that the product has."""

from pathlib import Path
from typing import Any

import pytest
from avk import api
from fastapi.testclient import TestClient

from avk_agents.builder import engine
from avk_agents.builder.builds import Builds
from avk_agents.builder.described import BasisArgs, as_toml

from .test_builds import Checks
from .test_chat import App, Chat, of, opened, said

Json = dict[str, Any]
GROSS: Json = {
    "product": "TERM",
    "name": "Gross premium reserve",
    "key": "gpr",
    "method": "gross premium",
    "curve": "vroi",
    "interest_margin": -0.5,
    "mortality_margin": 20,
    "lapse_margin": -20,
    "expense_margin": 10,
}
ANNUITY: Json = {
    "product": "IMMEDIATE_ANNUITY",
    "name": "Annuity reserve",
    "key": "stat",
    "method": "gross premium",
    "interest_rate": 3,
    "mortality_margin": -20,
}


@pytest.fixture(autouse=True)
def own_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AVK_EXTENSIONS_FILE", str(tmp_path / "enabled.json"))
    monkeypatch.delenv("AVK_BUILDER", raising=False)


def test_a_basis_is_proposed_changed_and_built_without_a_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(engine, "check_package", Checks())
    with opened(tmp_path, Chat(("propose_basis", GROSS)), None) as client:
        app = App(client)
        [proposal] = of(app.say("Add a gross premium reserve with 20% on deaths"), "proposal")
        assert client.get("/api/assistant/builds").json()["builds"] == []
        shown = {item["path"]: item["after"] for item in proposal["changes"]}
        assert shown["mortality_margin"] == 20 and shown["interest_margin"] == -0.5
        assert shown["expense_inflation"] == 0  # a usual value is shown too
        assert "lapses, expenses and commission" in proposal["summary"]
        changes = [{"path": "mortality_margin", "label": "Deaths", "after": "25"}]
        [again] = of(app.decide(proposal, "edit", changes=changes), "proposal")
        done = app.decide(again, "approve")
        assert "press Use this product" in said(done)
        [build] = client.get("/api/assistant/builds").json()["builds"]
        assert (build["title"], build["enabled"]) == (
            "Term assurance with gross premium reserve",
            False,
        )
        path = f"/api/assistant/builds/{build['build_id']}"
        held = client.get(path).json()
        assert held["model"] == "" and "- Added to the death rates, %: 25" in held["report_md"]
        assert "gpr_basis.py" in client.get(f"{path}/diff").json()["diff"]
        assert client.post(f"{path}/revise", json={"text": "30%"}).status_code == 409


@pytest.mark.parametrize(
    ("change", "told"),
    [
        ({"floor": "surrender value"}, "no surrender value"),
        ({"interest_rate": 3}, "either rate or curve"),
        ({"method": "net premium"}, "level"),
        ({"zillmer_rate": 2}, "Zillmer"),
        ({"key": "G P R"}, "key must be"),
    ],
)
def test_settings_that_do_not_fit_are_told_before_anything_is_built(
    change: Json, told: str, tmp_path: Path
) -> None:
    with opened(tmp_path, Chat(("propose_basis", GROSS | change), "Sorry."), None) as client:
        app = App(client)
        events = app.say("Add a basis")
        assert not of(events, "proposal")
        assert told in str(of(events, "tool"))


def test_an_annuity_gets_a_basis_that_cannot_be_the_reserve_held(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(engine, "check_package", Checks())
    monkeypatch.setattr(engine, "require_proof", lambda _: {"changed": []})
    hold = ("propose_held_basis", {"product": "ANNUITY_STAT"})
    with opened(tmp_path, Chat(("propose_basis", ANNUITY), hold, "It cannot."), None) as client:
        app = App(client)
        [proposal] = of(app.say("Add a reserve to the annuity"), "proposal")
        assert "the guarantee lasts, with the expense" in proposal["summary"]
        assert "lapse_margin" not in {item["path"] for item in proposal["changes"]}
        app.decide(proposal, "approve")
        [build] = client.get("/api/assistant/builds").json()["builds"]
        assert build["title"] == "Immediate annuity with annuity reserve"
        client.post(f"/api/assistant/builds/{build['build_id']}/enable", json={}).raise_for_status()
        events = app.say("Make it the reserve held")
        assert not of(events, "proposal") and "no other result" in str(of(events, "tool"))


def test_the_reserve_held_changes_only_after_its_own_approval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(engine, "check_package", Checks())
    monkeypatch.setattr(engine, "require_proof", lambda _: {"changed": []})
    hold = ("propose_held_basis", {"product": "TERM_GPR"})
    wanted = GROSS | {"reinsurance": True, "capital": True}
    chat = Chat(("propose_basis", wanted), hold, "Use it first.", hold)
    with opened(tmp_path, chat, None) as client:
        app = App(client)
        [first] = of(app.say("Add a gross premium reserve after reinsurance"), "proposal")
        assert "It is after reinsurance" in first["summary"]
        assert "capital it would require" in first["summary"]
        app.decide(first, "approve")
        assert not of(app.say("Make it the reserve held"), "proposal")  # it is not in use yet
        [build] = client.get("/api/assistant/builds").json()["builds"]
        client.post(f"/api/assistant/builds/{build['build_id']}/enable", json={}).raise_for_status()
        events = app.say("Make it the reserve held")
        [table], [proposal] = of(events, "card"), of(events, "proposal")
        names = [row["name"] for row in table["data"]["rows"]]
        assert "MCEV_BEL_BE" in names  # the cover ceded follows the reserve held
        runs = [row["run"] for row in table["data"]["rows"]]
        told = f"{runs.count('Every run')} results of term assurance move in a valuation, "
        told += f"{runs.count('IFRS 17')} in IFRS 17 and {runs.count('Stress capital')} in Stress"
        assert proposal["summary"].startswith(told)
        assert len(client.get("/api/assistant/builds").json()["builds"]) == 1
        assert "press Use this product" in said(app.decide(proposal, "approve"))
        held, usual = client.get("/api/assistant/builds").json()["builds"]
        assert (held["enabled"], usual["enabled"]) == (False, True)
        assert held["title"] == "Term assurance with gross premium reserve as the reserve held"


def test_a_result_that_was_not_in_the_list_stops_the_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checked = Checks()

    def moved(*args: Any, **given: Any) -> engine.Report:
        report = checked(*args, **given)
        report.changed = [{"column": "MCEV_BEL_BE", "sum_of_changes": 1.0}]
        return report

    monkeypatch.setattr(engine, "check_package", moved)
    builds = Builds(tmp_path)
    text = "held = true\n" + as_toml(BasisArgs.model_validate(GROSS))
    made = builds.describe("TERM", "Gross", "", text, moves=("CASHFLOWS_BE_RESERVES_BE",))
    builds.wait()
    shown = builds.shown(made)
    assert shown["status"] == "stopped" and "not in the list" in shown["detail"]


def test_a_failed_check_leaves_nothing_to_enable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(engine, "check_package", Checks("one figure differs"))
    builds = Builds(tmp_path)
    made = builds.describe("TERM", "Gross", "", as_toml(BasisArgs.model_validate(GROSS)))
    builds.wait()
    shown = builds.shown(made)
    assert shown["status"] == "stopped" and "one figure differs" in shown["detail"]


@pytest.mark.engine
@pytest.mark.parametrize(("wanted", "code"), [(GROSS, "TERM_GPR"), (ANNUITY, "ANNUITY_STAT")])
def test_the_basis_stands_beside_the_others_on_the_persons_own_book(
    wanted: Json, code: str, tmp_path: Path
) -> None:
    ask = ("compare_bases", {"product": code})
    base = wanted["product"]
    demo: list[Any] = [("propose_demo", {"product": base, "policies": 40}), "Ready."]
    offered = base in api.demo_products()  # the app makes no demo book of an annuity
    chat = Chat(
        *(demo if offered else []),
        ("propose_basis", wanted),
        ask,
        "There they are.",
        ask,
        "The same.",
    )
    with opened(tmp_path, chat, None) as client:
        app = App(client)
        if offered:
            app.decide(of(app.say("Make a demo book"), "proposal")[0], "approve")
        else:
            api.generate_demo(tmp_path / "book", base, 40)
            body = {"name": "My annuities", "folder": str(tmp_path / "book")}
            client.post("/api/workspaces", json=body).raise_for_status()
        [own] = client.get("/api/workspaces").json()["workspaces"]
        app.decide(of(app.say("Add a gross premium reserve"), "proposal")[0], "approve")
        [build] = client.get("/api/assistant/builds").json()["builds"]
        assert build["status"] == "ready", build["detail"]
        client.post(f"/api/assistant/builds/{build['build_id']}/enable", json={}).raise_for_status()
        before = _files(client, own)
        [proposal] = of(app.say("Show the bases on my book"), "proposal")
        assert own["name"] in proposal["title"] and proposal["estimate"]["policies"] == 40
        done = app.decide(proposal, "approve")
        [table, chart] = of(done, "card")
        rows = {row["basis"]: row for row in table["data"]["rows"]}
        assert list(rows) == [wanted["name"], "Reserve held", "Best estimate liability"]
        assert len({row["m12"] for row in rows.values()}) == 3
        assert all(line["values"] for line in chart["data"]["lines"])
        assert _files(client, own) == before
        # The newest first: a demo book was valued once when it was made, then on the bases.
        [run, *earlier] = client.get("/api/runs").json()["runs"]
        assert [item["products"] for item in earlier] == [[base]] * offered
        assert (run["workspace"], run["products"]) == (own["id"], [code])
        again = app.say("Show them again")  # the finished run is read, nothing new is proposed
        assert not of(again, "proposal") and of(again, "card")[0]["data"] == table["data"]


def _files(client: TestClient, book: Json) -> dict[str, bytes]:
    listed = client.get("/api/workspaces").json()["workspaces"]
    folder = Path(next(item["folder"] for item in listed if item["id"] == book["id"]))
    return {p.name: p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.mark.engine
def test_the_basis_as_the_reserve_held_moves_what_was_listed(tmp_path: Path) -> None:
    wanted = GROSS | {"reinsurance": True, "capital": True}
    text = "held = true\n" + as_toml(BasisArgs.model_validate(wanted))
    moves = engine.results_that_move("TERM")
    builds = Builds(tmp_path)
    made = builds.describe("TERM", "Gross as the reserve held", "", text, moves=moves)
    builds.wait()
    shown = builds.shown(made)
    assert shown["status"] == "ready", shown["detail"]
    assert f"so {len(moves)} results move" in shown["report_md"]
