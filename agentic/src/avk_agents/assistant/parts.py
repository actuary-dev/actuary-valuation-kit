"""A request in several parts: which part a model's proposal answers, and what waits for it.

"Value term, then compare the two" is two requests. The proposal answers the first, so the words
of the second are not left out: they are kept, shown beside the proposal, and done once it is
approved. A later part may only wait when it can be done as it stands. A number or a direction
that no part uses still stops the proposal.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from .cards import Json
from .hearing import NEXT_WISH, Heard, held_back, unlisted
from .language import CHANGING, DOWN, UP, Ask, _measure, plain, understand
from .unused import NUMBER, Left, left_out

IN_TURN = re.compile(r"\b(?:then|after|afterwards|next|finally|lastly)\b|;", re.I)
THE_TWO = re.compile(r"\b(?:the|these|those|last|both) 2\b|\bboth\b")


def split(text: str) -> list[tuple[str, bool]]:
    """The requests in a message as they were typed, and whether each is said to come later."""
    found, start, later = [], 0, False
    text = unlisted(text)
    for match in NEXT_WISH.finditer(text):
        found.append((text[start : match.start()].strip(" ,;"), later))
        start, later = match.end(), IN_TURN.search(match[0]) is not None
    found.append((text[start:].strip(" ,;"), later))
    return [(part, later) for part, later in found if part]


def reads_as(part: str, products: Mapping[str, Json]) -> str:
    """The tool a part asks for, or nothing where the program cannot tell."""
    found = understand(plain(part.lower().strip(" ?!.")), products)
    return found[0] if found else ""


def _may_wait(part: str, later: bool, asks: Sequence[Ask], products: Mapping[str, Json]) -> bool:
    said = plain(re.sub(r"\s+", " ", part.lower().strip(" ?!.")))
    found = understand(said, products)
    if found and found[0] in CHANGING and not later and any(tool in CHANGING for tool, _ in asks):
        return False  # "value term and run it with more deaths" may be one run
    if found and not left_out(said, [found], products, by_model=True, follows=True):
        return True
    said = THE_TWO.sub(" ", said)
    return not (NUMBER.search(said) or UP.search(said) or DOWN.search(said))


def check(
    text: str,
    asks: list[Ask],
    products: Mapping[str, Json],
    names: Mapping[str, Json],
    past: Sequence[Ask] = (),
    follows: bool = False,
    earlier: str = "",
) -> tuple[tuple[Left, str, list[str]] | None, list[str]]:
    """`held_back` for a message of one or more parts, and the parts that wait."""
    parts = split(text)

    def left(first: int, end: int) -> tuple[Left, str, list[str]] | None:
        said = "; ".join(part for part, _ in parts[first:end]) if len(parts) > 1 else text
        return held_back(said, asks, products, names, past, follows, earlier)

    first = 0  # "show my runs, then value term": the proposal answers the second part
    while first < len(parts) - 1:
        tool = reads_as(parts[first][0], products)
        if not tool or tool.startswith("propose_"):
            break
        first += 1
    end = len(parts)
    while end > first + 1 and _may_wait(*parts[end - 1], asks, products):
        end -= 1
    held = None
    for stop in range(min(max(end, first + len(asks)), len(parts)), len(parts) + 1):
        found = left(first, stop)
        if found is None:
            shown = {given.get("measure") for _, given in asks} - {None}
            rest = [part for part, _ in parts[stop:]]
            return None, [part for part in rest if _measure(part.lower()) not in shown]
        held = held or found
    return held, []


def undone(rest: Sequence[str], used: Sequence[str], products: Mapping[str, Json]) -> list[str]:
    """The parts of a request that none of the tools used since has answered."""
    if len(used) >= len(rest):
        return []
    return [part for part in rest if reads_as(part, products) not in used]


def missing(heard: Heard, used: Sequence[str]) -> list[Ask]:
    """What was asked for and needs a proposal, when none was made."""
    return [ask for ask in heard.asks if ask[0].startswith("propose_") and ask[0] not in used]
