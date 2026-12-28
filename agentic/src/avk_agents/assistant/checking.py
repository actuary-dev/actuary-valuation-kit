"""Whether anything in a finished run looks odd: what the engine warned about, the policy data and
the results by policy, and results that moved the wrong way.

These are simple screens with fixed limits, each named in the answer. They find what deserves a
look. They do not say that a run is right.
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import Iterator
from dataclasses import dataclass

import polars as pl
from avk import api

from . import cards, changes
from .cards import Json
from .comparing import Point, plain_case, unread
from .reading import listed
from .reasons import Reasoner
from .specs import CheckArgs, Context, Result

FAR = 10.0  # a value this many times above or below the middle one is extreme
SPREADS = 10.0  # with values on both sides of zero: this many times the middle half's width
FEW = 20  # below this number of policies, no value is extreme and every one carries a lot
ONE, TOP = 0.10, 0.25  # one policy, or the largest 1%, carries more than this share
SHARE = 5.0  # and more than this many times an equal share
JUMP, STEADY = 0.25, 0.05  # a result moved over 25% while the number of policies hardly did
STILL = 1e-9  # a relative change below this is no change
# A higher rate lowers future profits: always for costs, and for these where they pay claims.
LOWERS = {
    "expense": None,
    "inflation": None,
    "mortality": ("TERM", "CREDIT_LIFE", "ACCIDENTAL_DEATH_RIDER"),
    "morbidity": ("CRITICAL_ILLNESS_RIDER", "DISABILITY_RIDER"),
}


@dataclass
class Odd:
    """One thing to look at."""

    found: str
    figure: str
    policies: int | None
    look: str
    who: str = ""  # the policies meant, in front of `look`


def _aside(notes: list[Json]) -> str:
    """How many there are, for the end of an answer."""
    counts: list[str] = []
    for item in notes:
        many = item.get("count") or 1
        what = "" if counts else " setting" if many == 1 else " settings"
        code = item.get("product")
        whose = api.product_label(code) if code else "the product"
        counts.append(f"{many}{what} that {whose} does not use")
    return f" The basis holds {listed(counts)}." if counts else ""


def _extreme(values: pl.Series) -> pl.Series:
    """Which values are far from the rest."""
    known = values.drop_nulls()
    middle = known.median() if known.len() >= FEW else None
    codes = known.n_unique() <= 12 and float(known.abs().max() or 0) < 100  # type: ignore[arg-type]
    if not isinstance(middle, int | float) or codes:
        return pl.Series([False] * values.len())
    if float(known.min()) > 0:  # type: ignore[arg-type]
        far = (values > middle * FAR) | (values < middle / FAR)
        logs = known.log()
        width = float(logs.quantile(0.75) or 0) - float(logs.quantile(0.25) or 0)
        # Sums assured of very different sizes are normal in a book where most of them differ.
        far &= (values.log() - math.log(middle)).abs() > 4 * width
    else:
        width = float(known.quantile(0.75) or 0) - float(known.quantile(0.25) or 0)
        far = (values - middle).abs() > SPREADS * width if width else values.is_null() & False
    return far.fill_null(False)


def _named(ids: pl.Series) -> str:
    first = [str(item) for item in ids.head(3)]
    rest = ids.len() - len(first)
    return f"{'Policy' if ids.len() == 1 else 'Policies'} {', '.join(first)}" + (
        f" and {rest:,} more" if rest else ""
    )


def _finite(values: pl.Series) -> pl.Series:
    """The numbers of a column; what is no number is missing."""
    numbers = values.cast(pl.Float64, strict=False)
    return pl.select(pl.when(numbers.is_finite()).then(numbers)).to_series()


def _columns(frame: pl.DataFrame, ids: pl.Series, whose: str) -> Iterator[Odd]:
    """Missing and extreme values of each column with numbers."""
    for name in frame.columns:
        column = frame[name]
        label = api.column_label(name)
        numeric = column.dtype.is_numeric()
        values = _finite(column) if numeric else column
        gone = values.is_null()
        count = int(gone.sum())
        if 0 < count < values.len():
            yield Odd(
                f"{label} is missing in the {whose}",
                "no value",
                count,
                "Is it meant to be blank?",
                _named(ids.filter(gone)),
            )
        if not numeric:
            continue
        far = _extreme(values)
        if far.any():
            held = values.filter(far)
            middle = float(values.median() or 0)  # type: ignore[arg-type]
            most = max(held, key=lambda value: abs(float(value) - middle))
            yield Odd(
                f"{label} is far from the rest in the {whose}",
                f"{cards.money(float(most))}, where the middle value is {cards.money(middle)}",
                held.len(),
                "Check the unit and the number of zeros.",
                _named(ids.filter(far)),
            )


class Checker(Reasoner):
    async def _by_id(self, point: Point, product: str) -> pl.DataFrame | None:
        """The results by policy, where the run kept them. With scenarios, those of the first."""
        path = point.by_policy(product)
        if path is None:
            return None
        held = await self.studio.rows(point.run, path)
        if "Scenario" in held.columns:
            held = held.filter(pl.col("Scenario") == held["Scenario"][0]).drop("Scenario")
        return held

    def _weight(self, frame: pl.DataFrame, ids: pl.Series, lead: cards.Measure) -> Iterator[Odd]:
        """Few policies that carry much of the leading result."""
        if lead.name not in frame.columns or not lead.summable or frame.height < FEW:
            return
        sizes = _finite(frame[lead.name]).fill_null(0).abs()
        whole = math.fsum(sizes)
        order = sizes.arg_sort(descending=True)
        if not whole:
            return
        largest = float(sizes[order[0]])
        top = order.head(max(math.ceil(frame.height / 100), 1))
        carried = math.fsum(sizes[top]) / whole
        if largest / whole > max(ONE, SHARE / frame.height):  # in a small book each one counts
            top, carried = order.head(1), largest / whole
        elif not (top.len() > 1 and carried > TOP):
            return
        yield Odd(
            f"{'One policy carries' if top.len() == 1 else 'Few policies carry'} much of "
            f"{lead.label}",
            f"{carried:.0%} of the total of all policies, without their signs",
            top.len(),
            f"An error in {'it' if top.len() == 1 else 'one of them'} moves the whole result.",
            _named(ids[top]),
        )

    def _directions(self, detail: Json, product: str, lead: cards.Measure) -> Iterator[Odd]:
        """Cases whose result does not move the way their change should move it."""
        lines = {
            item["case"] or "Base": item["values"]
            for item in detail["headline"]
            if item["product"] == product
        }
        base = lines.get("Base")
        start = base.get(lead.name) if base else None
        if not base or start is None:
            return
        count = self._count(detail, product)
        moves: dict[str, list[tuple[float, float, str]]] = {}
        for case in (detail["run_file"] or {}).get("Cases") or ():
            name, held = case.get("Name"), lines.get(case.get("Name"))
            if held is None:
                continue
            pairs = [(value, base.get(key)) for key, value in held.items()]
            if all(a is None or b is None or math.isclose(a, b, rel_tol=STILL) for a, b in pairs):
                yield Odd(
                    f'"{plain_case(name)}" changed none of the main results',
                    cards.money(start),
                    count,
                    "Does this product use that assumption, and does the change reach its rates?",
                )
                continue
            shocks = case.get("Shocks") or {}
            if len(shocks) != 1 or case.get("Overrides") or held.get(lead.name) is None:
                continue
            ((what, shock),) = shocks.items()
            size = shock.get("Additive") or (shock.get("Multiplicative") or 1) - 1
            if size and not {"Start_Month", "End_Month"} & shock.keys():
                moves.setdefault(what, []).append((size, float(held[lead.name]) - start, name))
        for what, seen in moves.items():
            down = [move for move in seen if move[0] < 0]
            up = [move for move in seen if move[0] > 0]
            label = changes.FAMILIES.get(what, (what,))[0]
            for fall, rise in zip(down, up, strict=False):
                if fall[1] * rise[1] > 0:
                    yield Odd(
                        f"{label} up and down move {lead.label} the same way",
                        f"{cards.money(rise[1])} and {cards.money(fall[1])}",
                        count,
                        "Look for a floor, a guarantee or a cap that starts to work.",
                    )
            products = LOWERS.get(what, ())
            if "PVFP" not in lead.name or (products is not None and product not in products):
                continue
            for size, moved, name in seen:
                if size * moved > 0:
                    yield Odd(
                        f'{lead.label} moved against the direction of "{plain_case(name)}"',
                        f"{'+' if moved > 0 else ''}{cards.money(moved)}",
                        count,
                        "Trace the result, and check the sign of the change.",
                    )

    async def _since(self, detail: Json, product: str, lead: cards.Measure) -> list[Odd]:
        """A jump since the run before of the same book, with about the same policies."""
        meta = detail["run"]
        runs = [run for run in await self.studio.runs() if run["status"] == "completed"]
        ids = [run["id"] for run in runs]
        for run in runs[ids.index(meta["id"]) + 1 :] if meta["id"] in ids else ():
            same = all(run[key] == meta[key] for key in ("workspace", "run_file"))
            if same and product in run["products"] and not self.steps_ends(run["id"]):
                break
        else:
            return []
        before = await self.studio.run(run["id"])
        a = self._point(before, "Base").value(product, lead.name)
        b = self._point(detail, "Base").value(product, lead.name)
        old, new = self._count(before, product), self._count(detail, product)
        if not a or b is None or not old or not new or abs(new / old - 1) > STEADY:
            return []
        if abs(b / a - 1) <= JUMP:
            return []
        return [
            Odd(
                f'{lead.label} moved much more than the number of policies since "{run["label"]}"',
                f"{b / a - 1:+.0%}, from {cards.money(a)} to {cards.money(b)}",
                new,
                'Ask "what moved?" to split the change into its causes.',
            )
        ]

    @staticmethod
    def _count(detail: Json, product: str) -> int | None:
        scope = (detail.get("record") or {}).get("scope") or {}
        held = (scope.get("policies") or {}).get(product)
        return int(held) if held is not None else None

    async def _data(self, run_id: str, book: str, table: str) -> pl.DataFrame | None:
        """The policy data as the run read it. None when the file is gone."""
        path = self.studio.run_folder(run_id) / "run.json"
        try:
            await self.studio.only_own(book, run=run_id)
            return await asyncio.to_thread(api.read_input, path, table)
        except (api.AvkError, OSError):
            return None

    async def check_run(self, args: CheckArgs, context: Context) -> Result:
        run_id = await self._run_id(args.run, context, context.run_id)
        detail = await self.studio.run(run_id)
        meta = detail["run"]
        notes = unread(detail)
        if args.unread:
            named = " ".join(f"{str(item['message']).rstrip('.')}." for item in notes)
            return Result(
                named or f'The engine named no setting that "{meta["label"]}" does not use.'
            )
        point = self._point(detail, "Base")
        found = [
            Odd(
                str(item["message"]).rstrip("."),
                "a warning of the engine",
                item.get("count"),
                item.get("action") or "Check this input, then value the book again.",
            )
            for item in (detail.get("record") or {}).get("findings") or ()
            if item.get("severity") in ("warning", "error") and item not in notes
        ]
        looked, left, sources = ["the warnings of the engine"], [], []
        for product in meta["products"]:
            info = (await self.studio.products())[product]
            line = point.line(product)
            lead = cards.pick(None, list(line["values"]), cards.measures(product, meta["run_type"]))
            sources.append(point.source(product, None))
            for name, value in line["values"].items():
                if value is None or not math.isfinite(value):
                    label = api.column_label(name)
                    found.append(
                        Odd(f"{label} has no value", "no value", self._count(detail, product),
                            "Is it meant to be undefined for this book?")
                    )  # fmt: skip
            data = await self._data(run_id, meta["workspace"], info["policy_table"])
            key = api.identifier_column(data.columns) if data is not None else None
            if data is None or key is None:
                left.append("the policy data, because its file cannot be read any more")
            else:
                looked.append(f"the data of {data.height:,} {info['label']} policies")
                found += _columns(data.drop(key), data[key], "policy data")
            rows = await self._by_id(point, product)
            if rows is None:
                left.append("results by policy, because the run did not keep them")
            else:
                looked.append(f"the results of {rows.height:,} policies")
                ids = rows["Policy_Number"]
                numbers = rows.select(pl.selectors.numeric())
                gone = [
                    odd for odd in _columns(numbers, ids, "results") if odd.figure == "no value"
                ]
                found += [*gone, *self._weight(rows, ids, lead)]
            if (detail["run_file"] or {}).get("Cases"):
                looked.append("the direction of each change")
                names = [name for name in line["values"] if "PVFP" in name]
                profit = cards.measures(product, meta["run_type"])[names[0]] if names else lead
                found += self._directions(detail, product, profit)  # its direction is known
            found += await self._since(detail, product, lead)
        result = self._told(meta["label"], found, looked, left, sources)
        if notes:
            result.say += _aside(notes)
            result.buttons = ["Which settings are not used?", "What moved?", "Write this up"]
        return result

    @staticmethod
    def _told(
        label: str, found: list[Odd], looked: list[str], left: list[str], sources: list[Json]
    ) -> Result:
        looked, left = list(dict.fromkeys(looked)), list(dict.fromkeys(left))
        about = f" I looked at {listed(looked)}."
        if left:
            about += f" I could not look at {listed(left)}."
        if not found:
            return Result(
                f'I found nothing odd in "{label}".{about} These are simple checks, not a review.'
            )
        columns = (
            ("found", "What stands out", "text"),
            ("figure", "Figure", "text"),
            ("policies", "Policies", "number"),
            ("look", "What to look at", "text"),
        )
        rows = [
            vars(odd) | {"look": f"{odd.who}. {odd.look}" if odd.who else odd.look} for odd in found
        ]
        shown = cards.table(f"What to look at in {label}", columns, rows)
        shown["sources"] = sources
        who = [odd.who for odd in found if odd.who]
        many = "1 thing stands out" if len(found) == 1 else f"{len(found)} things stand out"
        return Result(f'{many} in "{label}". First: {found[0].found}.{about}', [shown], private=who)
