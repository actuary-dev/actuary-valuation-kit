"""Why a result changed, from the formulas of the product and the figures of the runs.

The compiler's text of a product says which cash flows a result is made of and with which sign.
The output dictionary describes each of them, and the result files hold their amounts. Nothing
here is written for one product or one assumption: where the engine says nothing, so does this.
"""

from __future__ import annotations

import ast
import functools
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from avk import api

from . import cards, changes
from .cards import Card, Measure, NotFound
from .comparing import SAME, TOGETHER, Point, cases, plain_case
from .reading import listed
from .report import Reporter
from .specs import Context, PairArgs, ReasonArgs, Result

HEADER = re.compile(r"^  (\w+(?:@\w+)?)\s+(?:formula|state)\s+\S")
AT = "__on__"
STEP = "Projection_Step"
LONG = 80  # a description is cut at its first pause beyond this
WORTH = 0.1  # a cash flow is named when it moved the result a tenth of what the largest did
NAMED = 2  # cash flows named that push the result the way it went


@dataclass(frozen=True)
class Column:
    """A column of a product that is written to the result files."""

    output: str
    label: str
    kind: str
    money: bool
    summable: bool
    description: str


@dataclass
class Parts:
    """The cash flows a result is made of: 1 raises it, -1 lowers it, 0 does both."""

    flows: dict[str, int] = field(default_factory=dict)
    unseen: set[str] = field(default_factory=set)  # parts that no result file holds

    def add(self, name: str, sign: int) -> None:
        self.flows[name] = sign if self.flows.get(name, sign) == sign else 0


@functools.lru_cache(maxsize=32)
def expressions(code: str) -> dict[str, ast.expr]:
    """The formula of each column on each basis, as `name` or `name@basis`."""
    (told,) = api.compile([code], explain=True)
    lines = (told.explanation or "").splitlines()
    found: dict[str, ast.expr] = {}
    for head, body in zip(lines, lines[1:], strict=False):
        match = HEADER.match(head)
        if match and body.startswith("    = "):
            try:
                text = re.sub(r"(\w)@(\w)", rf"\1{AT}\2", body[6:])
                found[match[1]] = ast.parse(text, mode="eval").body
            except SyntaxError:
                continue  # a column that cannot be read counts as not described
    return found


@functools.lru_cache(maxsize=32)
def written(code: str) -> dict[str, Column]:
    """The written columns by the name of their formula."""
    found: dict[str, Column] = {}
    for row in api.output_dictionary([code]).to_dicts():
        if not row["Source"]:
            continue
        name = f"{row['Source']}@{row['Basis']}" if row["Basis"] else str(row["Source"])
        output = str(row["Output"])
        column = Column(
            output,
            api.column_label(output),
            str(row["Kind"]),
            "$" in str(row["Units"] or ""),
            bool(row["Summable"]),
            " ".join(str(row["Description"] or "").split()),
        )
        for key in (name, str(row["Source"])):
            found.setdefault(key, column)
    return found


def _names(node: ast.AST) -> list[str]:
    return [n.id.replace(AT, "@") for n in ast.walk(node) if isinstance(n, ast.Name)]


