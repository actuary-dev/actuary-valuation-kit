"""The assistant's tools. A model and the offline parser call the same ones.

A tool reads or compares at once. A tool that would run something returns a proposal, and
`Toolbox.approve` is the only way to carry it out.
"""

from __future__ import annotations

import asyncio
import json
import re
import secrets
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Any

import polars as pl
from avk import api
from pydantic import ValidationError

from . import cards, changes, repeating, steps, understood
from .cards import Json, NotFound
from .changes import Change
from .checking import Checker
from .comparing import TOGETHER, Point, cases
from .opening import NotOpen, same
from .outside import Outside, called, edited, shown_arguments
from .reading import OWN, NoBook, listed
from .report import Words
from .specs import (
    SPECS,
    Context,
    DemoArgs,
    ImpactArgs,
    OneRun,
    PairArgs,
    PoliciesArgs,
    RepeatArgs,
    ReportArgs,
    Result,
    RunArgs,
    SensitivityArgs,
    Spec,
    WorkbookArgs,
)
from .studio import Session, Studio, StudioError

Tell = Callable[[Json], Awaitable[None]]
STANDARD = (
    ("mortality", {"multiply_by": 1.1}),
    ("mortality", {"multiply_by": 0.9}),
    ("morbidity", {"multiply_by": 1.1}),
    ("lapse", {"multiply_by": 1.1}),
    ("lapse", {"multiply_by": 0.9}),
    ("expense", {"multiply_by": 1.1}),
    ("interest", {"add": 0.01}),
    ("interest", {"add": -0.01}),
    ("equity", {"multiply_by": 0.8}),
)


IN_RATES = re.compile(r"In rates: (.*?)\.(?= [A-Z]|$)")
PLAIN_ID = re.compile(r"[^\s,;\"]{1,40}")  # one word, so not a sentence about a policy
VALUED_ONLY = re.compile(r"(\w+) supports the Valuation run type only")


class Changed(Exception):
    """What the proposal rests on changed after the person saw it. The text says what."""

    def __init__(
        self, why: str = "The book changed after I showed you this, so I checked it again. "
    ) -> None:
        super().__init__(why)


