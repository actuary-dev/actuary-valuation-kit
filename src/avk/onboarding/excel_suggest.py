"""Propose a first map of a workbook from its headings, its shapes and its numbers, without AI.

Months, ages and years are found as lines of numbers that rise by one. Their titles, and a list
of common words (`excel_words.csv`), say what each block holds. A unit is a guess from the title,
checked against the size of AVK's example rates. Every guess says why, and is `confirmed` only
where the words and the numbers leave one reading."""

import csv
import math
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from functools import cache
from importlib.resources import files
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from typing import Any

from avk.onboarding.contracts import PolicyContract, PolicyField, normalise, policy_contract
from avk.onboarding.excel_map import (
    SCHEMA,
    SHEET,
    Place,
    Reader,
    column_index,
    example_tables,
    parse_map,
    read_model,
    same,
    turned,
    whole,
)
from avk.onboarding.proposal import _alike, _suggest, propose
from avk.onboarding.xlsx import Cells, Number, Stored, cell_reference
from avk.outputs.labels import product_label, readable
from avk.products.registry import ProductRegistry
from avk.replication.capture import replicated_columns
from avk.replication.labels import rate_column
from avk.runs.compile import product_ir
from avk.runtime.errors import AvkError

_UNITS = (
    ("per_mille", r"per[ -]?mille|‰|per[ -]thousand|per 1[, ]?000|/ ?1[, ]?000|promille"),
    ("percent", r"%|per ?cent|\bpct\b"),
    ("million", r"\bmillions?\b|\bmio\b|\(m\)"),
    ("crore", r"\bcrores?\b"),
    ("lakh", r"\blakhs?\b"),
    ("thousand", r"\(?['’]?\b000'?s?\b\)?|\bthousands?\b|\(k\)"),
)
_RATES = ("fraction", "percent", "per_mille")
_DATE = re.compile(r"([0-9]{4})-([0-9]{2})-[0-9]{2}.*")
_PLAIN = set(  # words of a mortality title that leave one reading
    "male males man men female females woman women age ages rate rates qx mortality death deaths "
    "annual yearly year per mille percent of the lives table".split()
)
_PART_YEAR = re.compile(r"m(on)?th|quarter|qtr|\bp\.?m\b|week|dail", re.I)
_SOME_LIVES = re.compile(r"smok|select|ultimate|reinsur|disab|critical|accident", re.I)
_MIXED = " Only some of its cells have a percent sign."
_TERM = "No title names it. AVK takes the policy term."
_BLOCKS = 300  # on one sheet: each is compared with all others
_GAP = 4  # records this far apart still belong to one line


@dataclass(frozen=True)
class Word:
    use: str
    name: str
    keys: dict[str, str]
    words: tuple[str, ...]


@cache
def _words() -> tuple[Word, ...]:
    text = files("avk.onboarding").joinpath("excel_words.csv").read_text(encoding="utf-8")
    return tuple(
        Word(
            row["use"],
            row["name"],
            dict(pair.split("=") for pair in re.split(r" (?=\w+=)", row["keys"]) if pair),
            tuple(row["words"].split("|")),
        )
        for row in csv.DictReader(text.splitlines())
    )


def _holds(text: str, words: str) -> bool:
    """Every word of `words` begins some word of the text."""
    parts = re.findall(r"[\w%]+|%", text.casefold().replace("%", " % "))
    return all(any(p.startswith(w) for p in parts) for w in words.split())


def _said(name: str, label: str) -> bool:
    """A label names this setting of the run."""
    return any(_holds(label, w) for x in _words() if x.name == name for w in x.words)


def _hint(text: str) -> tuple[str, str]:
    """The unit that a title states, and the title without it."""
    for unit, pattern in _UNITS:
        if re.search(pattern, text, re.I):
            return unit, " ".join(re.sub(pattern, " ", text, flags=re.I).replace("()", "").split())
    return "", text


def _step(value: str) -> int | None:
    """A month, age or year as a number that rises by one."""
    if isinstance(value, Number):
        return int(value) if value.isdecimal() and not value.percent else None
    found = _DATE.fullmatch(value)
    if found:
        return int(found[1]) * 12 + int(found[2])
    return whole(value.rstrip("+"))


@dataclass
class Run:
    """A line of rising numbers, and the block that it heads. Lines and records are rows and
    columns of a block that runs down, and the other way round for one that runs across."""

    sheet: str
    across: bool
    line: int
    first: int
    last: int
    steps: list[int]
    title: str
    dated: bool
    view: dict[int, dict[int, str]] = field(repr=False)
    low: int = 0
    heads: tuple[int, int] | None = None
    lines: list[int] = field(default_factory=list)

    def cell(self, record: int, line: int) -> str:
        return cell_reference(record, line) if self.across else cell_reference(line, record)

    def place(self) -> dict[str, Any]:
        assert self.heads is not None
        names = [cell_reference(h, 1)[:-1] if self.across else str(h) for h in self.heads]
        return {
            "sheet": self.sheet,
            "first_cell": self.cell(self.first, self.line),
            "last_cell": self.cell(self.last, max((*self.lines, self.line))),
            "direction": "across" if self.across else "down",
            "headings": ":".join(dict.fromkeys(names)),
        }

    def titles(self, line: int) -> list[str]:
        """The titles of a line, the nearest to the numbers first."""
        if self.heads is None:
            return []
        found = (self.view.get(h, {}).get(line, "") for h in range(*_span(self.heads)))
        return list(dict.fromkeys(t for t in found if t))[::-1]

    def values(self, line: int) -> list[tuple[int, Number]]:
        found = []
        for step, record in zip(self.steps, self.records(), strict=True):
            value = self.view[record].get(line)
            if isinstance(value, Number):
                found.append((step, value))
        return found

    def records(self) -> list[int]:
        return [
            r
            for r in range(self.first, self.last + 1)
            if self.line in self.view.get(r, {}) and _step(self.view[r][self.line]) is not None
        ]


