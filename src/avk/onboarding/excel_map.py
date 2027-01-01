"""Say where a person's own workbook holds its policies, rates and results, and read them there.

The map is a small JSON file. A `place` is a block of cells: one line of it holds the months,
ages, years or policy numbers, and `headings` names the rows or columns of its titles. Merged
titles are read over their whole width, and titles on two lines are joined with a space.
"""

import csv
import json
import math
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Final, Literal, Self

from pydantic import Field, ValidationError, model_validator

from avk.extend.create import write_example
from avk.onboarding.contracts import Value, normalise, policy_contract
from avk.onboarding.converting import SCALE, convert
from avk.onboarding.mapping import FieldMapping, _FileModel, _validated
from avk.onboarding.proposal import _identity
from avk.onboarding.reading import read_source
from avk.onboarding.source import SourceOptions, SourceTable
from avk.onboarding.xlsx import Cells, Number, Stored, cell_reference
from avk.products.registry import ProductRegistry, made_from
from avk.replication.labels import rate_column
from avk.runtime.errors import InputError

SCHEMA: Final = "avk.excel-map/1"
SHEET = "Policy of the sheet"
_PARTS = {"1": 1.0, "fraction": 1.0, "percent": 100.0, "per_mille": 1000.0}
_CELL = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,6})")
_STEP = re.compile(r"(?:projection |policy )?(?:month|mth|year|yr|age|m|t|y)?\s*([0-9]+)", re.I)
_ONWARDS = re.compile(r"([0-9]+)\s*(?:\+|and (?:over|above|later|after)|onwards)", re.I)

type Table = dict[int, dict[str, str]]
type Point = tuple[str, int, str]  # policy number, projection month, AVK's name of the figure


class Item(_FileModel):
    """One figure or setting: a titled line of a block (`source`), a `cell`, or a `constant`.

    `keys` say which rows of AVK's table a rate fills. A key that is left out means every one.
    An item without `confirmed` counts as confirmed, because a person wrote it."""

    source: str | None = None
    cell: str | None = None
    constant: Value | None = None
    unit: Literal[
        "1", "fraction", "percent", "per_mille", "thousand", "lakh", "million", "crore"
    ] = "1"
    negative: bool = False
    keys: dict[str, Value] = Field(default_factory=dict)
    confirmed: bool = True
    reason: str = ""

    @model_validator(mode="after")
    def one_place(self) -> Self:
        if sum(x is not None for x in (self.source, self.cell, self.constant)) != 1:
            raise ValueError("Give one of source, cell or constant.")
        return self


class Place(_FileModel):
    """A block of cells. `first_cell` holds its first month, age, year or policy number, and
    `last_cell` is the opposite corner. Without it, the block runs to the end of the sheet.

    Use `sheets` instead of `sheet` when every policy has a sheet of its own: it pairs each
    sheet with its policy number."""

    sheet: str | None = None
    sheets: dict[str, str] = Field(default_factory=dict)
    first_cell: str = Field(pattern=f"^{_CELL.pattern}$")
    last_cell: str | None = Field(default=None, pattern=f"^{_CELL.pattern}$")
    direction: Literal["down", "across"] = "down"
    headings: str = Field(pattern="^([A-Z]{1,3}(:[A-Z]{1,3})?|[1-9][0-9]*(:[1-9][0-9]*)?)$")
    confirmed: bool = True
    reason: str = ""

    @model_validator(mode="after")
    def one_choice(self) -> Self:
        if (self.sheet is None) == (not self.sheets):
            raise ValueError("Give one of sheet or sheets.")
        if self.headings[0].isdigit() == (self.direction == "across"):
            raise ValueError("Use heading rows such as 4:5 for down, or columns A:B for across.")
        return self


class Policies(_FileModel):
    """The policy block. `fields` follow the rules of the policy importer."""

    place: Place
    fields: dict[str, FieldMapping]


class Rates(_FileModel):
    """Values for one AVK table, from a block along an `axis` or from single cells."""

    table: str
    place: Place | None = None
    axis: str = "year"
    carry_on: bool = False  # the last rate also serves every later age or year
    values: tuple[Item, ...]

    @model_validator(mode="after")
    def block_has_place(self) -> Self:
        if self.place is None and any(v.source is not None for v in self.values):
            raise ValueError("Give a place for the values that have a source.")
        return self


