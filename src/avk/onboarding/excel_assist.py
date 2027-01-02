"""Let an AI help to map a workbook. It sees titles and shapes, and every entry that it proposes
waits for a person. AVK checks a proposed map as it checks any other. No AI is called here."""

import hashlib
import json
import re
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from avk.onboarding.excel_map import (
    SCHEMA,
    Place,
    Reader,
    compare_command,
    describe,
    example_tables,
    guesses,
    parse_map,
    read_model,
    unsure,
    write_json,
)
from avk.onboarding.excel_suggest import figure_names, suggest_map
from avk.onboarding.xlsx import Cells, Number, Stored, cell_reference, model_cells
from avk.products.registry import ProductRegistry
from avk.runtime.errors import AvkError

_FORM = (
    "Each entry has one of source (a title of its block), cell (Sheet!B2) or constant, and where "
    "needed unit (fraction, percent, per_mille, thousand, lakh, million, crore), negative: true "
    "for outgo shown below zero, and keys (columns of AVK's table). A place has sheet, or sheets "
    "with the policy number of each, first_cell, last_cell, direction (down or across) and "
    "headings (rows such as 4:5, or columns such as A:B when across). Give each change a reason."
)
_HIDDEN = (
    "AVK found no policy data, so it shows the texts of the first row of each block only: the "
    "others may be names or amounts. Ask the person for the titles that you miss."
)
# Four digits or more may be an amount or a policy number, except in an address such as Flow!B1200.
_LONG = re.compile(
    r"(?<![0-9])(?<![!:][A-Z])(?<![!:][A-Z]{2})(?<![!:][A-Z]{3})[0-9](?:[0-9]|[,. ](?=[0-9])){3,}"
)


def _policy_cells(cells: Cells, place: dict[str, Any]) -> set[str]:
    chosen = Place.model_validate(place)
    blocks = (Reader(cells).block(chosen, s) for s in chosen.sheets or [str(chosen.sheet)])
    return {value.at for b in blocks for _, record in b.records for value in record.values()}


def _kind(value: str) -> str:
    if not isinstance(value, Number):
        return "date" if re.match(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) else "text"
    kind = "percent" if value.percent else "whole number" if value.isdecimal() else "number"
    return "negative " + kind if value.startswith("-") else kind


def masked(text: str) -> str:
    """A title with its long numbers hidden, except the thousand of `per 1,000`."""

    def hide(found: re.Match[str]) -> str:
        return found[0] if re.sub(r"[^0-9]", "", found[0]) == "1000" else "#"

    return _LONG.sub(hide, text)


def outline(cells: Cells, policies: set[str] | None) -> dict[str, list[str]]:
    """The titles of each sheet with their cells, and the kind of every other cell. Rows of one
    shape share a line. Policy data shows its kind only, and no amount or rate is shown."""
    found: dict[str, list[str]] = {}
    for sheet, rows in cells.items():
        lines: list[tuple[int, int, list[tuple[int, int, str]]]] = []
        for r in sorted(rows):
            parts: list[tuple[int, int, str]] = []
            for i, value in sorted(rows[r].items()):
                hidden = (
                    r - 1 in rows
                    if policies is None
                    else isinstance(value, Stored) and value.at in policies
                )
                kind = _kind(value)
                text = kind if kind != "text" or hidden else f'"{masked(value[:60])}"'
                if parts and parts[-1][2] == text and parts[-1][1] == i - 1:
                    parts[-1] = (parts[-1][0], i, text)
                else:
                    parts.append((i, i, text))
            if lines and lines[-1][2] == parts and lines[-1][1] == r - 1:
                lines[-1] = (lines[-1][0], r, parts)
            else:
                lines.append((r, r, parts))
        found[sheet] = [
            ", ".join(
                cell_reference(a, top)
                + (f":{cell_reference(b, end)}" if (a, top) != (b, end) else "")
                + f" {text}"
                for a, b, text in parts
            )
            for top, end, parts in lines
        ]
    return found


def map_workbook(
    workbook: Path, proposal: dict[str, Any] | None, product: str | None, folder: Path, room: int
) -> dict[str, Any]:
    """Without a proposal, what an AI needs to make one, in about `room` characters. With one, the
    map after AVK's checks, saved in `folder`, and what the person has to confirm."""
    try:
        cells = model_cells(workbook, as_is=True)
        if proposal is None:
            look = first_look(cells, product, room)
            return {**look, "do": "Correct avk_map and send the whole map as proposal."}
        data = judge(cells, proposal)
        digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:8]
        folder.mkdir(parents=True, exist_ok=True)
        saved = folder / f"{workbook.stem}-{digest}.json"
        write_json(saved, data)
    except (AvkError, OSError) as error:
        return {"error": masked(str(error)), "do": "Correct this and call map_workbook again."}
    return {
        "map_path": str(saved),
        "unsure": [masked(f"{n}. {title}: {describe(item)}") for n, title, item in unsure(data)],
        "command": compare_command(workbook, saved),
        "do": "Show the person every unsure line. Only the person confirms them, with this "
        "command in a terminal. Do not run it for them.",
    }


