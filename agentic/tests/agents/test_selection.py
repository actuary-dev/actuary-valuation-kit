"""Scope decisions use the official runs visible at the time of the decision."""

import asyncio
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

from avk_agents.agents.fixtures.world import PRODUCT, DemoWorld, WorldGateway, run_id
from avk_agents.agents.gateway import FastMCPGateway, ToolCallFailed
from avk_agents.agents.nodes.scope import _digest, read_runs, selection_holds
from avk_agents.catalog.run_store import RunStore
from avk_agents.config import Settings
from avk_agents.mcp_servers.actuarial_data.server import build_server
from avk_agents.mcp_servers.actuarial_data.service import ActuarialDataService
from avk_agents.schemas.decisions import RunStanding
from avk_agents.schemas.provenance import SavedRunRef
from avk_agents.schemas.tools import Principal, TemplateRef, ToolError
from tests.agents import support

OPEN, CLOSE, NEW = (run_id(f"valuation-{side}") for side in ("opening", "closing", "new"))
QUESTION = "Why did unit-linked reserves increase? Use existing runs only."


class Book(DemoWorld):
    """Register additional invented valuations as template sources."""

    def __post_init__(self) -> None:
        super().__post_init__()
        self.add(NEW, date(2026, 6, 30))

    def add(self, key: str, when: date) -> None:
        original = self.runs[CLOSE]
        self.runs[key] = replace(
            original,
            name=key,
            ref=original.ref.model_copy(update={"valuation_date": when, "run_id": key}),
        )

    def list_templates(self, product: str) -> list[TemplateRef]:
        templates = super().list_templates(product)
        if product == PRODUCT:
            for key, run in self.runs.items():
                if (
                    key not in (OPEN, CLOSE)
                    and run.kind == "valuation"
                    and run.ref.products == (PRODUCT,)
                ):
                    templates.append(
                        templates[0].model_copy(
                            update={
                                "source_run_id": key,
                                "template_id": f"ul-{key}@v",
                                "valuation_date": run.ref.valuation_date,
                            }
                        )
                    )
        return templates


def test_single_pair_and_explicit_latest(tmp_path: Path) -> None:
    for world, question, expected in (
        (DemoWorld(), QUESTION, {OPEN, CLOSE}),
        (Book(), support.Q1, {CLOSE, NEW}),
    ):
        rt = support.runtime(tmp_path, WorldGateway(world))
        result = asyncio.run(support.ask(rt, question))
        assert not any(c["kind"] == "clarify_scope" for c in result.interrupts)
        assert set(result.state["scope"]["run_ids"].values()) == expected
        assert rt.ledger.answers("thread-1")[0].extra["selection"]["source"] == "latest"


def test_research_is_skipped_automatically_and_can_be_selected(tmp_path: Path) -> None:
    from langgraph.runtime import Runtime

    from avk_agents.agents.nodes.scope import scope_resolver
    from avk_agents.agents.selection import bind
    from avk_agents.agents.state import AnalysisState
    from avk_agents.schemas.selection import RunSelection

    class Research(Book):
        def list_templates(self, product: str) -> list[TemplateRef]:
            return [t for t in super().list_templates(product) if t.source_run_id != NEW]

        def get_run_standing(self, run_ids: list[str]) -> dict[str, RunStanding]:
            return {
                key: RunStanding(standing="research" if key == NEW else "official")
                for key in run_ids
            }

    world = Research()
    rt = support.runtime(tmp_path, WorldGateway(world))
    state: AnalysisState = {
        "thread_id": "standing",
        "question": support.Q1,
        "scope": {"family": "movement_driver", "products": [PRODUCT]},
    }
    context = Runtime(context=rt)
    automatic = asyncio.run(scope_resolver(state, context))
    assert set(automatic["scope"]["run_ids"].values()) == {OPEN, CLOSE}
    selected = RunSelection(
        kind="run_pair", product=PRODUCT, opening_run_id=CLOSE, closing_run_id=NEW
    )
    state["selection"] = bind(selected, world.runs[CLOSE].ref, world.runs[NEW].ref, "request")
    explicit = asyncio.run(scope_resolver(state, context))
    assert set(explicit["scope"]["run_ids"].values()) == {CLOSE, NEW}
    (note,) = [n for n in explicit["scope"]["notes"] if "research" in n]
    assert note == (
        "The selected closing valuation run is a research run that no reviewer has made official."
    )


