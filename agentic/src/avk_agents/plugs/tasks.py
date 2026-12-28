"""Five small tasks for one AI. What it gets right decides which jobs it is offered for.

Each task has one right answer, so AVK checks it without another AI. A task counts as wrong after
two wrong answers. When nobody answers, for example without a connection, nothing is noted.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, ConfigDict

from avk_agents.builder.hand import HandError, arithmetic
from avk_agents.plugs.ask import Make, Malformed, Shaped, model_for
from avk_agents.plugs.talk import Connection, Need, Record, Tool, whole

DOLLARS = 1.0  # the most one answer may cost
LONG = 60_000  # characters: about what the smallest build sends at once


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Payment(Form):
    name: str
    amount: float
    paid_by_customer: bool


class Payments(Form):
    payments: list[Payment]


class Formula(Form):
    formula: str


class Codes(Form):
    north: int
    middle: int
    south: int


Ask = Callable[[str, list[dict[str, Any]], type[Any]], Any]


def _form(ask: Ask) -> str:
    said = "The customer pays a premium of 120. At death the insurer pays a benefit of 10,000."
    text = f"{said} List both payments."
    found = ask("You turn sentences into data.", [_user(text)], Payments).payments
    right = sorted((item.amount, item.paid_by_customer) for item in found)
    return "" if right == [(120.0, True), (10_000.0, False)] else "It filled in a set form wrongly."


FORMULAS = (
    "You write formulas for a life insurance model. Use only the names you are given, numbers, "
    "+ - * / ** and min(...) and max(...)."
)


def _formula(ask: Ask) -> str:
    text = (
        "A cover starts at `cover` and falls by the same amount every month. After `years` years "
        "it is zero, and it stays zero. Write the formula for the cover after `month` months, with "
        "the names cover, years and month."
    )
    given = ask(FORMULAS, [_user(text)], Formula).formula
    cases = {0: 120_000.0, 30: 90_000.0, 120: 0.0, 130: 0.0}
    right = all(
        _gives(given, {"cover": 120_000.0, "years": 10.0, "month": float(month)}, cover)
        for month, cover in cases.items()
    )
    return "" if right else "It wrote a wrong formula for a cover that falls every month."


def _repair(ask: Ask) -> str:
    text = (
        "Write the formula for the value today of 1 paid at the end of each of `years` years, at "
        "the yearly interest `rate`, with the names years and rate."
    )
    wrong = {"formula": "(1 - (1 + rate) ** years) / rate"}
    turn: Record = {
        "role": "assistant",
        "text": json.dumps(wrong),
        "calls": [],
        "raw": None,
        "by": "",
    }
    fault = "For years 10 and rate 0.05 this gives -12.5779. It must be 7.7217. Correct it."
    talk = [_user(text), {"role": "assistant", "content": turn}, _user(fault)]
    given = ask(FORMULAS, talk, Formula).formula
    right = all(
        _gives(given, {"years": years, "rate": rate}, value)
        for years, rate, value in ((10.0, 0.05, 7.721734929), (20.0, 0.03, 14.877474860))
    )
    return "" if right else "It could not correct a formula after being told the right figure."


def _long(ask: Ask) -> str:
    note = "Note {}: the file of branch {} was read on day {} and nothing was missing.\n"
    lines = [note.format(n, n * 7 % 311, n * 3 % 28 + 1) for n in range(1, LONG // 72)]
    for name, code, place in (("south", 5823, -2), ("middle", 6194, len(lines) // 2)):
        lines[place] = f"The code of the {name} office is {code}.\n"
    lines[1] = "The code of the north office is 4719.\n"
    text = f"<notes>\n{''.join(lines)}</notes>\nGive the codes of the three offices."
    found = ask("You look things up in notes.", [_user(text)], Codes)
    if (found.north, found.middle, found.south) == (4719, 6194, 5823):
        return ""
    return f"It lost part of a text of {LONG:,} characters."


def _user(text: str) -> dict[str, Any]:
    return {"role": "user", "content": text}


def _gives(formula: str, names: dict[str, float], wanted: float) -> bool:
    try:
        return abs(arithmetic(formula, names) - wanted) <= 1e-6 * max(1.0, abs(wanted))
    except HandError:
        return False


RATES = Tool(
    "yearly_death_rate",
    "The yearly rate of death for one age, from the person's own table.",
    {
        "type": "object",
        "properties": {"age": {"type": "integer"}},
        "required": ["age"],
        "additionalProperties": False,
    },
)


async def _tool(connection: Connection, make: Make) -> str:
    """The chat's way of asking: a tool call, its result, and an answer in words."""
    model = make(connection, Need("test", dollars=DOLLARS))
    system = "You answer from the person's own tables. Look a figure up; never guess it."
    talk: list[Record] = [{"role": "user", "text": "What is the death rate at age 47 in my table?"}]
    asked = await whole(model, system, talk, [RATES])
    call = next((c for c in asked.calls if c.name == RATES.name), None)
    if call is None or (call.arguments or {}).get("age") != 47:
        return "It did not use a tool to look a figure up."
    held = {"id": call.id, "name": call.name, "content": '{"rate": 0.003187}', "error": False}
    talk += [asked.record(), {"role": "tools", "results": [held]}]
    said = (await whole(model, system, talk, [RATES])).text
    return "" if "3187" in said or "3.187" in said else "It did not say what the tool had found."


SHAPED = {"form": _form, "formula": _formula, "repair": _repair, "long": _long}


def attempt(name: str, connection: Connection, make: Make = model_for) -> str:
    """Why the AI is not up to one task, or nothing. `ModelError` when it gave no answer."""

    def ask(system: str, talk: list[dict[str, Any]], shape: type[Any]) -> Any:
        return Shaped(connection, make, "test").ask(system, talk, shape, DOLLARS).answer

    why = ""
    for _ in range(2):
        try:
            why = SHAPED[name](ask) if name != "tool" else asyncio.run(_tool(connection, make))
        except Malformed:
            why = "It did not keep to the form it was asked for."
        if not why:
            break
    return why
