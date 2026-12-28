"""A report of one to two pages from finished runs, for a person who was not there.

Every figure is read again from the result files when the report is written, and a report whose
figures do not agree is not written. The review pack of the same runs is made with it, so that
others can check it without the policy data. The page is one HTML file without scripts or links.
"""

from __future__ import annotations

import csv
import json
import math
import re
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from html import escape, unescape
from pathlib import Path
from typing import Any

import polars as pl
from avk import api

from . import cards, understood
from .cards import Card, Json, Measure, NotFound
from .comparing import (
    APART,
    SAME,
    TOGETHER,
    Comparer,
    Point,
    cases,
    plain_case,
    unread,
)
from .reading import listed
from .specs import Context, PairArgs, Result
from .studio import StudioError

# What a model gets to word the opening: the facts and the program's own sentences.
Words = Callable[[Json, str], Awaitable[str | None]]

NAMED = 3  # causes in the answer
REASONS = 2  # changes that get their reason, if they are a fifth of the largest or more
MATTERS = 0.2
OTHERS = 6  # results beside the lead that fit on the page
AGREES = 1e-9  # a figure on the page against the one in its file, as a share of it
STYLE = """
@page{size:A4;margin:14mm}
*{box-sizing:border-box}
body{margin:0;background:#f5f3ee;color:#1c1b18;font:14px/1.45 "Segoe UI",system-ui,sans-serif}
main{max-width:800px;margin:0 auto;background:#fff;padding:32px 40px 40px}
h1{font:600 25px/1.2 Georgia,serif;margin:0 0 4px}
h2{font:600 16px/1.3 Georgia,serif;color:#0b5a53;margin:20px 0 4px;break-after:avoid}
p{margin:4px 0}ul{margin:4px 0;padding-left:18px}li{margin:3px 0}
.soft,figcaption{color:#55514a;font-size:12.5px}
.answer{border-left:4px solid #0f6e66;padding:2px 0 2px 14px;margin:14px 0}
.answer p:first-child{font-size:16.5px;font-weight:600}
table{border-collapse:collapse;width:100%;margin:6px 0;font-variant-numeric:tabular-nums}
th,td{text-align:left;vertical-align:top;padding:4px 8px 4px 0;border-bottom:1px solid #e3ded3}
th{font-size:12px;color:#55514a;font-weight:600;vertical-align:bottom}
.n{text-align:right;white-space:nowrap;padding-right:0;padding-left:8px}
.wide .n{white-space:normal}.wide td.n,.wide td:first-child{white-space:nowrap}
.total td{font-weight:600}td.bar{width:230px;padding:0 4px;vertical-align:middle}
code{font:11.5px Consolas,monospace;color:#55514a;overflow-wrap:anywhere}
svg{display:block;print-color-adjust:exact;-webkit-print-color-adjust:exact}
tr{break-inside:avoid}
@media print{body{background:#fff;font-size:11.5px}main{max-width:none;padding:0}
h2{margin-top:12px}.answer{margin:8px 0}th,td{padding-top:2px;padding-bottom:2px}}
"""


@dataclass
class Story:
    """What the report is about: a change in steps, some separate effects, or one result."""

    a: Point
    b: Point
    product: str
    lead: Measure
    unit: str
    say: str = ""  # the answer in one or two sentences
    notes: str = ""  # what the steps cannot tell
    bars: list[Json] = field(default_factory=list)
    separate: bool = False  # the bars are alternatives, not steps to an end
    by_policy: bool = False  # the bars are groups of policies, not causes
    again: bool = False  # the engine worked the steps out again, in no run of their own
    points: list[Point] = field(default_factory=list)  # every place a figure was read
    # Before and after each change of one run that matters, the largest first.
    causes: list[tuple[Point, Point]] = field(default_factory=list)

    @property
    def alone(self) -> bool:
        return (self.a.run, self.a.case) == (self.b.run, self.b.case)


def _cell(value: Any) -> str:
    return cards.money(value) if isinstance(value, int | float) else escape(str(value or ""))


def _table(heads: Sequence[str], rows: Iterable[Sequence[Any]], numeric: Iterable[int] = ()) -> str:
    right = set(numeric)

    def line(tag: str, cells: Sequence[Any]) -> str:
        return "".join(
            f"<{tag}{' class=n' if n in right else ''}>{_cell(cell)}</{tag}>"
            for n, cell in enumerate(cells)
        )

    body = "".join(f"<tr>{line('td', row)}</tr>" for row in rows)
    return f"<table><thead><tr>{line('th', heads)}</tr></thead><tbody>{body}</tbody></table>"