def test_choice_binds_the_listed_pair(tmp_path: Path) -> None:
    def choose(card: dict[str, Any]) -> dict[str, Any]:
        if card["kind"] != "clarify_scope":
            return support.approve_everything(card)
        options = card["payload"]["interpretations"]
        assert len(options) == 3 and options[0]["default"]
        label = options[-1]["label"]
        assert all(
            word in label for word in (PRODUCT, "2024-12-31", "2025-12-31", OPEN[-8:], CLOSE[-8:])
        )
        return {"decision": "choice", "value": options[-1]["key"]}

    result = asyncio.run(
        support.ask(support.runtime(tmp_path, WorldGateway(Book())), QUESTION, decide=choose)
    )
    assert result.state["selection"].source == "clarified"
    assert result.state["approvals"][0].interrupt == "clarify_scope"
    assert set(result.state["scope"]["run_ids"].values()) == {OPEN, CLOSE}


def test_unlisted_pair_and_invalid_replies(tmp_path: Path) -> None:
    world = Book()
    for month in range(7, 10):
        world.add(run_id(str(month)), date(2026, month, 1))

    def choose(card: dict[str, Any]) -> dict[str, Any]:
        if card["kind"] != "clarify_scope":
            return support.approve_everything(card)
        options = card["payload"]["interpretations"]
        assert len(options) == 6
        assert all(OPEN[-8:] not in o["label"] or CLOSE[-8:] not in o["label"] for o in options)
        return {"decision": "choice", "value": {"opening_run_id": OPEN, "closing_run_id": CLOSE}}

    rt = support.runtime(tmp_path, WorldGateway(world))
    result = asyncio.run(support.ask(rt, QUESTION, decide=choose))
    assert set(result.state["scope"]["run_ids"].values()) == {OPEN, CLOSE}
    result = asyncio.run(
        support.ask(
            rt,
            QUESTION,
            thread_id="unclear",
            decide=lambda _: {"decision": "choice", "value": {"text": "unsure"}},
        )
    )
    assert len(result.interrupts) == 3
    assert result.status == "insufficient_evidence"
    assert not result.state["evidence"]


def test_same_date_alternatives_make_latest_ambiguous(tmp_path: Path) -> None:
    world = Book()
    world.add(run_id("alternative"), world.runs[NEW].ref.valuation_date)
    result = asyncio.run(support.ask(support.runtime(tmp_path, WorldGateway(world)), support.Q1))
    assert result.interrupts[0]["kind"] == "clarify_scope"


def test_other_job_cannot_expand_a_selected_scope(tmp_path: Path) -> None:
    from langgraph.runtime import Runtime

    from avk_agents.agents.nodes.answer import audit_gate
    from avk_agents.agents.selection import bind
    from avk_agents.agents.state import AnalysisState
    from avk_agents.agents.text import placeholder
    from avk_agents.schemas.plan import Draft
    from avk_agents.schemas.selection import RunSelection

    world = Book()
    rt = support.runtime(tmp_path, WorldGateway(world))
    selection = RunSelection(
        kind="run_pair", product=PRODUCT, opening_run_id=OPEN, closing_run_id=CLOSE
    )
    bound = bind(selection, world.runs[OPEN].ref, world.runs[CLOSE].ref, "request")
    items = world.get_measure(NEW, "ul.total_reserve")
    assert isinstance(items, list)
    rt.ledger.record("audit", items)
    state = AnalysisState(
        thread_id="audit",
        selection=bound,
        scope={
            "products": [PRODUCT],
            "run_ids": {
                "UNIT_LINKED:opening_valuation": OPEN,
                "UNIT_LINKED:closing_valuation": CLOSE,
            },
        },
        audit_facts={"allowed_run_ids": [NEW]},
        draft=Draft(markdown=placeholder(items[0])),
    )
    result = asyncio.run(audit_gate(state, Runtime(context=rt)))
    assert any(
        not check.passed
        and items[0].evidence_id in check.offending
        and "out-of-scope" in check.detail
        for check in result["audit"].checks
    )