def _span(heads: tuple[int, int]) -> tuple[int, int]:
    return heads[0], heads[1] + 1


def _find_runs(cells: Cells) -> list[Run]:
    runs: list[Run] = []
    for sheet, rows in cells.items():
        for across in (False, True):
            view = turned(rows) if across else rows
            lines: dict[int, list[tuple[int, str]]] = {}
            for record in sorted(view):
                for line, value in view[record].items():
                    lines.setdefault(line, []).append((record, value))
            found = [
                run
                for line, items in lines.items()
                for run in _runs_on(sheet, across, line, items, view)
            ]
            if len(found) > _BLOCKS:
                raise AvkError(
                    f"Sheet {sheet} has more than {_BLOCKS} blocks of months, ages or years. "
                    "Keep a smaller copy."
                )
            runs.extend(_blocks(found))
    return runs


def _runs_on(
    sheet: str,
    across: bool,
    line: int,
    items: list[tuple[int, str]],
    view: dict[int, dict[int, str]],
) -> Iterator[Run]:
    chains: list[list[tuple[int, int]]] = [[]]
    texts = {record: value for record, value in items if not isinstance(value, Number)}
    for record, value in items:
        step = _step(value)
        chain = chains[-1]
        if not chain or step != chain[-1][1] + 1 or record - chain[-1][0] > _GAP:
            chains.append(chain := [])
        if step is not None:
            chain.append((record, step))
    for chain in chains:
        if len(chain) >= 3:
            first = chain[0][0]
            title = next((texts[r] for r in range(first - 1, first - 7, -1) if r in texts), "")
            dated = bool(_DATE.fullmatch(view[first][line]))
            if not title and not dated:
                title = texts.get(first, "").rstrip("0123456789+ ")  # as in `Month 1`
            steps = [step for _, step in chain]
            yield Run(sheet, across, line, first, chain[-1][0], steps, title, dated, view)


def _blocks(runs: list[Run]) -> list[Run]:
    """Give each run its data lines and headings. A run without headings of its own goes on
    from the one before it on the same line, as contracts below each other do."""
    kept: list[Run] = []
    for run in sorted(runs, key=lambda r: (r.line, r.first)):
        rivals = [r for r in runs if r is not run and r.first <= run.last and run.first <= r.last]
        run.low = max((r.line for r in rivals if r.line < run.line), default=-1)
        high = min((r.line for r in rivals if r.line > run.line), default=1 << 30)
        records = run.records()
        run.lines = sorted(
            {
                i
                for r in records
                for i, value in run.view[r].items()
                if run.low < i < high and i != run.line and isinstance(value, Number)
            }
        )
        if run.low >= 0:
            run.lines = [i for i in run.lines if i > run.line]
        _head(run)
        before = next((r for r in reversed(kept) if r.line == run.line), None)
        if run.heads is None and before is not None and before.sheet == run.sheet:
            before.last, before.steps = run.last, before.steps + run.steps
            before.lines = sorted({*before.lines, *run.lines})
        elif run.heads is not None and run.lines:
            kept.append(run)
    return kept


def _head(run: Run) -> None:
    def texts(h: int) -> dict[int, str]:
        row = run.view.get(h, {})
        return {i: row[i] for i in run.lines if i in row and not isinstance(row[i], Number)}

    for h in range(run.first - 1, max(run.first - 8, -1), -1):
        found = texts(h)
        if not found:
            if any(isinstance(v, Number) for i, v in run.view.get(h, {}).items() if i in run.lines):
                return  # figures of another block stand between
            continue
        top = h
        while top - 1 >= 0 and h - top < 2:
            above = texts(top - 1)
            key = run.view.get(top - 1, {}).get(run.line, "")
            if not above or key in above.values():
                break
            top -= 1
        # A merged title stands in its first row or column.
        anchors = {_anchor(value, run.across) for value in found.values()}
        if top == h and len(anchors) == 1:
            h = top = min(h, anchors.pop())
        run.heads = (top, h)
        return


def _anchor(value: str, across: bool) -> int:
    place = re.fullmatch(r"(.*)!([A-Z]+)([0-9]+)", value.at) if isinstance(value, Stored) else None
    if place is None:
        return 1 << 30
    return column_index(place[2]) if across else int(place[3])


def _kind(run: Run) -> tuple[str, bool]:
    title = normalise(run.title)
    for word in _words():
        if word.use == "line" and word.name in ("month", "age", "year"):
            if title in {normalise(w) for w in word.words}:
                return word.name, True
            if any(len(w) > 2 and _holds(run.title, w) for w in word.words):
                return word.name, word.name != "month" or "policy" not in run.title.casefold()
    if run.dated:
        return "month", True
    return ("age", False) if run.steps[0] >= 15 else ("month", False)


def _percent(run: Run, line: int) -> tuple[bool, bool]:
    """Whether Excel shows a line in per cent, and whether only in some of its cells."""
    signs = {value.percent for _, value in run.values(line) if float(value)}
    return True in signs, len(signs) == 2