def _chart(story: Story, start: float, end: float | None) -> str:
    """The steps as bars from one zero line, each with its effect and where it leads."""
    sizes = [float(bar["value"]) for bar in story.bars]
    low, high = min(0.0, *sizes), max(0.0, *sizes)
    scale = 222 / ((high - low) or 1.0)
    zero = 4 - low * scale
    now, rows = start, []
    for bar, size in zip(story.bars, sizes, strict=True):
        now = start + size if story.separate else now + size
        left = zero + min(size, 0) * scale
        # Blue adds and red takes away; the sign beside the bar says the same.
        colour = "#257de0" if size >= 0 else "#ec4647"
        rows.append(
            f"<tr><td>{escape(bar['label'])}</td><td class=bar><svg width=230 height=16 "
            f"viewBox='0 0 230 16' aria-hidden=true><rect x='{left:.1f}' y=3 "
            f"width='{max(abs(size) * scale, 1):.1f}' height=10 rx=2 fill='{colour}'/>"
            f"<path d='M{zero:.1f} 0V16' stroke='#8d887e'/></svg></td>"
            f"<td class=n>{'+' if size > 0 else ''}{cards.money(size)}</td>"
            f"<td class=n>{cards.money(now)}</td></tr>"
        )

    def total(label: str, value: float) -> str:
        return (
            f"<tr class=total><td>{escape(label)}</td><td></td><td></td>"
            f"<td class=n>{cards.money(value)}</td></tr>"
        )

    first, last = ("Before any change" if story.a.run == story.b.run else story.a.label), "After"
    if story.a.run != story.b.run:
        last = story.b.label
    body = total(first, start) + "".join(rows) + (total(last, end) if end is not None else "")
    heads = "<th></th><th></th><th class=n>Effect</th><th class=n>Result</th>"
    return f"<table><thead><tr>{heads}</tr></thead><tbody>{body}</tbody></table>"


def _day(point: Point) -> str:
    return understood.on_date(point.detail["run"]["valuation_date"])


def _same_day(a: Point, b: Point) -> bool:
    return _day(a) == _day(b)


def _dates(a: Point, b: Point) -> str:
    """When the figures of a sentence are for."""
    return f"at {_day(b)}" if _same_day(a, b) else f"between {_day(a)} and {_day(b)}"


def _causes(bars: Sequence[Json], unit: str) -> str:
    """The steps in a sentence, the largest first, with their share where they all go one way."""
    ranked = sorted((bar for bar in bars if bar["value"]), key=lambda bar: -abs(bar["value"]))
    if len(ranked) < 2:
        return f" The cause: {ranked[0]['label']}." if ranked else ""
    whole = math.fsum(bar["value"] for bar in ranked)
    one_way = len({bar["value"] > 0 for bar in ranked}) == 1
    said = [
        f"{bar['label']}, {cards.money(bar['value'], unit)}"
        + (f" ({bar['value'] / whole:.0%} of the change)" if one_way else "")
        for bar in ranked[:NAMED]
    ]
    more = f"; and {len(ranked) - NAMED} smaller" if len(ranked) > NAMED else ""
    return f" The causes, largest first: {'; '.join(said)}{more}."


def _sentences(text: str) -> str:
    return "".join(f"<p>{escape(part)}</p>" for part in text.split("\n") if part.strip())