def test_old_checkpoint_resumes_without_selection(tmp_path: Path) -> None:
    from avk_agents.agents.checkpoint import memory_checkpointer, run_config
    from avk_agents.agents.graph import build_graph
    from avk_agents.agents.state import initial_state

    async def resume() -> None:
        rt = support.runtime(tmp_path)
        graph = build_graph(memory_checkpointer())
        state = dict(initial_state(QUESTION, thread_id="old", user=support.REQUESTER))
        for key in ("selection", "workspace_id", "run_choices", "run_cards"):
            state.pop(key, None)
        await graph.ainvoke(
            state, run_config("old"), context=rt, interrupt_before=["scope_resolver"]
        )
        result = await graph.ainvoke(None, run_config("old"), context=rt)
        assert set(result["scope"]["run_ids"].values()) == {OPEN, CLOSE}

    asyncio.run(resume())


TWO_PRODUCTS = "Explain the unit-linked and term reserve movement using existing runs"


def test_an_answer_about_two_products_claims_no_single_pair(tmp_path: Path) -> None:
    rt = support.runtime(tmp_path, WorldGateway(DemoWorld()))
    asyncio.run(support.ask(rt, TWO_PRODUCTS))
    record = rt.ledger.answers("thread-1")[0].extra["selection"]
    assert {key.split(":")[0] for key in record["run_ids"]} == {PRODUCT, "TERM"}
    assert record["product"] is None and record["digest"] is None


def test_choosing_one_product_pair_says_the_other_product_is_left_out(tmp_path: Path) -> None:
    rt = support.runtime(tmp_path, WorldGateway(Book()))
    result = asyncio.run(support.ask(rt, TWO_PRODUCTS))
    scope = result.state["scope"]
    assert scope["products"] == [PRODUCT]
    assert any("term" in note.lower() and "separate" in note for note in scope["notes"])
    assert "separate" in rt.ledger.answers("thread-1")[0].markdown


def test_a_change_to_any_product_pair_withholds_the_answer(tmp_path: Path) -> None:
    world = DemoWorld()
    rt = support.runtime(tmp_path, WorldGateway(world))

    def change_term(card: dict[str, Any]) -> dict[str, Any]:
        if card["kind"] == "release_answer":
            key = run_id("term-valuation-closing")
            original = world.runs[key]
            world.runs[key] = replace(
                original, ref=original.ref.model_copy(update={"config_sha256": "e" * 64})
            )
        return support.approve_everything(card)

    result = asyncio.run(support.ask(rt, TWO_PRODUCTS, decide=change_term, tags=("external",)))
    assert any(card["kind"] == "release_answer" for card in result.interrupts)
    assert result.state["status"] == "insufficient_evidence"
    assert "What is known" not in rt.ledger.answers("thread-1")[0].markdown


def test_rework_change(tmp_path: Path) -> None:
    world = DemoWorld()
    rt = support.runtime(tmp_path, WorldGateway(world), max_audit_replans=0)

    def decide(card: dict[str, Any]) -> dict[str, Any]:
        if card["kind"] == "release_answer":
            del world.runs[OPEN]
            return {"decision": "return_for_rework", "user": support.REVIEWER}
        return support.approve_everything(card)

    result = asyncio.run(support.ask(rt, QUESTION, decide=decide, tags=("external",)))
    assert result.status == "insufficient_evidence"
    assert "What is known" not in result.state["markdown"]


def test_capital_change(tmp_path: Path) -> None:
    world = DemoWorld()
    rt = support.runtime(tmp_path, WorldGateway(world))

    def decide(card: dict[str, Any]) -> dict[str, Any]:
        if card["kind"] == "release_answer":
            del world.runs[run_id("capital-closing")]
        return support.approve_everything(card)

    result = asyncio.run(support.ask(rt, support.Q2, decide=decide, tags=("external",)))
    assert any(c["kind"] == "release_answer" for c in result.interrupts)
    assert result.status == "insufficient_evidence"


def test_legacy_template(tmp_path: Path) -> None:
    class Legacy(DemoWorld):
        def list_templates(self, product: str) -> list[TemplateRef]:
            return [
                t.model_copy(update={"source_run_id": None})
                for t in super().list_templates(product)
            ]

    result = asyncio.run(support.ask(support.runtime(tmp_path, WorldGateway(Legacy())), support.Q3))
    assert not result.state["compute"]


