"""A product from start to finish by the AI of a connected tool.

The tool's own AI is the author. It gets the questions of an ordinary build, one after another,
and AVK does the rest: the same limits, checks, corrections, report and label as for a build on
the New products page, where the build shows as well. Only the person puts a product in use.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import secrets
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Sequence
from contextvars import ContextVar
from pathlib import Path
from typing import Any

import polars as pl
from fastmcp.server.dependencies import get_context
from pydantic import BaseModel, ValidationError

from avk_agents.builder import engine
from avk_agents.builder.builds import BuildError, Builds, seconds_of
from avk_agents.builder.loop import Model
from avk_agents.builder.shapes import BASES, Second
from avk_agents.catalog.object_store import is_run_id
from avk_agents.connect.questions import Question, ask, asked
from avk_agents.connect.questions import answer as give
from avk_agents.mcp_servers import entry_point
from avk_agents.plugs.ask import Answer
from avk_agents.plugs.store import Plugs
from avk_agents.plugs.talk import ModelError

PATIENCE = 25.0  # seconds that one call waits: tools give up after a minute or less
PAGE = 30_000  # characters of one page, about 8,000 tokens
RUN_SECONDS = 1800.0
IN_USE = (
    "Only the person puts a product in use, after reading its report: on the New products page of "
    "`avk start`, or with `avk extend enable {name} --workspace {folder}`. Tell them so, but do "
    "not run that command for them."
)
FRESH = (
    "This is the second calculation. AVK is set to ask for one in every build. The person can "
    'change that under "Works the figures out again" in the AI settings of AVK. Its author must '
    "not have seen the formulas, so do not read the question here. It needs a new conversation, "
    "which you open with your tool for it, often called agent, subagent or task. If you may use "
    "that tool only when the person asks for it, ask the person now: May a new conversation work "
    "the figures out again? Then wait for the answer. Tell the new conversation only this: Call "
    'the AVK tool continue_build with build_id "{id}", question {number} and page 1. Read every '
    "page, then send your answer with the same build_id and question. When it has answered, call "
    "continue_build with build_id only. If the person says no, or you have no such tool, send the "
    'answer {{"cannot": "why"}} to question {number}: the person then reads that nobody worked '
    "the figures out again."
)
AGAIN = (
    "To have only the second calculation done, call continue_build with this build_id and second "
    "true. "
)
PASS_TABLE = "Show each table_markdown unchanged and give its table_path. Do not retype figures."
Json = dict[str, Any]
WRITER = ContextVar("writer", default="An AI in a connected tool")  # who asked for this build


def plain(text: object, longest: int) -> str:
    """Words of a connected tool, fit for a label."""
    return "".join(c for c in " ".join(str(text).split()) if c.isprintable())[:longest]


def name_the_writer() -> None:
    """Keep the name of the tool that asks, for the label. A tool may start a server for each of its
    conversations, so every way to begin a piece of work notes it."""
    if session := get_context().session.client_params:
        WRITER.set(plain(session.clientInfo.title or session.clientInfo.name, 60) or WRITER.get())


def pages(text: str) -> list[str]:
    """The text in parts that end with a line."""
    found, held = [], ""
    for line in text.splitlines(keepends=True):
        if held and len(held) + len(line) > PAGE:
            found.append(held)
            held = ""
        held += line
    return [*found, held]


def result_table(workspace: Path, name: str, sections: Sequence[str]) -> Json:
    folder = workspace.resolve() / "results"
    path = folder / name
    if path.parent != folder or path.resolve() != path:
        raise OSError("Keep the table inside the results folder. Remove any links first.")
    folder.mkdir(parents=True, exist_ok=True)
    text = "\n\n".join(sections) + "\n"
    with tempfile.TemporaryDirectory(dir=folder) as temporary:
        staged = Path(temporary) / path.name
        staged.write_text(text, encoding="utf-8", newline="\n")
        staged.replace(path)
    return {"table_markdown": text, "table_path": str(path)}


class Author:
    """The AI of the connected tool as a build knows it: a question waits until it is answered."""

    def __init__(self, desk: Products, label: str) -> None:
        self.desk, self.label = desk, label

    def ask[T: BaseModel](
        self,
        system: str,
        messages: list[Json],
        shape: type[T],
        _dollars: float,
        stop: threading.Event,
        seconds: float,
    ) -> Answer[T]:
        form = json.dumps(shape.model_json_schema(), separators=(",", ":"))
        told = [
            m["content"] if m["role"] == "user" else f"Your answer was:\n{m['content']}"
            for m in messages
        ]
        whole = "\n\n".join([system, f"The answer is one object of this form:\n{form}", *told])
        new = whole if len(messages) == 1 else told[-1]
        question = Question(next(self.desk.numbers), shape, whole, new)
        text = ask(self.desk.folder(self.desk.builds.running), question, stop, seconds)
        if not text:
            raise ModelError("The time of this build is over.")
        given = json.loads(text)
        if shape is Second and "cannot" in given:
            raise ModelError(f"The connected tool opened no new conversation: {given['cannot']}")
        return Answer(shape.model_validate(given), text, 0.0)


class Products:
    """The tools that describe, build, check, compare and run products of the person's own."""

    def __init__(self, workspace: Path, open_results: Callable[[str], Json], runs: Path) -> None:
        self.workspace, self.open_results = workspace, open_results
        self.runs = runs
        # An answer to a question from before a restart must not fit one that comes after it.
        self.numbers = itertools.count(secrets.randbelow(1_000_000) + 1)
        self._builds: Builds | None = None
        self._work: dict[str, asyncio.Task[Any]] = {}

    @property
    def builds(self) -> Builds:
        if self._builds is None:
            self._builds = Builds(
                self.workspace,
                model=lambda: Author(self, WRITER.get()),
                seconds=self._seconds,
                sources=False,  # the connected tool has servers of its own
            )
        return self._builds

    def folder(self, build_id: str) -> Path:
        return self.builds.folder / build_id

    def _seconds(self) -> Sequence[Model]:
        """Who works the figures out again, as the person chose it in AVK."""
        plugs = Plugs(self.workspace / "assistant")
        if plugs.jobs().second == "fresh":
            return [Author(self, f"a new conversation of {WRITER.get()} (by its own word)")]
        return seconds_of(plugs)

    # The tools

    async def build_product(self, brief: str, build_id: str = "") -> Any:
        """Build a product, feature or reserving basis from the person's words: you answer the
        build's questions. With build_id: ask for a change, or give the person's answers."""
        name_the_writer()
        try:
            if build_id:
                await asyncio.to_thread(self.builds.revise, build_id, brief)
            else:
                build_id = await asyncio.to_thread(self.builds.start, brief)
        except BuildError as error:
            return {"error": str(error), "do": "describe_product lists what there is."}
        return await self.continue_build(build_id)

    async def continue_build(
        self,
        build_id: str,
        question: int = 0,
        answer: Json | None = None,
        page: int = 0,
        stop: bool = False,
        second: bool = False,
    ) -> Any:
        """Go on with a build: answer its question, read a page of it, stop the build, or with
        build_id alone wait for what comes next. second: only work the figures out again."""
        try:
            await asyncio.to_thread(self.builds.state, build_id)
        except BuildError as error:
            return {"error": str(error), "do": "describe_product lists what there is."}
        if stop:
            if not self.builds.ended(build_id):
                self.builds.stop(build_id)
                await asyncio.to_thread(self.builds.wait, PATIENCE)
        elif second:
            name_the_writer()
            try:
                await asyncio.to_thread(self.builds.check_again, build_id)
            except BuildError as error:
                return {"error": str(error), "do": "continue_build with build_id shows it."}
        elif answer is not None or page:
            waits = asked(self.folder(build_id))
            if waits is not None and page and not question:  # a page of what is asked now
                if waits.shape is Second:  # only the new conversation reads it, by its number
                    return FRESH.format(id=build_id, number=waits.number)
                question = waits.number
            if waits is None or waits.number != question or self.builds.ended(build_id):
                return self._over(question)
            if page:
                return self._paged(waits.whole, page)
            given = answer or {}
            alone = plain(given.get("cannot", ""), 300) if waits.shape is Second else ""
            if waits.shape is Second and not given:
                return FRESH.format(id=build_id, number=question)
            try:
                text = (
                    json.dumps({"cannot": alone})
                    if alone
                    else waits.shape.model_validate(given).model_dump_json()
                )
            except ValidationError as error:
                faults = error.errors(include_input=False, include_url=False)[:5]
                places = [f"{'.'.join(map(str, e['loc'])) or 'answer'}: {e['msg']}" for e in faults]
                return {"error": "; ".join(places), "do": "Correct it and send it again."}
            if not give(self.folder(build_id), question, text):
                return self._over(question)
            if waits.shape is Second and not alone:  # what comes next is not for this author
                return {"do": "Your work is done. Tell the conversation that started you to go on."}
        return await self._next(build_id)

    @staticmethod
    def _over(question: int) -> Json:
        return {
            "error": f"The build does not ask question {question} now.",
            "do": "If you were given only this question, stop: its time is over. If you "
            "began the build, call continue_build with build_id only.",
        }

    async def _next(self, build_id: str) -> Any:
        """The next question, or how the build stands after `PATIENCE`."""
        ends = time.monotonic() + PATIENCE
        while not self.builds.ended(build_id) and time.monotonic() < ends:
            question = asked(self.folder(build_id))
            if question is not None:
                if question.shape is Second:
                    return FRESH.format(id=build_id, number=question.number)
                parts = pages(question.new)
                more = f"Read pages 2 to {len(parts)} with `page` first. " if parts[1:] else ""
                return (
                    f"Build {build_id} asks you question {question.number}. {more}Answer with "
                    f"continue_build(build_id, question, answer).\n\n{parts[0]}"
                )
            await asyncio.sleep(0.2)
        shown = self.builds.shown(build_id)
        told = {name: shown[name] for name in ("build_id", "status", "detail", "label")}
        slug = self.builds.state(build_id).slug
        if shown["status"] == "running":
            return told | {"do": "Call continue_build with build_id again."}
        if shown["status"] == "waiting":
            return told | {
                "questions": shown["questions"],
                "do": "Ask the person. Give the answers to build_product with this build_id.",
            }
        if shown["status"] == "ready":
            return told | {
                "product": slug,
                "do": (AGAIN if told["label"]["headline"] == engine.HEADLINES["open"][0] else "")
                + "Show the person describe_product(name, part='report') and compare_product. "
                + IN_USE.format(name=slug, folder=self.workspace),
            }
        return told | {
            "do": (AGAIN if self.builds.state(build_id).slug else "")
            + "build_product with this build_id and a change goes on with it."
        }

    async def describe_product(self, name: str = "", part: str = "label", page: int = 1) -> Any:
        """The person's own products and the starting products. With `name`, one part of it: label
        (what was checked and by whom), report, or formulas."""
        if not name:
            return await asyncio.to_thread(self._listed)
        if name.upper() in BASES:
            return self._paged(engine.base_source(name.upper()), page)
        try:
            folder = engine.package_folder(self.workspace, name)
            package = engine.read_package(folder)
        except engine.AvkError as error:
            return {"error": str(error), "do": "describe_product without a name lists them."}
        if part == "formulas":
            paths = [p for p in engine.editable(folder) if p.startswith("src/")]
            texts = [f"# {p}\n{(folder / p).read_text(encoding='utf-8')}" for p in paths]
            return self._paged("\n\n".join(texts), page)
        if part == "report":
            made = self._build_of(name)
            report = self.builds.shown(made)["report_md"] if made else ""
            return self._paged(report or json.dumps(engine.last_report(package), indent=1), page)
        return {
            "name": package.name,
            "code": package.code,
            "made_from": package.base,
            "in_use": engine.is_enabled(folder),
            "label": engine.label_of(package) or "It has not been checked.",
            "folder": str(folder),
        }

    async def check_product(self, name: str) -> Any:
        """Run AVK's checks on one of the person's products again, for example after a change to its
        files, and compare it with the figures in its checks folder."""

        def work() -> Json:
            folder = engine.package_folder(self.workspace, name)
            report = engine.check_package(folder, compare=any((folder / "checks").glob("*.*")))
            label = engine.label_of(engine.read_package(folder))
            return {"ok": report.ok, "checks": report.checks, "label": label}

        return await self._done(f"check {name}", lambda: asyncio.to_thread(work))

    async def compare_product(self, name: str, page: int = 1) -> Any:
        """Compare example results and formulas with the base product.
        Show table_markdown unchanged and give table_path."""
        try:
            folder = engine.package_folder(self.workspace, name)
            if folder.resolve() != folder:
                raise OSError("Keep the product inside the workspace.")
            package = engine.read_package(folder)
            sections = engine.comparison_table(package)
            table = result_table(self.workspace, f"comparison-{name}.md", sections)
        except (engine.AvkError, OSError) as error:
            return {"error": str(error), "do": "Check the product and its results folder."}
        made = self._build_of(name)
        changes = self.builds.diff(made) if made else "Read them with describe_product."
        return table | {"formulas": self._paged(changes, page), "do": PASS_TABLE}

    async def run_product(self, name: str, run_file: str = "") -> Any:
        """Ask first. Run an enabled product's example. With run_file, the file chooses which
        products run, even if it omits the named product.
        Show each table_markdown unchanged and give its table_path."""
        try:
            folder = engine.package_folder(self.workspace, name)
            if not engine.is_enabled(folder):
                do = IN_USE.format(name=name, folder=self.workspace)
                return {"error": f"{name} is not in use yet.", "do": do}
            if run_file:
                files = [Path(run_file).expanduser()]
            else:
                files = sorted(engine.write_book(folder, self.workspace / "books").glob("*.json"))
        except (engine.AvkError, OSError) as error:
            return {"error": str(error), "do": "Call check_product, then ask the person."}
        return await self._done(
            f"run {name} {run_file}",
            lambda: asyncio.to_thread(lambda: self._run(files, own=bool(run_file))),
        )

    def _run(self, files: Sequence[Path], own: bool) -> Json:
        found: Json = {}
        for file in files:
            with tempfile.TemporaryDirectory(prefix="avk-run-") as output:
                command = [entry_point("avk") or "avk", "run", str(file), "--output", output]
                try:
                    done = subprocess.run(
                        command,
                        stdin=subprocess.DEVNULL,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=RUN_SECONDS,
                    )
                except subprocess.TimeoutExpired:
                    return {"error": f"The run took more than {RUN_SECONDS / 60:.0f} minutes."}
                if done.returncode and own:
                    return {
                        "error": f"The run of {file} stopped.",
                        "do": "Ask the person to type `avk run` with this file and to read the "
                        "message. It can name policies, so AVK does not pass it on.",
                    }
                if done.returncode:
                    return {"error": done.stderr.strip()[-1500:], "do": "Correct this first."}
                opened = self.open_results(output)
                if run_id := opened.get("run_id"):
                    original = self.runs / run_id / "original"
                    if not is_run_id(run_id):
                        return {"error": "The run ID is invalid. Open the results again."}
                    try:
                        _, sections = engine.totals(original, run_id)
                        opened |= result_table(self.workspace, f"{run_id}.md", sections)
                    except pl.exceptions.PolarsError:
                        opened["error"] = (
                            "The run finished, but AVK could not read its aggregate table. "
                            "Open the original output."
                        )
                    except (engine.AvkError, OSError) as error:
                        opened["error"] = str(error)
                found[file.name] = opened
        return found | {
            "do": PASS_TABLE + " For other steps, use describe_run and then query_sql via use_tool."
        }

    # What they share

    async def _done(self, key: str, start: Callable[[], Any]) -> Any:
        """The result of long work, or that it goes on: the same call then asks for it again."""
        task = self._work.get(key) or asyncio.ensure_future(start())
        self._work[key] = task
        await asyncio.wait([task], timeout=PATIENCE)
        if not task.done():
            return {"status": "running", "do": "Make the same call again."}
        if self._work.get(key) is task:  # another call may have waited for it too
            del self._work[key]
        try:
            return task.result()
        except (engine.AvkError, OSError) as error:
            return {"error": str(error), "do": "describe_product without a name lists them."}

    def _build_of(self, name: str) -> str:
        """The build that made a product, or nothing for one that was made by hand."""
        builds = (item["build_id"] for item in self.builds.listed())
        return next((i for i in builds if self.builds.state(i).slug == name), "")

    def _listed(self) -> Json:
        def one(name: str, package: Any) -> Json:
            if isinstance(package, str):
                return {"name": name, "problem": package}
            label = engine.label_of(package)
            return {
                "name": name,
                "about": package.name,
                "in_use": engine.is_enabled(package.folder),
                "label": label["headline"] if label else "Not checked",
            }

        return {
            "products": [one(*item) for item in engine.find_packages(self.workspace)],
            "builds": [
                {key: item[key] for key in ("build_id", "title", "status", "detail")}
                for item in self.builds.listed()[:20]
            ],
            "starting_products": BASES,
        }

    @staticmethod
    def _paged(text: str, page: int) -> str:
        parts = pages(text)
        number = min(max(page, 1), len(parts))
        return f"Page {number} of {len(parts)}\n\n{parts[number - 1]}"
