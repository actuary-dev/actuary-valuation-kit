"""Run selections are validated before accepting a question and on recovery."""

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from avk_agents.agents.fixtures.world import PRODUCT, WorldGateway, run_id
from avk_agents.schemas.plan import AnswerRecord
from avk_agents.schemas.threads import ThreadRecord
from avk_agents.schemas.tools import Principal
from avk_agents.service.app import create_app
from avk_agents.service.wiring import StaticGateway
from tests.agents import support
from tests.agents.test_selection import CLOSE, NEW, OPEN, QUESTION, Book
from tests.service.test_app import app_for, decide_all, settings_for, settle


def pair(a: str = OPEN, b: str = CLOSE, **options: str) -> dict[str, str]:
    return dict(kind="run_pair", product=PRODUCT, opening_run_id=a, closing_run_id=b) | options


def turn(client: TestClient, question: str = QUESTION, **kwargs: Any) -> dict[str, Any]:
    response = client.post("/api/threads", json={"question": question, **kwargs})
    assert response.status_code == 200, response.text
    key = response.json()["thread_id"]
    return decide_all(client, key, settle(client, key))


def test_selected_older_pair_anchors_the_audited_chain(tmp_path: Path) -> None:
    world = Book()
    with TestClient(app_for(tmp_path, world)) as client:
        view = turn(
            client, support.Q1, selection=pair(measure="ul.total_reserve", basis="reserving")
        )
        assert view["summary"]["status"] == "answered"
        scope = view["scope"]
        assert set(scope["run_ids"].values()) == {OPEN, CLOSE}
        assert "latest" not in scope["interpretation"] and "selected" in scope["interpretation"]
        assert scope["period"] == ["2024-12-31", "2025-12-31"]
        answer = view["answer"]
        assert answer["extra"]["selection"]["digest"] == view["selection"]["digest"]
        assert answer["extra"]["selection"]["run_ids"] == scope["run_ids"]
        assert view["selection"]["selection"]["measure"] == "ul.total_reserve"
        cited = {r for row in answer["appendix"] for r in row["run_ids"]}
        assert cited and NEW not in cited
        assert all(world.runs[r].kind == "chain" for r in cited - {OPEN, CLOSE})
        answer["extra"].pop("selection")
        assert AnswerRecord.model_validate(answer).answer_id == answer["answer_id"]


def test_followups_recheck_only_their_own_pair(tmp_path: Path) -> None:
    world = Book()
    with TestClient(app_for(tmp_path, world)) as client:
        first = turn(client, selection=pair())
        second = turn(client, f"Explain reserves for {NEW} and {CLOSE} using existing runs")
        assert second["selection"]["source"] == "question"
        a, b = (v["summary"]["thread_id"] for v in (first, second))
        for key, expected in ((a, first), (b, second)):
            follow = turn(client, thread_id=key)
            assert follow["selection"]["digest"] == expected["selection"]["digest"]
            assert follow["answer"]["extra"]["selection"]["source"] == "thread"
            assert follow["scope"]["run_ids"] == expected["scope"]["run_ids"]
        switched = turn(client, thread_id=a, selection=pair(OPEN, NEW))
        assert set(switched["scope"]["run_ids"].values()) == {OPEN, NEW}
        assert turn(client, thread_id=b)["scope"]["run_ids"] == second["scope"]["run_ids"]
        run = world.runs[OPEN]
        world.runs[OPEN] = replace(run, ref=run.ref.model_copy(update={"config_sha256": "e" * 64}))
        response = client.post("/api/threads", json={"thread_id": a, "question": QUESTION})
        assert response.status_code == 409 and "select the runs again" in response.text.lower()


