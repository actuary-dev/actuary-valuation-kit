"""Run selections are validated before accepting a question and on recovery."""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from avk_agents.agents.fixtures.world import PRODUCT, DemoWorld, WorldGateway, run_id
from avk_agents.governance.render import FORMATS, format_compatible, format_value
from avk_agents.schemas.plan import AnswerRecord
from avk_agents.schemas.provenance import EvidenceItem
from avk_agents.schemas.threads import ThreadRecord
from avk_agents.schemas.tools import Principal
from avk_agents.service.app import create_app
from avk_agents.service.wiring import StaticGateway
from tests.agents import support
from tests.agents.test_selection import CLOSE, NEW, OPEN, QUESTION, Book
from tests.service.test_app import REVIEWER, app_for, decide_all, settings_for, settle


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


def test_revoked_thread(tmp_path: Path) -> None:
    world = Book()
    with TestClient(app_for(tmp_path, world)) as client:
        view = turn(client, selection=pair())
        key = view["summary"]["thread_id"]
        eid = view["evidence"][0]["evidence_id"]
        del world.runs[OPEN]
        url = f"/api/threads/{key}"
        hidden = client.get(url).json()
        assert not hidden["evidence"] and not hidden["findings"] and not hidden["draft"]
        assert not hidden["answer"]
        assert hidden["reason"] and hidden["summary"]["question"] == QUESTION
        assert eid not in client.get(url + "/events").text
        assert eid not in client.get(url + "/events", headers={"accept": "text/event-stream"}).text
        assert client.get("/api/answers/" + view["answer"]["answer_id"]).status_code == 404
        assert client.get("/api/answers").json() == []
        assert client.get(f"/api/evidence/{eid}?thread_id={key}").status_code == 404


@pytest.mark.parametrize("explicit", [True, False])
def test_resubmitted_pair(tmp_path: Path, explicit: bool) -> None:
    world = Book()
    with TestClient(app_for(tmp_path, world)) as client:
        view = turn(client, selection=pair())
        original = world.runs[OPEN]
        world.runs[OPEN] = replace(
            original, ref=original.ref.model_copy(update={"config_sha256": "e" * 64})
        )
        fields = (
            {"selection": pair(opening_fingerprint=view["selection"]["opening"]["fingerprint"])}
            if explicit
            else {"thread_id": view["summary"]["thread_id"], "selection": pair()}
        )
        response = client.post("/api/threads", json={"question": QUESTION, **fields})
        assert response.status_code == 409 and "select the runs again" in response.text


def test_pending_release_hides_evidence(tmp_path: Path) -> None:
    app = app_for(tmp_path, Book())
    with TestClient(app) as client:
        key = client.post(
            "/api/threads", json={"question": QUESTION, "selection": pair(), "tags": ["external"]}
        ).json()["thread_id"]
        view = settle(client, key)
        assert view["pending"][0]["kind"] == "release_answer"
        eid = next(iter(app.state.wiring.ledger.items(key)))
        assert eid not in str(view) and not view["evidence"]
        assert eid not in client.get(f"/api/threads/{key}/events").text
        assert client.get(f"/api/evidence/{eid}?thread_id={key}").status_code == 404
        assert decide_all(client, key, view)["evidence"]


def test_selected_capital_fingerprint_checked_at_release(tmp_path: Path) -> None:
    world = Book()
    with TestClient(app_for(tmp_path, world)) as client:
        key = client.post(
            "/api/threads", json={"question": support.Q2, "selection": pair(), "tags": ["external"]}
        ).json()["thread_id"]
        view = settle(client, key)
        assert view["pending"][0]["kind"] == "release_answer"
        cap = run_id("capital-closing")
        original = world.runs[cap]
        world.runs[cap] = replace(
            original, ref=original.ref.model_copy(update={"engine_build": "e" * 64})
        )
        final = decide_all(client, key, view)
        assert final["summary"]["status"] == "insufficient_evidence"
        assert not final["evidence"] and not final["answer"]["appendix"]
        assert cap not in str(final)


