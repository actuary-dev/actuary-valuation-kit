"""The builder in the chat: a request becomes a proposal, an approved proposal a build that the
person follows, and the finished product is compared with the one it started from."""

from __future__ import annotations

import asyncio
import contextlib
import tomllib
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from avk import api
from pydantic import Field, ValidationError

from avk_agents.assistant import cards
from avk_agents.assistant.cards import Json, NotFound
from avk_agents.assistant.comparing import Point
from avk_agents.assistant.llm import ChatModel, HttpModel, Tool
from avk_agents.assistant.loop import SYSTEM, Assistant, Emit
from avk_agents.assistant.providers import Connection, Providers
from avk_agents.assistant.specs import RUN, TOOLS, Args, Context, NoArgs, Result, RunArgs
from avk_agents.assistant.studio import Studio
from avk_agents.assistant.tools import Toolbox
from avk_agents.builder import engine
from avk_agents.builder.builds import BuildError, Builds
from avk_agents.builder.described import (
    CARRIERS,
    PERCENT,
    BasisArgs,
    as_toml,
    in_words,
    numbers,
    product_name,
)
from avk_agents.builder.shapes import BASES

PAUSE = 0.5  # seconds between two looks at a running build

MORE = """
- For a new reserving basis of term assurance, the savings endowment or the immediate annuity, \
use propose_basis. Fill in only what the person said, and tell them which settings keep their \
usual value. If they did not say what the interest is, or whether the premium is gross or net, \
ask. When the basis is in use, compare_bases shows it beside the reserve held and the best \
estimate on their own book. Only when they ask for it to become the reserve held, use \
propose_held_basis, which lists every result that moves.
- For a new product, a changed product feature or any other basis, use propose_product. \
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


class HeldArgs(Args):
    product: str = Field(description="The product with the added basis, by code or name")


class BasesArgs(Args):
    product: str = Field(description="The product with the added basis, by code or name")
    book: str | None = Field(None, description="Book id. Leave out for the one that is open")
    run: str | None = Field(None, description="A finished run of that product. " + RUN)


SPECS: dict[str, tuple[type[Args], str, str]] = {
    "propose_product": (
        ProductArgs,
        "Preparing a new product",
        "Have a new product or product feature built, or an earlier build changed. Needs approval.",
    ),
    "propose_basis": (
        BasisArgs,
        "Preparing a reserving basis",
        "Add a gross or net premium reserving basis, with its own interest and margins, to term "
        "assurance, the savings endowment or the immediate annuity. Needs approval.",
    ),
    "propose_held_basis": (
        HeldArgs,
        "Listing the results that would move",
        "Make an added reserving basis the reserve held. It becomes one more product, and the "
        "approval lists every result that moves. Needs approval.",
    ),
    "compare_bases": (
        BasesArgs,
        "Comparing the reserving bases",
        "Show an added reserving basis beside the reserve held and the best estimate, on the same "
        "policies. Values the book first if that has not been done, which needs approval.",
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

    async def propose_basis(self, args: BasisArgs, context: Context) -> Result:
        try:
            text = as_toml(args)
            basis = engine.fitted(engine.parse_basis(tomllib.loads(text)), args.product)
            engine.formulas(basis, args.product)
        except (engine.AvkError, ValueError) as error:
            raise NotFound(f"{error}. Change that setting.") from error
        return self._propose(
            "build",
            f"Add the basis {basis.name}",
            f"{in_words(basis, args.product)} It becomes a new product beside "
            f"{CARRIERS[args.product].lower()}, which does not change. It is checked against a "
            "second calculation, and nothing is sent to a model.",
            {
                "mode": "basis",
                "tool": "propose_basis",
                "args": args.model_dump(),
                "build": {"base": args.product, "name": product_name(args), "basis": text},
            },
            changed=[
                {"label": PERCENT[name], "path": name, "before": None, "after": value}
                for name, value in numbers(basis).items()
            ],
            confirm="Build it",
        )

    async def propose_held_basis(self, args: HeldArgs, context: Context) -> Result:
        """One more product, in which the basis takes the place of the reserve held."""
        info = await self._product(args.product)
        added = await asyncio.to_thread(engine.added_basis, info["code"])
        if added is None:
            raise NotFound(
                f"{info['label']} has no added reserving basis. Ask for one first, and use it."
            )
        basis, base, text = added
        if basis.held:
            raise NotFound(f"In {info['label']}, the {basis.name} is the reserve held already.")
        text = f"held = true\n{text}"
        try:
            engine.fitted(engine.parse_basis(tomllib.loads(text)), base)
        except engine.AvkError as error:
            raise NotFound(f"{error}.") from error
        moves = await asyncio.to_thread(engine.results_that_move, base)
        title = f"Make the {basis.name} the reserve held"
        ceded = ""
        if base == "TERM" and not basis.reinsurance:
            ceded = "The basis is before reinsurance, so the reserve held takes no credit for it. "
        result = self._propose(
            "build",
            title,
            f"{len(moves)} results of {CARRIERS[base].lower()} move. The table lists every one. "
            f"{ceded}It becomes one more product: {info['label']} and {CARRIERS[base].lower()} "
            "stay as they are. The build stops if any other result moves.",
            {
                "mode": "basis",
                "tool": "propose_held_basis",
                "args": args.model_dump(),
                "build": {
                    "base": base,
                    "name": f"{info['label']} as the reserve held",
                    "basis": text,
                    "moves": moves,
                },
            },
            confirm="Build it",
        )
        rows = [{"result": api.column_label(name), "name": name} for name in moves]
        columns = (("result", "Result", "text"), ("name", "Name in the files", "text"))
        result.cards.append(cards.table("Results that will move", columns, rows))
        return result

    async def compare_bases(self, args: BasesArgs, context: Context) -> Result:
        """The added basis beside the two that every product has, from one run of one book."""
        info = await self._product(args.product)
        added = await asyncio.to_thread(engine.added_basis, info["code"])
        if added is None:
            raise NotFound(f"{info['label']} has no added reserving basis.")
        if args.run:
            return await self._bases(await self._run_id(args.run, context, None), info["code"])
        book, run_file = await self._own_book(added[1], args.book, context)
        for run in await self.studio.runs():
            if (
                (run["workspace"], run["status"]) == (book["id"], "completed")
                and info["code"] in run["products"]
                and not (await self.studio.run(run["id"]))["drift"]
            ):
                return await self._bases(run["id"], info["code"])
        setup: Json = {
            "workspace": book["id"],
            "run_file": run_file,
            "label": f"{book['name']} as {info['label']}"[:120],
            "tables": {},
            "settings": {"Products_to_run": [info["code"]]},
        }
        checks = await self._check([setup])
        seen = checks[0][1]
        result = self._propose(
            "run",
            f"Value {book['name']} on all three bases",
            f"Values the policies of {book['name']} once as {info['label']}, for the reserve "
            "held, the best estimate and the new basis. Your files stay as they are.",
            {
                "mode": "run",
                "tool": "compare_bases",
                "args": args.model_dump() | {"book": book["id"]},
                "setups": [setup],
                "digests": [seen["digest"]],
                "base": None,
                "product": info["code"],
            },
            estimate={
                "seconds": round(seen["timing"]["high"], 1) if seen["timing"] else None,
                "policies": (seen["work"] or {}).get("policies"),
            },
        )
        assert result.proposal is not None
        self._checks[result.proposal["id"]] = checks
        return result

    async def _own_book(self, base: str, named: str | None, context: Context) -> tuple[Json, str]:
        """The book that is named or open, else the newest one that is not a build's example."""
        books = {book["id"]: book for book in await self.studio.books()}
        if named:
            found, file, _ = await self._book(RunArgs(product=base, book=named), context)
            return books[found], file
        examples = {
            f"{(state['title'] or '')} example"
            for state in await asyncio.to_thread(self.builds.listed)
        }
        opened = context.workspace_id
        if context.run_id:
            opened = (await self.studio.run(context.run_id))["run"]["workspace"]
        order = sorted(
            books.values(),
            key=lambda book: (book["id"] == opened, book["name"] not in examples, book["created"]),
            reverse=True,
        )
        for book in order:
            with contextlib.suppress(NotFound):
                _, file, _ = await self._book(RunArgs(product=base, book=book["id"]), context)
                return book, file
        raise NotFound(f"No book has a valuation of {CARRIERS[base]}. Ask me to make a demo book.")

    async def _outcome(self, plan: Json, runs: list[str]) -> Result:
        if plan["tool"] == "compare_bases":
            return await self._bases(runs[-1], plan["product"])
        return await super()._outcome(plan, runs)

    async def _bases(self, run_id: str, code: str) -> Result:
        added = await asyncio.to_thread(engine.added_basis, code)
        if added is None:
            raise NotFound("That product is no longer in use.")
        basis = added[0]
        point = self._point(await self.studio.run(run_id), "Base")
        at = point.source(code, None)
        new = f"CASHFLOWS_RESERVE_{basis.key.upper()}"
        # The best estimate is written with income positive; a liability is its negative.
        wanted = (
            (basis.name, new, 1),
            *([] if basis.held else [("Reserve held", "CASHFLOWS_BE_RESERVES_BE", 1)]),
            ("Best estimate liability", "MCEV_BEL_BE", -1),
        )
        if added[1] == "IMMEDIATE_ANNUITY":  # it reports both as reserves of the contracts
            wanted = (
                wanted[0],
                ("Reserve held", "CASHFLOWS_RESERVE_RESERVING", 1),
                ("Best estimate liability", "CASHFLOWS_RESERVE_BE", 1),
            )
        capital = {}
        if basis.capital and not basis.held:
            capital = {
                "With the reserve held": "CASHFLOWS_REQUIRED_SOLVENCY_CAPITAL_BE",
                f"With the {basis.name}": f"CASHFLOWS_REQUIRED_CAPITAL_{basis.key.upper()}",
            }
        held = await self.studio.get(
            f"/api/runs/{run_id}/series",
            path=point.line(code)["file"],
            columns=[*(name for _, name, _ in wanted), *capital.values()],
        )
        lines = {
            label: [None if v is None else sign * v for v in held[name]]
            for label, name, sign in wanted
        }
        months = [m for m in (1, 12, 60, 120, 240) if m < len(held[new])]
        rows = [
            {"basis": label} | {f"m{month}": values[month] for month in months}
            for label, values in lines.items()
        ]
        columns = [("basis", "Basis", "text")]
        columns += [
            (
                f"m{m}",
                "After 1 month" if m == 1 else f"After {m // 12} year{'s' * (m > 12)}",
                "number",
            )
            for m in months
        ]
        unit = point.detail["run"]["currency"] or ""
        first = {label: cards.money(values[1], unit) for label, values in lines.items()}
        years = {label: values[1::12] for label, values in lines.items()}
        chart = {
            "x": [1 + 12 * year for year in range(len(years[basis.name]))],
            "lines": [{"label": label, "values": values} for label, values in years.items()],
        }
        best = f"the best estimate liability {first['Best estimate liability']}."
        said = f"After one month the {basis.name}, which is the reserve held, is "
        said += f"{first[basis.name]} and {best}"
        if not basis.held:
            said = f"After one month the {basis.name} is {first[basis.name]}. The reserve held is "
            said += f"{first['Reserve held']} and {best}"
        if added[1] == "TERM" and basis.reinsurance:
            said += " All are after reinsurance."
        elif added[1] == "TERM":
            said += f" The {basis.name} is before reinsurance; the rest is after it."
        shown = [
            cards.table(f"{'Two' if basis.held else 'Three'} bases, same policies", columns, rows),
            cards.card("series", "The bases by projection month", unit, chart, [at]),
        ]
        if capital:
            needs = [
                {"basis": label} | {f"m{month}": held[name][month] for month in months}
                for label, name in capital.items()
            ]
            shown.append(cards.table("Capital required", columns, needs))
        return Result(said, shown)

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
        self,
        thread: Json,
        connection: Connection,
        context: Context,
        emit: Emit,
        *,
        approved: bool = False,
    ) -> None:
        if thread["prompt"] is None:
            tools = [asdict(tool) for tool in (*TOOLS, *BUILD_TOOLS)]
            thread["prompt"] = {"system": SYSTEM + MORE, "tools": tools}
        await super()._live(thread, connection, context, emit, approved=approved)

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
        if proposal["plan"]["mode"] not in ("build", "basis"):
            await super()._approved(thread, proposal, emit)
            return
        plan = proposal["plan"]
        args = plan["args"]
        try:
            build = args.get("build")
            if plan["mode"] == "basis":
                build = await asyncio.to_thread(
                    self.builds.describe,
                    brief=f"{proposal['title']}. {proposal['summary']}",
                    thread_id=thread["thread_id"],
                    **plan["build"],
                )
            elif build:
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