class Results(_FileModel):
    """Monthly results. `policy` names the line, cell or number that identifies the policy."""

    place: Place
    policy: Item | None = None
    month_shift: int = 0  # added to the workbook's month number
    figures: dict[str, Item]

    @model_validator(mode="after")
    def one_policy(self) -> Self:
        if (self.policy is None) == (not self.place.sheets):
            raise ValueError("Give one of policy or sheets.")
        return self


class WorkbookMap(_FileModel):
    """Everything that a comparison reads from one workbook."""

    schema_name: Literal["avk.excel-map/1"] = Field(default=SCHEMA, alias="schema")
    product: Item
    valuation_date: Item
    projection_years: Item
    fiscal_start_month: Item = Item(constant=1)
    policies: Policies
    assumptions: tuple[Rates, ...] = ()
    results: tuple[Results, ...]
    not_placed: tuple[str, ...] = ()


def read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_bytes())
    except (OSError, ValueError) as exc:
        line = getattr(exc, "lineno", 1)
        raise InputError(
            f"Cannot read {path}. Check the file and its JSON at line {line}."
        ) from None
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise InputError(f"{path} needs schema {SCHEMA}. Check that it is a map of a workbook.")
    return data


def parse_map(data: dict[str, Any]) -> WorkbookMap:
    """Check a map's shape. A policy field without `confirmed` was written by a person."""
    data = json.loads(json.dumps(data))
    policies = data.get("policies")
    fields = policies.get("fields") if isinstance(policies, dict) else None
    for rule in fields.values() if isinstance(fields, dict) else ():
        if isinstance(rule, dict):
            rule.setdefault("confirmed", True)
    try:
        return WorkbookMap.model_validate(data)
    except ValidationError as exc:
        error = exc.errors(include_input=False)[0]
        where = ".".join(map(str, error["loc"]))
        text = error["msg"].removeprefix("Value error, ")
        raise InputError(f"Check {where or 'the map'} in the map. {text}") from None