def test_workspace_thread_and_run_rejections_leave_no_trace(tmp_path: Path) -> None:
    world = Book()
    with TestClient(app_for(tmp_path / "a", world)) as first:
        workspace = first.get("/api/info").json()["workspace_id"]
    app = app_for(tmp_path / "b", world)
    with TestClient(app) as client:
        assert workspace != client.get("/api/info").json()["workspace_id"]
        cases: list[tuple[int, dict[str, Any]]] = [
            (409, {"selection": pair(workspace_id=workspace)}),
            (404, {"thread_id": "unknown"}),
            (404, {"thread_id": "unknown", "selection": pair()}),
            (422, {"selection": pair(OPEN, OPEN)}),
            (422, {"selection": pair(NEW, CLOSE)}),
            (422, {"selection": pair(OPEN, run_id("term-valuation-closing"))}),
            (422, {"selection": pair(OPEN, run_id("capital-closing"))}),
            (422, {"selection": pair(), "question": QUESTION + " " + NEW}),
        ]
        for status, fields in cases:
            response = client.post("/api/threads", json={"question": QUESTION, **fields})
            assert response.status_code == status, response.text
            if status == 409:
                assert "select the runs again" in response.text.lower()
        for update in ({"parent_run_ids": (OPEN,)}, {"status": "failed"}):
            original = world.runs[NEW]
            world.runs[NEW] = replace(original, ref=original.ref.model_copy(update=update))
            assert (
                client.post(
                    "/api/threads", json={"question": QUESTION, "selection": pair(OPEN, NEW)}
                ).status_code
                == 422
            )
        assert client.get("/api/threads").json() == []
        assert not app.state.wiring.ledger.events("unknown")


def test_hidden_and_missing_runs_are_indistinguishable(tmp_path: Path) -> None:
    settings = replace(
        settings_for(tmp_path), principal=Principal(user_id="demo", products=(PRODUCT,))
    )
    app = create_app(settings, worker=False, tools=StaticGateway(WorldGateway(Book())))
    with TestClient(app) as client:
        hidden = run_id("term-valuation-closing")
        responses = [
            client.post("/api/threads", json={"question": QUESTION, "selection": selection})
            for selection in (
                pair(product="TERM"),
                pair(OPEN, hidden),
                pair(OPEN, run_id("missing")),
            )
        ]
        assert [r.status_code for r in responses] == [403, 404, 404]
        assert responses[1].json() == responses[2].json()


@pytest.mark.parametrize("change", ["none", "gone", "fingerprint"])
def test_restart_before_scope(tmp_path: Path, change: str, monkeypatch: pytest.MonkeyPatch) -> None:
    world = Book()
    app = app_for(tmp_path, world)
    with TestClient(app) as client:
        monkeypatch.setattr(app.state.threads, "_launch", lambda *_: None)
        key = client.post(
            "/api/threads", json={"question": QUESTION, "selection": pair(OPEN, NEW)}
        ).json()["thread_id"]
        raw = app.state.threads.store.get(key).model_dump(exclude={"selection"})
        assert ThreadRecord.model_validate(raw).selection is None
    if change == "gone":
        del world.runs[NEW]
    elif change == "fingerprint":
        row = world.runs[NEW]
        world.runs[NEW] = replace(row, ref=row.ref.model_copy(update={"engine_build": "a" * 64}))
    with TestClient(app_for(tmp_path, world)) as client:
        view = settle(client, key)
        if change == "none":
            assert set(view["scope"]["run_ids"].values()) == {OPEN, NEW}
        else:
            assert view["summary"]["status"] == "insufficient_evidence"
            assert not view["evidence"] and not view["answer"]["appendix"]


def test_capital_matches_the_pair_or_asks(tmp_path: Path) -> None:
    world = Book()
    q = "Why did unit-linked capital increase?"
    with TestClient(app_for(tmp_path, world)) as client:
        missing = turn(client, q, selection=pair(CLOSE, NEW))
        assert "UNIT_LINKED:closing_capital" not in missing["scope"]["run_ids"]
        assert any("capital" in note for note in missing["scope"]["notes"])
        cap = world.runs[run_id("capital-opening")]
        other = run_id("other-capital")
        world.runs[other] = replace(cap, ref=cap.ref.model_copy(update={"run_id": other}))
        chosen = turn(client, q, selection=pair())
        assert chosen["approvals"][0]["interrupt"] == "clarify_scope"
        assert chosen["scope"]["run_ids"]["UNIT_LINKED:opening_capital"] in (other, cap.ref.run_id)


