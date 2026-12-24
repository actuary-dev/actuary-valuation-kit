"""The builder in the chat: a request becomes a proposal, an approved proposal a build that the
person follows, and the finished product is compared with the one it started from."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from pydantic import Field, ValidationError

from avk_agents.assistant import cards
from avk_agents.assistant.cards import Json, NotFound
from avk_agents.assistant.comparing import Point
from avk_agents.assistant.llm import ChatModel, HttpModel, Tool
from avk_agents.assistant.loop import SYSTEM, Assistant, Emit
from avk_agents.assistant.providers import Connection, Providers
from avk_agents.assistant.specs import RUN, TOOLS, Args, Context, NoArgs, Result
from avk_agents.assistant.studio import Studio
from avk_agents.assistant.tools import Toolbox
from avk_agents.builder.builds import BuildError, Builds
from avk_agents.builder.shapes import BASES

PAUSE = 0.5  # seconds between two looks at a running build

MORE = """
- For a new product, a changed product feature or a new reserving basis, use propose_product. \
Put everything the person said about it in the brief, in their words, and add nothing they did \
not say. When a build has questions, put the person's answers in the brief and name the build.
- A built product is used only after the person presses Use this product on the New products \
page. You cannot do that for them."""


class ProductArgs(Args):
    brief: str = Field(description="What the product does, or the answers or the change wanted")
    build: str | None = Field(None, description="The build this answers or changes")


class PairOfProducts(Args):
    product: str = Field(description="The new product, by code or name")
    other: str = Field(description="The product to compare it with, by code or name")
    run: str | None = Field(
        None, description="Leave empty for the latest run of the new product, or name one. " + RUN
    )
    other_run: str | None = Field(
        None, description="The same for the other product, when it has a run of its own. " + RUN
    )


SPECS: dict[str, tuple[type[Args], str, str]] = {
    "propose_product": (
        ProductArgs,
        "Preparing a new product",
        "Have a new product, product feature or reserving basis built, or an earlier build "
        "changed. Needs approval.",
    ),
    "list_builds": (
        NoArgs,
        "Looking at the new products",
        "The products being built or built already, and how far each one is.",
    ),
    "compare_products": (
        PairOfProducts,
        "Comparing two products",
        "Compare the results of two products that were valued on the same policies.",
    ),
}
BUILD_TOOLS = tuple(
    Tool(name, spec[2], spec[0].model_json_schema()) for name, spec in SPECS.items()
)


class BuildingToolbox(Toolbox):
    def __init__(self, studio: Studio, folder: Path, builds: Builds) -> None:
        super().__init__(studio, folder)
        self.builds = builds

    async def call(self, name: str, arguments: Json | None, context: Context) -> Result:
        if name not in SPECS or arguments is None:
            return await super().call(name, arguments, context)
        try:
            given = SPECS[name][0].model_validate(arguments)
        except ValidationError as error:
            first = error.errors()[0]
            raise NotFound(f"{'.'.join(map(str, first['loc']))}: {first['msg']}") from error
        result: Result = await getattr(self, name)(given, context)
        return result

    async def propose_product(self, args: ProductArgs, context: Context) -> Result:
        state = await asyncio.to_thread(self.builds.available)
        if not state["available"]:
            raise NotFound(str(state["reason"]))
        brief = args.brief.strip()
        if not brief:
            raise NotFound("Say what the product should do.")
        title = "Build a new product"
        if args.build:
            try:
                held = self.builds.shown(args.build)
            except BuildError as error:
                raise NotFound(f"{error} Ask for the list of new products.") from error
            title = f"Go on with {held['title'] or 'the new product'}"
        limits = self.builds.limits
        *first, last = BASES.values()
        return self._propose(
            "build",
            title,
            f"It starts from {', '.join(first).lower()} or {last.lower()}, and is checked "
            "against a second calculation. Your words and an invented example go to the model. "
            f"It ends after {limits.minutes:g} minutes or an estimated {limits.dollars:g} US "
            "dollars at most.",
            {"mode": "build", "tool": "propose_product", "args": args.model_dump()},
            changed=[{"label": "What you asked for", "path": "brief", "before": None}
                     | {"after": brief}],
            confirm="Build it",
        )  # fmt: skip

    @staticmethod
    def edited(proposal: Json, given: list[Json]) -> Json:
        if proposal["plan"]["mode"] != "build":
            return Toolbox.edited(proposal, given)
        brief = next((str(item["after"]) for item in given if item.get("path") == "brief"), "")
        args: Json = proposal["plan"]["args"]
        return args | {"brief": brief.strip() or args["brief"]}

    async def list_builds(self, args: NoArgs, context: Context) -> Result:
        held = await asyncio.to_thread(self.builds.listed)
        if not held:
            return Result("No new product has been asked for yet.")
        rows = [
            {
                "product": item["title"] or item["brief"][:60],
                "state": "in use" if item["enabled"] else item["detail"],
                "build": item["build_id"],
            }
            for item in held
        ]
        columns = (
            ("name", "Product", "text"),
            ("state", "State", "text"),
            ("build", "Build", "text"),
        )
        return Result(
            f"There {'is' if len(rows) == 1 else 'are'} {len(rows)} on the New products page.",
            [cards.table("New products", columns, rows)],
        )

    async def _valued(
        self, product: Json, named: str | None, context: Context, book: str | None = None
    ) -> Point:
        """The run of a product that was named, or its latest one, of one book when given."""
        if named:
            found = await self._run_id(named, context, None)
        else:
            runs = [
                run["id"]
                for run in await self.studio.runs()
                if run["status"] == "completed"
                and product["code"] in run["products"]
                and book in (None, run["workspace"])
            ]
            if not runs:
                raise NotFound(f"There is no finished run of {product['label']} on this book yet.")
            found = runs[0]
        return self._point(await self.studio.run(found), "Base")

    async def compare_products(self, args: PairOfProducts, context: Context) -> Result:
        """What the new product does to each main result, from one run or from one run each."""
        new, old = await self._product(args.product), await self._product(args.other)
        point = await self._valued(new, args.run, context)
        meta = point.detail["run"]
        beside = args.other_run or (meta["id"] if old["code"] in meta["products"] else None)
        usual = await self._valued(old, beside, context, meta["workspace"])
        same = usual.detail["run"]["workspace"] == meta["workspace"]
        before, after = usual.line(old["code"])["values"], point.line(new["code"])["values"]
        known = cards.measures(new["code"], point.detail["run"]["run_type"])
        rows = [
            cards.row(known[name].label if name in known else name, before[name], after[name])
            for name in after
            if name in before
        ]
        if not rows:
            raise NotFound("The two products have no main result in common.")
        card = cards.card(
            "comparison",
            f"{old['label']} and {new['label']}" + (", same book" if same else ""),
            point.detail["run"]["currency"] or "",
            {"rows": rows, "a_label": old["label"], "b_label": new["label"]},
            [usual.source(old["code"], None), point.source(new["code"], None)],
        )
        return Result(cards.moved(rows[0]["label"], rows[0], card["unit"]), [card])


class BuildingAssistant(Assistant):
    """The assistant with the product builder beside it."""

    def __init__(
        self,
        studio: Studio,
        folder: Path,
        builds: Builds,
        *,
        providers: Providers | None = None,
        model: Callable[[Connection], ChatModel] = HttpModel,
    ) -> None:
        super().__init__(studio, folder, providers=providers, model=model)
        self.builds = builds
        self.tools = BuildingToolbox(studio, folder, builds)

    def status(self) -> Json:
        return super().status() | {"builder": self.builds.available()}

    async def _live(
        self, thread: Json, connection: Connection, context: Context, emit: Emit
    ) -> None:
        if thread["prompt"] is None:
            tools = [asdict(tool) for tool in (*TOOLS, *BUILD_TOOLS)]
            thread["prompt"] = {"system": SYSTEM + MORE, "tools": tools}
        await super()._live(thread, connection, context, emit)

    async def _use(
        self,
        thread: Json,
        call_id: str,
        name: str,
        arguments: Json | None,
        context: Context,
        emit: Emit,
    ) -> tuple[Result | None, str]:
        async def named(event: str, data: Json) -> None:
            if event == "tool" and name in SPECS:
                data = data | {"label": SPECS[name][1]}
            await emit(event, data)

        return await super()._use(thread, call_id, name, arguments, context, named)

    async def _approved(self, thread: Json, proposal: Json, emit: Emit) -> None:
        if proposal["plan"]["mode"] != "build":
            await super()._approved(thread, proposal, emit)
            return
        args = proposal["plan"]["args"]
        try:
            build = args["build"]
            if build:
                await asyncio.to_thread(self.builds.revise, build, args["brief"])
            else:
                build = await asyncio.to_thread(
                    self.builds.start, args["brief"], thread["thread_id"]
                )
        except BuildError as error:
            self._tell_model(thread, f'"{proposal["title"]}" did not start: {error}')
            await emit("error", {"message": f"It did not start. {error}", "action": "retry"})
            return
        shown = await self._follow(build, emit)
        said, ideas = _outcome(shown)
        self._tell_model(
            thread, f'The person approved "{proposal["title"]}". Build {build}: {said}'
        )
        await emit("text", {"delta": said})
        await emit("suggestions", {"items": ideas})

    async def _follow(self, build: str, emit: Emit) -> Json:
        """Tell each new step until the build ends or waits for an answer."""
        told: tuple[Any, ...] = ()
        while True:
            state = self.builds.state(build)
            now = (state.stage, state.status, state.detail)
            if now != told:
                await emit("build", {"build_id": build} | dict(zip(
                    ("stage", "status", "detail"), now, strict=True)))  # fmt: skip
                told = now
            if state.status != "running":
                return await asyncio.to_thread(self.builds.shown, build)
            await asyncio.sleep(PAUSE)


def _outcome(shown: Json) -> tuple[str, list[str]]:
    name = shown["title"] or "The product"
    if shown["status"] == "ready":
        return (
            f"{name} is built and every check passes. Open the New products page, read what it "
            "is, and press Use this product if it is what you meant.",
            ["Open the New products page"],
        )
    if shown["status"] == "waiting":
        asked = "\n".join(
            f"{number}. {item['question']} {item['why']} Usual: {item['usual']}"
            for number, item in enumerate(shown["questions"], 1)
        )
        return f"Before I build it, I need to know:\n\n{asked}", ["Use the usual answers"]
    return f"It was not finished. {shown['detail']}", ["Open the New products page"]