def _guess(sure: bool, reason: str, **values: Any) -> dict[str, Any]:
    kept = {k: v for k, v in values.items() if v not in (None, "", False) and v != {}}
    return {**kept, "confirmed": sure, "reason": reason}


class Proposal:
    """One workbook's map in the making, with the list of what found no place."""

    def __init__(self, cells: Cells, product: str | None, folder: Path) -> None:
        self.cells = cells
        self.reader = Reader(cells)
        self.folder = folder
        self.left: list[str] = []
        self.placed: set[str] = set()  # cells that a guess uses
        self.runs = _find_runs(cells)
        self.product, self.policies = self._policies(product)
        self.contract = policy_contract(self.product["constant"])
        number = next(f for f in self.contract.fields if f.kind == "identifier")
        self.numbered = {normalise(number.name), *number.aliases}
        self.sheets: dict[str, str] = {}  # the policy of a sheet that holds one
        self.example = example_tables(self.contract.product, folder)
        years = max(int(float(r["year"])) for r in self.example["interest_rates"].values()) - 1
        self.years = _guess(
            True,
            "As long as AVK's example rates last. It only says where the run stops.",
            constant=years,
        )
        self.fiscal = _guess(False, "No title names it. AVK takes January.", constant=1)

    # Policies ------------------------------------------------------------------------------

    def _policies(self, product: str | None) -> tuple[dict[str, Any], list[tuple[Any, ...]]]:
        """The product and the best block of policy data, judged together."""
        codes = [product] if product else [w.name for w in _words() if w.use == "product"]
        named, said = self._named_product()
        best: list[tuple[float, str, list[tuple[Any, ...]]]] = []
        for code in codes:
            contract = policy_contract(code)
            found = self._titled(contract)
            if found:
                needed = sum(f.required for f in contract.fields)
                share = len(found[0][4]) / needed + (0.5 if code == named else 0)
                best.append((share, code, found))
        if not best:
            raise AvkError(
                "AVK found no policy data. It looks for at least three titles such as Policy "
                "number, Start date, Term and Sum assured. Write the map by hand."
            )
        share, code, found = max(best, key=lambda b: b[0])
        if product:
            return _guess(True, "You named it.", constant=code), found
        if code == named:
            return _guess(True, f"{said}, and the policy titles fit.", constant=code), found
        why = f"The policy titles fit {product_label(code)} best."
        return _guess(False, why, constant=code), found

    def _named_product(self) -> tuple[str, str]:
        for label, value in self._pairs():
            if normalise(label) in ("product", "plan", "producttype", "productname", "plantype"):
                hits = [
                    (len(w), word.name)
                    for word in _words()
                    if word.use == "product"
                    for w in (*word.words, word.name.replace("_", " "))
                    if _holds(value, w)
                ]
                if hits:
                    self.placed.update((label.at, value.at))
                    return max(hits)[1], f"{value.at} says {value}"
        return "", ""

    def _pairs(self) -> Iterator[tuple[Stored, Stored]]:
        """Each text with the next filled cell to its right, up to four columns away."""
        for rows in self.cells.values():
            for row in rows.values():
                items = sorted(row.items())
                for (i, label), (j, value) in zip(items, items[1:], strict=False):
                    if (
                        isinstance(label, Stored)
                        and isinstance(value, Stored)
                        and not isinstance(label, Number)
                        and label.at != value.at
                        and j - i <= _GAP
                    ):
                        yield label, value

    def _titled(self, contract: PolicyContract) -> list[tuple[Any, ...]]:
        """The line of titles that names most policy fields, on every sheet that repeats it."""
        known: dict[str, str] = {}
        for f in contract.fields:
            for alias in (normalise(f.name), *f.aliases):
                known.setdefault(alias, f.name)
        found = []
        for sheet, rows in self.cells.items():
            for across in (False, True):
                view = turned(rows) if across else rows
                for h, row in view.items():
                    hits: dict[str, int] = {}
                    for i, text in sorted(row.items()):
                        name = known.get(normalise(_hint(text)[1]))
                        if name and not isinstance(text, Number) and name not in hits:
                            hits[name] = i
                    if len(hits) >= 3:
                        found.append((sheet, across, view, h, hits))
        if not found:
            return []
        top = max(len(f[4]) for f in found)
        first = next(f for f in found if len(f[4]) == top)
        return [f for f in found if f[1:2] + f[3:] == first[1:2] + first[3:]]

    def policy_block(self) -> dict[str, Any]:
        sheet, across, view, h, hits = self.policies[0]
        number = next(f.name for f in self.contract.fields if f.kind == "identifier")
        low, high = min(hits.values()), max(hits.values())
        lines = [i for i in view[h] if i >= low and not isinstance(view[h][i], Number)]
        if across:  # a later table may share the column of titles
            lines = [i for i in lines if i <= high]
        line = hits.get(number, low)
        records: list[int] = []
        for r in sorted(r for r in view if r > h):
            filled = [i for i in lines if i in view[r]]
            again = all(view[r][i] == view[h].get(i) for i in filled)
            if records and r - records[-1] > _GAP:
                break
            if (
                len(filled) * 2 >= len(hits)
                and not again
                and not _holds(view[r].get(line, ""), "total")
            ):
                records.append(r)
        if not records:
            raise AvkError(f"The policy titles on sheet {sheet} have no data beside them.")

        def cell(record: int, i: int) -> str:
            return cell_reference(record, i) if across else cell_reference(i, record)

        head = cell_reference(h, 1)[:-1] if across else str(h)
        place: dict[str, Any] = {
            "first_cell": cell(records[0], line),
            "last_cell": cell(records[-1], max(lines)),
            "direction": "across" if across else "down",
            "headings": head,
        }
        reason = f"{len(hits)} titles name policy fields."
        if len(self.policies) == 1:
            place = {"sheet": sheet, **place}
        else:
            sheets = {}
            for name, _, other, _, _ in self.policies:
                own = other.get(records[0], {}).get(hits.get(number, -1)) or _in_name(name)
                sheets[name] = str(own)
            self.sheets = sheets
            place = {"sheets": sheets, **place}
            reason += " Each sheet holds one policy."
            for name, own in sheets.items():
                if _in_name(name) != own and _in_name(name) in sheets.values():
                    hits, reason = {}, f"{reason} Sheet {name} says policy {own}."
        fields = self._fields(place, number)
        return {"place": {**place, "confirmed": len(hits) >= 5, "reason": reason}, "fields": fields}

    def _fields(self, place: dict[str, Any], number: str) -> dict[str, Any]:
        source, blocks = self.reader.policy_source(Place(**place), self.folder)
        hints = [_hint(h) for h in source.headers]
        cleaned = replace(source, headers=tuple(h for _, h in hints))
        units = dict(zip(source.columns, (unit for unit, _ in hints), strict=True))
        mapping, questions = propose(cleaned, self.contract.product)
        fields: dict[str, Any] = {}
        for f in self.contract.fields:
            rule = mapping.fields[f.name]
            if f.name == number and place.get("sheets"):
                continue
            if rule.source is None or rule.source == SHEET:
                self._missing(f, fields)
                continue
            text = f"The title {rule.source} names this field."
            sure = rule.match in ("exact", "normalised", "alias")
            entry: dict[str, Any] = {"source": rule.source}
            asked = {q.kind: q for q in questions if q.field == f.name}
            hint = units.get(rule.source, "")
            if f.kind == "amount":
                entry["scale"] = hint if hint not in ("", *_RATES) else "1"
                text += "" if hint else " No title says thousands or millions."
            if f.units:
                unit = asked["unit"].suggested if "unit" in asked else None
                entry["unit"] = str(unit or f.units[0].value)
                shown = {
                    value.percent
                    for block in blocks
                    for _, record in block.records
                    if isinstance(value := record.get(block.labels.get(rule.source, -1)), Number)
                }
                if f.kind == "rate" and True in shown:
                    entry["unit"], sure = "fraction", sure and False not in shown
                elif f.kind == "rate" and hint == "percent":
                    sure = sure and entry["unit"] == "percent"
                elif f.units[0].value == "completed":
                    sure, text = False, text + " Is it the age last birthday?"
                elif f.units[0].value == "annual" and not _holds(rule.source, "annual"):
                    sure, text = False, text + " Is it the premium of a whole year?"
            if f.kind in ("code", "label"):
                values = source.frame[rule.source].drop_nulls().unique().to_list()
                codes = {v: rule.codes.get(v, _suggest(f, v)) for v in values}
                lost = [v for v, code in codes.items() if code is None]
                short = [v for v, c in codes.items() if v not in rule.codes and len(v) < 3 and c]
                entry["codes"] = {v: c for v, c in sorted(codes.items()) if c is not None}
                if lost or short:
                    sure = False
                    text += f" Check what {', '.join(lost or short)} means."
            if rule.date_formats:
                entry["date_formats"] = list(rule.date_formats)
            elif f.kind == "date":
                sure, text = False, text + " Say how its dates are written in date_formats."
            fields[f.name] = {**entry, "confirmed": sure, "reason": text}
            line = next(b.labels[rule.source] for b in blocks if rule.source in b.labels)
            self._use_lines(blocks, line)
        sources = {entry.get("source") for entry in fields.values()}
        for block in blocks:
            for label, i in block.labels.items():
                found = [r[i] for _, r in block.records if i in r]
                known = label in sources or normalise(label) == normalise(number)
                if not known and any(v not in label for v in found):  # a merged title repeats
                    self.left.append(f"Policy data {label} ({found[0].at})")
                    self._use_lines([block], i)
        return fields

    def _use_lines(self, blocks: list[Any], line: int) -> None:
        for block in blocks:
            self.placed.update(r[line].at for _, r in block.records if line in r)

    def _missing(self, f: PolicyField, fields: dict[str, Any]) -> None:
        """A field without a title: a stated value where one is usual, else a gap to fill."""
        usual: dict[str, tuple[Any, bool, str]] = {
            "Distribution Channel": (0, True, "It names no channel. Rates read from it serve all."),
            "Currency": ("USD", True, "Only a label here. Use one currency throughout."),
            "Smoking Status": ("NS", False, "No title names it. AVK assumes non-smokers."),
            "Premium Frequency": (1, False, "No title names it. AVK assumes one a year."),
            "Policy Status": (1, False, "AVK values every policy as in force."),
            "Payment Timing": ("Arrears", False, "No title names it. AVK assumes month ends."),
            "Annuitant Status": ("Alive", False, "No title names it."),
            "Guarantee Period (Months)": (0, False, "No title names it. AVK assumes none."),
            "Monthly Income": (0, False, "No title names it. Right only before vesting."),
        }
        if f.name == "Policy Status" and f.kind == "label":
            usual[f.name] = ("Deferred", False, "No title names it. AVK assumes deferral.")
        if f.name in usual:
            value, sure, reason = usual[f.name]
            fields[f.name] = {"constant": value, "confirmed": sure, "reason": reason}
        elif f.name == "Premium Payment Term" and "Policy Term (Years)" in fields:
            term = fields["Policy Term (Years)"]
            fields[f.name] = {**term, "confirmed": False, "reason": _TERM}
        elif f.required:
            self.left.append(f"AVK needs {f.name}. Add it under policies, fields in the map")

    def numbers(self, policies: dict[str, Any]) -> list[str]:
        sheets = policies["place"].get("sheets")
        if sheets:
            return list(sheets.values())
        number = next(f.name for f in self.contract.fields if f.kind == "identifier")
        rule = policies["fields"].get(number, {})
        source, _ = self.reader.policy_source(Place(**policies["place"]), self.folder)
        return source.frame[rule["source"]].drop_nulls().to_list() if rule else []

    def _use_run(self, run: Run) -> None:
        """The whole block is dealt with: placed, or named in the list of what is left."""
        for r in [*run.records(), *(range(*_span(run.heads)) if run.heads else ())]:
            for line, value in run.view.get(r, {}).items():
                if line in run.lines or line == run.line:
                    self.placed.add(getattr(value, "at", ""))

    # Results -------------------------------------------------------------------------------

    def results(self, numbers: list[str]) -> list[dict[str, Any]]:
        names = figure_names(self.contract.product)
        parts: list[dict[str, Any]] = []
        seen: dict[str, dict[str, Any]] = {}
        for run in self.runs:
            kind, sure = _kind(run)
            if kind != "month" or self._taken(run):
                continue
            first = run.steps[0]
            owner, number = self._owner(run, numbers)
            figures = self._figures(run, names, owner.get("source"))
            self._use_run(run)
            if not figures:
                continue
            reason = f"The line {run.title or 'of months'} rises by one."
            if not run.dated and (first != 1 or not sure):
                sure = False
                reason += (
                    f" It starts at {first}. Month 1 must be the first month after the valuation "
                    "date. If it is not, add month_shift beside figures."
                )
            place = {**run.place(), "confirmed": sure, "reason": reason}
            stated = [{**figure, "reason": ""} for figure in figures.values()]
            shape = repr([run.across, run.line, run.first, place["headings"], sure, stated, first])
            if number and shape in seen:
                twin = seen[shape]
                twin["place"]["sheets"][run.sheet] = number
                twin["place"]["last_cell"] = _farther(
                    twin["place"]["last_cell"], place["last_cell"]
                )
                continue
            part = {"place": place, "policy": owner, "figures": figures}
            if number:
                sheet = place.pop("sheet")
                part = {"place": {"sheets": {sheet: number}, **place}, "figures": figures}
                seen[shape] = part
            parts.append(part)
        if not parts:
            self.left.append("AVK found no monthly results. Add them under results in the map")
        return parts

    def _taken(self, run: Run) -> bool:
        return getattr(run.view[run.first][run.line], "at", "") in self.placed

    def _figures(self, run: Run, names: set[str], owner: str | None) -> dict[str, Any]:
        figures: dict[str, Any] = {}
        labels = self._labels(run)
        for line in run.lines:
            if owner and labels.get(line) == owner:
                continue
            values = [float(v) for _, v in run.values(line)]
            titles = run.titles(line)
            hint = next((u for u, _ in map(_hint, titles) if u), "")
            title = next((t for _, t in map(_hint, titles) if t), "")
            name, sure, why = _figure(title, values, names)
            where = run.cell(run.first, line)
            if not name or line not in labels:
                self.left.append(
                    f"{run.sheet}!{where} {' '.join(titles[::-1]) or 'without a title'}"
                )
                continue
            if name in figures:
                self.left.append(f"{run.sheet}!{where} {title}: {name} is already placed")
                figures[name]["confirmed"] = False
                figures[name]["reason"] += " Another line fits as well."
                continue
            if rate_column(name):
                shown, mixed = _percent(run, line)
                if mixed:
                    sure, why = False, why + _MIXED
                unit = (
                    "fraction" if shown else hint or ("fraction" if max(values) <= 1 else "percent")
                )
                sure = sure and unit in _RATES
            else:
                unit = hint if hint not in ("", *_RATES) else ""
            signs = {math.copysign(1, v) for v in values if v}
            if signs == {-1.0}:
                why += " Every value is below zero."
            elif len(signs) == 2:
                sure, why = False, why + " It has values on both sides of zero."
            figures[name] = _guess(
                sure, why, source=labels[line], unit=unit, negative=signs == {-1.0}
            )
        return figures

    def _labels(self, run: Run) -> dict[int, str]:
        block = self.reader.block(Place(**run.place()), run.sheet)
        return {i: label for label, i in block.labels.items()}

    def _owner(self, run: Run, numbers: list[str]) -> tuple[dict[str, Any], str]:
        """Who the block belongs to: a titled line of policy numbers, a cell before the block, its
        sheet, or a line that only looks like policy numbers."""
        known, labels = set(numbers), self._labels(run)
        likely = ""
        for line in sorted({i for r in run.records() for i in run.view[r]} - {run.line}):
            texts = {run.view[r][line] for r in run.records() if line in run.view[r]}
            if texts and texts <= known and line in labels:
                if any(normalise(title) in self.numbered for title in run.titles(line)):
                    why = f"Its title is {labels[line]}, and it holds your policy numbers."
                    return _guess(True, why, source=labels[line]), ""
                likely = likely or labels[line]
        own = self.sheets.get(run.sheet) or (_in_name(run.sheet) if not self.sheets else "")
        item, number, titled = self._named_before(run, known)
        # The number in a sheet's own policy data outweighs one without a title.
        agrees = number in ("", own) or (run.sheet in self.sheets and not titled)
        if own in known and agrees:
            return {}, own
        if item:
            if own in known:
                item["confirmed"] = False
                item["reason"] += f" But the sheet is for policy {own}."
            return item, ""
        if likely:
            why = "It holds only policy numbers, but its title does not say so."
            return _guess(False, why, source=likely), ""
        if len(known) == 1:
            return _guess(True, "The workbook has one policy.", constant=numbers[0]), ""
        why = "AVK found no policy number here. A total of many policies cannot be compared."
        return _guess(False, why, constant=numbers[0] if numbers else "?"), ""

    def _named_before(self, run: Run, known: set[str]) -> tuple[dict[str, Any], str, bool]:
        """The nearest cell before the block that names a policy, as `2` beside a title or as
        `Policy 2`, with its number. Without a title, a number is only a likely one."""
        found: dict[bool, tuple[dict[str, Any], str]] = {}
        nearest = True
        for r, row in sorted(self.cells[run.sheet].items()):
            if not (run.low < r < run.line if run.across else r < run.first):
                continue
            title = ""
            for _, value in sorted(row.items()):
                assert isinstance(value, Stored)
                start, _, last = value.rpartition(" ")
                cell = value.at.rpartition("!")[2]
                alone = not title and not value.isdecimal()  # as in `T-001` above a table
                titled = normalise(title) in self.numbered or alone
                if value in known:
                    why = f"It holds {value}, a policy number."
                    sure = why if titled else why + " No title beside it says so."
                    item = _guess(titled, sure, cell=cell)
                    found[titled] = item, str(value)
                    nearest = titled
                elif last in known and normalise(start) in self.numbered:
                    found[True] = _guess(True, f"{cell} says {value}.", constant=last), last
                    nearest = True
                title = value
        if found.get(True) and not nearest:
            found[True][0]["confirmed"] = False
            found[True][0]["reason"] += " Another number nearer to the block fits as well."
        item, number = found.get(True) or found.get(False) or ({}, "")
        return item, number, True in found

    # Rates and settings --------------------------------------------------------------------

    def rates(self) -> list[dict[str, Any]]:
        parts: list[dict[str, Any]] = []
        for run in self.runs:
            kind, sure = _kind(run)
            if kind == "month" or self._taken(run):
                continue
            part: dict[str, dict[str, Any]] = {}
            labels = self._labels(run)
            self._use_run(run)
            for line in run.lines:
                titles = run.titles(line)
                text = " ".join(titles[::-1])
                name, keys, clear = self._table(kind, text, run.sheet)
                taken = name in {p["table"] for p in parts}
                if not name or line not in labels or taken:
                    extra = f": {name} is already placed" if taken else ""
                    self.left.append(f"{run.sheet}!{run.cell(run.first, line)} {text}{extra}")
                    continue
                fits = True
                if "mortality" in name:
                    sex = _sex(titles)
                    fits, keys = bool(sex), {"field": sex} if sex else {}
                unit, known, why = self._unit(name, keys, run, line, text)
                if clear:
                    known, why = False, f"{why} {clear}"
                if not fits:
                    why += " No title says male or female, so the rates serve both."
                item = _guess(
                    sure and known and fits, why, source=labels[line], unit=unit, keys=keys
                )
                items = part.setdefault(name, {"values": []})["values"]
                twin = next((i for i in items if i.get("keys") == item.get("keys")), None)
                if twin:
                    twin["confirmed"] = False
                    twin["reason"] += f" {labels[line]} fits as well."
                    self.left.append(f"{run.sheet}!{run.cell(run.first, line)} {text}")
                    continue
                items.append(item)
            for name, found in part.items():
                reason = f"The line {run.title} rises by one and holds each {kind}."
                place = {**run.place(), "confirmed": sure, "reason": reason}
                parts.append({"table": name, "place": place, "axis": kind, **found})
        return parts

    def _table(self, kind: str, text: str, sheet: str) -> tuple[str, dict[str, str], str]:
        """AVK's table for a titled line of rates, its keys, and what a person should check."""
        for title in (text, sheet):
            for word in _words():
                hit = next((w for w in word.words if _holds(title, w.rstrip("?"))), "")
                name = next(
                    (
                        n
                        for n, rows in self.example.items()
                        if n.startswith(word.name) and kind in rows[0]
                    ),
                    "",
                )
                if word.use != "rate" or not hit or not name:
                    continue
                check = ""
                if hit.endswith("?"):
                    check = (
                        f"AVK takes it for {' '.join(word.keys.values())}. Check what it is for."
                    )
                elif title == sheet and "mortality" not in name:
                    check = "Only the name of the sheet says so."
                rest = set(re.findall(r"[a-z]{2,}", _hint(text)[1].casefold())) - _PLAIN
                if _PART_YEAR.search(f"{text} {sheet}"):
                    check = "AVK needs rates of a whole year."
                elif "mortality" in name and rest:
                    check = f"Check what {' '.join(sorted(rest))} means for these rates."
                elif "mortality" in name and _SOME_LIVES.search(sheet):
                    check = f"Check which lives the sheet {sheet} is for."
                return name, dict(word.keys), check
        return "", {}, ""

    def _unit(
        self, table: str, keys: dict[str, str], run: Run, line: int, title: str
    ) -> tuple[str, bool, str]:
        """The unit that the title states and the unit that the size of the rates suggests."""
        axis = "age" if "age" in self.example[table][0] else "year"
        usual: dict[int, list[float]] = {}
        for row in self.example[table].values():
            if all(row[k] == v for k, v in keys.items()):
                usual.setdefault(int(float(row[axis])), []).append(float(row["value"]))
        pairs = [(float(v), median(usual[s])) for s, v in run.values(line) if s in usual]
        ratios = [value / other for value, other in pairs if value > 0 and other > 0]
        hint = _hint(title)[0]
        shown, mixed = _percent(run, line)
        if shown:
            return "fraction", not mixed, "Excel shows it with a percent sign." + _MIXED * mixed
        return _by_size(hint if hint in _RATES else "", median(ratios) if ratios else 0)

    def settings(self) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Single cells: the valuation date, expenses, charges and factors."""
        when: dict[str, Any] | None = None
        horizon = int(self.years["constant"])
        found: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {}
        for label, value in self._pairs():
            if label.at in self.placed or value.at in self.placed:
                continue
            if when is None and _DATE.fullmatch(value):
                if _said("valuation_date", label):
                    when = _guess(True, f"Its title is {label}.", cell=value.at)
                    self.placed.update((label.at, value.at))
                continue
            if not isinstance(value, Number):
                continue
            number = whole(value)
            if _said("projection_years", label) and number and number <= horizon:
                self.years = _guess(True, f"Its title is {label}.", cell=value.at)
                self.placed.update((label.at, value.at))
                continue
            if _said("fiscal_start_month", label) and number and number <= 12:
                self.fiscal = _guess(True, f"Its title is {label}.", cell=value.at)
                self.placed.update((label.at, value.at))
                continue
            hit = self._cell(label)
            if hit is None:
                self.left.append(f"{value.at} {label}")
                continue
            table, keys = hit
            self.placed.update((label.at, value.at))
            unit, sure, why = self._cell_unit(table, keys, value, label)
            if _PART_YEAR.search(label) and keys.get("field") == "fixed_expenses":
                sure, why = False, why + " AVK needs the amount of a whole year."
            key = (table, repr(keys))
            if key in found:
                found[key][1]["confirmed"] = False
                found[key][1]["reason"] += f" {value.at} {label} fits as well."
                self.left.append(f"{value.at} {label}")
                continue
            why = f"Its title is {label}. {why}".strip()
            found[key] = table, _guess(sure, why, cell=value.at, unit=unit, keys=keys)
        parts: dict[str, list[dict[str, Any]]] = {}
        for table, item in found.values():
            parts.setdefault(table, []).append(item)
        return when or {}, [{"table": name, "values": items} for name, items in parts.items()]

    def _cell(self, label: str) -> tuple[str, dict[str, str]] | None:
        for word in _words():
            if word.use != "cell" or not any(_holds(label, w) for w in word.words):
                continue
            for name, rows in self.example.items():
                if name.startswith(word.name) and any(
                    all(same(row.get(k, ""), v) for k, v in word.keys.items())
                    for row in rows.values()
                ):
                    return name, dict(word.keys)
        return None

    def _cell_unit(
        self, table: str, keys: dict[str, str], value: Number, label: str
    ) -> tuple[str, bool, str]:
        if value.percent:
            return "fraction", True, ""
        hint = _hint(label)[0]
        if hint not in _RATES:
            return hint, True, ""
        rows = self.example[table].values()
        usual = [float(r["value"]) for r in rows if all(same(r[k], v) for k, v in keys.items())]
        middle = median(usual) if usual else 0
        return _by_size(hint, float(value) / middle if middle else 0)

    def completed(self, parts: list[dict[str, Any]], fields: dict[str, Any]) -> None:
        """Values that a workbook seldom states, each with its reason."""
        given = {part["table"] for part in parts}
        for name, rows in self.example.items():
            if name.startswith("mortality_loadings") and name not in given:
                why = "No title names a loading on mortality. AVK takes none."
                parts.append({"table": name, "values": [_guess(False, why, constant=1)]})
            if name.startswith("expenses_") and name in given:
                part = next(p for p in parts if p["table"] == name)
                have = {item["keys"]["field"] for item in part["values"]}
                renewal = {r["field"] for r in rows.values() if r["section"] == "renewal"}
                for key in sorted(renewal - have):
                    if key == "claim_expenses":
                        continue  # its own figure, and the report says when it matters
                    why = f"No title names {key.replace('_', ' ')} beside the other expenses."
                    keys = {"section": "renewal", "field": key}
                    part["values"].append({**_guess(False, why, keys=keys), "constant": 0})
        if "premium_frequency_factors" not in given and "premium_frequency_factors" in self.example:
            rule = fields.get("Premium Frequency", {})
            used = {*rule.get("codes", {}).values(), rule.get("constant")} - {None}
            items = []
            for count in sorted(int(float(c)) for c in used):
                why = "One premium a year has no loading."
                if count > 1:
                    why = f"No title names a factor. AVK takes 1/{count} of a year's premium."
                keys = {"frequency": str(count)}
                items.append(
                    _guess(count == 1, why, constant=1 / count if count > 1 else 1, keys=keys)
                )
            if items:
                parts.append({"table": "premium_frequency_factors", "values": items})


def figure_names(product: str) -> set[str]:
    """The monthly figures that a comparison of this product can read."""
    factory = ProductRegistry.default().for_code(product)
    columns = replicated_columns(product_ir(factory.definition()), None)
    return {name for name, basis in columns if basis in (None, "be")}


def _in_name(sheet: str) -> str:
    """The policy number in a sheet's name: its last word, as in `Policy 1001`."""
    words = sheet.replace("_", " ").split()
    return words[-1] if words else ""


