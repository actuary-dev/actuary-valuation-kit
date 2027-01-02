"""The combined MCP server: what a client reads, the gateway, and local HTTP with its key."""

import asyncio
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import duckdb
import httpx
import pytest
import xlsxwriter  # type: ignore[import-untyped]
from fastmcp import Client
from fastmcp.exceptions import ToolError

from avk_agents.catalog import engine_build
from avk_agents.config import Settings
from avk_agents.connect import server as combined
from avk_agents.jobs.engine_identity import current_engine_build
from avk_agents.mcp_servers.methodology_docs.indexer import PassageIndex, resolve_commit
from avk_agents.mcp_servers.scopes import TOOL_ACCESS
from avk_agents.service.cli import ensure_docs_index

EVERY_TOOL = {tool for tools in TOOL_ACCESS.values() for tool in tools} | {"map_workbook"}
Build = Callable[..., Any]


@pytest.fixture
def build(tmp_path: Path) -> Build:
    settings = Settings.from_env(tmp_path / "home")

    def server(**options: Any) -> Any:
        return combined.build_server(settings, studio=tmp_path / "studio", **options)

    return server


def call(server: Any, tool: str, **arguments: Any) -> Any:
    async def go() -> Any:
        async with Client(server) as client:
            result = await client.call_tool(tool, arguments)
        assert result.structured_content is None, "a result is sent once"
        return json.loads(result.content[0].text)

    return asyncio.run(go())


def listed(server: Any) -> dict[str, Any]:
    async def go() -> Any:
        async with Client(server) as client:
            return await client.list_tools()

    return {tool.name: tool for tool in asyncio.run(go())}


def test_the_everyday_list_is_short_and_the_rest_is_one_call_away(build: Build) -> None:
    server = build()
    tools = listed(server)
    size = sum(len(tool.model_dump_json(exclude_none=True)) for tool in tools.values())
    assert size < 15_500, "the tool list must stay below 4,000 tokens"
    assert all(tool.outputSchema is None for tool in tools.values())
    assert all(len(tool.description) <= 200 for tool in tools.values())
    assert set(combined.EVERYDAY) <= EVERY_TOOL
    more = set(call(server, "more_tools")["tools"])
    assert more | set(combined.EVERYDAY) == EVERY_TOOL
    assert not more & set(tools)


def test_every_tool_can_be_listed(build: Build) -> None:
    assert set(listed(build(everything=True))) == EVERY_TOOL | combined.OWN - {
        "more_tools",
        "use_tool",
    }


def test_the_gateway_describes_and_runs_a_tool(build: Build) -> None:
    server = build()
    assert "job_id" in call(server, "more_tools", name="cancel_job")["arguments"]["properties"]
    assert call(server, "use_tool", name="list_jobs", arguments={}) == []
    assert "no tool" in call(server, "more_tools", name="nothing")["error"]
    for name in ("nothing", "use_tool"):
        with pytest.raises(ToolError):
            call(server, "use_tool", name=name)


def test_tools_that_change_something_are_marked_so_that_a_client_asks(build: Build) -> None:
    tools = listed(build())
    for name in ("submit_run", "issue_approval", "open_run_file", "open_results", "use_tool"):
        assert tools[name].annotations.readOnlyHint is False
    assert tools["use_tool"].annotations.destructiveHint is True
    assert tools["get_measure"].annotations.readOnlyHint is True


def test_a_long_result_is_cut_and_says_so() -> None:
    rows = [{"policy": n, "reserve": n * 1.123456789012345, "note": None} for n in range(5000)]
    text = combined.result_text(rows, 4000)
    value = json.loads(text)
    assert len(text) <= 4000 and "Shortened" in value["note"]
    kept = value["result"][:-1]
    assert kept == [{"policy": r["policy"], "reserve": r["reserve"]} for r in rows[: len(kept)]]
    assert value["result"][-1] == f"({5000 - len(kept)} more not shown)"
    assert json.loads(combined.result_text(rows[:2], 4000)) == [
        {"policy": 0, "reserve": 0.0},
        {"policy": 1, "reserve": 1.123456789012345},
    ]
    assert "Too large" in json.loads(combined.result_text({"text": "x" * 9000}, 4000))["note"]


def test_slim_schemas_keep_a_property_called_title() -> None:
    schema = {
        "title": "Args",
        "properties": {"title": {"title": "Title", "type": "string"}},
        "$defs": {"title": {"title": "Def", "type": "object"}},
    }
    assert combined.slim_schema(schema) == {
        "properties": {"title": {"type": "string"}},
        "$defs": {"title": {"type": "object"}},
    }


def test_opening_what_is_not_there_says_what_to_give(build: Build, tmp_path: Path) -> None:
    server = build()
    assert "full path" in call(server, "open_run_file", path=str(tmp_path / "no.json"))["do"]
    wrong = tmp_path / "cases.json"
    wrong.write_text('{"Run_Type": "Sensitivities"}', encoding="utf-8")
    assert "Run_Type Valuation" in call(server, "open_run_file", path=str(wrong))["do"]
    assert "avk run" in call(server, "open_results", folder=str(tmp_path))["do"]