class Reporter(Comparer):
    folder: Path  # of the proposals; the reports are kept beside it

    async def why(self, a: Point, b: Point, product: str, lead: Measure) -> str:
        """The reason for a change from the product's formulas."""
        raise NotFound("The formulas cannot be read here.")

    def opposite(self, product: str, lead: str, names: Sequence[str]) -> list[str]:
        """The results that fall for the reasons that make the lead rise."""
        return []

    def in_rates(self, run_id: str) -> str:
        """The changes of a run on the book's own rates, as the person approved them."""
        return ""

    def before(self, run_id: str) -> str | None:
        """The run without the changes that this one was compared with."""
        return None

    @property
    def reports(self) -> Path:
        return self.folder.parent / "reports"

    def file_name(self, report_id: str) -> str:
        """What a written report is called when it is saved or sent."""
        page = (self.reports / f"{report_id}.html").read_text(encoding="utf-8")
        title = unescape(page.partition("<title>")[2].partition("</title>")[0])
        return f"{re.sub(r'[^A-Za-z0-9]+', '-', title).strip('-')[:80]}.html"

    async def _report_ends(self, args: Any, context: Context) -> tuple[Point, Point]:
        """The runs a report is about: the two named, the change in one run, or one run."""
        if args.run_a or (context.run_id and context.other_run_id):
            pair = PairArgs(run_a=args.run_a, run_b=args.run_b, measure=args.measure)
            return await self._pair(pair, context)
        walk = self.steps_ends(context.run_id)
        run_id = (
            walk["closing"] if walk else await self._run_id(args.run_b, context, context.run_id)
        )
        detail = await self.studio.run(run_id)
        first = walk["opening"] if walk else self.before(run_id)
        if first is None and args.about == "change" and not cases(detail):
            done = [run["id"] for run in await self.studio.runs() if run["status"] == "completed"]
            earlier = [
                key
                for key in done
                if key < run_id
                and not self.steps_ends(key)
                and set(detail["run"]["products"])
                & set((await self.studio.run(key))["run"]["products"])
            ]
            if not earlier:
                raise NotFound(
                    "There is no earlier run of this product to compare with. Run the book once "
                    "more, or ask me to write up this run on its own."
                )
            first = earlier[0]
        if first is not None:
            return self._point(await self.studio.run(first)), self._point(detail)
        return self._point(detail, "Base"), self._point(detail, ["Base", *cases(detail)][-1])

    async def _story(self, a: Point, b: Point, product: str, words: str | None) -> Story:
        lead = self._lead(a, b, product, words)
        unit = lead.unit(b.detail["run"]["currency"])
        story = Story(a, b, product, lead, unit, points=[a, b])
        start, end = a.value(product, lead.name), b.value(product, lead.name)
        if start is None or end is None:
            raise NotFound(f"{lead.label} is missing from one of the runs.")
        if story.alone:
            story.say = f"{lead.label} is {cards.money(end, unit)} {_dates(a, b)}."
            story.points = [b]
            return story
        moved = cards.moved(lead.label, cards.row("", start, end), unit)
        story.say = f"{moved[:-1]}{' ' if _same_day(a, b) else ', '}{_dates(a, b)}."
        if a.run != b.run:
            pair = PairArgs(run_a=a.run, run_b=b.run, measure=lead.name)
            told = await self.explain_movement(pair, Context(product=product), offer=False)
            story.bars = [dict(bar) for c in told.cards for bar in c["data"].get("bars") or ()]
            story.notes = told.say.removeprefix(moved).strip()
            done = self.steps_done(a.run, b.run, product)
            if done:  # every step is a result of its own, so it is read and named too
                details = [await self.studio.run(run) for run in done["runs"]]
                steps = ("Base", *done["labels"]) if done["in_one_run"] else ("Base",)
                story.points += [self._point(detail, case) for detail in details for case in steps]
            story.by_policy = not done and any(
                bar["label"].startswith(("Policies in both", "New policies (", "All changes"))
                for bar in story.bars
            )
            story.again = bool(story.bars) and not done and not story.by_policy
            story.say += "" if story.by_policy else _causes(story.bars, unit)
            return story
        names = cases(b.detail)
        story.points = [a, *(self._point(b.detail, name) for name in names)]
        effects = [(p.value(product, lead.name) or 0) - start for p in story.points[1:]]
        story.bars = [
            {"label": plain_case(name), "value": effect}
            for name, effect in zip(names, effects, strict=True)
        ]
        ordered = len(names) > 1 and names[-1] != TOGETHER and self.in_order(b.run)
        if ordered:
            story.bars = self._case_bars(b, product, lead.name)
        tried = [bar for bar in story.bars if bar["label"] != TOGETHER]
        ranked = sorted(range(len(tried)), key=lambda n: -abs(tried[n]["value"]))
        least = abs(tried[ranked[0]]["value"]) * MATTERS
        story.causes = [
            (story.points[n if ordered else 0], story.points[n + 1])
            for n in ranked[:REASONS]
            if abs(tried[n]["value"]) >= least
        ]
        if names[-1] == TOGETHER:
            both = story.bars.pop()["value"]
            rest = both - sum(bar["value"] for bar in story.bars)
            story.bars.append({"label": "The changes acting on each other", "value": rest})
        elif len(names) > 1 and not ordered:
            story.separate, story.causes = True, story.causes[:1]
            pairs = sorted(
                zip(story.bars, story.points[1:], strict=True),
                key=lambda pair: -abs(pair[0]["value"]),
            )
            story.bars, story.points = [bar for bar, _ in pairs], [a, *(p for _, p in pairs)]
            largest = story.bars[0]
            size = f" ({abs(largest['value'] / start):.1%})" if start else ""
            story.say = (
                f"{lead.label} is {cards.money(start, unit)} {_dates(a, b)}, before any change. Of "
                f"the changes tried one at a time, {largest['label']} matters most: "
                f"{cards.money(largest['value'], unit)}{size}."
            )
            up = largest["value"] > 0
            other = next((bar for bar in story.bars if bar["value"] * largest["value"] < 0), None)
            if other:
                story.say += (
                    f" The largest {'fall' if up else 'rise'} comes from {other['label']}: "
                    f"{cards.money(other['value'], unit)}."
                )
            return story
        story.say += _causes(story.bars, unit)
        return story

    # Reading every figure again -----------------------------------------------------------------

    async def _reread(self, point: Point, product: str, names: Sequence[str]) -> None:
        """The figures of a point against the rows of its own result file."""
        line = point.line(product)
        at = pl.col("Projection_Step") == line["step"]
        rows = await self.studio.rows(point.run, line["file"], at)
        sets = (point.detail.get("record") or {}).get("scenario_sets") or {}
        paths = sets.get(product) or {}
        for name in names:
            shown = line["values"].get(name)
            if shown is None:
                continue
            found = [float(value) for value in rows[name]] if name in rows.columns else []
            if len(found) > 1:  # the weighted mean of the scenarios
                weights = dict(zip(paths.get("ids") or (), paths.get("weights") or (), strict=True))
                shares = [float(weights.get(str(key), math.nan)) for key in rows["Scenario"]]
                found = [math.sumprod(found, shares) / math.fsum(shares)]
            if not found or not math.isclose(found[0], shown, rel_tol=AGREES, abs_tol=1e-9):
                raise NotFound(
                    f"I did not write the report. {cards.measures(product)[name].label} of "
                    f"{point.label} is not the figure in its result file any more. Run it again."
                )

    async def _pack(self, story: Story, title: str) -> tuple[Json, Path]:
        """The review pack of the same runs: the control totals, and the evidence to send."""
        body: Json = {"run": story.b.run, "title": title}
        if story.a.run != story.b.run:
            body["reference"] = story.a.run
        made = await self.studio.post("/api/packs/", body)
        return made, self.studio.home / "packs" / made["id"]

    # The parts of the page ----------------------------------------------------------------------

    async def _policies(self, story: Story, count: int) -> tuple[str, str, set[str], int]:
        """Who is behind the change, by group. Policy numbers only when they were asked for."""
        product, lead = story.product, story.lead
        first, second = story.causes[0] if story.separate else (story.a, story.b)
        try:
            seen, _ = await self._by_policy(first, second, product, lead)
        except NotFound:
            return (
                ""
                if story.alone
                else f"The runs do not keep {lead.label} by policy, so it is not split here.",
                "",
                set(),
                0,
            )
        ids = {str(row["id"]) for row in seen["rows"]}
        text = f"{seen['matched']:,} policies were valued."
        if story.a.run != story.b.run:
            text = f"The same {seen['matched']:,} policies are in both runs."
        if seen["only_a"] or seen["only_b"]:
            text = (
                f"{seen['matched']:,} policies are in both runs, {seen['only_b']:,} are new and "
                f"{seen['only_a']:,} left."
            )
        if story.alone:
            return text, "", ids, 0
        blocks = ""
        bridge = seen["bridge"]
        if bridge:
            groups = (
                ("Policies in both", seen["matched"], bridge["matched"]),
                ("New policies", seen["only_b"], bridge["entered"]),
                ("Policies that left", seen["only_a"], bridge["exited"]),
            )
            rows = [(name, f"{n:,}", value) for name, n, value in groups if n]
            if len(rows) > 1:
                blocks = _table(("Group", "Policies", "Effect"), rows, (1, 2))
            whole = math.fsum(value for _, _, value in groups if value)
            top = math.fsum(row["diff"] or 0 for row in seen["rows"][:10])
            if whole and 0 < top / whole <= 1 and seen["matched"] > 20:
                what = f"change from {plain_case(second.case)}" if story.separate else "change"
                text += f" The 10 that changed most carry {top / whole:.0%} of the {what}."
        named: list[tuple[Any, ...]] = []
        if count:
            if seen["step"] != seen["headline_step"]:
                text += APART
            apart = {"only_a": ", left", "only_b": ", new"}
            named = [
                (f"{row['id']}{apart.get(row['status'], '')}", row["a"], row["b"], row["diff"])
                for row in seen["rows"][:count]
                if row["diff"]
            ]
            if named:
                blocks += _table(("Policy", "Before", "After", "Change"), named, (1, 2, 3))
            else:
                text += " None of them changed there, so none is named."
        return text, blocks, ids, len(named)

    def _assumptions(self, story: Story, pack: Path) -> tuple[str, str, int]:
        with (pack / "inputs.csv").open(encoding="utf-8", newline="") as file:
            rows = [row for row in csv.DictReader(file) if row["role"] != "run file"]
        made: list[tuple[str, str]] = []
        tried = [
            bar["label"]
            for bar in (story.bars if story.a.run == story.b.run else ())
            if bar["label"] != "The changes acting on each other"
        ]
        for item in story.b.detail["changes"]:
            if not isinstance(item, dict) or item["name"] in ("Cases", "Run_Type"):
                continue
            detail = (
                item["detail"].partition(":")[0] if item["kind"] == "policies" else item["detail"]
            )
            made.append((item["name"].replace("_", " "), f"Changed for this run: {detail}"))
        words = {"changed": "Different from", "not in A": "Not in", "only in A": "Only in"}
        for row in rows:
            state = words.get(row.get("against_a") or "")
            name = row["name"].replace("_", " ")
            if state and name not in [known for known, _ in made]:
                made.append((name, f"{state} {story.a.label} ({row['role']})"))
        same = sum((row.get("against_a") or "") == "same" for row in rows)
        text = ""
        if story.a.run != story.b.run:
            text = f"{same} of {len(rows)} input files are the same in both runs."
        if tried:
            text += f" It tried these changes, and the files stay as they are: {listed(tried)}."
        elif not made:
            text += " No assumption was changed."
        table = _table(("Changed", "How"), made) if made else ""
        if rates := self.in_rates(story.b.run):
            each = [part.partition(", so ") for part in rates.split("; ")]
            table += _table(
                ("Change", "Example of a rate in the book"),
                [(name, rate) for name, _, rate in each],
            )
        return text.strip(), table, len(rows)

    async def _basis(self, story: Story) -> tuple[str, bool]:
        """What was valued, when and how far ahead, and whether a book was made up."""
        books = {book["id"]: book for book in await self.studio.books()}
        said, invented = [], False
        for point in dict.fromkeys([story.a.run, story.b.run]):
            detail = story.a.detail if point == story.a.run else story.b.detail
            meta = detail["run"]
            book = books.get(meta["workspace"]) or {}
            invented |= str(book.get("origin") or "").startswith("demo")
            term = (detail["run_file"] or {}).get("Projection_Term")
            ahead = f" and projected {term} years ahead" if term else ""
            day = understood.on_date(meta["valuation_date"])
            work = (detail.get("record") or {}).get("workload") or {}
            many = len(meta["products"]) > 1 or not work.get("policies")
            size = "" if many else f" with {work['policies']:,} policies"
            said.append(f"{book.get('name') or meta['label']}{size}, valued at {day}{ahead}")
        text = f"{said[0]}." if len(set(said)) == 1 else f"A is {said[0]}. B is {said[1]}."
        return text + (" Its policies and rates are invented." if invented else ""), invented

    def _open(self, story: Story, pack: Path, rest: float | None, invented: bool) -> list[str]:
        """What the report does not explain or say, and what a person still has to decide."""
        found = []
        if invented:
            found.append(
                "The policies and rates are invented, so no decision about real business can rest "
                "on these figures."
            )
        if rest is not None and not story.by_policy:
            small = abs(rest) <= SAME * max(
                abs(story.b.value(story.product, story.lead.name) or 0), 1
            )
            found.append(
                "The steps add up to the whole change. Nothing is left over."
                if small
                else f"{cards.money(rest, story.unit)} of the change is not explained by any step."
            )
        if story.notes:
            notes = re.sub(r"^The largest part is:.*?\.(?=\s|$)\s*", "", story.notes)
            found.append(notes.replace("Nothing is left unexplained.", "").strip())
        if story.by_policy:
            found.append(
                "To see the causes, ask the assistant "
                "what moved, approve the steps and write the report again."
            )
        rows = json.loads((pack / "findings.json").read_text(encoding="utf-8"))
        for row in rows:
            # The page says these two in its own words above.
            said = "currency" in row["rule"] or row["rule"] == "pair: input contents"
            if row["severity"] in ("blocker", "review") and not said:
                found.append(f"{row['message']} {row['remedy']}")
        ends = [story.b.detail] if story.a.run == story.b.run else [story.a.detail, story.b.detail]
        found += dict.fromkeys(
            f"{str(item['message']).rstrip('.')}. {item.get('action') or ''}".strip(" .") + "."
            for detail in ends
            for item in unread(detail, story.product)
        )
        if story.separate:
            found.append(
                "Each change was tried on its own. Several at once need not move the result by "
                "the sum of their effects."
            )
        elif len(story.bars) > 1 and not story.by_policy:
            found.append(
                "The steps follow the order shown. In another order each has another share of the "
                "same change."
            )
        elif story.alone:
            found.append(
                "No changed assumption was tried, so the report does not say how far the result "
                "moves if one is wrong. Ask for the standard sensitivities to see that."
            )
        record = story.b.detail.get("record") or {}
        paths = ((record.get("scenario_sets") or {}).get(story.product) or {}).get("ids") or ()
        if record and len(paths) < 2:
            found.append(
                "The figures follow one path of interest rates. They do not show how far the "
                "result can swing by chance."
            )
        elif record:
            found.append(
                f"The results are weighted means over {len(paths):,} economic paths. An amount per "
                "policy is the mean of the amounts on each path."
            )
        found.append("The assumptions are taken as they are. Whether they are right is not judged.")
        return [text for text in found if text]

    async def write_report(self, plan: Json, words: Words | None = None) -> Result:
        """Write the page a person approved, from the result files as they are now."""
        ends = [
            self._point(await self.studio.run(plan[side]["run"]), plan[side]["case"])
            for side in ("a", "b")
        ]
        product = plan["product"]
        story = await self._story(ends[0], ends[1], product, plan["measure"])
        count = 0 if story.alone else int(plan["args"]["policies"])
        lead, unit = story.lead, story.unit
        seen = list(story.b.line(product)["values"])
        for point in story.points:
            both = [name for name in point.line(product)["values"] if name in seen]
            await self._reread(point, product, both)
        made, pack = await self._pack(story, plan["title"])
        known = cards.measures(product, story.b.detail["run"]["run_type"])
        start = float(story.a.value(product, lead.name) or 0)
        end = float(story.b.value(product, lead.name) or 0)
        rest = None
        if story.bars and not story.separate:
            left = [bar for bar in story.bars if bar["label"] == "Unexplained"]
            rest = end - start - sum(b["value"] for b in story.bars if b not in left)
            if not left and abs(rest) > SAME * max(abs(start), abs(end), 1.0):
                story.bars.append({"label": "Unexplained", "value": rest})
        policies, groups, ids, count = await self._policies(story, count)
        inputs, changed, read = self._assumptions(story, pack)
        basis, invented = await self._basis(story)
        still = self._open(story, pack, rest, invented)
        reason = "" if story.alone else await self._reasons(story)
        ties = sum(row["status"] == "ties" for row in made["controls"])
        off = [row["name"] for row in made["controls"] if row["status"] not in ("ties",)]
        steps = " The steps are the differences between them."
        if story.again:
            steps = (
                " The engine worked out the steps by valuing the policies again, one change at a "
                "time, from the first result to the last."
            )
        elif not story.bars or story.by_policy:
            steps = ""
        elif story.separate:
            steps = " Each effect is the difference from the first of them."
        checks = f"{ties} of {len(made['controls'])} control totals agree. The run read {read} "
        checks += "input files, which the review pack lists."
        if off:
            checks += f" These do not, or could not be checked: {listed(off)}."

        one = story.alone or story.separate
        points = [story.b if story.alone else story.a] if one else [story.a, story.b]
        heads = ["Result", *(f"{'AB'[n]}. {self._called(p, story)}" for n, p in enumerate(points))]
        if not _same_day(story.a, story.b):
            heads[1:] = [f"{head}, {_day(p)}" for head, p in zip(heads[1:], points, strict=True)]
        lines = []
        for name in sorted(seen, key=lambda name: name != lead.name):
            held = [point.line(product)["values"].get(name) for point in points]
            if None in held:
                continue
            label = known[name].label if name in known else api.column_label(name)
            change = [] if one else [held[1] - held[0]]
            lines.append((label, name, *held, *change))
        facts: Json = {
            "measure": {"name": lead.label, "meaning": lead.description, "unit": unit},
            "about": basis,
            "answer": story.say,
            "reason": reason,
            "steps": [] if story.alone else story.bars,
            "results": [{"name": line[0], "values": line[2:]} for line in lines],
            "policies": policies,
            "assumptions": inputs,
            "open": still,
        }
        opening = await words(facts, plan["audience"]) if words else None

        side = [
            f"<tr><td>{escape(line[0])} <code>{escape(line[1])}</code></td>"
            + "".join(f"<td class=n>{cards.money(value)}</td>" for value in line[2:])
            + ("" if one else f"<td class=n>{_percent(line[2], line[3])}</td>")
            + "</tr>"
            for line in lines
        ]
        top = "".join(
            f"<th{' class=n' if n else ''}>{escape(text)}</th>"
            for n, text in enumerate([*heads, *([] if one else ["Change", "In %"])])
        )
        ends_at = None if story.separate else end
        where = [
            (
                f"{chr(65 + n)}" if point in points else "",
                self._called(point, story),
                point.run,
                point.line(product)["file"],
                str(point.line(product)["step"]),
            )
            for n, point in enumerate(sorted(story.points, key=lambda p: p not in points))
        ]
        amounts = f"Amounts are in {unit}." if unit else "The runs record no currency."
        meaning = re.sub(r" at the (?:end|start) of month `t`|`", "", lead.description)
        if "income positive" in lead.label:
            meaning = (
                f"{lead.label.partition(' (')[0]} counts income as positive here: above zero, the "
                "policies are expected to bring in more than they pay out. A fall makes the book "
                "worth less."
            )
        parts = [
            f"<p>{escape(basis)} {amounts}</p>",
            f"<section class=answer><p>{escape(story.say)}</p>",
            f"{_sentences(opening or '')}</section>",
            f"<p class=soft>{escape(meaning)}</p>",
        ]
        if story.bars:
            title = "What each change does on its own" if story.separate else "The change in steps"
            title = "The change by policy" if story.by_policy else title
            parts += [f"<h2>{title}</h2>", _chart(story, start, ends_at)]
        if reason:
            parts += ["<h2>Why it changes</h2>", _sentences(reason)]
        shown = self._beside(story, seen, known) if story.separate else seen
        turned = [known[name].label for name in self.opposite(product, lead.name, shown)]
        title = "What each change does to other results" if story.separate else "Main results"
        when = f" at {_day(story.b)}" if _same_day(story.a, story.b) else ""
        parts += [
            f"<h2>{title}{when}</h2>",
            self._others(story, shown, known)
            if story.separate
            else f"<table><thead><tr>{top}</tr></thead><tbody>{''.join(side)}</tbody></table>",
            f"<p class=soft>{escape(listed(turned))}: the same cash flows count with the opposite "
            f"sign here than in {escape(lead.label)}, so what raises one lowers the other.</p>"
            if turned
            else "",
            f"<h2>The policies behind it</h2><p>{escape(policies)}</p>{groups}" if policies else "",
            "<h2>Assumptions and changes</h2>",
            f"<p>{escape(inputs)}</p>{changed}",
            "<h2>Limits and open points</h2>",
            f"<ul>{''.join(f'<li>{escape(text)}</li>' for text in still)}</ul>",
            "<h2>How to check it</h2>",
            f"<p>{escape(checks)} The results above were read again from the files below when this "
            f"page was written, and they agree.{steps}</p>",
            _table(("", "Run", "Run id", "Result file", "Projection step"), where),
            f"<p>The review pack <code>{made['id']}</code> holds these results without policy "
            "numbers, and the Review pack page of the Studio downloads it. Its fingerprint is "
            f"<code>{made['digest']}</code>. <code>avk pack verify</code> checks it.</p>",
        ]
        if opening:
            parts.append(
                "<p class=soft>An AI model worded the opening. Its figures were checked against "
                "this page.</p>"
            )
        now = datetime.now(UTC)
        audience = f" for {plan['audience']}" if plan["audience"] else ""
        page = (
            "<!doctype html><html lang=en><head><meta charset=utf-8>"
            "<meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>{escape(plan['title'])}</title><style>{STYLE}</style></head><body><main>"
            f"<h1>{escape(plan['title'])}</h1><p class=soft>Written{escape(audience)} on "
            f"{now:%Y-%m-%d} at {now:%H:%M} UTC with Actuary Valuation Kit</p>"
            + "\n".join(parts)
            + "</main></body></html>\n"
        )
        if not count:
            page = self._without(page, ids | await self._numbers(story))
        self.reports.mkdir(parents=True, exist_ok=True)
        (self.reports / f"{plan['report']}.html").write_text(page, encoding="utf-8")
        sources = [point.source(product, lead.name) for point in story.points]
        return Result(
            f"The report is written. {story.say}",
            [self._card(plan, made, story, count, len(lines), bool(opening), sources)],
        )

    async def _reasons(self, story: Story) -> str:
        """Why the largest changes move the result, a paragraph for each."""
        said: list[str] = []
        for first, second in story.causes or [(story.a, story.b)]:
            try:
                reason = await self.why(first, second, story.product, story.lead)
            except (NotFound, StudioError) as error:
                reason = f"The reason is not given. {error}"
            if story.causes:
                reason = f"{plain_case(second.case)}: {reason}"
            for one in said:  # what holds for every reason is said once
                for line in re.split(r"(?<=\.) (?=[A-Z])", one)[1:]:
                    reason = reason.replace(f" {line}", "")
            said.append(reason)
        return "\n".join(said)

    @staticmethod
    def _beside(story: Story, seen: Sequence[str], known: dict[str, Measure]) -> list[str]:
        """The results that stand beside the lead in a table with a column for each."""
        names = [name for name in seen if name != story.lead.name]
        whole = [name for name in names if name in known and known[name].summable]
        return (whole or names)[:OTHERS]

    @staticmethod
    def _others(story: Story, names: Sequence[str], known: dict[str, Measure]) -> str:
        """What each change does to the results beside the lead."""
        base = story.a.line(story.product)["values"]
        rows: list[list[Any]] = [["Before any change", *(base[name] for name in names)]]
        for bar, point in zip(story.bars, story.points[1:], strict=True):
            held = point.line(story.product)["values"]
            moved = [held[n] - base[n] if held.get(n) is not None else None for n in names]
            rows.append([bar["label"], *moved])
        heads = ["", *(known[n].label if n in known else api.column_label(n) for n in names)]
        table = _table(heads, rows, range(1, len(heads)))
        return (
            f"<div class=wide>{table}</div><p class=soft>The first line holds the results, and "
            "the lines below it how much each change adds or takes away.</p>"
        )

    @staticmethod
    def _called(point: Point, story: Story) -> str:
        if story.a.run == story.b.run and not story.alone:
            if point.case == "Base":
                return "Before any change"
            chain = len(story.bars) > 1 and not story.separate and point == story.b
            return "After all changes" if chain else plain_case(point.case)
        return point.label + ("" if point.case == "Base" else f": {plain_case(point.case)}")

    async def _numbers(self, story: Story) -> set[str]:
        """The policy numbers of the runs, to keep them out of names people typed."""
        found: set[str] = set()
        for point in (story.a, story.b):
            files = point.detail["files"]
            path = next((item["path"] for item in files if item["kind"] == "seriatim"), None)
            if path:
                held = (await self.studio.rows(point.run, path))["Policy_Number"]
                found |= set(held.cast(pl.String).drop_nulls())
        return found

    @staticmethod
    def _without(page: str, numbers: set[str]) -> str:
        """The page with any policy number in a run's name or a note replaced."""
        # A short number is as likely to be a count or a year as a policy.
        own = {name for name in numbers if not (name.isdigit() and len(name) < 5)}
        words = re.compile(r"[\w-]+(?:[./][\w-]+)*")
        head, body = page.split("<body>", 1)
        head = re.sub(r"(?<=<title>)[^<]*", lambda m: words.sub(_other(own), m[0]), head)
        body = re.sub(r"(?<=>)[^<]+", lambda m: words.sub(_other(own), m[0]), body)
        return f"{head}<body>{body}"

    def _card(
        self, plan: Json, pack: Json, story: Story, count: int, figures: int, worded: bool,
        sources: list[Json],
    ) -> Card:  # fmt: skip
        address = f"/api/assistant/reports/{plan['report']}"
        return cards.card(
            "report",
            plan["title"],
            story.unit,
            {
                "url": address,
                "download_url": f"{address}?download=1",
                "file_name": self.file_name(plan["report"]),
                "summary": story.say,
                "measure": story.lead.label,
                "audience": plan["audience"],
                "policies_named": count,
                "pack_id": pack["id"],
                "worded_by_model": worded,
            },
            sources,
        )


def _percent(first: float, second: float) -> str:
    share = cards.row("", first, second)["change_pct"]
    if share is None:
        return ""
    return "0.0%" if abs(share) < 0.05 else f"{share:+.1f}%"


def _other(own: set[str]) -> Callable[[re.Match[str]], str]:
    return lambda match: "(a policy)" if match[0] in own else match[0]
