"""What a message asks for when no model is connected: its wishes, or the question to ask back.

`language.understand` reads one plain request. This adds what a conversation needs: words typed
wrongly, two wishes in one message, and short messages that lean on the one before.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from . import changes
from .cards import Json
from .language import AMOUNT, DOWN, NICKNAMES, SEX, Ask, _amount, _measure, _ranges, understand

VERBS = (
    "add ask build change chart compare create decrease display double explain find give halve "
    "increase list lower make open plot put raise reduce rerun run show tell trace try value"
)
# Words the parser knows, against which a typing mistake is measured.
KNOWN = sorted(
    set(
        f"{VERBS} about again all and assumption assumptions best between book books calculated "
        "capital changed chart curve deaths difference discount down each equity estimate excel "
        "expense expenses fewer figures first for from higher inflation instead interest lapse "
        "lapses largest last latest less liability linked lives more mortality morbidity moved "
        "movement moves over page parameter parameters percent points policies policy premium "
        "previous product profit rates report reserve reserves result results runs sample "
        "sensitivities sensitivity separately show standard table term than the these this "
        "through under unit what which with workbook year years your".split()
    )
)
FIRST = r"(?:what|which|why|how|is|are|can|could|please|" + VERBS.replace(" ", "|") + r")\b"
NEXT_WISH = re.compile(
    rf"(?:[;.?!]\s+(?:and\s+|then\s+|also\s+)*|,?\s+(?:and\s+then|and\s+also|and|then|also)\s+)"
    rf"(?={FIRST})"
)
YES = re.compile(
    r"^(?:yes|yep|ok|okay|sure|approved?|confirm(?:ed)?|go(?: ahead)?|do it|proceed|run it now)\b"
    r"(?:[ ,]+(?:please|go ahead|do it|run it|then|thanks))*$"
)
LEANING = re.compile(
    r"^(?:and|actually|no|what about|how about|same|now|also|but|make it|try|only|just|instead"
    r"|again|or)\b"
    r"|\b(?:instead|it again|same again)$"
)
ANOTHER = re.compile(r"^(?:run|do|try|value|repeat)?\s*(?:it|that|this|the same)?\s*again$|^repeat")
UP = re.compile(r"\b(?:up|higher|more|increas\w*|rais\w*|rise|plus|heavier)\b|\+")
WELCOME = (
    "I value life policies, change assumptions such as deaths, lapses or interest, and "
    "show what moved a result. You see each run before it starts, and approve it."
)
HELP = re.compile(
    r"^(?:help(?: me)?|hi|hey|hello|start|get started|good (?:morning|afternoon|evening))$"
    r"|^(?:and )?what (?:can|do|could) (?:you|i|we|this|it) (?:do|ask|say)\b"
    r"(?! (?:with|about|if)\b)"
    r"|^what(?: is|'s) (?:this|avk)$|^who are you$|^how (?:do|can) (?:i|we) (?:start|begin|use)\b"
    r"|^(?:where|how) (?:do|should) (?:i|we) (?:start|begin)\b|^how does (?:this|it) work$"
)
COURTESY = re.compile(
    r"^(?:(?:pls|please|hi|hey|hello|ok|so|well|now(?= (?:run|show|compare|open)\b))[, ]+)+"
    r"(?=\w+ \w)"
)
NARROWER = re.compile(
    r"\b(?:(?:non[- ]?)?smokers?|(?:new|existing) (?:business|policies)|channel \w+"
    r"|(?:agency|broker|bancassurance|direct|online) (?:channel|business|policies)"
    r"|policies (?:over|above|under|below) \S+)"
)
RUNS = ("propose_run", "propose_sensitivities")
LOOKED = ("compare_runs", "explain_movement", "largest_policies")


@dataclass
class Heard:
    asks: list[Ask] = field(default_factory=list)
    note: str = ""  # which words were read as others
    question: str = ""  # what to ask back when there is nothing to do yet
    lost: bool = False  # the person wants to know what the assistant is for


def _corrected(text: str, products: Mapping[str, Json]) -> tuple[str, dict[str, str]]:
    names = {word for info in products.values() for word in info["label"].lower().split()}
    known = [*KNOWN, *names, *(word for name in NICKNAMES for word in name.split())]
    found: dict[str, str] = {}

    def word(match: re.Match[str]) -> str:
        typed = match[0]
        if typed in known or changes.family(typed) or _measure(typed):
            return typed
        near: list[str] = difflib.get_close_matches(typed, known, n=1, cutoff=0.74)
        if not near or near[0][0] != typed[0]:
            return typed
        found[typed] = near[0]
        return near[0]

    return re.sub(r"(?<![\w-])[a-z]{4,}(?![\w-])", word, text), found


def _follow(text: str, last: Ask | None) -> Ask | None:
    """A short message read as a change to the request before it."""
    if last is None:
        return None
    tool, held = last
    family, measure = changes.family(text), _measure(text)
    if ANOTHER.search(text):
        return last if tool in RUNS else None
    if not LEANING.search(text):
        return None
    before = list(held.get("changes") or [])
    marked, ranges = _ranges(text)
    if tool in RUNS and before:
        size = _amount(marked, family or before[0]["assumption"])
        if family and size:
            return None  # a whole request of its own
        if size:
            new = []
            for change in before:
                own = _amount(marked, change["assumption"]) or size
                fell = change.get("multiply_by", 1) < 1 or change.get("add", 0) < 0
                if fell and not DOWN.search(text) and not UP.search(text):
                    own = _amount(f"{marked} less", change["assumption"]) or own
                kept = {k: v for k, v in change.items() if k not in ("multiply_by", "add")}
                new.append(kept | own)
            return tool, held | {"changes": new}
        if family:
            amount = {k: v for k, v in before[0].items() if k in ("multiply_by", "add")}
            return tool, held | {"changes": [{"assumption": family, **amount}]}
        sex = SEX.search(text)
        extra: Json = {} if not ranges else dict(ranges[0])
        if sex:
            extra["column"] = {"women": "female", "men": "male"}.get(sex[1], sex[1])
        if extra:
            return tool, held | {"changes": [change | extra for change in before]}
        return None
    if tool == "show_table" and family:
        return tool, held | {"table": family}
    if measure and tool not in RUNS:
        return tool, held | {"measure": measure}
    return None


def _missing(text: str, last: Ask | None) -> str:
    """The question that would complete a request."""
    if YES.search(text) or re.search(r"^(?:no|cancel|stop|decline)\b", text):
        return (
            "Use the buttons on the proposal to approve, change or decline it. "
            "Words in the chat never start anything."
        )
    if re.search(r"\bclaims?\b", text):
        return "Do you mean deaths or illness? For example: deaths up 10%, or illness up 10%."
    if re.search(r"\bpersistency\b", text):
        return "Persistency is set through the lapse rates. For example: lapses down 10%."
    family = changes.family(text)
    if family and re.search(r"chang|adjust|shock|stress|flex|what if|\bup\b|\bdown\b", text):
        return f"By how much should {family} change? For example: {family} up 10%."
    if family or _measure(text):
        about = family or _measure(text)
        return f'What would you like to do with {about}? For example: "show {about}".'
    if AMOUNT.search(text):
        return "Which assumption should change by that? For example: lapses up 10%."
    if re.search(r"\b(?:it|this|that|these|them)\b", text):
        return "What should I do with it? You can run it, compare it or ask what moved."
    return ""


def _ignored(text: str, asks: list[Ask]) -> str:
    """A limit in the request that the parser cannot carry over is said, never dropped."""
    limit = NARROWER.search(text)
    if limit is None or not any(tool in RUNS and given.get("changes") for tool, given in asks):
        return ""
    return f'The change below is not limited to "{limit[0]}": I cannot do that without a model. '


def _one(text: str, products: Mapping[str, Json], last: Ask | None) -> Ask | None:
    found = _follow(text, last) or understand(text, products)
    if found and found[0] == "propose_report" and last:
        # "Write this up" means the figure just asked about, and the runs just compared.
        looked = last[0] in LOOKED
        names = ("run_a", "run_b", "measure") if looked else ("measure",)
        kept = {name: last[1][name] for name in names if name in last[1]}
        return found[0], ({"about": "change"} if looked else {}) | kept | found[1]
    return found


def _asks(text: str, products: Mapping[str, Json], last: Ask | None) -> list[Ask]:
    parts = [part.strip(" ,") for part in NEXT_WISH.split(text)]
    if len(parts) > 1:
        found: list[Ask] = []
        for part in parts:
            one = _one(part, products, found[-1] if found else last)
            if one is None:
                break
            found.append(one)
        else:
            if len({tool for tool, _ in found}) == len(found):
                return found
    whole = _one(text, products, last)
    return [whole] if whole else []


def hear(text: str, products: Mapping[str, Json], last: Ask | None = None) -> Heard:
    """The requests in a message. `last` is the request before it in the conversation."""
    said = re.sub(r"\s+", " ", text.lower().replace("’", "'")).strip(" ?!.")
    said = COURTESY.sub("", said) or said
    if HELP.search(said):
        return Heard(question=WELCOME, lost=True)
    if YES.search(said):
        return Heard(question=_missing(said, last))
    asks = _asks(said, products, last)
    corrected, words = _corrected(said, products)
    if words:
        better = _asks(corrected, products, last)

        def told(asked: list[Ask]) -> int:
            # A run may be named with a word that only looks like a mistake.
            return sum(
                1 + sum(len(v) if isinstance(v, list) else 1 for v in given.values())
                for _, given in asked
            )

        if better and (not asks or told(better) > told(asks)):
            named: dict[str, Any] = {
                key: value
                for _, given in asks
                for key, value in given.items()
                if key in ("run_a", "run_b")
            }
            asks = [(tool, given | (named if "run_a" in given else {})) for tool, given in better]
            read = ", ".join(f'"{typed}" as "{meant}"' for typed, meant in words.items())
            return Heard(asks, note=f"I read {read}. " + _ignored(said, asks))
    if asks:
        for tool, given in asks:  # a policy's name keeps the letters as they were typed
            if tool == "propose_workbook" and "policies" in given:
                typed = {word.lower(): word for word in re.findall(r"[\w-]+", text)}
                given["policies"] = [typed.get(name, name) for name in given["policies"]]
        return Heard(asks, note=_ignored(said, asks))
    clear = words and (changes.family(corrected) or _measure(corrected))
    return Heard(question=_missing(corrected if clear else said, last))