def _farther(left: str, right: str) -> str:
    def place(cell: str) -> tuple[int, int]:
        letters = cell.rstrip("0123456789")
        return column_index(letters), int(cell[len(letters) :])

    (a, b), (c, d) = place(left), place(right)
    return cell_reference(max(a, c), max(b, d))


def _sex(titles: list[str]) -> str:
    for title in titles:
        words = set(re.findall(r"[a-z]+", title.casefold()))
        for word in _words():
            if word.use == "line" and word.name in ("male", "female") and words & {*word.words}:
                return word.name
    return ""


def _by_size(hint: str, ratio: float) -> tuple[str, bool, str]:
    """Judge a unit by how many times larger the rates are than AVK's example."""
    if ratio <= 0:
        return hint or "fraction", False, "AVK could not judge the size of the rates."
    sizes = {"fraction": 0.0, "percent": 2.0, "per_mille": 3.0}
    size = math.log10(ratio)
    fits = min(sizes, key=lambda unit: abs(size - sizes[unit]))
    close = abs(size - sizes[fits]) < 0.7
    said = f"The title says {hint.replace('_', ' ')}"
    if hint == fits:
        return hint, True, f"{said}, and the size of the rates agrees."
    if hint and not close:
        return hint, False, f"{said}, but the size is unusual."
    if hint:
        return fits, False, f"{said}, but the size suggests {fits.replace('_', ' ')}."
    sure = fits == "fraction" and close
    return fits, sure, f"No title names a unit. The size suggests {fits.replace('_', ' ')}."


