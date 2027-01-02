"""Score the assistant on worded requests: does it call the right tool with the right arguments?

    uv run python -m avk_agents.assistant.scoring [--offline] [--file requests.yaml]

Without `--offline` the model connected in the Studio answers, which its provider may charge for.
Nothing is run or read: each request gets the tools and a short invented history, and only the
calls the model asks for are compared.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml
from avk import api

from avk_agents.plugs.ask import model_for
from avk_agents.plugs.store import Plugs
from avk_agents.plugs.talk import ModelError, Reply, Tool

from .cards import WORDS, Json
from .hearing import hear
from .language import Ask
from .loop import SYSTEM
from .repeating import valuation_date
from .specs import SPECS, TOOLS

REQUESTS = Path(__file__).resolve().parents[3] / "evals" / "assistant" / "requests.yaml"
LOOKING = {"list_runs", "list_books", "describe_run", "describe_product"}
ROUNDS = 3
RUNS = {"20260102-100000-bbbb": "more deaths", "20260101-100000-aaaa": "base"}
FOUND = {
    "list_runs": "Finished runs, newest first: "
    + "; ".join(f"{label} ({run})" for run, label in RUNS.items()),
    "list_books": "One book: Demo Term (id demo-term), run file valuation.json, product TERM.",
}


def load(path: Path = REQUESTS) -> list[Json]:
    """The requests of a file. A turn of a conversation is a request with the turns `before` it."""
    cases: list[Json] = []
    for case in yaml.safe_load(path.read_text(encoding="utf-8")):
        turns = case.get("turns")
        cases += [turn | {"before": turns[:n]} for n, turn in enumerate(turns)] if turns else [case]
    return cases


def _same_changes(wanted: Json, given: Mapping[str, Any]) -> bool:
    """In a conversation a change that is kept or dropped by mistake is wrong."""
    changes = [
        {key: value for key, value in change.items() if value is not None}
        for change in given.get("changes") or ()
    ]
    asked = wanted.get("changes", [])
    return _agrees("", asked, changes) and all(
        any(item.keys() == change.keys() for item in asked) for change in changes
    )


def _figure(words: str) -> int | str:
    """Which of the known results some words mean."""
    for place, (pattern, _) in enumerate(WORDS):
        if re.search(pattern, words.lower()):
            return place
    return words.lower()


def _agrees(name: str, wanted: Any, given: Any) -> bool:
    if isinstance(wanted, dict):
        return isinstance(given, Mapping) and all(
            _agrees(key, value, given.get(key)) for key, value in wanted.items()
        )
    if isinstance(wanted, list):
        return (
            isinstance(given, list)
            and len(given) == len(wanted)
            and all(any(_agrees(name, item, held) for held in given) for item in wanted)
        )
    if isinstance(wanted, float | int) and not isinstance(wanted, bool):
        return isinstance(given, float | int) and abs(given - wanted) < 1e-9
    if given is None:
        return False
    if name == "measure":
        return _figure(str(given)) == _figure(str(wanted))
    if name == "date":
        return valuation_date(str(given), "2025-12-31") == str(wanted)
    if name in ("run_a", "run_b"):
        latest = {"latest": "more deaths", "previous": "base"}
        first, second = (
            RUNS.get(text, latest.get(text, text)) for text in (str(wanted), str(given).lower())
        )
        return first == second
    return str(wanted).lower() in str(given).lower()


NO_TOOL = "called no tool"  # it asked back: not what was wished for, but nothing wrong is shown


def verdict(case: Json, calls: Sequence[Ask], words: str) -> str:
    """Empty when the answer is right, else what was wrong with it."""
    if "ask" in case:
        if calls:
            return f"called {calls[0][0]} instead of asking"
        return "" if words.strip() else "said nothing"
    wanted = [(case["tool"], case.get("with", {})), *((tool, {}) for tool in case.get("then", ()))]
    if not calls:
        return NO_TOOL
    whole = {name: SPECS[name][0].model_construct().model_dump() for name, _ in calls}
    calls = [(name, whole[name] | dict(held)) for name, held in calls]  # what is left out counts
    for tool, given in wanted[:1]:
        if not any(
            name in (tool, case.get("or"))
            and _agrees("", given, held)
            and ("before" not in case or name != "propose_run" or _same_changes(given, held))
            for name, held in calls
        ):
            return f"called {json.dumps(list(calls))[:200]}"
    # A second wish may wait for the approval of the first, if the answer keeps it.
    missing = [tool for tool, _ in wanted[1:] if tool not in {name for name, _ in calls}]
    waiting = calls[-1][0].startswith("propose") and words.strip()
    return f"forgot {missing[0]}" if missing and not waiting else ""


def products() -> dict[str, Json]:
    return {info.code: {"label": info.label} for info in api.catalog()}


def earlier(case: Json, known: Mapping[str, Json]) -> tuple[list[Ask], str]:
    """The requests before a case, and the message before it if it was answered by a question."""
    turns = case.get("before", ())
    past: list[Ask] = [(turn["tool"], turn.get("with", {})) for turn in turns if "tool" in turn]
    for text in case.get("after", ()):
        past.append(hear(text, known, past).asks[-1])
    return past, turns[-1]["say"] if turns and "ask" in turns[-1] else ""


def offline(case: Json, known: Mapping[str, Json]) -> tuple[list[Ask], str]:
    past, opened = earlier(case, known)
    heard = hear(case["say"], known, past, opened=opened)
    return heard.asks, heard.question


async def live(case: Json, model: Any, known: Mapping[str, Json]) -> tuple[list[Ask], str]:
    history: list[Json] = []
    past: list[Ask] = []

    def answered(call_id: str, tool: str) -> Json:
        done = "It was approved and has finished." if tool.startswith("propose") else "Done."
        content = json.dumps({"result": FOUND.get(tool, done)})
        return {"id": call_id, "name": tool, "content": content, "error": False}

    # What came before is written down, not asked: every model gets the same conversation.
    turns = [(turn["say"], (turn["tool"], turn.get("with", {})) if "tool" in turn else None)
             for turn in case.get("before", ())]  # fmt: skip
    for text in case.get("after", ()):
        past.append(hear(text, known, past).asks[-1])
        turns.append((text, past[-1]))
    for place, (text, used) in enumerate(turns):
        if used is not None:
            text += f"\n\n[The program used {used[0]} {json.dumps(used[1])}. It finished.]"
        history.append({"role": "user", "text": text})
        reply = Reply(text=f"Done ({place + 1})." if used else "What would you like to do?")
        history.append(reply.record())
    history.append({"role": "user", "text": case["say"]})
    calls: list[Ask] = []
    said = ""
    tools: list[Tool] = list(TOOLS)
    for _ in range(ROUNDS):
        reply = Reply()
        async for piece in model.stream(SYSTEM, history, tools):
            if isinstance(piece, Reply):
                reply = piece
            else:
                said += piece
        history.append(reply.record())
        calls += [(call.name, call.arguments or {}) for call in reply.calls]
        if not reply.calls or not {call.name for call in reply.calls} <= LOOKING:
            break
        if verdict(case, calls, said) == "":
            break
        history.append(
            {"role": "tools", "results": [answered(call.id, call.name) for call in reply.calls]}
        )
    asked = [call for call in calls if call[0] not in LOOKING or "ask" not in case]
    return asked, said


async def score(cases: Sequence[Json], model: Any | None) -> list[str]:
    """What was wrong with each answer, empty where it was right."""
    known, found = products(), []
    for case in cases:
        try:
            calls, words = offline(case, known) if model is None else await live(case, model, known)
        except ModelError as error:
            found.append(f"no answer: {error.message}")
            continue
        found.append(verdict(case, calls, words))
    return found


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--offline", action="store_true", help="score the parser, not a model")
    parser.add_argument("--file", type=Path, default=REQUESTS)
    given = parser.parse_args(argv)
    model = None
    if not given.offline:
        home = Path(os.environ.get("AVK_STUDIO_HOME") or Path.home() / "avk-studio")
        connection = Plugs(home / "assistant").connection()
        if connection is None:
            print("No model is connected. Connect one on the Studio's AI page, or use --offline.")
            return 2
        model = model_for(connection)
    cases = load(given.file)
    wrong = asyncio.run(score(cases, model))
    for case, why in zip(cases, wrong, strict=True):
        if why:
            print(f"{case['say']}\n    {why}")
    asked = sum(why == NO_TOOL for why in wrong)
    right = wrong.count("")
    print(f"{right} of {len(cases)} right, {asked} asked back, {len(cases) - right - asked} wrong")
    if any("before" in case for case in cases):
        proposed = sum(why.startswith("called propose_") or '[["propose_' in why for why in wrong)
        lost = len(cases) - right - asked + proposed
        print(f"{proposed} wrong proposals, which count double: {lost} points lost")
    return 0 if not any(wrong) else 1


if __name__ == "__main__":
    raise SystemExit(main())