def test_a_reviewer_sees_what_they_are_asked_to_release(tmp_path: Path) -> None:
    world = Book()
    app = app_for(tmp_path, world)
    with TestClient(app) as client:
        key = client.post(
            "/api/threads", json={"question": QUESTION, "selection": pair(), "tags": ["external"]}
        ).json()["thread_id"]
        settle(client, key)
        url = f"/api/threads/{key}"
        view = client.get(url, headers=REVIEWER).json()
        eid = view["evidence"][0]["evidence_id"]
        assert view["draft"] and view["pending"][0]["payload"]["draft"] == view["draft"]
        (card,) = client.get("/api/interrupts", headers=REVIEWER).json()
        assert card["payload"]["audit"]["verdict"] in ("pass", "qualified")
        assert client.get(f"/api/evidence/{eid}?thread_id={key}", headers=REVIEWER).is_success
        # The person who asked waits for the release, but still sees the work so far.
        waiting = client.get(url).json()
        assert not waiting["draft"] and "draft" not in waiting["pending"][0]["payload"]
        assert waiting["plan"] and waiting["scope"]["run_ids"]
        # A run that changed during the review withholds the draft from the reviewer too.
        original = world.runs[OPEN]
        world.runs[OPEN] = replace(
            original, ref=original.ref.model_copy(update={"spec_sha256": "f" * 64})
        )
        changed = client.get(url, headers=REVIEWER).json()
        assert not changed["draft"] and "draft" not in changed["pending"][0]["payload"]


def test_progress_is_reported_before_the_figures_are_released(tmp_path: Path) -> None:
    with TestClient(app_for(tmp_path, Book())) as client:
        key = client.post(
            "/api/threads", json={"question": QUESTION, "selection": pair(), "tags": ["external"]}
        ).json()["thread_id"]
        settle(client, key)
        events = client.get(f"/api/threads/{key}/events").json()
        assert events[0]["message"] == "Question received"
        started = [e for e in events if e["kind"] == "node_started"]
        assert started and all(e["payload"]["task_id"] and e["payload"]["agent"] for e in started)
        shown = {name for e in events for name in e["payload"]}
        assert not shown & {"arguments", "evidence_ids", "draft", "audit", "finding", "scope"}


def test_earlier_answers_stay_readable_until_a_run_they_cite_is_revoked(tmp_path: Path) -> None:
    world = Book()
    with TestClient(app_for(tmp_path, world)) as client:
        first = turn(client, selection=pair())
        key = first["summary"]["thread_id"]
        second = turn(client, thread_id=key, selection=pair(CLOSE, NEW))
        ids = [v["answer"]["answer_id"] for v in (first, second)]
        assert ids[0] != ids[1]
        assert {a["answer_id"] for a in client.get("/api/answers").json()} == set(ids)
        evidence = f"/api/evidence/{first['answer']['evidence_ids'][0]}?thread_id={key}"
        assert client.get(evidence).is_success
        del world.runs[OPEN]
        assert [a["answer_id"] for a in client.get("/api/answers").json()] == [ids[1]]
        assert client.get(f"/api/answers/{ids[0]}").status_code == 404
        assert client.get(evidence).status_code == 404
        assert client.get(f"/api/threads/{key}").json()["answer"]["answer_id"] == ids[1]


def test_an_answer_without_its_thread_state_needs_only_access(tmp_path: Path) -> None:
    """A copied workspace holds the released answers but not the graph's checkpoints."""
    world = Book()
    app = app_for(tmp_path, world)
    with TestClient(app) as client:
        view = turn(client, selection=pair())
        key = view["summary"]["thread_id"]
        events = client.get(f"/api/threads/{key}/events").json()
        threads = app.state.threads

        async def no_state(record: ThreadRecord) -> None:
            return None

        threads._snapshot, threads._leases = no_state, True
        assert client.get(f"/api/threads/{key}").json()["answer"] == view["answer"]
        assert client.get(f"/api/threads/{key}/events").json() == events
        threads._leases = False