def test_product_conflict_and_clarified_thread(tmp_path: Path) -> None:
    with TestClient(app_for(tmp_path, Book())) as client:
        view = turn(client, "Why did term reserves increase? Use existing runs", selection=pair())
        assert view["approvals"][0]["interrupt"] == "clarify_scope"
        assert view["scope"]["products"] == [PRODUCT]
        chosen = turn(client)
        assert chosen["selection"]["source"] == "clarified"
        assert (
            turn(client, thread_id=chosen["summary"]["thread_id"])["selection"]["source"]
            == "thread"
        )


def test_workspace_identity_ignores_database_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from avk_agents.config import Settings
    from avk_agents.service.selection import workspace_id

    settings = settings_for(tmp_path)
    local = workspace_id(settings)
    assert local == workspace_id(settings_for(tmp_path))

    def database(user: str, book: str) -> str:
        url = f"postgresql://{user}@localhost:5432/{book}"
        return workspace_id(replace(settings, database_url=url))

    assert database("analyst", "demo") == database("reviewer", "demo")
    assert database("analyst", "demo") != database("analyst", "other")
    monkeypatch.setenv("AVK_AGENTS_WORKSPACE_ID", "invented")
    assert workspace_id(Settings.from_env(home=tmp_path)) == "invented"


def test_cli_requires_a_complete_pair(monkeypatch: pytest.MonkeyPatch) -> None:
    from avk_agents.schemas.selection import RunSelection
    from avk_agents.service import cli

    with pytest.raises(SystemExit) as exc:
        cli.main(["ask", QUESTION, "--product", PRODUCT])
    assert exc.value.code == 2
    received = []

    def capture(*args: Any) -> int:
        received.append(args[-1])
        return 0

    monkeypatch.setattr(cli, "ask", capture)
    assert (
        cli.main(["ask", QUESTION, "--product", PRODUCT, "--opening", OPEN, "--closing", CLOSE])
        == 0
    )
    assert received == [RunSelection.model_validate(pair())]


def test_question_product_can_replace_the_selection(tmp_path: Path) -> None:
    with TestClient(app_for(tmp_path, Book())) as client:
        key = client.post(
            "/api/threads",
            json={
                "question": "Explain the term reserve movement using existing runs",
                "selection": pair(),
            },
        ).json()["thread_id"]
        card = settle(client, key)["pending"][0]
        reply = {
            "interrupt_id": card["interrupt_id"],
            "decision": "choice",
            "value": {"choice": "question"},
        }
        assert client.post(f"/api/threads/{key}/resume", json=reply).status_code == 200
        view = settle(client, key)
        assert view["selection"] is None and view["scope"]["products"] == ["TERM"]
        assert not {OPEN, CLOSE}.intersection(view["scope"]["run_ids"].values())


def test_closing_rollforward_never_falls_back_to_another_date(tmp_path: Path) -> None:
    with TestClient(app_for(tmp_path, Book())) as client:
        view = turn(client, support.Q2, selection=pair(CLOSE, NEW))
        assert "UNIT_LINKED:ifrs_rollforward" not in view["scope"]["run_ids"]
        assert "UNIT_LINKED:closing_capital" not in view["scope"]["run_ids"]
        assert view["scope"]["run_ids"]["UNIT_LINKED:opening_capital"] == run_id("capital-closing")


def test_changed_selection_before_release_withholds_figures(tmp_path: Path) -> None:
    world = Book()
    with TestClient(app_for(tmp_path, world)) as client:
        key = client.post(
            "/api/threads", json={"question": QUESTION, "selection": pair(), "tags": ["external"]}
        ).json()["thread_id"]
        view = settle(client, key)
        assert view["pending"][0]["kind"] == "release_answer"
        original = world.runs[OPEN]
        world.runs[OPEN] = replace(
            original, ref=original.ref.model_copy(update={"spec_sha256": "f" * 64})
        )
        final = decide_all(client, key, view)
        assert final["summary"]["status"] == "insufficient_evidence"
        assert not final["answer"]["appendix"]
        assert "What is known" not in final["answer"]["markdown"]