def guesses(data: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """Every statement in a checked map's JSON with a name to show, in a stable order."""
    found = [
        (key.replace("_", " "), data[key])
        for key in ("product", "valuation_date", "projection_years", "fiscal_start_month")
        if key in data
    ]
    found.append(("policy block", data["policies"]["place"]))
    found.extend(data["policies"]["fields"].items())
    for part in data.get("assumptions", []):
        if part.get("place"):
            found.append((f"{part['table']} block", part["place"]))
        for item in part["values"]:
            keys = " ".join(str(value) for value in item.get("keys", {}).values())
            found.append((f"{part['table']} {keys}".strip(), item))
    for part in data["results"]:
        found.append(("results block", part["place"]))
        if part.get("policy"):
            found.append(("policy of the results", part["policy"]))
        found.extend(part["figures"].items())
    return found


def unsure(data: dict[str, Any]) -> list[tuple[int, str, dict[str, Any]]]:
    """The guesses that wait for a person, with the number that confirms each."""
    return [
        (number, name, item)
        for number, (name, item) in enumerate(guesses(data), 1)
        if not item.get("confirmed", True)
    ]


def compare_command(workbook: Path, file: Path) -> str:
    """What a person runs once every unsure guess is right."""
    return f'avk compare-excel "{workbook}" --map "{file}" --confirm all --output comparison.html'


def describe(item: dict[str, Any]) -> str:
    """A guess in words: where it reads, how it converts and why AVK thinks so."""
    if "first_cell" in item:
        sheets = ", ".join(item.get("sheets", {})) or item.get("sheet")
        text = f"sheet {sheets} from {item['first_cell']} {item.get('direction', 'down')}"
    elif item.get("source") is not None:
        text = f"heading {item['source']}"
    elif item.get("cell") is not None:
        text = f"cell {item['cell']}"
    else:
        text = "left out" if item.get("absent") else f"the value {item.get('constant')}"
    units = [str(item[key]).replace("_", " ") for key in ("unit", "scale") if item.get(key)]
    units = [unit for unit in units if unit != "1"] + ["sign turned"] * bool(item.get("negative"))
    text = f"{text}{' in ' if units else ''}{', '.join(units)}. {item.get('reason', '')}".strip()
    return "".join(c for c in text if c.isprintable())  # shown in a terminal


def confirm(path: Path, chosen: list[str]) -> None:
    """Mark guesses in the file as confirmed by a person: their numbers, or `all`."""
    data = read_json(path)
    parse_map(data)
    waiting = {str(number): item for number, _, item in unsure(data)}
    wrong = [number for number in chosen if number != "all" and number not in waiting]
    if wrong:
        raise InputError(f"No guess {wrong[0]} waits for you. Use a number from the list or all.")
    for number in waiting if "all" in chosen else chosen:
        waiting[number]["confirmed"] = True
    write_json(path, data)


def write_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


@dataclass
class Model:
    """A workbook's inputs in AVK's names and units. `filled` counts the rows of each table
    that the workbook does not give and that hold AVK's example value."""

    product: str
    when: date
    years: int
    fiscal: int
    policies: Table
    tables: dict[str, Table]
    filled: dict[str, set[int]] = field(default_factory=dict)


@dataclass
class Block:
    """One sheet's part of a place, always read downwards: an across block is turned."""

    sheet: str
    labels: dict[str, int]
    records: list[tuple[Stored, dict[int, Stored]]]

    def find(self, source: str) -> int:
        if source in self.labels:
            return self.labels[source]
        close = [i for name, i in self.labels.items() if normalise(name) == normalise(source)]
        if len(close) != 1:
            known = ", ".join(list(self.labels)[:12])
            raise InputError(f"Sheet {self.sheet} has no heading {source} there. It has {known}.")
        return close[0]


def _corner(cell: str, across: bool) -> tuple[int, int]:
    """The line of the first record and the line of its key."""
    match = _CELL.fullmatch(cell)
    assert match is not None
    column, row = column_index(match[1]), int(match[2])
    return (column, row) if across else (row, column)


def column_index(letters: str) -> int:
    column = 0
    for letter in letters:
        column = column * 26 + ord(letter) - 64
    return column - 1


def whole(key: str) -> int | None:
    """The number in `12`, `Month 12` or `Year 3`."""
    match = _STEP.fullmatch(key.strip())
    return int(match[1]) if match else None


def turned(rows: dict[int, dict[int, str]]) -> dict[int, dict[int, str]]:
    """The same cells by column and then by row."""
    found: dict[int, dict[int, str]] = {}
    for r, row in rows.items():
        for i, value in row.items():
            found.setdefault(i, {})[r] = value
    return found


class Reader:
    """Read a workbook through its map and remember every cell in use."""

    def __init__(self, cells: Cells) -> None:
        self.cells = cells
        self.used: set[str] = set()
        self.views: dict[str, dict[int, dict[int, str]]] = {}  # sheets turned on their side

    def _use(self, value: Stored) -> Stored:
        if value.fault:
            raise InputError(value.fault)
        self.used.add(value.at)
        return value

    def at(self, address: str, sheet: str = "") -> Stored:
        """One cell. The title to its left counts as read too."""
        name, _, cell = address.rpartition("!")
        match = _CELL.fullmatch(cell.replace("$", ""))
        place = (int(match[2]), column_index(match[1])) if match else (0, 0)
        row = self.cells.get(name.strip("'") or sheet, {}).get(place[0], {})
        value = row.get(place[1])
        if not isinstance(value, Stored):
            raise InputError(f"{address} is empty. Check the map.")
        title = row.get(max((i for i in row if i < place[1]), default=-1))
        if isinstance(title, Stored) and not isinstance(title, Number):
            self.used.add(title.at)
        return self._use(value)

    def setting(self, item: Item, sheet: str = "") -> str:
        if item.source is not None:
            raise InputError(f"Give a cell or a constant instead of the heading {item.source}.")
        return str(item.constant) if item.cell is None else self.at(item.cell, sheet)

    def fraction(self, value: Number, unit: str) -> None:
        """Excel stores 2% as 0.02, so a cell with a percent sign holds a fraction."""
        if value.percent and float(value) and unit not in ("1", "fraction"):
            raise InputError(
                f"{value.at} is shown with a percent sign, so Excel stores a fraction. "
                "Use the unit fraction."
            )

    def number(self, item: Item, value: str | Value) -> float:
        """The value in AVK's unit and sign."""
        if isinstance(value, Stored) and not isinstance(self._use(value), Number):
            raise InputError(f"Expected a number at {value.at}. Check the map.")
        if isinstance(value, Number):
            self.fraction(value, item.unit)
        number = float(value)
        number = number / _PARTS[item.unit] if item.unit in _PARTS else number * SCALE[item.unit]
        return -number if item.negative and number else number

    def block(self, place: Place, sheet: str) -> Block:
        rows = self.cells.get(sheet)
        if rows is None:
            raise InputError(f"The workbook has no sheet {sheet}. Check the map.")
        across = place.direction == "across"
        if across:
            rows = self.views.setdefault(sheet, {}) or turned(rows)
            self.views[sheet] = rows
        start, line = _corner(place.first_cell, across)
        stop, end = (
            _corner(place.last_cell, across)
            if place.last_cell
            else (max(rows, default=0), max((i for row in rows.values() for i in row), default=0))
        )
        ends = place.headings.split(":")
        heads = [column_index(e) if across else int(e) for e in (ends[0], ends[-1])]
        records = []
        for r in sorted(r for r in rows if start <= r <= stop):
            key = rows[r].get(line)
            if isinstance(key, Stored):
                cells = {i: v for i, v in rows[r].items() if i <= end and isinstance(v, Stored)}
                records.append((key, cells))
        if not records:
            raise InputError(f"Sheet {sheet} is empty from {place.first_cell}. Check the map.")
        names: dict[int, str] = {}
        # Another block may stand before this one: its titles give way to the block's own.
        for i in sorted({i for _, cells in records for i in cells}, key=lambda i: (i < line, i)):
            parts = [rows.get(h, {}).get(i, "") for h in range(heads[0], heads[1] + 1)]
            self.used.update(p.at for p in parts if isinstance(p, Stored))
            names[i] = " ".join(dict.fromkeys(p for p in parts if p))
        labels: dict[str, int] = {}
        own = [name for i, name in names.items() if i >= line]
        for i, name in names.items():
            if not name or name in labels or (i >= line and own.count(name) > 1):
                where = f"row {i}" if across else f"column {cell_reference(i, 1)[:-1]}"
                name = f"{name} ({where})".strip()
            labels[name] = i
        return Block(sheet, labels, records)

    def policy_source(self, place: Place, folder: Path) -> tuple[SourceTable, list[Block]]:
        """The policy block as a file for the policy importer, one row per policy."""
        blocks = [self.block(place, sheet) for sheet in place.sheets or [str(place.sheet)]]
        rows = [
            {name: record[i] for name, i in block.labels.items() if i in record}
            | ({SHEET: place.sheets[block.sheet]} if place.sheets else {})
            for block in blocks
            for _, record in block.records
        ]
        path = folder / "workbook.csv"
        with path.open("w", encoding="utf-8", newline="") as stream:
            names = list(dict.fromkeys(name for row in rows for name in row))
            writer = csv.DictWriter(stream, names, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        return read_source(path, SourceOptions(delimiter=",", encoding="utf-8")), blocks

    def policies(self, chosen: Policies, product: str, when: date, folder: Path) -> Table:
        contract = policy_contract(product)
        source, blocks = self.policy_source(chosen.place, folder)
        rules = dict(chosen.fields)
        number = next(f.name for f in contract.fields if f.kind == "identifier")
        if chosen.place.sheets and number not in rules:
            rules[number] = FieldMapping(source=SHEET, confirmed=True)
        data, missing = {}, []
        for f in contract.fields:
            rule = rules.pop(f.name, None)
            if rule is None:
                if f.required or f.name in ("Currency", "Policy Status"):
                    missing.append(f.name)
                data[f.name] = {"absent": True}
                continue
            values = rule.model_dump(exclude_unset=True)
            if rule.source is not None:
                label = rule.source
                if label != SHEET:
                    for block in blocks:
                        i = block.find(rule.source)
                        label = next(name for name, j in block.labels.items() if i == j)
                        for _, record in block.records:
                            if i not in record:
                                continue
                            value = self._use(record[i])
                            if rule.unit == "percent" and isinstance(value, Number):
                                self.fraction(value, rule.unit)
                values["source"] = label
                texts = source.frame[label].drop_nulls().unique().to_list()
                if f.kind in ("code", "label") and not rule.codes:
                    found = {text: _identity(f, text) for text in texts}
                    values["codes"] = {k: v for k, v in found.items() if v is not None}
                if f.kind == "date" and not rule.date_formats:
                    values["date_formats"] = ("%Y-%m-%d",)
            if f.units and rule.unit is None:
                values["unit"] = f.units[0].value
            data[f.name] = values
        if missing or rules:
            raise InputError(
                f"Say where these policy fields stand: {', '.join(missing)}."
                if missing
                else f"{product} has no policy field {next(iter(rules))}. Check the map."
            )
        mapping = _validated({"product": product, "name": "workbook", "fields": data}, "Policies")
        conversion = convert(source, mapping, contract, when)
        for fault in conversion.rejections:
            keys = [key for block in blocks for key, _ in block.records]
            raise InputError(
                f"Policies, {fault.field}: {fault.rule} in {fault.rows} row(s), first beside "
                f"{keys[fault.first_row - 1].at}. Check the workbook and the map."
            )
        return {
            i: {k: "" if v is None else str(v) for k, v in row.items()}
            for i, row in enumerate(conversion.frame.to_dicts())
        }

    def rates(self, name: str, chosen: list[Rates], example: Table) -> tuple[Table, set[int]]:
        """AVK's table with the workbook's values in it, and the rows they do not reach."""
        rows = {i: dict(row) for i, row in example.items()}
        filled = set(rows)
        source: dict[int, str] = {}  # the place that gave each row its value

        def put(keys: dict[str, str], value: float, where: str) -> None:
            for key, wanted in keys.items():
                known = list(dict.fromkeys(row.get(key, "") for row in rows.values()))
                if not any(same(k, wanted) for k in known) and key not in ("age", "year"):
                    raise InputError(
                        f"{name} has no {key} {wanted} for {where}. Use {', '.join(known[:12])}."
                    )
            found = [i for i, row in rows.items() if all(same(row[k], v) for k, v in keys.items())]
            if not found:
                fixed = {k: v for k, v in keys.items() if k not in ("age", "year")}
                new = {
                    tuple((row | keys | {"value": ""}).items())
                    for row in rows.values()
                    if all(same(row[k], v) for k, v in fixed.items())
                }
                found = list(range(len(rows), len(rows) + len(new)))
                rows.update(zip(found, map(dict, sorted(new)), strict=True))
            for i in found:
                old = float(rows[i]["value"]) if i in source else value
                if not math.isclose(old, value, rel_tol=1e-12):  # 1.4% and 0.014 are one rate
                    raise InputError(
                        f"{source[i]} and {where} give {name} two values for one row. Keep one."
                    )
                rows[i]["value"], source[i] = repr(value), where
            filled.difference_update(found)

        for part in chosen:
            block = self.block(part.place, str(part.place.sheet)) if part.place else None
            if block and part.axis not in next(iter(rows.values())):
                raise InputError(f"{name} has no {part.axis}. Check axis in the map.")
            for item in part.values:
                keys = {k: str(v) for k, v in item.keys.items()}
                if item.source is None:
                    raw = self.at(item.cell) if item.cell else item.constant
                    put(keys, self.number(item, raw or 0), item.cell or "the constant")
                    continue
                assert block is not None
                line, last = block.find(item.source), (-1, 0.0, False)
                self.used.update(key.at for key, _ in block.records)
                for key, record in block.records:
                    onwards = _ONWARDS.fullmatch(key)
                    step = whole(self._use(key)) if onwards is None else int(onwards[1])
                    if step is None:
                        raise InputError(
                            f"Expected a whole {part.axis} at {key.at}. Check the map."
                        )
                    if line in record:
                        value = self.number(item, record[line])
                        put({**keys, part.axis: str(step)}, value, record[line].at)
                        last = max(last, (step, value, bool(onwards)))
                if part.carry_on or last[2]:
                    for later in {int(float(row[part.axis])) for row in rows.values()}:
                        if later > last[0] >= 0:
                            put({**keys, part.axis: str(later)}, last[1], f"the last {part.axis}")
        return rows, filled

    def results(self, chosen: tuple[Results, ...], when: date) -> dict[Point, Stored]:
        """Every mapped figure in AVK's unit and sign, with the cell it came from."""
        points: dict[Point, Stored] = {}
        for part in chosen:
            for sheet in part.place.sheets or [str(part.place.sheet)]:
                block = self.block(part.place, sheet)
                lines = {name: block.find(str(v.source)) for name, v in part.figures.items()}
                owner = part.policy or Item(constant=part.place.sheets.get(sheet, ""))
                column = block.find(owner.source) if owner.source is not None else None
                policy = self.setting(owner, sheet) if column is None else ""
                for key, record in block.records:
                    if column is not None:
                        if column not in record:
                            raise InputError(
                                f"{key.at} has no policy number beside it. Fill in {owner.source}."
                            )
                        policy = self._use(record[column])
                    month = _month(self._use(key), when)
                    if month is None:
                        raise InputError(f"Expected a month at {key.at}. Check the map.")
                    for name, line in lines.items():
                        if line not in record:
                            continue
                        raw, point = record[line], (str(policy), month + part.month_shift, name)
                        value = self.number(part.figures[name], raw)
                        if isinstance(raw, Number) and raw.percent and not rate_column(name):
                            raise InputError(f"Remove the percent sign at {raw.at} for {name}.")
                        if point in points:
                            raise InputError(
                                f"{raw.at} and {points[point].at} both give {name} for one policy "
                                "and month. Check the map."
                            )
                        points[point] = Stored(repr(value))
                        points[point].at = raw.at
        return points


def same(left: str, right: str) -> bool:
    if left.casefold() == right.casefold():
        return True
    try:
        return float(left) == float(right)
    except ValueError:
        return False


def _month(key: str, when: date) -> int | None:
    try:
        day = date.fromisoformat(key[:10])
    except ValueError:
        return whole(key)
    return (day.year - when.year) * 12 + day.month - when.month


def example_tables(product: str, folder: Path) -> dict[str, Table]:
    """The invented basis of AVK's own example for the product, table by table."""
    base = made_from(product)
    factory = ProductRegistry.default().for_code(base)
    write_example(folder, factory, base, 1)
    places = json.loads((folder / "example" / "run.json").read_text(encoding="utf-8"))["Inputs"][
        "Replace"
    ]
    tables = {}
    for name, place in places.items():
        if name != factory.policy_table:
            text = (folder / "example" / place["Path"]).read_text(encoding="utf-8")
            tables[name] = dict(enumerate(csv.DictReader(text.splitlines())))
    return tables


def read_model(
    reader: Reader, chosen: WorkbookMap, product: str | None, folder: Path
) -> tuple[Model, dict[Point, Stored]]:
    """The model behind a mapped workbook. AVK's example fills the tables that it lacks."""
    code = product or reader.setting(chosen.product)
    factory = ProductRegistry.default().for_code(code)
    try:
        when = date.fromisoformat(reader.setting(chosen.valuation_date)[:10])
        years = int(float(reader.setting(chosen.projection_years)))
        fiscal = int(float(reader.setting(chosen.fiscal_start_month)))
        if not (1 <= years <= 100 and 1 <= fiscal <= 12):
            raise ValueError
    except ValueError:
        raise InputError(
            "Check the valuation date, 1 to 100 projection years and the fiscal start month."
        ) from None
    policies = reader.policies(chosen.policies, factory.code, when, folder)
    example = example_tables(factory.code, folder / "basis")
    parts: dict[str, list[Rates]] = {}
    for part in chosen.assumptions:
        if part.table not in example:
            raise InputError(f"{code} has no table {part.table}. Use {', '.join(example)}.")
        parts.setdefault(part.table, []).append(part)
    tables, filled = dict(example), {name: set(rows) for name, rows in example.items()}
    for name, chosen_parts in parts.items():
        tables[name], filled[name] = reader.rates(name, chosen_parts, example[name])
    model = Model(factory.code, when, years, fiscal, policies, tables, filled)
    return model, reader.results(chosen.results, when)
