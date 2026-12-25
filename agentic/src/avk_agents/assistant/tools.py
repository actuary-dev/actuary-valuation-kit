"""The assistant's tools. A model and the offline parser call the same ones.

A tool reads or compares at once. A tool that would run something returns a proposal, and
`Toolbox.approve` is the only way to carry it out.
"""

from __future__ import annotations

import asyncio
import json
import secrets
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from avk import api
from pydantic import ValidationError

from . import cards, changes, steps
from .cards import Json, NotFound
from .changes import Change
from .comparing import Comparer, Point
from .outside import Outside, called, edited, shown_arguments
from .reading import NoBook, listed
from .specs import (
    SPECS,
    Context,
    DemoArgs,
    OneRun,
    PairArgs,
    Result,
    RunArgs,
    SensitivityArgs,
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


class Changed(Exception):
    """What the proposal rests on changed after the person saw it. The text says what."""

    def __init__(
        self, why: str = "The book changed after I showed you this, so I checked it again. "
    ) -> None:
        super().__init__(why)


class Toolbox(Comparer):
    def __init__(self, studio: Studio, folder: Path) -> None:
        super().__init__(studio)
        self.outside = Outside(folder)
        self.folder = folder / "proposals"
        self.folder.mkdir(parents=True, exist_ok=True)
        self._checks: dict[str, list[tuple[Session, Json]]] = {}
        self._built_on: set[str] = set()  # runs whose cases build on each other
        self._walks: dict[str, Json] = {}  # runs that split a change into steps, with their plans
        for path in self.folder.glob("*.json"):
            self._remember(json.loads(path.read_text(encoding="utf-8")))

    async def call(self, name: str, arguments: Json | None, context: Context) -> Result:
        """Run one tool. A refusal is raised as NotFound or StudioError, in plain English."""
        spec = SPECS.get(name)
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
        result: Result = await getattr(self, name)(given, context)
        return result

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
        if runs and (plan["mode"] == "run" or (plan["mode"] == "steps" and plan["in_one_run"])):
            self._built_on.add(runs[-1])
        if plan["mode"] == "steps":
            walk = {key: value for key, value in plan.items() if key != "setups"}
            walk |= {"runs": runs, "finished": bool(proposal.get("finished"))}
            self._walks.update(dict.fromkeys(runs, walk))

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
        label = f"Steps from {a.label} to {b.label}"
        # Some products are valued without cases, and some refuse a policy that starts after the
        # valuation date: then each step is a run of its own, or the date is the first step.
        ways = [(one, early) for one in (True, False) for early in (False, True)]
        if first.get("policies"):  # a selection does not cut the policy file of a case
            ways = ways[2:]
        refused: Exception | None = None
        for in_one_run, date_first in ways:
            folder = self.folder.parent / "steps" / f"{a.run}-{b.run}-{product}-{date_first:d}"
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
        times = [seen["timing"] for _, seen in checks]
        count = len(found.cases)
        result = self._propose(
            "run",
            "Split the change into steps",
            f"Values {a.label} again with {count} {'change' if count == 1 else 'changes'} made one "
            f"after another: {'; '.join(found.labels.values())}. What they leave is shown as "
            "unexplained.",
            {"mode": "steps", "tool": "explain_movement", "setups": setups, "base": None,
             "in_one_run": in_one_run, "digests": [seen["digest"] for _, seen in checks],
             "opening": a.run, "closing": b.run, "product": product,
             "labels": found.labels, "left": found.left, "measure": words,
             "args": {"run_a": a.run, "run_b": b.run, "measure": words}},
            estimate={
                "seconds": round(sum(time["high"] for time in times), 1) if all(times) else None,
                "policies": (checks[-1][1]["work"] or {}).get("policies"),
            },
        )  # fmt: skip
        assert result.proposal is not None
        self._checks[result.proposal["id"]] = checks
        return result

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
        estimate: Json | None = None,
        confirm: str = "Run it",
    ) -> Result:
        proposal = {
            "id": secrets.token_hex(8),
            "kind": kind,
            "title": title,
            "summary": summary,
            "changes": changed or [],
            "estimate": estimate,
            "confirm_label": confirm,
            "state": "open",
            "plan": plan,
        }
        self.save(proposal)
        return Result(f"{summary} Nothing runs until you approve it.", proposal=proposal)

    async def _check(self, setups: list[Json]) -> list[tuple[Session, Json]]:
        """Have the engine check each setup, each in a session of its own."""
        setups = [await asyncio.to_thread(steps.filled, setup) for setup in setups]
        sessions = [self.studio.session() for _ in setups]
        seen = await asyncio.gather(
            *(session.check(setup) for session, setup in zip(sessions, setups, strict=True))
        )
        return list(zip(sessions, seen, strict=True))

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
        times = [seen["timing"] for _, seen in checks]
        work = checks[-1][1]["work"] or {}
        policies = work.get("policies")
        estimate = {
            "seconds": round(sum(time["high"] for time in times), 1) if all(times) else None,
            "policies": policies,
        }
        plan = {
            "mode": "run" if together else "sensitivities",
            "tool": "propose_run" if together else "propose_sensitivities",
            "args": args.model_dump(exclude_none=True)
            | {"changes": [change.model_dump(exclude_none=True) for change in wanted]}
            | {"book": book, "run_file": run_file, "product": info["code"]},
            "setups": setups,
            "digests": [seen["digest"] for _, seen in checks],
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
        if len(setups) > 1:
            summary += " It also runs the book with no changes, to compare with."
        result = self._propose(
            "change" if words else "run",
            title,
            summary,
            plan,
            changed=changes.shown(wanted),
            estimate=estimate,
        )
        assert result.proposal is not None
        self._checks[result.proposal["id"]] = checks
        return result

    async def propose_run(self, args: RunArgs, context: Context) -> Result:
        return await self._propose_checked(args, context, together=True)

    async def propose_sensitivities(self, args: SensitivityArgs, context: Context) -> Result:
        return await self._propose_checked(args, context, together=False)

    async def propose_workbook(self, args: WorkbookArgs, context: Context) -> Result:
        run_id = await self._run_id(args.run, context, context.run_id)
        meta = (await self.studio.run(run_id))["run"]
        product = (await self._product(args.product))["code"] if args.product else None
        if product is None:
            product = (
                context.product if context.product in meta["products"] else meta["products"][0]
            )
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

    async def propose_demo(self, args: DemoArgs, context: Context) -> Result:
        info = await self._product(args.product)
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
            try:
                value = float(str(item["after"]).replace(",", "").strip())
            except (KeyError, ValueError) as error:
                raise NotFound(f"{item.get('label', 'The new value')} must be a number.") from error
            target: Any = args
            *way, last = path.split(".")
            for part in way:
                target = target[int(part)] if part.isdigit() else target[part]
            target[last] = (
                int(value) if value.is_integer() and last in ("first", "policies") else value
            )
        return args

    async def approve(self, proposal: Json, tell: Tell) -> Result:
        """Do what the person approved, and only that."""
        plan = proposal["plan"]
        if plan["mode"] == "demo":
            job = await self.studio.post("/api/workspaces/demo", plan["body"])
            done = await self.studio.finish_job(job["id"])
            _succeeded(done["status"], done.get("error") or done.get("message"))
            made = max(await self.studio.books(), key=lambda book: str(book["created"]))
            return await self._first_value(made, plan["product"], tell)
        if plan["mode"] == "workbook":
            started = await self.studio.post(f"/api/runs/{plan['run']}/audit", plan["body"])
            done = await self.studio.finish_job(started["job"]["id"])
            _succeeded(done["status"], done.get("error") or done.get("message"))
            return Result(
                "The workbook is ready on the Audit page.",
                open={"screen": "audit", "run_id": plan["run"]},
            )
        if plan["mode"] == "outside":
            tool = await self.outside.tool(plan["tool"])
            if self.outside.mark(tool.server) != plan["mark"]:
                raise Changed(f"The settings of {tool.server} changed after I showed you this. ")
            return await self.outside.use(tool, plan["args"])
        checks = self._checks.pop(proposal["id"], None) or await self._check(plan["setups"])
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
                session, seen = (await self._check([setup]))[0]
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
        result = await self._outcome(plan, runs)
        result.now = {"run": runs[-1]}
        return result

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
