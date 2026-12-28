"""Tools that compare: two runs side by side, what moved a result, and the policies behind it."""

from __future__ import annotations

import csv
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import anyio
from avk import api

from . import cards
from .cards import Card, Json, Measure, NotFound
from .reading import Reader, listed
from .specs import Context, PairArgs, PoliciesArgs, Result
from .studio import StudioError

MOVEMENT_MINUTES = 30
RUN_AVK = "import sys; from avk.cli import main; sys.exit(main())"
FULL_RUNS = ("Valuation", "Sensitivities")
TOGETHER = "All together"  # the case that holds every change of a table of impacts
SAME = 1e-9  # differences below this share of the figure are rounding


APART = (
    " These values by policy are from one step before the main results, so they do not add up to "
    "them."
)


@dataclass(frozen=True)
class Point:
    """One place a comparison starts or ends: a case of a run."""

    run: str
    case: str
    label: str
    detail: Json

    def line(self, product: str) -> Json:
        for item in self.detail["headline"]:
            if item["product"] == product and (item["case"] or "Base") == self.case:
                return dict(item)
        raise NotFound(f"{self.label} has no results for {api.product_label(product)}.")

    def value(self, product: str, name: str) -> float | None:
        held = self.line(product)["values"].get(name)
        return None if held is None else float(held)

    def by_policy(self, product: str) -> str | None:
        """The file of this case with a row for each policy, where the run kept one."""
        for item in self.detail["files"]:
            if (item["kind"], item["product"], item["case"] or "Base") == (
                "seriatim",
                product,
                self.case,
            ):
                return str(item["path"])
        return None

    def source(self, product: str, column: str | None) -> Json:
        line = self.line(product)
        return cards.source(self.run, line["file"], column, line["step"], self.case)


def cases(detail: Json) -> list[str]:
    """The cases of a run in the order they were asked for."""
    held = {item["case"] for item in detail["headline"]} - {None, "Base"}
    asked = [item["Name"] for item in (detail["run_file"] or {}).get("Cases") or []]
    return sorted(held, key=lambda name: asked.index(name) if name in asked else len(asked))


def largest_part(bars: list[Json], unit: str) -> str:
    largest = max(bars, key=lambda bar: abs(bar["value"]))
    return f" The largest part is: {largest['label']}, {cards.money(largest['value'], unit)}."


UNREAD = "basis.unread_parameter"  # the engine's code for settings that no formula reads


def unread(detail: Json, product: str | None = None) -> list[Json]:
    """The engine's notes on settings of the basis that a product does not use. They are the same
    in every run on that basis, so they are no sign of anything odd in this one."""
    return [
        item
        for item in (detail.get("record") or {}).get("findings") or ()
        if item.get("code") == UNREAD and product in (None, item.get("product"))
    ]


def plain_case(name: str) -> str:
    """A case's name as the person asked for it."""
    text = name.replace("pct", "%").removeprefix("Plus ")
    return text[:1].upper() + text[1:]