def first_look(cells: Cells, product: str | None, room: int) -> dict[str, Any]:
    """What an AI needs to propose a map, in about `room` characters: AVK's own map, the names
    that AVK knows, and the outline of the workbook."""
    answer: dict[str, Any] = {"form": _FORM}
    policies = None
    try:
        own = suggest_map(cells, product)
        policies = _policy_cells(cells, own["policies"]["place"])
        code = own["product"]["constant"]
        with TemporaryDirectory() as folder:
            tables = example_tables(code, Path(folder))
        for _, item in guesses(own):
            if item.get("source"):
                item["source"] = masked(item["source"])
            if item["confirmed"]:
                del item["confirmed"], item["reason"]
            else:
                item["reason"] = masked(item["reason"])
        own["not_placed"] = [masked(line) for line in own["not_placed"]]
        answer["avk_map"] = own
        answer["figures"] = " ".join(sorted(figure_names(code)))
        answer["tables"] = {
            name: {
                key: " ".join(dict.fromkeys(row[key] for row in rows.values()))
                for key in next(iter(rows.values()))
                if key not in ("age", "year", "value")
            }
            for name, rows in tables.items()
        }
    except AvkError as error:
        answer["avk_map"] = f"AVK could not suggest one. {masked(str(error))}"
    if policies is None:
        answer["hidden"] = _HIDDEN
    found = outline(cells, policies)
    left = room - len(json.dumps(answer, ensure_ascii=False))
    for sheet, lines in found.items():
        share, kept = max(left // len(found), 200), 0
        for count, line in enumerate(lines):
            kept += len(line) + 3
            if kept > share:
                found[sheet] = [*lines[:count], f"{len(lines) - count} more lines"]
                break
    return {"outline": found, **answer}


def judge(cells: Cells, proposal: dict[str, Any]) -> dict[str, Any]:
    """A proposed map after the same checks as any map, or an error that says what is wrong.
    Only an entry that AVK is sure of itself keeps its mark. A person confirms all others."""
    data: dict[str, Any] = {**json.loads(json.dumps(proposal)), "schema": SCHEMA}
    data.setdefault("fiscal_start_month", {"constant": 1})  # what AVK takes when a map is silent
    chosen = parse_map(data)
    _unmask(cells, data)
    code = str(chosen.product.constant or "") or Reader(cells).setting(chosen.product)
    ProductRegistry.default().for_code(code)
    own = {}
    with suppress(AvkError):
        own = _stated(suggest_map(cells, code))
        # The proposal named the product here, so that AVK's own choice has to be asked for.
        own = {key: item for key, item in own.items() if key[0] != "product"}
        own |= {k: v for k, v in _stated(suggest_map(cells)).items() if k[0] == "product"}
    others = {key[0]: describe({**item, "reason": ""}) for key, item in reversed(own.items())}
    for key, item in _stated(data).items():
        twin = own.get(key)
        item["confirmed"] = twin is not None and twin["confirmed"]
        reason = " ".join(str(item.get("reason", "")).split())[:200]
        other = f"AVK's own guess was {others[key[0]]}" if key[0] in others else ""
        item["reason"] = (
            twin["reason"] if twin else f"An AI proposed this. {reason} {other}".strip()
        )
    names = {name for name, _ in guesses(data)}
    gone = [f"The AI left out {n}: {text}" for n, text in others.items() if n not in names]
    data["not_placed"] = [*(line[:200] for line in chosen.not_placed[:40]), *gone]
    with TemporaryDirectory() as folder:
        read_model(Reader(cells), parse_map(data), None, Path(folder))
    return data


def _blocks(data: dict[str, Any]) -> Iterator[tuple[dict[str, Any], list[dict[str, Any]]]]:
    """Each part of a map with the guesses in it, its place among them."""
    for part in [data["policies"], *data.get("assumptions", []), *data["results"]]:
        items = [part.get("place"), part.get("policy"), *part.get("values", [])]
        items += [*part.get("fields", {}).values(), *part.get("figures", {}).values()]
        yield part, [item for item in items if item]


def _unmask(cells: Cells, data: dict[str, Any]) -> None:
    """Put the workbook's own title where the AI returns one with a hidden number."""
    for part, items in _blocks(data):
        hidden = [item for item in items if "#" in str(item.get("source") or "")]
        if hidden and part.get("place"):
            place = Place.model_validate(part["place"])
            labels = Reader(cells).block(place, next(iter(place.sheets), str(place.sheet))).labels
            for item in hidden:
                fits = [label for label in labels if masked(label) == item["source"]]
                item["source"] = fits[0] if len(fits) == 1 else item["source"]


def _stated(data: dict[str, Any]) -> dict[tuple[str, str, int], dict[str, Any]]:
    """Every guess of a map under all that it states. Within a block, that includes the place of
    the block, its axis and the shift of its months: the same title elsewhere is another claim."""

    def bare(item: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in item.items() if k not in ("confirmed", "reason")}

    around: dict[int, str] = {}
    for part, items in _blocks(data):
        block = {k: part[k] for k in ("axis", "carry_on", "month_shift") if part.get(k)}
        text = json.dumps([bare(part.get("place") or {}), block], sort_keys=True)
        around.update((id(item), text) for item in items)
    found: dict[tuple[str, str, int], dict[str, Any]] = {}
    for name, item in guesses(data):
        key = (name, json.dumps(bare(item), sort_keys=True) + around.get(id(item), ""))
        found[*key, sum(k[:2] == key for k in found)] = item
    return found