def test_second_product(tmp_path: Path) -> None:
    class MoreTerm(DemoWorld):
        def list_templates(self, product: str) -> list[TemplateRef]:
            templates = super().list_templates(product)
            if product == "TERM" and templates:
                templates.append(templates[0].model_copy(update={"source_run_id": NEW}))
            return templates

    world = MoreTerm()
    old = world.runs[run_id("term-valuation-closing")]
    world.runs[NEW] = replace(
        old, ref=old.ref.model_copy(update={"run_id": NEW, "valuation_date": date(2026, 6, 30)})
    )
    result = asyncio.run(support.ask(support.runtime(tmp_path, WorldGateway(world)), TWO_PRODUCTS))
    assert len([c for c in result.interrupts if c["kind"] == "clarify_scope"]) == 1
    assert result.state["scope"]["products"] == ["TERM"]


def test_undersized_movement_has_no_headline(tmp_path: Path) -> None:
    from avk_agents.schemas.tools import ToolError

    class Restricted(DemoWorld):
        def attribute_movement(self, *args: Any, **kwargs: Any) -> ToolError:
            return ToolError(code="guardrail", message="Attribution is unavailable")

    rt = support.runtime(tmp_path, WorldGateway(Restricted()))
    result = asyncio.run(support.ask(rt, QUESTION))
    assert not rt.ledger.items("thread-1")
    assert not result.state["findings"] and not result.state["audit_facts"]
    assert "What is known" not in result.state["markdown"]


def test_a_saved_reference_is_verified_like_a_run() -> None:
    saved = SavedRunRef(
        run_id=run_id("saved"),
        run_type="Valuation",
        products=(PRODUCT,),
        mode="valuation",
        source="saved/demo",
        reference="invented",
        seed=1,
        policies=20,
        manifest_sha256="a" * 64,
        files=(),
        cases=(),
    )

    class Gateway:
        listed = [saved.model_dump(mode="json")]

        async def call(self, server: str, tool: str, arguments: dict[str, Any]) -> Any:
            if tool == "list_runs":
                return self.listed
            raise ToolCallFailed(ToolError(code="not_found", message="unknown run"))

    gateway: Any = Gateway()
    scope: Any = {
        "run_ids": {f"{PRODUCT}:closing_valuation": saved.run_id},
        "run_digests": {saved.run_id: _digest(saved)},
    }
    assert asyncio.run(read_runs(gateway, [saved.run_id])) == {saved.run_id: saved}
    assert asyncio.run(selection_holds(gateway, {"scope": scope}))
    assert not asyncio.run(selection_holds(gateway, {"scope": scope | {"run_digests": {}}}))
    gateway.listed = []
    assert not asyncio.run(selection_holds(gateway, {"scope": scope}))
    # An answer from the methodology alone rests on no run.
    assert asyncio.run(selection_holds(gateway, {"scope": {"run_ids": {}}}))


def test_saved_reference_lookup_has_no_listing_cutoff(tmp_path: Path) -> None:
    principal = Principal(user_id="reader", products=(PRODUCT,))
    settings = Settings.from_env(home=tmp_path).with_principal(principal)
    store = RunStore(tmp_path)
    oldest = SavedRunRef(
        run_id="run_0000000000000000",
        run_type="Valuation",
        products=(PRODUCT,),
        mode="valuation",
        source="saved/demo",
        reference="invented",
        seed=1,
        policies=20,
        manifest_sha256="a" * 64,
        files=(),
        cases=(),
    )
    for index in range(501):
        key = f"run_{index:016x}"
        folder = store.run_dir(key)
        folder.mkdir(parents=True)
        ref = oldest.model_copy(update={"run_id": key})
        (folder / "run_ref.json").write_text(ref.model_dump_json(), encoding="utf-8")
    hidden = "run_00000000000001f5"
    folder = store.run_dir(hidden)
    folder.mkdir()
    ref = oldest.model_copy(update={"run_id": hidden, "products": ("TERM",)})
    (folder / "run_ref.json").write_text(ref.model_dump_json(), encoding="utf-8")
    service = ActuarialDataService(settings, principal, store=store)

    async def check() -> None:
        async with FastMCPGateway(
            {"actuarial-data": build_server(settings, service=service)}
        ) as gw:
            args = {"kind": "saved_reference", "limit": 500}
            listed = await gw.call("actuarial-data", "list_runs", args)
            assert len(listed) == 500 and oldest.run_id not in {r["run_id"] for r in listed}
            assert await read_runs(gw, [oldest.run_id]) == {oldest.run_id: oldest}
            for key in (hidden, "run_ffffffffffffffff"):
                assert await gw.call("actuarial-data", "list_runs", args | {"run_id": key}) == []
                assert await read_runs(gw, [key]) is None

    asyncio.run(check())