def _figure(title: str, values: list[float], names: set[str]) -> tuple[str, bool, str]:
    """AVK's name for a titled line of results, checked against the size of its values."""
    text = normalise(title)
    if not text or not values:
        return "", False, ""
    counts = {"deaths", "lapses", "surrenders", "lives_begin", "lives_end", "vestings"}
    counts |= {"alive_begin", "alive_end"}
    small = max(map(abs, values)) <= 1
    figures = [w for w in _words() if w.use == "figure" and w.name in names]
    hits = [(w.name, not t.endswith("?")) for w in figures for t in w.words if text == normalise(t)]
    if not hits:
        known = (n for n in sorted(names) if text in (normalise(n), normalise(readable(n))))
        hits = [(name, True) for name in known]
    why = f"The title {title} names it."
    if not hits:
        close = [
            (max(_alike(text, normalise(t)) for t in w.words), w.name)
            for w in figures
            if (w.name in counts) <= small
        ]
        score, name = max(close, default=(0.0, ""))
        if score < 0.8:
            return "", False, ""
        hits, why = [(name, False)], f"The title {title} looks like it."
    fitting = [hit for hit in hits if (hit[0] in counts) <= small]
    if not fitting:
        return hits[0][0], False, why + " Its values are too large for one policy."
    name, sure = max(fitting, key=lambda hit: hit[1])
    if name == "lives_end" and values[0] == 1 and "lives_begin" in names:
        return "lives_begin", False, why + " It starts at 1, as at the start of a month."
    if len({n for n, s in fitting if s == sure}) > 1:
        return name, False, why + " It could also mean another figure."
    return name, sure, why if sure else why + " Check what it holds."