class Toolbox(Checker):
    """Every tool in `specs` is a method of the same name. A subclass adds tools with both."""

    specs: Mapping[str, Spec] = SPECS

    def __init__(self, studio: Studio, folder: Path) -> None:
        super().__init__(studio)
        self.outside = Outside(folder)
        self.folder = folder / "proposals"
        self.folder.mkdir(parents=True, exist_ok=True)
        self.steps_folder = folder / "steps"
        studio.made.append(self.steps_folder)
        self._checks: dict[str, list[tuple[Session, Json]]] = {}
        self._built_on: set[str] = set()  # runs whose cases build on each other
        self._before: dict[str, str] = {}  # a run with changed tables, and the one without them
        self.named_here: set[str] = set()  # runs whose label the assistant wrote from the changes
        self._rates: dict[str, str] = {}  # what a run changed, on the book's own rates
        self._walks: dict[str, Json] = {}  # runs that split a change into steps, with their plans
        for path in self.folder.glob("*.json"):
            self._remember(json.loads(path.read_text(encoding="utf-8")))

    async def call(
        self, name: str, arguments: Json | None, context: Context, said: str = ""
    ) -> Result:
        """Run one tool. A refusal is raised as NotFound or StudioError, in plain English.
        `said` is what the person wrote: a file whose full path they gave is theirs to open."""
        spec = self.specs.get(name)
        if arguments is None:
            raise NotFound("The arguments could not be read. Send them as one JSON object.")
        if spec is None:
            return await self._own_tool(name, arguments)
        try:
            given = spec[0].model_validate(arguments)
        except ValidationError as error:
            first = error.errors()[0]
            place = ".".join(str(part) for part in first["loc"])
            raise NotFound(f"{place}: {first['msg']}") from error
        try:
            result: Result = await getattr(self, name)(given, context)
        except NotOpen as held:
            words = said.replace("/", "\\").lower()
            named = [p for p in held.files if same(p).replace("/", "\\").lower() in words]
            if not named:
                return self._ask_to_open(held, name, arguments, context)
            self.studio.allowed.add(held.book, named)
            return await self.call(name, arguments, context)
        return result

    def _ask_to_open(self, held: NotOpen, tool: str, arguments: Json, context: Context) -> Result:
        """A proposal to open files outside a book, after which the request goes on."""
        one = len(held.files) == 1
        return self._propose(
            "change",
            f"Open {'a file' if one else f'{len(held.files)} files'} outside the book",
            f"To do this I need {'a file' if one else 'files'} outside the folder of "
            f'"{held.name}": '
            f"{', '.join(held.files)}. If you allow {'it' if one else 'them'}, the chat can show "
            f"what is in {'it' if one else 'them'}, and an AI model you have connected can read "
            "it. If you do not know a file listed here, do not allow it. Or copy the files into "
            "the book's folder and write the new paths in the run file, or run the book on the "
            "Run setup page.",
            {"mode": "files", "tool": tool, "args": arguments, "book": held.book,
             "files": held.files, "context": asdict(context)},
            confirm="Allow and go on",
        )  # fmt: skip

    async def _own_tool(self, name: str, arguments: Json) -> Result:
        """A tool of the person's own servers: at once if it only reads, else a proposal."""
        tool = await self.outside.tool(name)
        if tool.read_only:
            return await self.outside.use(tool, arguments)
        return self._propose(
            "change",
            f"Use {called(tool)} from {tool.server}",
            f"This may change something in {tool.server}, outside AVK. Check what is sent.",
            {"mode": "outside", "tool": name, "args": arguments, "server": tool.server,
             "mark": self.outside.mark(tool.server)},
            changed=shown_arguments(arguments),
            confirm="Allow it once",
        )  # fmt: skip

    # Proposals: kept on disk, so an approval survives a restart ---------------------------------

    def _remember(self, proposal: Json) -> None:
        plan = proposal["plan"]
        runs = proposal.get("runs") or []
        if plan["mode"] in ("run", "impacts"):
            self.named_here.update(run for run in runs if run != plan["base"])
        if runs and (plan["mode"] == "run" or (plan["mode"] == "steps" and plan["in_one_run"])):
            self._built_on.add(runs[-1])
        if runs and (rates := IN_RATES.search(proposal["summary"])):
            self._rates[runs[-1]] = rates[1]
        if len(runs) > 1 and plan["mode"] == "run":
            self._before[runs[-1]] = runs[0]
        if plan["mode"] == "steps":
            walk = {key: value for key, value in plan.items() if key != "setups"}
            walk |= {"runs": runs, "finished": bool(proposal.get("finished"))}
            self._walks.update(dict.fromkeys(runs, walk))

    def before(self, run_id: str) -> str | None:
        return self._before.get(run_id)

    def in_rates(self, run_id: str) -> str:
        return self._rates.get(run_id, "")

    def in_order(self, run_id: str) -> bool:
        return run_id in self._built_on

    def steps_ends(self, run_id: str | None) -> Json | None:
        return self._walks.get(run_id or "")

    def steps_done(self, opening: str, closing: str, product: str) -> Json | None:
        wanted = (opening, closing, product)
        for plan in reversed(self._walks.values()):
            held = (plan["opening"], plan["closing"], plan["product"])
            if plan["finished"] and held == wanted:
                return plan
        return None

    async def offer_steps(self, a: Point, b: Point, product: str, words: str | None) -> Result:
        """Propose the runs that lead from `a` to `b`: one with cases, or one for each step."""
        info = (await self.studio.products())[product]
        first = a.detail["setup"]
        for point in (a, b):
            await self.studio.only_own(point.detail["run"]["workspace"], run=point.run)
        label = f"Steps from {a.label} to {b.label}"
        # Some products are valued without cases, and some refuse a policy that starts after the
        # valuation date: then each step is a run of its own, or the date is the first step.
        ways = [(one, early) for one in (True, False) for early in (False, True)]
        if first.get("policies"):  # a selection does not cut the policy file of a case
            ways = ways[2:]
        refused: Exception | None = None
        for in_one_run, date_first in ways:
            folder = self.steps_folder / f"{a.run}-{b.run}-{product}-{date_first:d}"
            try:
                found = await asyncio.to_thread(
                    steps.between,
                    self.studio.run_folder(a.run) / "run.json",
                    self.studio.run_folder(b.run) / "run.json",
                    product, info["policy_table"], folder, date_first=date_first,
                )  # fmt: skip
                if not found.cases:
                    why = f"They differ only in {listed(found.left)}." if found.left else ""
                    raise NotFound(f"The two runs read the same inputs. {why}".strip())
                setups = steps.setups(first, product, label, found, in_one_run=in_one_run)
                checks = await self._check(setups)
                break
            except OSError:
                raise NotFound("The files of these runs cannot be read any more.") from None
            except (StudioError, api.AvkError, ValueError) as error:
                refused = error
        else:
            raise NotFound(f"{str(refused).rstrip('.')}.")
        count = len(found.cases)
        return self._propose(
            "run",
            "Split the change into steps",
            f"Values {a.label} again with {count} {'change' if count == 1 else 'changes'} made one "
            f"after another: {'; '.join(found.labels.values())}. What they leave is shown as "
            "unexplained.",
            {"mode": "steps", "tool": "explain_movement", "setups": setups, "base": None,
             "in_one_run": in_one_run,
             "opening": a.run, "closing": b.run, "product": product,
             "labels": found.labels, "left": found.left, "measure": words,
             "args": {"run_a": a.run, "run_b": b.run, "measure": words}},
            checks=checks,
        )  # fmt: skip

    def save(self, proposal: Json) -> None:
        path = self.folder / f"{proposal['id']}.json"
        part = path.with_suffix(".part")
        part.write_text(json.dumps(proposal), encoding="utf-8")
        part.replace(path)

    def load(self, proposal_id: str) -> Json | None:
        path = self.folder / f"{proposal_id}.json"
        if not proposal_id.isalnum() or not path.is_file():
            return None
        return dict(json.loads(path.read_text(encoding="utf-8")))

    def _propose(
        self,
        kind: str,
        title: str,
        summary: str,
        plan: Json,
        *,
        changed: list[Json] | None = None,
        checks: list[tuple[Session, Json]] | None = None,
        estimate: Json | None = None,
        confirm: str = "Run it",
        understood: str = "",
    ) -> Result:
        """Keep a proposal. `checks` are the engine's own of its runs, which an approval starts."""
        if checks:
            seen = [each for _, each in checks]
            plan["digests"] = [each["digest"] for each in seen]
            times = [each["timing"] for each in seen]
            # A run beside the one with the changes values the same policies again.
            counts = [(each["work"] or {}).get("policies") for each in seen]
            estimate = {
                "seconds": round(sum(time["high"] for time in times), 1) if all(times) else None,
                "policies": sum(n or 0 for n in counts)
                if plan["mode"] == "impacts"
                else counts[-1],
            }
        proposal = {
            "id": secrets.token_hex(8),
            "kind": kind,
            "title": title,
            "summary": summary,
            "changes": changed or [],
            "estimate": estimate,
            "confirm_label": confirm,
            "state": "open",
            "understood": understood,
            "plan": plan,
        }
        self.save(proposal)
        if checks:
            self._checks[str(proposal["id"])] = checks
        return Result(f"{summary} Nothing runs until you approve it.", proposal=proposal)

    async def _check(self, setups: list[Json]) -> list[tuple[Session, Json]]:
        """Have the engine check each setup, each in a session of its own."""
        for setup in setups:
            await self.studio.only_own(
                setup["workspace"],
                setup["run_file"],
                files=(setup.get(steps.FROM_FILES) or {}).values(),
            )
        setups = [await asyncio.to_thread(steps.filled, setup) for setup in setups]
        sessions = [self.studio.session() for _ in setups]
        try:
            seen = await asyncio.gather(
                *(session.check(setup) for session, setup in zip(sessions, setups, strict=True))
            )
        except StudioError as error:
            only = VALUED_ONLY.search(str(error))
            if only is None:
                raise
            raise StudioError(
                f"The engine does not try changed assumptions on {api.product_label(only[1])}. "
                "Change its tables on the Assumptions page, or name another product."
            ) from error
        return list(zip(sessions, seen, strict=True))

    async def _again(self, setups: list[Json]) -> list[tuple[Session, Json]]:
        """The check of an approved setup, which must not need more than the person saw."""
        try:
            return await self._check(setups)
        except NotOpen as held:
            raise Changed from held

    async def _in_rates(self, book: str, run_file: str, info: Json, wanted: list[Change]) -> str:
        """Every change in its other form, with one of the book's own rates before and after."""
        each = [
            await changes.in_rates(self.studio, book, run_file, info, change) for change in wanted
        ]
        return f"In rates: {'; '.join(each)}."

    async def _unchanged(self, book: str, run_file: str) -> str | None:
        """A finished run of the book as it is now, to compare a changed one with."""
        for run in await self.studio.runs():
            if (
                (run["workspace"], run["run_file"], run["status"]) == (book, run_file, "completed")
                and not run["changes"]
                and not (await self.studio.run(run["id"]))["drift"]
            ):
                return str(run["id"])
        return None

    async def _propose_checked(self, args: Any, context: Context, *, together: bool) -> Result:
        try:
            book, run_file, info = await self._book(args, context)
        except NoBook as none:
            result = await self.propose_demo(DemoArgs(product=none.product or "TERM"), context)
            if result.proposal is None:
                result.say = f"{none} {result.say}"
                return result
            if args.changes:
                info = await self._product(result.proposal["plan"]["product"])
                result.proposal["understood"] = understood.invented(
                    info["label"],
                    result.proposal["plan"]["body"]["count"],
                    [changes.describe(one) for one in args.changes],
                )
            result.say = (
                f"{none} To value your own, open Import policies and choose your Excel or CSV "
                f"list. To see a result first, approve the invented book. {result.say}"
            )
            return result
        wanted = args.changes
        if not together and not wanted:
            wanted = [
                Change(assumption=name, **amount)
                for name, amount in STANDARD
                if name in info["supported_shocks"]
            ]
        if together:
            wanted, done = await changes.apply(self.studio, book, run_file, info, wanted)
            shocks, tables, notes = done.shocks, done.tables, done.notes
        else:
            found: list[Change] = []
            shocks, tables, notes = [], {}, []
            for change in wanted:
                one, done = await changes.apply(self.studio, book, run_file, info, [change])
                if done.tables:
                    raise NotFound(
                        f"{changes.describe(one[0])} changes part of a table, which needs its own "
                        "run. Ask for that change alone."
                    )
                shocks, found = shocks + done.shocks, found + one
            wanted = found
        words = [changes.describe(change) for change in wanted]
        if args.measure:  # an unknown figure is better refused before the run than after
            cards.pick(args.measure, info["headline_metrics"], cards.measures(info["code"]))
        name = next((b["name"] for b in await self.studio.books() if b["id"] == book), book)
        label = (
            ("; ".join(words) if together else f"Sensitivities of {name}")
            if words
            else f"{name}, no changes"
        )
        setup: Json = {
            "workspace": book,
            "run_file": run_file,
            "label": label[:120],
            "tables": tables,
        }
        if shocks:
            carried: Json = {}
            cases: list[Json] = []
            for place, (change, shock) in enumerate(shocks):
                carried = (carried if together else {}) | {change.assumption: shock}
                first = place == 0 or not together
                cases.append({"Name": changes.case_name(change, first), "Shocks": dict(carried)})
            if len({case["Name"].lower() for case in cases}) < len(cases):
                raise NotFound("Two of these changes are the same. Give each one once.")
            setup["settings"] = {"Run_Type": "Sensitivities", "Cases": cases}
        setups = [setup]
        base = None
        if tables:
            base = await self._unchanged(book, run_file)
            if base is None:
                setups.insert(
                    0, {"workspace": book, "run_file": run_file, "label": f"{name}, no changes"}
                )
        checks = await self._check(setups)
        plan = {
            "mode": "run" if together else "sensitivities",
            "tool": "propose_run" if together else "propose_sensitivities",
            "args": args.model_dump(exclude_none=True)
            | {"changes": [change.model_dump(exclude_none=True) for change in wanted]}
            | {"book": book, "run_file": run_file, "product": info["code"]},
            "setups": setups,
            "base": base,
            "product": info["code"],
            "measure": args.measure,
            "table_changes": [changes.describe(change) for change in done.table_changes]
            if together
            else [],
        }
        if not words:
            title, summary = f"Run {name}", f"Values {name} as it is, from {run_file}."
        elif together:
            title = f"Run {name} with {words[0][0].lower()}{words[0][1:]}"
            if len(words) > 1:
                title += f" and {len(words) - 1} more"
            summary = (
                f"Values {name} before and after these changes: {listed(words)}. "
                "Your files stay as they are."
            )
        else:
            title = f"Try {len(words)} changes on {name}"
            summary = f"Values {name} once for each change: {'; '.join(words)}."
        summary = " ".join([summary, *notes])
        if words:
            summary += " " + await self._in_rates(book, run_file, info, wanted)
        if len(setups) > 1:
            summary += " It also runs the book with no changes, to compare with."
        return self._propose(
            "change" if words else "run",
            title,
            summary,
            plan,
            changed=changes.shown(wanted),
            checks=checks,
            understood=understood.line(
                [checks[-1][1]],
                [f"{name} ({info['label']})"],
                run_file,
                words,
                how="all at the same time" if together else "each on its own",
                measure=args.measure,
            ),
        )

    async def propose_run(self, args: RunArgs, context: Context) -> Result:
        return await self._propose_checked(args, context, together=True)

    async def propose_sensitivities(self, args: SensitivityArgs, context: Context) -> Result:
        return await self._propose_checked(args, context, together=False)

    async def propose_impacts(self, args: ImpactArgs, context: Context) -> Result:
        """One run a product, with a case for each change alone and one for all of them."""
        wanted = args.changes or [
            Change(assumption=name, **amount) for name, amount in dict(reversed(STANDARD)).items()
        ]
        if len(wanted) == 1:
            return await self.propose_run(
                RunArgs(
                    changes=wanted,
                    product=args.products[0] if args.products else None,
                    measure=args.measure,
                ),
                context,
            )
        products: list[str | None] = list(args.products) or [None]
        if [str(name).lower() for name in products] == ["all"]:
            files = [
                f for b in await self.studio.books() for f in await self.studio.run_files(b["id"])
            ]
            held = {str(code) for file in files for code in file["products"]}
            products = [*sorted(held)] if held else [None]
        setups, checks, codes, notes, used = [], [], [], [], []
        for product in products:
            try:
                setup, info, kept = await self._impact_setup(wanted, product, args, context)
                checks += await self._check([setup])
            except NoBook as none:
                if len(products) == 1:
                    return await self._propose_checked(
                        RunArgs(product=none.product), context, together=True
                    )
                notes.append(str(none))
                continue
            except (NotFound, StudioError) as error:
                if len(products) == 1:
                    raise
                notes.append(f"{(await self._product(product))['label']} is left out: {error}")
                continue
            setups.append(setup)
            codes.append(info["code"])
            used += [change for change in kept if change not in used]
            if len(kept) < len(wanted):
                left = [changes.subject(c).lower() for c in wanted if c not in kept]
                notes.append(f"{info['label']} does not depend on {listed(left)}.")
        if not setups:
            raise NotFound(" ".join(notes))
        words = [changes.describe(change) for change in used]
        first, info = setups[0], await self._product(codes[0])
        rates = await self._in_rates(first["workspace"], first["run_file"], info, used)
        names = listed([api.product_label(code) for code in codes])
        return self._propose(
            "change",
            f"Show what {len(words)} assumption changes do",
            " ".join(
                [
                    f"Values {names} with each change alone and with all together: "
                    f"{'; '.join(words)}. Your files stay as they are.",
                    rates,
                    *notes,
                ]
            ),
            {"mode": "impacts", "tool": "propose_impacts", "setups": setups, "base": None,
             "product": codes[0], "products": codes, "measure": args.measure,
             "args": args.model_dump(exclude_none=True)
             | {"changes": [change.model_dump(exclude_none=True) for change in wanted]}},
            changed=changes.shown(wanted),
            checks=checks,
            understood=understood.line(
                [seen for _, seen in checks],
                [api.product_label(code) for code in codes],
                listed(sorted({setup["run_file"] for setup in setups})),
                words,
                how="each on its own and all together",
                measure=args.measure,
            ),
        )  # fmt: skip

    async def _impact_setup(
        self, wanted: list[Change], product: str | None, args: ImpactArgs, context: Context
    ) -> tuple[Json, Json, list[Change]]:
        book, run_file, info = await self._book(RunArgs(product=product), context)
        if args.measure:
            cards.pick(args.measure, info["headline_metrics"], cards.measures(info["code"]))
        kept = [
            change
            for change in wanted
            if changes.family(change.assumption) in (None, *info["supported_shocks"])
        ]
        if len(kept) < 2:
            raise NotFound(
                f"{info['label']} depends on fewer than two of these. "
                f"You can change: {', '.join(info['supported_shocks'])}."
            )
        order, done = await changes.apply(self.studio, book, run_file, info, kept)
        cases: dict[int, Json] = {}
        whole: Json = {"Name": TOGETHER, "Shocks": {}}
        for change, shock in done.shocks:
            whole["Shocks"][change.assumption] = shock
            name = changes.case_name(change, True)
            cases[id(change)] = {"Name": name, "Shocks": {change.assumption: shock}}
        folder = self.folder.parent / "impacts" / secrets.token_hex(8)
        places: Json = {}
        for change, (table, held) in zip(done.table_changes, done.tables.items(), strict=True):
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / f"{table}.csv"
            pl.DataFrame(held["rows"], schema=held["columns"], orient="row").write_csv(target)
            places[table] = {"Path": str(target)}
            own = {"Tables": {table: places[table]}}
            cases[id(change)] = {"Name": changes.case_name(change, True), "Overrides": own}
        if places:
            whole["Overrides"] = {"Tables": places}
        setup = {
            "workspace": book,
            "run_file": run_file,
            "label": f"Impact of {len(kept)} changes on {info['label']}"[:120],
            "tables": {},
            "settings": {
                "Run_Type": "Sensitivities",
                "Cases": [*(cases[id(c)] for c in order), whole],
            },
        }
        return setup, info, kept

    async def propose_workbook(self, args: WorkbookArgs, context: Context) -> Result:
        run_id = await self._run_id(args.run, context, context.run_id)
        meta = (await self.studio.run(run_id))["run"]
        product = (await self._product(args.product))["code"] if args.product else None
        if product is None:
            product = (
                context.product if context.product in meta["products"] else meta["products"][0]
            )
        if args.policies:
            code = str(product)
            args.policies = await self._known_policies(args.policies, run_id, meta, code)
        count = len(args.policies)
        who = listed(args.policies) if 0 < count <= 3 else f"{count or args.first} policies"
        body = {"product": product} | (
            {"policies": args.policies} if args.policies else {"first": args.first}
        )
        return self._propose(
            "run",
            f"Make a workbook for {who}",
            f"Builds an Excel workbook with live formulas for {who} of {meta['label']}, "
            "and checks it against the run.",
            {"mode": "workbook", "tool": "propose_workbook", "run": run_id, "body": body,
             "args": args.model_dump() | {"run": run_id, "product": product}},
            changed=[] if args.policies else [_count("First policies", "first", args.first)],
            confirm="Make it",
        )  # fmt: skip

    async def _known_policies(
        self, wanted: list[str], run_id: str, meta: Json, product: str
    ) -> list[str]:
        """Policy numbers as the run's own policy file writes them. An unknown one is refused."""
        table = (await self.studio.products())[product]["policy_table"]
        data = await self._data(run_id, meta["workspace"], table)
        key = api.identifier_column(data.columns) if data is not None else None
        if data is None or key is None:
            raise NotFound(
                "I cannot look these policy numbers up, because the policy file of that run "
                "cannot be read or has no policy numbers. Ask for the first 5 policies instead."
            )
        held = data[key].cast(pl.String).drop_nulls().str.strip_chars()
        asked = [name.strip() for name in wanted]
        kept = held.filter(held.str.to_lowercase().is_in([name.lower() for name in asked]))
        # Two numbers can differ in capitals only, so the one written exactly comes first.
        exact, loose = set(kept), {name.lower(): name for name in reversed(kept.to_list())}
        found = {name: name if name in exact else loose.get(name.lower()) for name in asked}
        if unknown := [name for name, own in found.items() if own is None]:
            named = [f'"{name}"' for name in unknown if PLAIN_ID.fullmatch(name)][:5]
            what = f"no policy {' or '.join(named)}" if named else "no policy of that name"
            first = " or ".join(held.head(3))
            raise NotFound(
                f'There is {what} in "{meta["label"]}". Write the policy numbers as in the policy '
                f"file, such as {first}, or ask for the first 5 policies."
            )
        return list(dict.fromkeys(name for name in found.values() if name is not None))

    async def propose_report(self, args: ReportArgs, context: Context) -> Result:
        """What the report would hold. It is written from the runs as they are on approval."""
        a, b = await self._report_ends(args, context)
        product = self._shared(a, b, context)
        await self._checked(a, b)
        lead = self._lead(a, b, product, args.measure)
        label = api.product_label(product)
        alone = (a.run, a.case) == (b.run, b.case)
        subject = lead.label
        if subject[1:2].islower():  # not "IFRS 17"
            subject = subject[:1].lower() + subject[1:]
        tried = cases(b.detail) if a.run == b.run else []
        separate = len(tried) > 1 and tried[-1] != TOGETHER and not self.in_order(b.run)
        what = "" if alone else "sensitivities of " if separate else "change in "
        day = understood.on_date(b.detail["run"]["valuation_date"])
        title = f"{label} at {day}: {what}{subject}"
        if a.run != b.run:
            named = f'from "{a.label}" to "{b.label}"'
        else:
            named = f'from "{b.label}"' + (
                ""
                if alone
                else ", each change on its own"
                if separate
                else ", before and after its changes"
            )
        who = "It holds no policy numbers."
        if args.policies and not alone:
            pair = PoliciesArgs(measure=lead.name, count=args.policies)
            if a.run != b.run:
                pair = pair.model_copy(update={"run_a": a.run, "run_b": b.run})
            seen = await self.largest_policies(pair, Context(product=product, run_id=b.run))
            ids = [str(row["policy"]) for card in seen.cards for row in card["data"]["rows"]]
            who = f"It names these policies: {', '.join(ids)}." if ids else who
        elif args.policies:
            who = "It is about one run without a change, so it names no policy."
        result = self._propose(
            "run",
            "Write a report" + (f" for {args.audience}" if args.audience else ""),
            f"One to two pages on {subject}, {named}: the answer, "
            f"{'' if alone else 'what changed it, why, '}the policies and assumptions behind it, "
            f"what is open and how to check it. {who} It also makes a review pack of the same "
            "results, so that others can check them.",
            {"mode": "report", "tool": "propose_report", "report": secrets.token_hex(8),
             "title": title, "audience": args.audience, "product": product, "measure": lead.name,
             "a": {"run": a.run, "case": a.case}, "b": {"run": b.run, "case": b.case},
             "args": args.model_dump() | {"run_a": None if a.run == b.run else a.run,
                                          "run_b": b.run}},
            changed=[] if alone else [_count("Policies named", "policies", args.policies)],
            confirm="Write it",
        )  # fmt: skip
        result.say = result.say.replace("Nothing runs until", "Nothing is written until")
        return result

    async def _new_policies(
        self, words: str | None, meta: Json, old: dict[str, Path], table: str
    ) -> repeating.Source | list[str]:
        """The new policies some words mean, or the ones to choose from."""
        product = meta["products"][0]
        books = await self.studio.books()

        async def of_book(book: Json) -> repeating.Source | None:
            for item in await self.studio.run_files(book["id"]):
                if product in item["products"] and not item["problem"]:
                    path = Path(book["folder"]) / item["file"]
                    files = await asyncio.to_thread(repeating.policy_files, path, product)
                    if table in files:
                        return repeating.Source(book["name"], files)
            return None

        if words:
            text = words.strip().strip("\"'")
            path = Path(text)
            if not path.is_absolute():
                path = old[table].parent / text
            if path.suffix.lower() in (".xlsx", ".xls", ".txt"):
                raise NotFound(f"{path.name} has to be read in first. {repeating.OTHER}")
            if path.suffix.lower() in repeating.READABLE:
                if not path.is_file():
                    raise NotFound(f"There is no file {path}. Write its full path.")
                return repeating.Source(path.name, {table: path})
            named = next((b for b in books if text.lower() in (b["id"], b["name"].lower())), None)
            found = await of_book(named) if named else None
            if found:
                return found
            raise NotFound(f'I found no policies called "{words}". Write the file\'s full path.')
        fresh = await asyncio.to_thread(repeating.newer, old[table], str(meta["finished"] or ""))
        found_now = [repeating.Source(path.name, {table: path}) for path in fresh]
        for book in books:
            if str(book["created"]) > str(meta["created"]):
                found_now += filter(None, [await of_book(book)])
        return found_now[0] if len(found_now) == 1 else [source.name for source in found_now]

    async def propose_repeat(self, args: RepeatArgs, context: Context) -> Result:
        """The last run again with new policies and a new date."""
        run_id = await self._run_id(args.run, context, context.run_id)
        detail = await self.studio.run(run_id)
        meta = detail["run"]
        if len(meta["products"]) != 1:
            raise NotFound(
                "That run values several products, each with its own policy file. Repeat a run of "
                "one product, or change the files on the Run setup page."
            )
        product, run_file = meta["products"][0], self.studio.run_folder(run_id) / "run.json"
        table = (await self.studio.products())[product]["policy_table"]
        await self.studio.only_own(meta["workspace"], run=run_id)
        old = await asyncio.to_thread(repeating.policy_files, run_file, product)
        if table not in old:
            raise NotFound("I cannot read which policies that run valued. Choose another run.")
        new = await self._new_policies(args.policies, meta, old, table)
        if isinstance(new, list):
            when = f" at {args.date}" if args.date else ""
            say = f'To repeat "{meta["label"]}", I need the new policies. '
            if not new:
                say += (
                    f"No new file has appeared beside {old[table].name} since that run. Write the "
                    "full path of the new file, or import it first."
                )
                return Result(say, buttons=["Import my policies"])
            say += "Which of these should I use?"
            return Result(say, buttons=[f'Repeat the last run with "{n}"{when}' for n in new[:3]])
        lacking = sorted(set(old) - set(new.files))
        if lacking:
            raise NotFound(
                f"{api.product_label(product)} also reads {listed(lacking)} for each policy. Link "
                "a folder that holds all these files on the Books page, then name that book here."
            )
        await self.studio.only_own(meta["workspace"], files=map(str, new.files.values()))
        seen = await asyncio.to_thread(repeating.compared, run_file, table, new.files[table])
        last = str(meta["valuation_date"])[:10]
        given = repeating.valuation_date(args.date, last)
        day = given or (seen.stamp if seen.stamp and seen.stamp > last else None)
        why = "" if given else " as its policies are dated" if day else ", the next month end"
        day = day or repeating.next_month_end(last)
        setup = detail["setup"] | {
            "label": f"{re.sub(r' at [0-9-]{10}$', '', meta['label'])} at {day}"[:120],
            "settings": (detail["setup"].get("settings") or {}) | {"Valuation_Date": day},
            "files": {
                name: path
                for name, path in (detail["setup"].get("files") or {}).items()
                if name not in new.files
            },
            steps.FROM_FILES: {name: str(path) for name, path in new.files.items()},
            "policies": None,
        }
        checks = await self._check([setup])
        checked = checks[0][1]
        rows = [
            {"what": "Valuation date", "last": last, "now": day},
            {"what": "Policy file", "last": old[table].name, "now": new.name},
            {"what": "Policies", "last": f"{seen.before:,}", "now": f"{seen.after:,}"},
            {"what": "New policies", "last": "-", "now": f"{seen.joined:,}"},
            {"what": "Policies that left", "last": "-", "now": f"{seen.left:,}"},
            {"what": "Policies with changed data", "last": "-", "now": f"{seen.changed:,}"},
        ]
        scope = (detail.get("record") or {}).get("scope") or {}
        other = list(repeating.differences(scope, checked.get("scope") or scope))
        books = {book["id"]: book for book in await self.studio.books()}
        book_file = Path(books[meta["workspace"]]["folder"]) / meta["run_file"]
        other += await asyncio.to_thread(
            lambda: list(repeating.settings_changed(run_file, book_file, setup["settings"]))
        )
        rows += [{"what": what, "last": was, "now": now} for what, was, now in other]
        kept = (
            f"Also different: {listed([what for what, *_ in other][:4])}."
            if other
            else "All settings and assumptions are as last time."
        )
        shown = cards.table(
            "What differs from the last time",
            (("what", "What", "text"), ("last", meta["label"], "text"), ("now", "Now", "text")),
            rows,
        )
        shown["sources"] = [self._point(detail).source(product, None)]
        path = new.files[table]  # beside the last file, the name alone says which
        source = args.policies or (path.name if path.parent == old[table].parent else str(path))
        result = self._propose(
            "run",
            f"Repeat {meta['label']} at {day}",
            f'Values the {seen.after:,} policies of {new.name} at {day}{why}, the way "'
            f'{meta["label"]}" did. {kept} Your files stay as they are.',
            {"mode": "repeat", "tool": "propose_repeat", "setups": [setup], "base": None,
             "opening": run_id, "product": product,
             "args": {"run": run_id, "date": day,
                      "policies": source}},
            changed=[
                {"label": "Valuation date", "path": "date", "before": last, "after": day},
                {"label": "Policies from", "path": "policies", "before": old[table].name,
                 "after": source},
            ],
            checks=checks,
            understood=understood.line(
                [checked],
                [f"{api.product_label(product)} from {new.name}"],
                f"{meta['run_file']} as \"{meta['label']}\" used them",
                besides=kept,
            ),
        )  # fmt: skip
        result.cards = [shown]
        return result

    async def propose_demo(self, args: DemoArgs, context: Context) -> Result:
        info = await self._product(args.product)
        if info["code"] not in api.demo_products():
            books = [api.product_label(code) for code in api.demo_products()]
            return Result(
                f"There is no invented book for {info['label']}. To value your own policies, open "
                "Import policies and choose your Excel or CSV list. To see a result first, take an "
                f"invented book of another product. There is one for {listed(books)}.",
                buttons=[OWN, *(f"Make a demo book of {name}" for name in books[:1] + books[-1:])],
            )
        body = {"product": info["code"], "count": args.policies}
        return self._propose(
            "run",
            f"Value an invented {info['label']} book",
            f"Makes a book of {args.policies:,} invented {info['label']} policies with every "
            "assumption filled in, and values it.",
            {"mode": "demo", "tool": "propose_demo", "body": body, "product": info["code"],
             "args": args.model_dump() | {"product": info["code"]}},
            changed=[_count("Policies", "policies", args.policies)],
            confirm="Make and value it",
            understood=understood.invented(info["label"], args.policies),
        )  # fmt: skip

    # Carrying out an approval ---------------------------------------------------------------------

    @staticmethod
    def edited(proposal: Json, given: list[Json]) -> Json:
        """The tool's arguments with the person's own numbers in place."""
        args: Json = json.loads(json.dumps(proposal["plan"]["args"]))
        if proposal["plan"]["mode"] == "outside":
            return edited(args, given)
        known = {item["path"] for item in proposal["changes"]}
        for item in given:
            path = str(item.get("path"))
            if path not in known:
                raise NotFound("That change is not part of this proposal. Ask for it in words.")
            target: Any = args
            *way, last = path.split(".")
            for part in way:
                target = target[int(part)] if part.isdigit() else target[part]
            if isinstance(target.get(last), str):  # a file or a date
                target[last] = str(item.get("after") or "").strip()
                continue
            try:
                value = float(str(item["after"]).replace(",", "").strip())
            except (KeyError, ValueError) as error:
                raise NotFound(f"{item.get('label', 'The new value')} must be a number.") from error
            target[last] = (
                int(value) if value.is_integer() and last in ("first", "policies") else value
            )
        return args

    async def approve(self, proposal: Json, tell: Tell, words: Words | None = None) -> Result:
        """Do what the person approved, and only that. `words` is a model that may word a report."""
        plan = proposal["plan"]
        if plan["mode"] == "report":
            return await self.write_report(plan, words)
        if plan["mode"] == "files":
            self.studio.allowed.add(plan["book"], plan["files"])
            return Result("I can open these files now.")
        if plan["mode"] == "demo":
            await self._finish(await self.studio.post("/api/workspaces/demo", plan["body"]))
            made = max(await self.studio.books(), key=lambda book: str(book["created"]))
            return await self._first_value(made, plan["product"], tell)
        if plan["mode"] == "workbook":
            started = await self.studio.post(f"/api/runs/{plan['run']}/audit", plan["body"])
            await self._finish(started["job"])
            return Result(
                "The workbook is ready on the Audit page.",
                open={"screen": "audit", "run_id": plan["run"]},
            )
        if plan["mode"] == "outside":
            tool = await self.outside.tool(plan["tool"])
            if self.outside.mark(tool.server) != plan["mark"]:
                raise Changed(f"The settings of {tool.server} changed after I showed you this. ")
            return await self.outside.use(tool, plan["args"])
        checks = self._checks.pop(proposal["id"], None) or await self._again(plan["setups"])
        runs = [plan["base"]] if plan["base"] else []
        for at, kept in enumerate(plan["setups"]):
            setup = await asyncio.to_thread(steps.filled, kept)
            session, seen = checks[at]
            if seen["digest"] != plan["digests"][at]:
                raise Changed
            try:
                run = await session.start(seen["id"], seen["digest"], setup)
            except StudioError as error:
                if error.status not in (404, 409, 410):
                    raise
                # The Studio let the check go, or saw an input change: look again.
                session, seen = (await self._again([setup]))[0]
                if seen["digest"] != plan["digests"][at]:
                    raise Changed from error
                run = await session.start(seen["id"], seen["digest"], setup)
            runs.append(run["id"])
            proposal["runs"] = runs
            self._remember(proposal)
            self.save(proposal)
            ended = await self.studio.finish_run(run["id"], tell)
            _succeeded(ended["status"], ended["error"])
        if plan["mode"] == "steps":
            proposal["finished"] = True
            self._remember(proposal)
            self.save(proposal)
            result = await self.explain_movement(
                PairArgs(**plan["args"]), Context(product=plan["product"])
            )
            result.now = {"run": plan["closing"]}
            return result
        if plan["mode"] == "repeat":
            result = await self.compare_runs(
                PairArgs(run_a=plan["opening"], run_b=runs[-1]), Context(product=plan["product"])
            )
        elif plan["mode"] == "impacts":
            details = [await self.studio.run(run) for run in runs]
            parts = list(zip(details, plan["products"], strict=True))
            result = self.impacts(parts, plan["measure"])
        else:
            result = await self._outcome(plan, runs)
        result.now = {"run": runs[-1]}
        return result

    async def _finish(self, job: Json) -> None:
        done = await self.studio.finish_job(job["id"])
        _succeeded(done["status"], done.get("error") or done.get("message"))

    async def _first_value(self, book: Json, product: str, tell: Tell) -> Result:
        """The run that belongs to the approval of a demo book."""
        try:
            first = (
                await self.propose_run(RunArgs(book=book["id"], product=product), Context())
            ).proposal
            assert first is not None
            first["state"] = "approved"
            self.save(first)
            result = await self.approve(first, tell)
        except (Changed, NotFound, StudioError) as error:
            say = f'The book "{book["name"]}" is made, but valuing it did not finish. {error}'
            return Result(say, now={"book": book["id"]})
        assert result.now is not None
        main = self._main(await self.studio.run(result.now["run"]))
        result.say = f'The book "{book["name"]}" is made and valued. {main}'
        return result

    async def _outcome(self, plan: Json, runs: list[str]) -> Result:
        detail = await self.studio.run(runs[-1])
        if not plan["args"]["changes"]:
            return await self.describe_run(OneRun(run=runs[-1]), Context(product=plan["product"]))
        if not plan["table_changes"]:
            return self.case_effects(detail, plan["product"], plan["measure"])
        product = plan["product"]
        a = self._point(await self.studio.run(runs[0]), "Base")
        b = self._point(detail)
        lead = self._lead(a, b, product, plan["measure"])
        start, end = a.value(product, lead.name), b.value(product, lead.name)
        unit = lead.unit(detail["run"]["currency"])
        shown = [self._side_by_side(a, b, product)]
        later = self._case_bars(b, product, lead.name)
        if later:
            edited = self._point(detail, "Base").value(product, lead.name)
            first = {
                "label": "; ".join(plan["table_changes"]),
                "value": (edited or 0) - (start or 0),
            }
            shown.append(
                cards.card(
                    "waterfall",
                    f"What each change did: {lead.label}",
                    unit,
                    {
                        "start": {"label": "Before", "value": start},
                        "end": {"label": "After", "value": end},
                        "bars": [first, *later],
                    },
                    [a.source(product, lead.name), b.source(product, lead.name)],
                )
            )
        return Result(cards.moved(lead.label, cards.row("", start, end), unit), shown)


def _count(label: str, path: str, count: int) -> Json:
    return {"label": label, "path": path, "before": None, "after": count}


def _succeeded(status: str, error: str | None) -> None:
    if status != "completed":
        reason = (error or "").strip()
        raise StudioError(reason or f"It ended as {status}, without a reason.")