class Comparer(Reader):
    def in_order(self, run_id: str) -> bool:
        """Whether a run's cases build on each other. The assistant's own runs say so."""
        return False

    def steps_done(self, opening: str, closing: str, product: str) -> Json | None:
        """The plan of the finished steps from one run to another."""
        return None

    async def offer_steps(self, a: Point, b: Point, product: str, words: str | None) -> Result:
        raise NotFound("The steps cannot be run here.")

    def _point(self, detail: Json, case: str | None = None) -> Point:
        meta, names = detail["run"], cases(detail)
        if case is None:
            last = names and (len(names) == 1 or self.in_order(meta["id"]))
            case = names[-1] if last else "Base"
        return Point(meta["id"], case, meta["label"], detail)

    async def _pair(self, args: PairArgs, context: Context) -> tuple[Point, Point]:
        """The two ends of a comparison, earlier first."""
        if args.run_a or args.run_b:
            first = await self._run_id(args.run_a, context, context.run_id or "previous")
            second = await self._run_id(args.run_b, context, "latest")
            if first == second and not args.run_a:
                first = await self._run_id("previous", context, None)
        elif context.run_id and context.other_run_id:
            first = await self._run_id(context.run_id, context, None)
            second = await self._run_id(context.other_run_id, context, None)
        else:
            first = await self._run_id("previous", context, None)
            second = await self._run_id("latest", context, None)
        if first == second:
            detail = await self.studio.run(second)
            return self._point(detail, "Base"), self._point(detail)
        return (
            self._point(await self.studio.run(first)),
            self._point(await self.studio.run(second)),
        )

    @staticmethod
    def _shared(a: Point, b: Point, context: Context) -> str:
        held = [code for code in a.detail["run"]["products"] if code in b.detail["run"]["products"]]
        if not held:
            raise NotFound("These two runs have no product in common, so they cannot be compared.")
        return str(context.product if context.product in held else held[0])

    async def _checked(self, a: Point, b: Point) -> tuple[Json, str]:
        """The Studio's own pairing checks, and what to say about them."""
        if a.run == b.run:
            return {}, ""
        seen = await self.studio.get(f"/api/runs/{a.run}/pair", other=b.run)
        if seen["blocked"]:
            raise NotFound("These runs are in different currencies, so they cannot be compared.")
        types = {a.detail["run"]["run_type"], b.detail["run"]["run_type"]}
        worries = [
            item["aspect"].split(" · ")[0].lower()
            for item in seen["checks"]
            if item["effect"] == "review"
            and item["status"] == "differs"
            and item["aspect"] != "Cases and settings"
            and not (item["aspect"] == "Run type" and types <= set(FULL_RUNS))
        ]
        note = f" The runs also differ in: {listed(worries)}." if worries else ""
        return {item["aspect"]: item["status"] for item in seen["checks"]}, note

    def _side_by_side(self, a: Point, b: Point, product: str) -> Card:
        known = cards.measures(product, b.detail["run"]["run_type"])
        first, second = a.line(product)["values"], b.line(product)["values"]
        rows = [
            cards.row(
                known[name].label if name in known else api.column_label(name),
                first[name],
                second[name],
            )
            for name in first
            if name in second
        ]
        if not rows:
            raise NotFound("These two runs have no result in common.")
        inside = a.run == b.run
        names = (
            ("Before", "After")
            if inside
            else (a.label, b.label if b.label != a.label else f"{b.label} (later)")
        )
        return cards.card(
            "comparison",
            f"{api.product_label(product)}: before and after"
            if inside
            else f"{names[0]} and {names[1]}",
            b.detail["run"]["currency"] or "",
            {"rows": rows, "a_label": names[0], "b_label": names[1]},
            [a.source(product, None), b.source(product, None)],
        )

    def _lead(self, a: Point, b: Point, product: str, words: str | None) -> Measure:
        held = [n for n in a.line(product)["values"] if n in b.line(product)["values"]]
        if not held:
            raise NotFound("These two runs have no result in common.")
        return cards.pick(words, held, cards.measures(product, b.detail["run"]["run_type"]))

    async def compare_runs(self, args: PairArgs, context: Context) -> Result:
        a, b = await self._pair(args, context)
        product = self._shared(a, b, context)
        _, note = await self._checked(a, b)
        lead = self._lead(a, b, product, args.measure)
        line = cards.row(lead.label, a.value(product, lead.name), b.value(product, lead.name))
        say = cards.moved(lead.label, line, lead.unit(b.detail["run"]["currency"])) + note
        return Result(say, [self._side_by_side(a, b, product)], pair=(a.run, b.run))

    # What moved -------------------------------------------------------------------------------

    async def explain_movement(
        self, args: PairArgs, context: Context, *, offer: bool = True
    ) -> Result:
        named = args.run_a or args.run_b or (context.run_id and context.other_run_id)
        walk = self.steps_ends(context.run_id) if not named else None
        if walk:
            args = PairArgs(run_a=walk["opening"], run_b=walk["closing"], measure=args.measure)
            context = Context(product=walk["product"])
        elif not named:  # a run that holds its own before and after explains itself
            detail = await self.studio.run(await self._run_id(None, context, context.run_id))
            if cases(detail):
                return self.case_effects(detail, context.product, args.measure)
        a, b = await self._pair(args, context)
        if a.run == b.run:
            return self.case_effects(b.detail, context.product, args.measure)
        product = self._shared(a, b, context)
        same, note = await self._checked(a, b)
        lead = self._lead(a, b, product, args.measure)
        start, end = a.value(product, lead.name), b.value(product, lead.name)
        base_a = self._point(a.detail, "Base")
        base_b = self._point(b.detail, "Base")
        bars = [
            {
                "label": f"Without: {bar['label'][0].lower()}{bar['label'][1:]}",
                "value": -bar["value"],
            }
            for bar in reversed(self._case_bars(a, product, lead.name))
        ]
        before, after = base_a.value(product, lead.name), base_b.value(product, lead.name)
        if None in (before, after, start, end):
            raise NotFound(f"{lead.label} is missing from one of the runs.")
        assert before is not None and after is not None
        moved = abs(after - before) > SAME * max(abs(before), abs(after), 1.0)
        proposal: Json | None = None
        sources: list[Json] = []
        last = ""
        types = {a.detail["run"]["run_type"], b.detail["run"]["run_type"]}
        if moved:
            causes: list[Json] | None = None
            why = "Only valuations and sensitivities can be split into causes"
            done = self.steps_done(a.run, b.run, product)
            if done:
                causes, sources, last = await self._walked(
                    done, base_a, before, after, product, lead
                )
                note = ""
            elif types <= set(FULL_RUNS):
                causes, why = await self._causes(a.run, b.run, product, lead.name)
                note = note if causes is None else ""
            if causes is None:
                causes, extra = await self._policy_bridge(base_a, base_b, product, lead)
                note += f" {why}, so {extra}"
                if types <= set(FULL_RUNS) and offer:
                    try:
                        made = await self.offer_steps(a, b, product, args.measure)
                        proposal, last = made.proposal, f" {made.say}"
                    except (NotFound, StudioError) as error:
                        last = f" A split by separate runs is not possible either: {error}"
            bars += causes
        bars += self._case_bars(b, product, lead.name)
        unit = lead.unit(b.detail["run"]["currency"])
        say = cards.moved(lead.label, cards.row(lead.label, start, end), unit)
        if bars:
            say += largest_part(bars, unit)
        elif same.get("Valuation date") == "same":
            say += " The two runs give the same results."
        held = cards.card(
            "waterfall",
            f"What moved: {lead.label}",
            unit,
            {
                "start": {"label": a.label, "value": start},
                "end": {"label": b.label, "value": end},
                "bars": bars,
            },
            [a.source(product, lead.name), b.source(product, lead.name), *sources],
        )
        shown = [held] if bars else [self._side_by_side(a, b, product)]
        return Result(say + note + last, shown, proposal, pair=(a.run, b.run))

    async def _walked(
        self, plan: Json, first: Point, before: float, after: float, product: str, lead: Measure
    ) -> tuple[list[Json], list[Json], str]:
        """The effect of each step of a finished walk, and what they leave unexplained."""
        details = [await self.studio.run(run) for run in plan["runs"]]
        if plan["in_one_run"]:
            points = [self._point(details[0], case) for case in ("Base", *plan["labels"])]
        else:
            points = [first, *(self._point(detail, "Base") for detail in details)]
        values = [point.value(product, lead.name) for point in points]
        if any(value is None for value in values):
            raise NotFound(f"{lead.label} is missing from one of the steps.")
        size = SAME * max(abs(before), abs(after), 1.0)
        bars, still = [], []
        for label, held, now in zip(plan["labels"].values(), values, values[1:], strict=False):
            effect = float(now or 0) - float(held or 0)
            if abs(effect) > size:
                bars.append({"label": label, "value": effect})
            else:
                still.append(label)
        rest = after - before - sum(bar["value"] for bar in bars)
        words = f" These changed nothing: {'; '.join(still)}." if still else ""
        if abs(rest) <= size:
            words += " Nothing is left unexplained."
        else:
            bars.append({"label": "Unexplained", "value": rest})
            unit = lead.unit(first.detail["run"]["currency"])
            words += f" {cards.money(rest, unit)} is unexplained."
            if plan["left"]:
                words += f" No step can switch {listed(plan['left'])}."
            if abs(float(values[0] or 0) - before) > size:
                words += " The first run no longer gives its old figure: its files changed since."
        return bars, [point.source(product, lead.name) for point in points[1:]], words

    def _case_bars(self, point: Point, product: str, name: str) -> list[Json]:
        """The steps from a run's base to the case a comparison uses."""
        if point.case == "Base":
            return []
        steps = cases(point.detail) if self.in_order(point.run) else [point.case]
        bars, held = [], self._point(point.detail, "Base").value(product, name)
        for case in steps:
            value = self._point(point.detail, case).value(product, name)
            if value is None or held is None:
                raise NotFound("One of the cases has no value for this result.")
            bars.append({"label": plain_case(case), "value": value - held})
            held = value
        return bars

    def case_effects(self, detail: Json, wanted: str | None, words: str | None) -> Result:
        """What each case of one run did."""
        codes = detail["run"]["products"]
        product = str(wanted if wanted in codes else codes[0])
        base = self._point(detail, "Base")
        names = cases(detail)
        if names[-1] == TOGETHER:
            return self.impacts([(detail, product)], words)
        last = self._point(detail, names[-1])
        lead = self._lead(base, last, product, words)
        unit = lead.unit(detail["run"]["currency"])
        start = base.value(product, lead.name)
        if len(names) == 1 or self.in_order(base.run):
            end = last.value(product, lead.name)
            shown = [self._side_by_side(base, last, product)]
            if len(names) > 1:
                data = {
                    "start": {"label": "Before", "value": start},
                    "end": {"label": "After", "value": end},
                    "bars": self._case_bars(last, product, lead.name),
                }
                ends = [base.source(product, lead.name), last.source(product, lead.name)]
                shown.append(
                    cards.card("waterfall", f"What each change did: {lead.label}", unit, data, ends)
                )
            say = cards.moved(lead.label, cards.row("", start, end), unit)
            return Result(say, shown, pair=(base.run, base.run))
        rows, bars, sources = [], [], [base.source(product, lead.name)]
        for name in names:
            point = self._point(detail, name)
            line = cards.row(plain_case(name), start, point.value(product, lead.name))
            rows.append(line)
            bars.append({"label": line["label"], "value": line["change"]})
            sources.append(point.source(product, lead.name))
        columns = (
            ("label", "Change", "text"),
            ("b", lead.label, "number"),
            ("change", "Effect", "number"),
            ("change_pct", "Effect, %", "percent"),
        )
        held = cards.table(f"Effect on {lead.label}", columns, rows)
        held["unit"], held["sources"] = unit, sources
        largest = max(bars, key=lambda bar: abs(bar["value"] or 0))
        say = (
            f"{lead.label} is {cards.money(start, unit)} before any change. The largest effect is "
            f"{largest['label']}: {cards.money(largest['value'], unit)}."
        )
        chart = cards.card(
            "sensitivity",
            f"Effect of each change on {lead.label}",
            unit,
            {"start": {"label": "Before any change", "value": start}, "bars": bars},
            sources,
        )
        return Result(say, [chart, held], pair=(base.run, base.run))

    def impacts(self, parts: list[tuple[Json, str]], words: str | None) -> Result:
        """Each change alone, all of them together and the difference, a column for each product."""
        rows: dict[str, Json] = {}
        columns: list[tuple[str, str, str]] = [("label", "Change", "text")]
        sources, said, units = [], [], set()

        def put(label: str, key: str, value: float | None) -> None:
            rows.setdefault(label, {"label": label})[key] = value

        labels = [name for detail, _ in parts for name in cases(detail) if name != TOGETHER]
        for name in ("Before any change", *map(plain_case, labels)):
            rows.setdefault(name, {"label": name})
        for place, (detail, product) in enumerate(parts):
            base, key = self._point(detail, "Base"), f"p{place}"
            lead = self._lead(base, self._point(detail, TOGETHER), product, words)
            unit = lead.unit(detail["run"]["currency"])
            start = base.value(product, lead.name)
            points = [self._point(detail, name) for name in cases(detail)]
            values = [point.value(product, lead.name) for point in points]
            if start is None or None in values:
                raise NotFound(f"{lead.label} is missing from one of the cases.")
            effects = [float(value or 0) - start for value in values]
            alone, both = sum(effects[:-1]), effects[-1]
            put("Before any change", key, start)
            for point, effect in zip(points[:-1], effects, strict=False):
                put(plain_case(point.case), key, effect)
            put("Sum of each alone", key, alone)
            put(TOGETHER, key, both)
            put("Difference", key, both - alone)
            named = api.product_label(product)
            columns.append(
                (key, f"{named}: {lead.label}" + (f", {unit}" if unit else ""), "number")
            )
            units.add(unit)
            sources += [point.source(product, lead.name) for point in (base, *points)]
            said.append(
                f"{named}: together the changes {'raise' if both > 0 else 'lower'} {lead.label} by "
                f"{cards.money(abs(both), unit)}. One at a time they add up to "
                f"{cards.money(alone, unit)}. The difference, {cards.money(both - alone, unit)}, "
                "comes from the changes acting on each other."
            )
        held = cards.table("What each assumption change does", columns, list(rows.values()))
        held["unit"], held["sources"] = units.pop() if len(units) == 1 else "", sources
        return Result(" ".join(said), [held])

    async def _causes(
        self, opening: str, closing: str, product: str, name: str
    ) -> tuple[list[Json] | None, str]:
        """The engine's own movement walk, in its own process. None and the reason if refused."""
        for run in (opening, closing):
            await self.studio.only_own((await self.studio.run(run))["run"]["workspace"], run=run)
        folders = [self.studio.run_folder(run) for run in (opening, closing)]
        with tempfile.TemporaryDirectory(prefix="avk-movement-") as target:
            command = [
                sys.executable, "-c", RUN_AVK, "movement",
                *(str(folder / "run.json") for folder in folders),
                "--product", product, "--measure", name,
                "--opening-published", str(folders[0] / "output"),
                "--closing-published", str(folders[1] / "output"),
                "--output", target,
            ]  # fmt: skip
            with anyio.move_on_after(MOVEMENT_MINUTES * 60) as limit:
                done = await anyio.run_process(command, check=False)
            if limit.cancelled_caught:
                return None, "Splitting this change into causes took too long"
            walk = Path(target) / "movement.csv"
            if done.returncode or not walk.is_file():
                lines = done.stderr.decode(errors="replace").strip().splitlines()
                reason = re.sub(r"^\w*Error: ", "", lines[-1]) if lines else ""
                return (
                    None,
                    f"This change could not be split into causes ({reason[:200].rstrip('.')})",
                )
            with walk.open(encoding="utf-8", newline="") as file:
                steps = [row for row in csv.DictReader(file) if row["Measure"] == name]
        size = max((abs(float(row["Value_After"])) for row in steps), default=1.0)
        bars = []
        for row in steps:
            if not row["Effect"] or abs(float(row["Effect"])) <= SAME * max(size, 1.0):
                continue
            label = re.sub(r"^(\S+) to the closing basis$", r"New assumptions: \1", row["Step"])
            label = re.sub(r"\b1 months\b", "1 month", label)
            bars.append({"label": label.replace("_", " "), "value": float(row["Effect"])})
        return bars, ""

    async def _policy_bridge(
        self, a: Point, b: Point, product: str, lead: Measure
    ) -> tuple[list[Json], str]:
        change = (b.value(product, lead.name) or 0) - (a.value(product, lead.name) or 0)
        if not lead.summable:
            return [{"label": "All changes together", "value": change}], (
                f"it is shown whole: {lead.label} is an average, which does not split by policy."
            )
        try:
            seen, _ = await self._by_policy(a, b, product, lead)
        except NotFound:
            return [{"label": "All changes together", "value": change}], (
                f"it is shown whole: the runs do not keep {lead.label} by policy."
            )
        bridge = seen["bridge"]
        bars = [
            {"label": f"Policies in both runs ({seen['matched']:,})", "value": bridge["matched"]},
            {"label": f"New policies ({seen['only_b']:,})", "value": bridge["entered"]},
            {"label": f"Policies that left ({seen['only_a']:,})", "value": bridge["exited"]},
        ]
        bars = [bar for bar in bars if bar["value"]]
        rest = change - sum(bar["value"] for bar in bars)
        if abs(rest) > SAME * max(abs(change), 1.0):
            bars.append({"label": "Not split by policy", "value": rest})
        return bars, "this shows policies in both runs, new ones and those that left."

    # The policies behind it -------------------------------------------------------------------

    async def _by_policy(
        self, a: Point, b: Point, product: str, measure: Measure
    ) -> tuple[Json, list[Json]]:
        """The Studio's comparison policy by policy, at the step of the main results where the
        engine can work the values out there."""
        paths: list[str] = []
        for point in (a, b):
            path = point.by_policy(product)
            if path is None:
                raise NotFound(f"{point.label} kept no results by policy.")
            paths.append(path)
        try:
            seen: Json = await self.studio.get(
                f"/api/runs/{a.run}/movers",
                other=b.run,
                path=paths[0],
                other_path=paths[1],
                column=measure.name,
                headline="true",
            )
        except StudioError as error:
            raise NotFound(f"The policies cannot be compared. {error}") from error
        return seen, [
            cards.source(point.run, path, measure.name, None, point.case)
            for point, path in zip((a, b), paths, strict=True)
        ]

    async def largest_policies(self, args: PoliciesArgs, context: Context) -> Result:
        named = args.run_a or args.run_b or (context.run_id and context.other_run_id)
        detail = await self.studio.run(await self._run_id(None, context, context.run_id))
        if not named and cases(detail):
            a, b = self._point(detail, "Base"), self._point(detail)
            if b.case == "Base":  # several separate cases: the last one tried
                b = self._point(detail, cases(detail)[-1])
        else:
            a, b = await self._pair(args, context)
        product = self._shared(a, b, context)
        await self._checked(a, b)
        info = (await self.studio.products())[product]
        held = [name for name in info["seriatim"] if name in info["seriatim_steps"]]
        known = cards.measures(product)
        measure = cards.pick(args.measure, held, known)
        seen, sources = await self._by_policy(a, b, product, measure)
        words = {"matched": "In both", "only_a": "Left", "only_b": "New"}
        rows: list[Any] = [
            {
                "policy": line["id"],
                "a": line["a"],
                "b": line["b"],
                "change": line["diff"],
                "status": words[line["status"]],
            }
            for line in seen["rows"][: args.count]
            if line["diff"]
        ]
        if not rows:
            return Result(f"No policy's {measure.label.lower()} changed between these two.")
        columns = (
            ("policy", "Policy", "text"),
            ("a", "Before", "number"),
            ("b", "After", "number"),
            ("change", "Change", "number"),
            ("status", "Status", "text"),
        )
        card = cards.table(f"Largest changes: {measure.label}", columns, rows)
        card["unit"], card["sources"] = measure.unit(b.detail["run"]["currency"]), sources
        say = f"Policy {rows[0]['policy']} changed most, by {cards.money(rows[0]['change'])}."
        if seen["step"] != seen["headline_step"]:
            say += APART
        return Result(say, [card], pair=(a.run, b.run))
