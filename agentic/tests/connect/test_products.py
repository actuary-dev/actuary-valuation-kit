"""A connected tool makes a product: it answers, AVK checks, and the person decides on its use."""

import asyncio
import json
import re
import subprocess
from collections import Counter
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from shutil import copytree
from typing import Any

import polars as pl
import pytest
from fastmcp import Client
from mcp.types import Implementation

from avk_agents.builder import engine
from avk_agents.builder.builds import Builds
from avk_agents.config import Settings
from avk_agents.connect import products
from avk_agents.connect import server as combined
from avk_agents.plugs.store import Jobs, Plugs

from ..builder.scripted import code, second, spec
from ..builder.test_builds import HAND, POLICIES, SOURCE, Checks

BRIEF = "A term policy whose cover falls each year."
Call = Callable[..., Any]


@pytest.fixture(autouse=True)
def quick(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AVK_EXTENSIONS_FILE", str(tmp_path / "enabled.json"))
    monkeypatch.setattr(engine, "check_package", Checks())
    monkeypatch.setattr(products, "PATIENCE", 20.0)
    monkeypatch.setattr("secrets.randbelow", lambda _: 0)  # the first question is number 1


@asynccontextmanager
async def connected(tmp_path: Path, limit: int = combined.RESULT_LIMIT) -> AsyncIterator[Call]:
    server = combined.build_server(
        Settings.from_env(tmp_path / "home"), studio=tmp_path / "studio", limit=limit
    )
    async with Client(server, client_info=Implementation(name="a-tool", version="1")) as client:

        async def call(tool: str, **arguments: Any) -> Any:
            result = await client.call_tool(tool, arguments)
            text = result.content[0].text
            if tool in ("run_product", "compare_product"):
                assert len(text) <= limit
            return json.loads(text) if text.startswith("{") else text

        yield call


def number_of(text: str) -> str:
    return text.split("Build ", 1)[1].split(" ", 1)[0]


def asked_in(text: str) -> int:
    return int(re.findall(r"question (\d+)", text)[0])


async def built(call: Call) -> str:
    """The build after a specification and formulas that pass."""
    made = number_of(await call("build_product", brief=BRIEF))
    asked = await call("continue_build", build_id=made, question=1, answer=spec().model_dump())
    assert "<starting_product>" in asked and asked_in(asked) == 2
    files = {SOURCE: "# product\n", "example/policies.csv": POLICIES}
    given = {"question": 2, "answer": code(files).model_dump()}
    asked = await call("continue_build", build_id=made, **given)
    assert "must not have seen the formulas" in asked and "<specification>" not in asked
    late = await call("continue_build", build_id=made, **given)
    assert "does not ask question 2" in late["error"] and "stop: its time is over" in late["do"]
    assert "error" in await call("continue_build", build_id=made, question=2, page=1)
    return made


def test_a_connected_tool_makes_a_product_and_only_the_person_uses_it(tmp_path: Path) -> None:
    async def go() -> None:
        async with connected(tmp_path) as call:
            made = await built(call)
            page = await call("continue_build", build_id=made, question=3, page=1)  # a new one
            assert "<specification>" in page and "# product" not in page
            given = second("# second\n", HAND).model_dump()
            told = await call("continue_build", build_id=made, question=3, answer=given)
            assert "work is done" in told["do"]
            ready = await call("continue_build", build_id=made)
            assert (ready["status"], ready["product"]) == ("ready", "decreasing-term")
            assert "The formulas were written by a-tool." in ready["label"]["lines"]
            assert any("by its own word" in line for line in ready["label"]["lines"])
            assert "avk extend enable decreasing-term" in ready["do"]

            refused = await call("run_product", name="decreasing-term")
            assert "not in use" in refused["error"] and "Only the person" in refused["do"]
            shown = await call("describe_product", name="decreasing-term")
            assert (shown["code"], shown["in_use"]) == ("DECREASING_TERM", False)
            column, change = "CASHFLOWS_NET_RESERVE_PP_RESERVING", -1234.56789012345
            folder = engine.package_folder(tmp_path / "studio", "decreasing-term")
            package = engine.read_package(folder)
            checked = engine.Report(package.code, package.digest, True)
            checked.changed = [{"column": column, "sum_of_changes": change}]
            saved = folder / ".build" / "report.json"
            saved.parent.mkdir(exist_ok=True)
            saved.write_text(json.dumps(checked.as_dict()), encoding="utf-8")
            comparison = await call("compare_product", name="decreasing-term")
            assert "+# product" in comparison["formulas"]
            table = Path(comparison["table_path"]).read_text(encoding="utf-8")
            assert table == comparison["table_markdown"]
            assert f"`{column}`" in table and "-1,234.56789012345" in table
            assert table_figures(table) == Counter({(column, change): 1})
            async with connected(tmp_path, limit=500) as limited:
                short = await limited("compare_product", name="decreasing-term")
                assert "table_markdown" not in short and "formulas" not in short
                assert Path(short["table_path"]).read_text(encoding="utf-8") == table
            report = await call("describe_product", name="decreasing-term", part="report")
            assert "The cover falls by an equal amount" in report
            checks = [call("check_product", name="decreasing-term") for _ in range(2)]
            assert [item["ok"] for item in await asyncio.gather(*checks)] == [True, True]
            listed = await call("describe_product")
            assert [item["name"] for item in listed["products"]] == ["decreasing-term"]

    asyncio.run(go())
    page = Builds(tmp_path / "studio")  # the person sees it on the New products page
    assert [(b["title"], b["status"], b["enabled"]) for b in page.listed()] == [
        ("Decreasing term", "ready", False)
    ]


def test_a_wrong_answer_is_said_at_once_and_costs_no_try(tmp_path: Path) -> None:
    async def go() -> None:
        async with connected(tmp_path) as call:
            made = number_of(await call("build_product", brief=BRIEF))
            wrong = await call("continue_build", build_id=made, question=1, answer={"name": "x"})
            assert "text: Field required" in wrong["error"]
            assert "<brief>" in await call("continue_build", build_id=made)
            assert "error" in await call("continue_build", build_id="none", question=1, answer={})
            stopped = await call("continue_build", build_id=made, stop=True)
            assert stopped["status"] == "stopped"
            assert "error" in await call("continue_build", build_id=made, question=1, page=1)

            second_one = number_of(await call("build_product", brief=BRIEF))
            assert (await call("continue_build", build_id=made, stop=True))["status"] == "stopped"
            assert number_of(await call("continue_build", build_id=second_one)) == second_one
            await call("continue_build", build_id=second_one, stop=True)

    asyncio.run(go())


def test_the_new_conversation_may_have_a_server_of_its_own(tmp_path: Path) -> None:
    async def go() -> None:
        async with connected(tmp_path) as call, connected(tmp_path) as other:
            made = await built(call)
            asked = await other("continue_build", build_id=made, question=3, page=1)
            assert "<specification>" in asked
            assert "error" in await other("continue_build", build_id=made, question=2, page=1)
            given = {"build_id": made, "question": 3, "answer": second("#\n", HAND).model_dump()}
            assert "work is done" in (await other("continue_build", **given))["do"]
            assert "error" in await call("continue_build", **given)  # one answer is enough
            ready = await call("continue_build", build_id=made)
            assert ready["label"]["headline"] == "A second calculation agrees"
        assert [f.name for f in (tmp_path / "studio" / "builds" / made).glob("*.json")] == [
            "state.json"
        ]

    asyncio.run(go())


def test_a_tool_without_a_new_conversation_says_so_on_the_label(tmp_path: Path) -> None:
    async def go() -> None:
        async with connected(tmp_path) as call:
            made = await built(call)
            page = await call("continue_build", build_id=made, page=1)  # without its number
            assert "Open" not in page and "must not have seen the formulas" in page
            again = await call("continue_build", build_id=made, question=3, answer={})
            assert "It needs a new conversation" in again and asked_in(again) == 3
            why = {"cannot": "I have no agent\ntool."}
            ready = await call("continue_build", build_id=made, question=3, answer=why)
            assert ready["label"]["headline"] == "The second calculation is not finished"
            assert any("I have no agent tool." in line for line in ready["label"]["lines"])
            assert "second true" in ready["do"]
            asked = await call("continue_build", build_id=made, second=True)
            assert "This is the second calculation" in asked and asked_in(asked) == 4
            given = second("#\n", HAND).model_dump()
            await call("continue_build", build_id=made, question=4, answer=given)
            ready = await call("continue_build", build_id=made)
            assert ready["label"]["headline"] == "A second calculation agrees"
            told = " ".join(ready["label"]["lines"])  # both by the name of the tool that asked
            assert "written by a-tool." in told and "conversation of a-tool" in told

    asyncio.run(go())


def test_only_a_built_product_has_its_figures_worked_out_again(tmp_path: Path) -> None:
    async def go() -> None:
        async with connected(tmp_path) as call:
            made = number_of(await call("build_product", brief=BRIEF))
            running = await call("continue_build", build_id=made, second=True)
            assert running["error"] == "This build is still running."
            await call("continue_build", build_id=made, stop=True)
            none = await call("continue_build", build_id=made, second=True)
            assert "no product" in none["error"]

    asyncio.run(go())


def test_a_question_of_a_server_that_was_closed_is_not_asked_again(tmp_path: Path) -> None:
    async def go() -> None:
        async with connected(tmp_path) as call:
            made = number_of(await call("build_product", brief=BRIEF))
            folder = tmp_path / "studio" / "builds" / made
            left = [(folder / name).read_text("utf-8") for name in ("state.json", "question.json")]
            await call("continue_build", build_id=made, stop=True)
        for name, text in zip(("state.json", "question.json"), left, strict=True):
            (folder / name).write_text(text, "utf-8")  # as a server leaves them that is ended
        async with connected(tmp_path) as call:
            stopped = await call("continue_build", build_id=made)
            assert stopped["status"] == "stopped" and not (folder / "question.json").exists()

    asyncio.run(go())

    asyncio.run(go())


def test_the_person_can_choose_no_second_calculation(tmp_path: Path) -> None:
    Plugs(tmp_path / "studio" / "assistant").give(Jobs(second="none"))

    async def go() -> None:
        async with connected(tmp_path) as call:
            made = number_of(await call("build_product", brief=BRIEF))
            await call("continue_build", build_id=made, question=1, answer=spec().model_dump())
            files = {SOURCE: "# product\n", "example/policies.csv": POLICIES}
            given = code(files).model_dump()
            ready = await call("continue_build", build_id=made, question=2, answer=given)
            assert ready["label"]["headline"] == "No second calculation"

    asyncio.run(go())


def test_the_questions_of_a_build_go_to_the_person(tmp_path: Path) -> None:
    question = {"question": "Per year or month?", "why": "It moves claims.", "usual": "Per year"}

    async def go() -> None:
        async with connected(tmp_path) as call:
            made = number_of(await call("build_product", brief=BRIEF))
            answer = spec(questions=[question]).model_dump()
            asked = await call("continue_build", build_id=made, question=1, answer=answer)
            assert asked["questions"] == [question] and "Ask the person" in asked["do"]
            again = await call("build_product", brief="Per year", build_id=made)
            assert "Per year" in again and number_of(again) == made

    asyncio.run(go())


def table_figures(markdown: str) -> Counter[tuple[str, float | str]]:
    figures: Counter[tuple[str, float | str]] = Counter()
    for line in markdown.splitlines():
        if line.startswith("| ") and "`" in line:
            _, _, column, _, number, _ = line.split("|")
            digits = number.strip().replace(",", "")
            value = digits if digits in ("nan", "inf", "-inf") else float(digits)
            figures[column.strip().strip("`"), value] += 1
    return figures


@pytest.mark.parametrize("limit", [500, combined.RESULT_LIMIT])
def test_a_run_gives_totals_and_no_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: int
) -> None:
    book = tmp_path / "book"
    book.mkdir()
    (book / "valuation.json").write_text("{}", encoding="utf-8")
    ended, real = [0, 1, 1], subprocess.run
    reserve = "CASHFLOWS_NET_RESERVE_PP_RESERVING"
    first_month = 12345.67890123456
    opening = 45678.90123456789

    def run(command: list[str], **options: Any) -> Any:
        if command[1:2] != ["run"]:
            return real(command, **options)
        output = Path(command[-1])
        rows = f"Projection_Step,{reserve},NOTHING\n0,1,0\n1,{first_month},0\n2,9,0\n"
        (output / "TERM_Base_aggregate_output.csv").write_text(rows, encoding="utf-8")
        rows = f"Scenario,Projection_Step,RATIO\n01,0,{opening}\n01,1,9\ndown,0,NaN\n"
        (output / "US_TERM_Paths_aggregate_output.csv").write_text(rows, encoding="utf-8")
        (output / "TERM_Base_seriatim_output.csv").write_text("Policy Number\nP-77012\n")
        record = {
            "status": "completed",
            "settings": {
                "Run_Type": "Valuation",
                "Products_to_run": ["TERM", "US_TERM"],
                "Valuation_Date": "2025-12-31",
            },
            "currency": "USD",
        }
        (output / "run_record.json").write_text(json.dumps(record), encoding="utf-8")
        told = "Policy Number P-77012: Sum Assured is missing"
        return subprocess.CompletedProcess(command, ended.pop(0), "", told)

    def open_results(workbench: Any, output: str) -> dict[str, str]:
        run_id = "run_0123456789abcdef"
        copytree(output, workbench.engine.store.run_dir(run_id) / "original")
        return {"run_id": run_id}

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(combined.Workbench, "open_results", open_results)
    monkeypatch.setattr(engine, "is_enabled", lambda _: True)
    monkeypatch.setattr(engine, "write_book", lambda *_: book)

    async def go() -> None:
        async with connected(tmp_path, limit=limit) as call:
            given = await call("run_product", name="mine")
            result = given["valuation.json"]
            assert "totals" not in result
            path = Path(result["table_path"])
            table = path.read_text(encoding="utf-8")
            assert path == tmp_path / "studio" / "results" / f"{result['run_id']}.md"
            if limit == 500:
                assert "table_markdown" not in result and "table_path" in given["do"]
            else:
                assert table == result["table_markdown"]
            assert "**Scenario** 01" in table and "**Scenario** down" in table
            assert "12,345.67890123456" in table and "USD" in table
            assert "**Valuation date** 2025-12-31" in table
            assert "`TERM`" in table and "`US_TERM`" in table
            assert table_figures(table) == Counter(
                {(reserve, first_month): 1, ("RATIO", opening): 1, ("RATIO", "nan"): 1}
            )
            assert "77012" not in str(given)
            example = await call("run_product", name="mine")
            assert "Sum Assured is missing" in example["error"], "its policies are invented"
            own = await call("run_product", name="mine", run_file=str(book / "valuation.json"))
            assert "valuation.json stopped" in own["error"] and "avk run" in own["do"]
            assert "77012" not in str(own)

    asyncio.run(go())


@pytest.mark.parametrize("error", [pl.exceptions.ComputeError, pl.exceptions.InvalidOperationError])
def test_unreadable_aggregate_keeps_run_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: type[Exception]
) -> None:
    run_id = "run_0123456789abcdef"
    desk = products.Products(tmp_path, lambda _: {"run_id": run_id}, tmp_path / "runs")

    def unreadable(*args: Any) -> None:
        raise error("private row")

    monkeypatch.setattr(engine, "totals", unreadable)
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess([], 0))
    result = desk._run([tmp_path / "valuation.json"], own=True)["valuation.json"]
    assert result["run_id"] == run_id
    assert "Open the original output" in result["error"]
    assert "private row" not in result["error"]


def test_result_table_stays_in_results(tmp_path: Path) -> None:
    for name in ("../outside.md", str(tmp_path / "outside.md")):
        with pytest.raises(OSError, match="results folder"):
            products.result_table(tmp_path, name, ["example"])
    assert not (tmp_path / "outside.md").exists()