def test_insufficient_answer_loses_figures_when_computed_run_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = DemoWorld()
    original_runs = set(world.runs)
    app = app_for(tmp_path, world)
    approve = support.approve_everything

    def return_for_rework(card: dict[str, Any]) -> dict[str, Any]:
        if card["kind"] == "release_answer":
            return {"decision": "return_for_rework"}
        return approve(card)

    monkeypatch.setattr(support, "approve_everything", return_for_rework)
    with TestClient(app) as client:
        app.state.threads.runtime.max_audit_replans = 0
        view = turn(client, support.Q3, tags=["external"])
        key = view["summary"]["thread_id"]
        assert view["summary"]["status"] == "insufficient_evidence"
        answer = view["answer"]
        assert not answer["appendix"]
        selected = set(answer["extra"]["selection"]["run_ids"].values())
        assert {OPEN, CLOSE} <= selected <= original_runs
        assert "### What is known" in answer["markdown"]
        known = answer["markdown"].split("### Evidence appendix")[0]
        computed_figures = [
            (run, figure)
            for raw in view["evidence"]
            if (item := EvidenceItem.model_validate(raw)).shape == "scalar"
            and item.value is not None
            for run in item.provenance.run_ids
            if run not in original_runs
            for base in FORMATS
            for fmt in (base, f"{base}:abs")
            if format_compatible(item.unit, fmt)
            if (figure := format_value(item, fmt, precision=2)) in known
        ]
        assert computed_figures, known
        run, figure = max(computed_figures, key=lambda source: len(source[1]))
        assert run in answer["extra"]["figure_run_ids"]
        path = f"/api/answers/{answer['answer_id']}"
        assert client.get(path).json() == answer

        async def no_state(record: ThreadRecord) -> None:
            return None

        with monkeypatch.context() as copied:
            copied.setattr(app.state.threads, "_snapshot", no_state)
            copied.setattr(app.state.threads, "_leases", True)
            assert figure in client.get(f"/api/threads/{key}").json()["answer"]["markdown"]
            del world.runs[run]
            assert client.get(path).status_code == 404
            assert client.get("/api/answers").json() == []
            assert figure not in client.get(f"/api/threads/{key}").text


@pytest.mark.parametrize("with_figure", [False, True])
def test_legacy_insufficient_answer_requires_traceable_figures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, with_figure: bool
) -> None:
    app = app_for(tmp_path, Book())
    now = datetime.now(UTC)
    owner = app.state.wiring.settings.principal
    markdown = "**Insufficient evidence.** IFRS 17 evidence is unavailable as of 2025-12-31."
    if with_figure:
        markdown += "\n\n### What is known\n\nThe sensitivity moved by 4,321.00."
    answer = AnswerRecord(
        answer_id="legacy-answer",
        thread_id="legacy-thread",
        question=support.Q3,
        user_id=owner.user_id,
        status="insufficient_evidence",
        verdict=None,
        markdown=markdown,
        draft_sha256="",
        evidence_ids=(),
        appendix=(),
        citations=(),
        approvals=(),
        audit=None,
        created_at=now,
        extra={"selection": {"run_ids": {"opening": OPEN, "closing": CLOSE}}},
    )
    with TestClient(app) as client:
        threads = app.state.threads
        threads.store.put(
            ThreadRecord(
                thread_id=answer.thread_id,
                question=answer.question,
                status=answer.status,
                owner=owner,
                created_at=now,
                updated_at=now,
            )
        )
        app.state.wiring.ledger.record_answer(answer)
        monkeypatch.setattr(threads, "_leases", True)
        detail = client.get(f"/api/answers/{answer.answer_id}")
        listed = client.get("/api/answers").json()
        view = client.get(f"/api/threads/{answer.thread_id}").json()
        if with_figure:
            assert detail.status_code == 404 and listed == []
            assert "4,321.00" not in view["answer"]["markdown"]
        else:
            assert detail.status_code == 200 and listed == [detail.json()]
            assert view["answer"]["markdown"] == markdown