def _short(left: list[str]) -> list[str]:
    """At most five lines for each sheet: a whole table without a title would hide the rest."""
    sheets = Counter(line.partition("!")[0] for line in dict.fromkeys(left))
    seen: Counter[str] = Counter()
    kept = []
    for line in dict.fromkeys(left):
        sheet = line.partition("!")[0]
        seen[sheet] += 1
        if seen[sheet] <= 5:
            kept.append(line)
        elif seen[sheet] == 6:
            kept.append(f"{sheet}: {sheets[sheet] - 5} more numbers with titles")
    return kept


def suggest_map(cells: Cells, product: str | None = None) -> dict[str, Any]:
    """A first map of the workbook, in the form of the map file."""
    with TemporaryDirectory() as folder:
        root = Path(folder)
        made = Proposal(cells, product, root)
        policies = made.policy_block()
        rates = made.rates()
        results = made.results(made.numbers(policies))
        when, singles = made.settings()
        parts = [*rates, *singles]
        made.completed(parts, policies["fields"])
        if not when:
            when = _guess(False, "AVK found no valuation date.", constant="2025-12-31")
        given = {part["table"] for part in parts}
        lacking = [name for name in made.example if name not in given]
        if lacking:
            made.left.append(f"AVK's invented example fills {', '.join(lacking)}")
        chosen = {
            "schema": SCHEMA,
            "product": made.product,
            "valuation_date": when,
            "projection_years": made.years,
            "fiscal_start_month": made.fiscal,
            "policies": policies,
            "assumptions": parts,
            "results": results,
        }
        try:
            read_model(Reader(cells), parse_map(chosen), None, root)
        except AvkError as error:
            made.left.insert(0, f"The map does not read yet. {error}")
        return {**chosen, "not_placed": _short(made.left)}