class Reading:
    """Follows a formula down to the cash flows that are written out."""

    def __init__(self, code: str) -> None:
        self.texts, self.columns = expressions(code), written(code)

    def key(self, name: str, home: str) -> str | None:
        """The column a name means inside a formula of the basis `home`."""
        for key in (name, f"{name}@{home}", name.split("@")[0]):
            if key in self.texts:
                return key
        return None

    def parts(self, source: str) -> Parts:
        found = Parts()
        self._column(source, source.partition("@")[2], 1, found, set(), top=True)
        return found

    def _column(
        self, name: str, home: str, sign: int, found: Parts, seen: set[Any], *, top: bool = False
    ) -> None:
        key = self.key(name, home)
        if key is None or (key, sign) in seen:
            return
        seen.add((key, sign))
        home = key.partition("@")[2] or home
        node, column = self.texts[key], self.columns.get(key)
        if top or column is None or column.kind != "flow" or not column.money:
            self._node(node, home, sign, found, seen, key)
            return
        inside = Parts()  # a written amount is split only into other written amounts
        change = any(isinstance(n, ast.Name) and n.id == "prev" for n in ast.walk(node))
        if _is_sum(node) and not change:
            self._node(node, home, sign, inside, set(seen), key)
        if not inside.flows or inside.unseen:
            inside = Parts({key: sign})
        for name_, way in inside.flows.items():
            found.add(name_, way)

    def _node(
        self, node: ast.expr, home: str, sign: int, found: Parts, seen: set[Any], within: str
    ) -> None:
        def go(part: ast.expr, way: int) -> None:
            self._node(part, home, way, found, seen, within)

        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add | ast.Sub):
            go(node.left, sign)
            go(node.right, sign if isinstance(node.op, ast.Add) else -sign)
        elif isinstance(node, ast.UnaryOp):
            go(node.operand, -sign if isinstance(node.op, ast.USub) else sign)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult | ast.Div):
            column = self.columns.get(within)
            stock = column is not None and column.kind != "flow"  # a reserve per policy x lives
            whole = isinstance(node.op, ast.Div) or _is_sum(node.left)
            used = any(self.key(name, home) for name in _names(node.right))
            if stock or whole or not used:
                go(node.left, sign)
            else:
                found.unseen.add(within)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            called = node.func.id
            for part in node.args[1:] if called == "if_" else node.args[:1]:
                if called in ("if_", "nxt", "max", "min"):
                    go(part, sign)
        elif isinstance(node, ast.Name):
            self._column(node.id.replace(AT, "@"), home, sign, found, seen)

    def behind(self, name: str) -> list[Column]:
        """The numbers of people or payments an amount is worked out from."""
        home = name.partition("@")[2]
        keys = [self.key(used, home) for used in _names(self.texts[name])]
        columns = [self.columns[key] for key in dict.fromkeys(keys) if key in self.columns]
        return [c for c in columns if c.kind == "flow" and not c.money and c.summable]


def _is_sum(node: ast.expr) -> bool:
    """Whether a formula only adds up other columns, whatever condition it stands under."""
    while True:
        if isinstance(node, ast.UnaryOp):
            node = node.operand
        elif isinstance(node, ast.BinOp) and isinstance(node.right, ast.Compare):
            node = node.left
        else:
            return isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add | ast.Sub)


def _short(label: str) -> str:
    return re.sub(r" \((?:best estimate|reserving)\)$", "", label)


@dataclass(frozen=True)
class Moved:
    """A cash flow that is not the same in the two results, added up over the projection."""

    key: str
    column: Column
    before: float
    after: float
    sign: int  # 1 when more of it raises the result

    @property
    def effect(self) -> float:
        return self.sign * (self.after - self.before)

    @property
    def label(self) -> str:
        return _short(self.column.label)


def _told(column: Column) -> str:
    """The engine's description of a column, as part of a sentence."""
    text = column.description.replace("`", "").rstrip(".")
    first = re.split(r"(?<=\w{3})[.:;] ", text)[0]
    if len(first) > LONG:
        first = re.split(r"(?<=\w{3}),? (?:and|from|plus|which)\b|, ", first)[0]
    return first[:1].lower() + first[1:] if first[1:2].islower() or first[1:2] == " " else first


def _went(what: str, first: float, second: float, unit: str) -> str:
    way = "up" if second > first else "down"
    return f"{what} went {way} from {cards.money(first, unit)} to {cards.money(second, unit)}"


