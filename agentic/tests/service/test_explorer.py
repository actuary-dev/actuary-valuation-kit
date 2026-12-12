"""Read-only explorer views over the invented demo world (plan sections 3, 9 and 12)."""

import importlib.util
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from avk_agents.agents.fixtures.world import (
    DemoWorld,
    Job,
    WorldGateway,
    WorldRun,
    ladder_values,
    run_id,
)
from avk_agents.analytics.tolerance import within
from avk_agents.schemas.engine import LadderPoint, LadderResult

from .test_app import client as client
from .test_app import world as world

pytestmark = pytest.mark.integration


def test_bases_use_the_data_tools(client: TestClient) -> None:
    params = {
        "product": "UNIT_LINKED",
        "run_a": run_id("valuation-opening"),
        "run_b": run_id("valuation-closing"),
    }
    reply = client.get("/api/views/bases", params=params)
    assert reply.status_code == 200, reply.text
    rows = {row["measure"]: row for row in reply.json()["rows"]}
    reserve = rows["ul.total_reserve"]
    # Opening = 841,235,000 + 14,960,000 + 1,240,000; closing = 921,858,000.
    assert reserve["opening"]["value"] == 857_435_000
    assert reserve["movement"]["value"] == 64_423_000
    percentage = reserve["percentage"]
    assert percentage["value"] == (64_423_000 / 857_435_000) * 100
    assert percentage["provenance"]["parents"] == [
        reserve[side]["evidence_id"] for side in ("opening", "closing")
    ]
    detail = client.get(f"/api/evidence/{percentage['evidence_id']}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["item"] == percentage
    assert rows["sii.technical_provisions"]["opening"] is None


def test_term_bases_show_opening_closing_and_movement(client: TestClient) -> None:
    """Plan 6.2 and 9. Term BE reserve changes by 3,572,000 - 3,200,000 = 372,000."""
    opening, closing = (run_id(f"term-valuation-{side}") for side in ("opening", "closing"))
    reply = client.get(
        "/api/views/bases", params={"product": "TERM", "run_a": opening, "run_b": closing}
    )
    assert reply.status_code == 200, reply.text
    rows = {row["measure"]: row for row in reply.json()["rows"]}
    reserve = rows["protection.be_reserve"]
    assert reserve["basis"] == "Best estimate" and reserve["note"] is None
    assert reserve["opening"]["value"] == 3_200_000
    assert reserve["closing"]["value"] == 3_572_000
    assert reserve["movement"]["value"] == 372_000
    assert reserve["opening"]["step"] == reserve["closing"]["step"] == 1
    assert reserve["movement"]["provenance"]["parents"] == [
        reserve[side]["evidence_id"] for side in ("opening", "closing")
    ]
    ratio = rows["protection.net_reserve_pp"]
    assert ratio["basis"] == "Statutory / reserving"
    assert ratio["opening"]["value"] == 320
    assert ratio["closing"]["value"] == 362
    assert ratio["movement"]["value"] == 42
    # A book ratio per policy must not share the totals' chart scale (360 vs 372,000).
    assert ratio["per_policy"] is True and reserve["per_policy"] is False


def test_series_measures_are_not_grid_figures(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A by-step measure compares as one vector per run; a basis-grid cell holds one figure, so
    # the row keeps its label and says why it has no opening, closing or movement.
    call = WorldGateway.call

    async def read(
        gateway: WorldGateway, server: str, tool: str, arguments: dict[str, object]
    ) -> object:
        result = await call(gateway, server, tool, arguments)
        if tool != "compare_runs" or arguments.get("measures") != ["ul.total_reserve"]:
            return result
        raw = result if isinstance(result, dict) else result.model_dump(mode="json")
        for row in raw["rows"]:
            for side in ("a", "b", "delta"):
                if row[side] is not None:
                    row[side].update(shape="vector", value=None, vector=[1.0, 2.0])
        return raw

    monkeypatch.setattr(WorldGateway, "call", read)
    params = {
        "product": "UNIT_LINKED",
        "run_a": run_id("valuation-opening"),
        "run_b": run_id("valuation-closing"),
    }
    reply = client.get("/api/views/bases", params=params)
    assert reply.status_code == 200, reply.text
    reserve = next(row for row in reply.json()["rows"] if row["measure"] == "ul.total_reserve")
    assert reserve["opening"] is None and reserve["closing"] is None
    assert reserve["movement"] is None and reserve["percentage"] is None
    assert reserve["note"] == "A series by projection step, not a single figure"


def test_no_invented_ladders(client: TestClient) -> None:
    reply = client.get("/api/views/ladders", params={"product": "UNIT_LINKED"})
    assert reply.status_code == 200, reply.text
    assert reply.json()["ladders"] == []


def test_ambiguous_reporting_run_is_unavailable(client: TestClient, world: DemoWorld) -> None:
    official = world.runs[run_id("capital-opening")]
    ref = official.ref.model_copy(update={"run_id": run_id("capital-alternative")})
    world.runs[ref.run_id] = WorldRun("alternative", ref, "capital", official.values)
    reply = client.get(
        "/api/views/bases",
        params={
            "product": "UNIT_LINKED",
            "run_a": run_id("valuation-opening"),
            "run_b": run_id("valuation-closing"),
        },
    )
    assert reply.status_code == 200, reply.text
    capital = next(row for row in reply.json()["rows"] if row["measure"] == "capital.total")
    assert capital["opening"] is None and capital["movement"] is None
    assert capital["closing"]["value"] == 31_000_000  # the uniquely matched closing capital


def test_ladder_changes_and_curvature_are_tool_evidence(
    client: TestClient, world: DemoWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = world.runs[run_id("valuation-closing")]
    job = "job_aaaabbbbcccc"
    points = [LadderPoint(run_id=base.ref.run_id, magnitude=0, values=())]
    for direction, shock in (("down", -0.01), ("up", 0.01)):
        ref = base.ref.model_copy(
            update={
                "run_id": run_id(direction),
                "parent_run_ids": (base.ref.run_id,),
                "purpose": f"Demo [shock_ladder {job}: interest {direction} 0.0099]",
            }
        )
        world.runs[ref.run_id] = WorldRun(
            direction, ref, "valuation", ladder_values(base.values, shock)
        )
        points.append(LadderPoint(run_id=ref.run_id, magnitude=shock, values=()))

    call = WorldGateway.call

    async def read(
        gateway: WorldGateway, server: str, tool: str, arguments: dict[str, object]
    ) -> object:
        if server == "valuation-engine" and tool == "get_ladder_result":
            assert arguments == {"job_id": job}
            return LadderResult(
                job_id=job,
                product="UNIT_LINKED",
                risk="interest",
                mode="additive",
                mechanism="derived_curve_valuations",
                step=1,
                columns=(),
                points=tuple(points),
            ).model_dump(mode="json")
        return await call(gateway, server, tool, arguments)

    # The label deliberately differs from the applied shock. Read the exact job metadata.
    monkeypatch.setattr(WorldGateway, "call", read)
    reply = client.get("/api/views/ladders", params={"product": "UNIT_LINKED"})
    assert reply.status_code == 200, reply.text
    (ladder,) = reply.json()["ladders"]
    assert {series["basis"] for series in ladder["series"]} == {
        "Statutory / reserving",
        "Best estimate",
        "Market-consistent",
    }
    be = next(series for series in ladder["series"] if series["measure"] == "ul.be_reserve")
    (pair,) = be["pairs"]
    assert pair["size"] == 0.01
    # The demo curve is 1 - 2.5h - 45h². At +/-1% the BE moves by +2.05% and -2.95%.
    scale = base.values["ul.be_reserve"]
    assert within("value", pair["up"]["value"], -0.0295 * scale, scale, monetary=True)
    assert within("value", pair["down"]["value"], 0.0205 * scale, scale, monetary=True)
    assert within("value", pair["ratio"]["value"], 0.0205 / 0.0295, 1)
    assert within("value", pair["convexity"]["value"], -90, 90)
    assert within("value", pair["duration"]["value"], 2.5, 2.5)
    for metric in ("ratio", "convexity", "duration"):
        assert len(pair[metric]["provenance"]["parents"]) == 3


def test_movement_preserves_order_and_residual(client: TestClient, world: DemoWorld) -> None:
    a, b = (world.runs[run_id(f"valuation-{role}")] for role in ("opening", "closing"))
    job = "job_ccccbbbbaaaa"
    ref = b.ref.model_copy(
        update={
            "run_id": run_id("economic"),
            "purpose": f"Demo [aoc {job}: S1 Economic]",
            "parent_run_ids": (a.ref.run_id,),
        }
    )
    world.runs[ref.run_id] = WorldRun("mid", ref, "valuation", a.values)
    world.jobs[job] = Job(
        job,
        "submit_aoc",
        (a.ref, ref, b.ref),
        polls=-1,
        step_names=("Opening", "Economic", "Data roll-forward"),
        templates=("open@1", "close@1"),
    )
    request = {
        "product": "UNIT_LINKED",
        "run_a": a.ref.run_id,
        "run_b": b.ref.run_id,
    }
    partial = client.get("/api/views/movement", params=request)
    assert partial.status_code == 200 and partial.json()["bridges"] == []
    world.jobs[job].polls = world.polls_to_complete
    response = client.get(
        "/api/views/movement",
        params=request,
    )
    assert response.status_code == 200, response.text
    assert len(response.json()["bridges"]) == 3
    first = response.json()["bridges"][0]
    assert [step["name"] for step in first["steps"]] == [
        "Opening",
        "Economic",
        "Data roll-forward",
        "Closing",
    ]
    # Identical opening and intermediate amounts followed by the 64,423,000 reserve increase.
    assert [step["evidence"]["value"] for step in first["steps"]] == [
        857_435_000,
        0,
        64_423_000,
        921_858_000,
    ]
    assert first["closes"] and first["residual"]["value"] == 0
    assert len(first["residual"]["provenance"]["parents"]) == 3


def test_recorder_reads_http_views_without_asking_threads(
    client: TestClient, world: DemoWorld
) -> None:
    path = Path(__file__).resolve().parents[2] / "web/scripts/record_fixtures.py"
    spec = importlib.util.spec_from_file_location("record_console_fixtures", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    data = module._record_views(client)
    module._check_views(data)
    products = {run.ref.products[0] for run in world.runs.values()}
    for view in ("bases", "movement"):
        pairs = {(row["product"], row["run_a"], row["run_b"]) for row in data[view]}
        assert {product for product, _, _ in pairs} == products
        assert len(pairs) == len(data[view]) == 2 * len(products)
        assert all((product, b, a) in pairs for product, a, b in pairs)
    assert {row["product"] for row in data["ladders"]} == products
    assert client.get("/api/threads").json() == []