def test_an_ai_helps_to_map_an_excel_model_and_the_person_confirms(
    build: Build, tmp_path: Path
) -> None:
    server, model = build(), tmp_path / "old model.xlsx"
    with xlsxwriter.Workbook(model) as book:
        page = book.add_worksheet("Book")
        for row, values in enumerate(
            (
                ["Policy number", "Start date", "Term", "Age", "Sex", "Sum assured", "Yearly"],
                ["P-77", "2020-01-01", 10, 40, "M", 123456, 500],
            )
        ):
            page.write_row(row, 0, values)
        page = book.add_worksheet("Flow")
        page.write_row(0, 0, ["Month", "Premium", "Money for deaths"])
        for month in range(1, 13):
            page.write_row(month, 0, [month, 500 / 12, 7.5])

    def map_workbook(**arguments: Any) -> Any:
        return call(server, "use_tool", name="map_workbook", arguments=arguments)

    look = map_workbook(workbook=str(model))
    assert 'A1 "Month", B1 "Premium", C1 "Money for deaths"' in look["outline"]["Flow"][0]
    assert "123456" not in json.dumps(look)
    assert "Flow!C2 Money for deaths" in look["avk_map"]["not_placed"]

    proposal = look["avk_map"]
    fields, figures = proposal["policies"]["fields"], proposal["results"][0]["figures"]
    fields["Premium Amount"] = {"source": "Yearly", "unit": "annual", "confirmed": True}
    figures["death_benefits"] = {"source": "Money for claims", "confirmed": True}
    wrong = map_workbook(workbook=str(model), proposal=proposal)
    assert "no heading Money for claims" in wrong["error"]
    assert not (tmp_path / "studio" / "maps").exists()

    figures["death_benefits"]["source"] = "Money for deaths"
    done = map_workbook(workbook=str(model), proposal=proposal)
    assert any("Money for deaths. An AI proposed this." in line for line in done["unsure"])
    saved = json.loads(Path(done["map_path"]).read_text(encoding="utf-8"))
    assert saved["policies"]["fields"]["Premium Amount"]["confirmed"] is False
    assert "--confirm all" in done["command"] and "Only the person" in done["do"]
    missing = map_workbook(workbook=str(tmp_path / "none.xlsx"))
    assert missing["error"] and missing["do"]


def test_finished_studio_runs_are_offered(build: Build, tmp_path: Path) -> None:
    for name, status in (("1", "completed"), ("2", "failed")):
        folder = tmp_path / "studio" / "runs" / name
        folder.mkdir(parents=True)
        meta = {"status": status, "label": f"Run {name}", "valuation_date": "2025-12-31"}
        (folder / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    (run,) = call(build(), "open_results")["studio_runs"]
    assert run["label"] == "Run 1"
    assert Path(run["folder"]) == tmp_path / "studio" / "runs" / "1" / "output"


def test_documents_are_searched_only_in_an_avk_checkout(
    build: Build, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AVK_AGENTS_REPO", str(tmp_path))  # some other folder
    settings = Settings.from_env(tmp_path / "home")
    tools = listed(combined.build_server(settings, studio=tmp_path, everything=True))
    assert EVERY_TOOL - set(tools) == set(combined.NEEDS_DOCS)


def test_an_installed_engine_is_identified_and_no_other_project_is_built_or_indexed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def built(*_: Any) -> None:
        raise AssertionError("the folder AVK was started in is not AVK's source")

    monkeypatch.setattr(engine_build, "build_wheel", built)
    monkeypatch.setenv("AVK_AGENTS_REPO", str(tmp_path))
    settings = Settings.from_env(tmp_path / "home")
    assert not settings.in_checkout
    build = current_engine_build(settings)
    assert build.version and len(build.wheel_sha256) == 64
    assert build == current_engine_build(settings)
    assert ensure_docs_index(settings) is None
    monkeypatch.undo()
    assert Settings.from_env(tmp_path / "other").in_checkout


def test_a_server_starts_while_another_one_writes_the_index(tmp_path: Path) -> None:
    settings = Settings.from_env(tmp_path)
    commit = resolve_commit(settings.repo_root)
    with duckdb.connect(str(settings.docs_index)) as other:  # what the other server holds
        other.execute("CREATE TABLE snapshots (commit_sha VARCHAR PRIMARY KEY)")
        combined._index_in_background(settings, wait=0.1)
        time.sleep(0.3)
    until = time.monotonic() + 30
    while not PassageIndex(settings.docs_index).has_commit(commit):
        assert time.monotonic() < until
        time.sleep(0.2)


def test_the_home_does_not_depend_on_the_folder_a_client_starts_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AVK_AGENTS_HOME", raising=False)
    studio = {"AVK_STUDIO_HOME": str(tmp_path / "s")}
    assert combined.personal_settings(studio).home == (tmp_path / "s" / "assistant").resolve()
    monkeypatch.setenv("AVK_AGENTS_HOME", str(tmp_path / "a"))
    chosen = combined.personal_settings({**studio, "AVK_AGENTS_HOME": str(tmp_path / "a")})
    assert chosen.home == (tmp_path / "a").resolve()


def test_http_needs_the_key_of_this_computer(build: Build, tmp_path: Path) -> None:
    app = combined.http_app(build, tmp_path)
    key = combined.access_key(tmp_path)
    assert key == (tmp_path / combined.KEY_FILE).read_text(encoding="ascii")
    request = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    accept = {"Accept": "application/json, text/event-stream"}

    async def go() -> list[httpx.Response]:
        transport = httpx.ASGITransport(app=app)
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8775") as client,
        ):
            tokens = (None, "wrong", key)
            sent = [{"Authorization": f"Bearer {t}"} if t else {} for t in tokens]
            return [await client.post("/mcp", json=request, headers=accept | s) for s in sent]

    without, wrong, right = asyncio.run(go())
    assert (without.status_code, wrong.status_code, right.status_code) == (401, 401, 200)
    assert "list_runs" in right.text and key not in without.text + right.text