class Reasoner(Reporter):
    async def explain_reason(self, args: ReasonArgs, context: Context) -> Result:
        a, b, named_change = await self._ends(args, context)
        code = self._shared(a, b, context)
        await self._checked(a, b)
        lead = self._lead(a, b, code, args.measure)
        unit = lead.unit(b.detail["run"]["currency"])
        start, end = a.value(code, lead.name), b.value(code, lead.name)
        pair = (a.run, b.run)
        said = cards.moved(lead.label, cards.row("", start, end), unit)
        about = f"{named_change}: {said}" if named_change else said
        if start is None or end is None or abs(end - start) <= SAME * max(abs(start), abs(end), 1):
            return Result(about, pair=pair)

        words, held = await self._reason(a, b, code, lead)
        return Result(f"{about} {words}", [held] if held else [], pair=pair)

    async def why(self, a: Point, b: Point, product: str, lead: Measure) -> str:
        words, _ = await self._reason(a, b, product, lead)
        return words.replace("so I cannot", "so this report cannot")

    def opposite(self, product: str, lead: str, names: Sequence[str]) -> list[str]:
        reading, flows = Reading(product), {}
        for key, column in written(product).items():
            if column.output in (lead, *names) and column.output not in flows:
                source = reading.key(key, key.partition("@")[2])
                signs = reading.parts(source).flows if source else {}
                flows[column.output] = {name.partition("@")[0]: s for name, s in signs.items()}
        first = flows.get(lead) or {}
        turned = []
        for name in names:
            both = [
                first[key] * sign for key, sign in (flows.get(name) or {}).items() if key in first
            ]
            if any(both) and max(both) <= 0:
                turned.append(name)
        return turned

    async def _reason(
        self, a: Point, b: Point, code: str, lead: Measure
    ) -> tuple[str, Card | None]:
        """What the formulas and the result files say about a change, and the cash flows of it."""
        unit = lead.unit(b.detail["run"]["currency"])
        change = (b.value(code, lead.name) or 0.0) - (a.value(code, lead.name) or 0.0)
        reading = Reading(code)
        named = next((k for k, c in written(code).items() if c.output == lead.name), "")
        source = reading.key(named, named.partition("@")[2])
        parts = reading.parts(source) if source else Parts()
        flows = {key: reading.columns[key] for key, sign in parts.flows.items() if sign}
        if not flows:
            return (
                "AVK has no description of the cash flows behind it, so I cannot say why.",
                None,
            )
        behind = {key: reading.behind(key) for key in flows}
        numbers = [column for held in behind.values() for column in held]
        wanted = {column.output for column in [*flows.values(), *numbers]}
        before, after = await self._sums(a, code, wanted), await self._sums(b, code, wanted)
        moved: list[Moved] = []
        for key, column in flows.items():
            first, second = before.get(column.output), after.get(column.output)
            if first is not None and second is not None:
                if abs(second - first) > SAME * max(abs(first), abs(second), 1.0):
                    moved.append(Moved(key, column, first, second, parts.flows[key]))
        moved.sort(key=lambda line: -abs(line.effect))
        for one, two in zip(moved, moved[1:], strict=False):  # what a reinsurer takes and returns
            if abs(one.effect + two.effect) <= SAME * abs(one.effect):
                moved = [line for line in moved if line not in (one, two)]

        missing = parts.unseen or len(before) < len(wanted)
        only_interest = all("interest" in line.label.lower() for line in moved)
        if only_interest and not missing and written(code)[named].kind == "present value":
            apart = ", apart from the interest on them" if moved else ""
            return (
                f"The cash flows behind it are the same in both{apart}. It is a present "
                "value, so the change comes from the interest rates that discount them.",
                None,
            )
        if not moved:
            return "No cash flow behind it changed in the result files, so I cannot say why.", None
        explained = sum(line.effect for line in moved) * change > 0
        words = self._sentences(moved, change, behind, (before, after), unit)
        if not explained:
            words.insert(
                0,
                "The reason is the discounting and the timing of the cash flows: their plain sums "
                "do not move that way.",
            )
        words.append("These are sums over the rest of the projection, before discounting.")
        if not lead.summable:
            words.append("They are for the whole book, while the result is an average.")
        if missing:
            words.append(
                "Some parts of this formula are not in the result files, so this may not be all."
            )
        rows = [
            cards.row(line.label, line.before, line.after)
            | {"way": "raises it" if line.effect > 0 else "lowers it"}
            for line in moved[:12]
        ]
        columns = (
            ("label", "Cash flow", "text"),
            ("a", "Before", "number"),
            ("b", "After", "number"),
            ("change", "Change", "number"),
            ("way", "Effect on the result", "text"),
        )
        held = cards.table(f"The cash flows behind {lead.label}", columns, rows)
        held["unit"], held["sources"] = unit, [point.source(code, None) for point in (a, b)]
        return " ".join(words), held

    @staticmethod
    def _sentences(
        moved: list[Moved],
        change: float,
        behind: Mapping[str, list[Column]],
        sums: tuple[Mapping[str, float], Mapping[str, float]],
        unit: str,
    ) -> list[str]:
        """The cash flows that push the result the way it went, and the largest against it."""
        says: list[str] = []
        least = max(abs(line.effect) for line in moved) * WORTH
        moved = [line for line in moved if abs(line.effect) >= least]
        for line in [line for line in moved if line.effect * change > 0][:NAMED]:
            say = _went(f"{line.label} ({_told(line.column)})", line.before, line.after, unit)
            say += f", which {'raises' if change > 0 else 'lowers'} it{' too' if says else ''}"
            for number in behind[line.key][:1] if not says else ():
                first, second = (held.get(number.output) for held in sums)
                if first is not None and second is not None and first != second:
                    say += f"; {_went(_short(number.label).lower(), first, second, '')}"
            says.append(say + ".")
        for line in [line for line in moved if line.effect * change < 0][:1]:
            say = _went(line.label, line.before, line.after, unit)
            says.append(f"{say}, which works the other way.")
        return says

    async def _ends(self, args: ReasonArgs, context: Context) -> tuple[Point, Point, str]:
        """The two results to explain. A run with several changes explains the largest, or the
        one that was named."""
        named = args.run_a or args.run_b or (context.run_id and context.other_run_id)
        walk = self.steps_ends(context.run_id) if not named else None
        if walk:
            args = args.model_copy(update={"run_a": walk["opening"], "run_b": walk["closing"]})
        pair = PairArgs(run_a=args.run_a, run_b=args.run_b, measure=args.measure)
        if not (named or walk):
            detail = await self.studio.run(await self._run_id(None, context, context.run_id))
            pair.run_a = pair.run_b = detail["run"]["id"] if cases(detail) else None
        a, b = await self._pair(pair, context)
        names = cases(b.detail) if a.run == b.run else []
        family = changes.family(args.change) if args.change else None
        if family and names and family not in {changes.family(name.lower()) for name in names}:
            tried = listed([f'"{plain_case(name)}"' for name in names if name != TOGETHER])
            what = changes.FAMILIES[family][0].lower()
            raise NotFound(f"This run did not change {what}. It tried {tried}.")
        if len(names) < 2 or self.in_order(b.run):
            return a, b, ""
        code = self._shared(a, b, context)
        base = self._point(b.detail, "Base")
        lead = self._lead(base, b, code, args.measure)
        points = [self._point(b.detail, name) for name in names if name != TOGETHER]
        chosen = [p for p in points if family in (None, changes.family(p.case.lower()))]
        start = base.value(code, lead.name) or 0.0
        largest = max(chosen, key=lambda p: abs((p.value(code, lead.name) or 0.0) - start))
        return base, largest, plain_case(largest.case)

    async def _sums(self, point: Point, code: str, wanted: set[str]) -> dict[str, float]:
        """Each column added up over the months after the date of the result."""
        line = point.line(code)
        held = await self.studio.get(
            f"/api/runs/{point.run}/series", path=line["file"], columns=[STEP, *sorted(wanted)]
        )
        steps = held.get(STEP) or []
        if len(set(steps)) != len(steps):
            raise NotFound("This run has several economic paths, so I cannot give one reason.")
        found = {}
        for name in wanted & held.keys():
            values = [
                float(value)
                for step, value in zip(steps, held[name], strict=True)
                if step > line["step"] and value is not None
            ]
            found[name] = math.fsum(values)
        return found
