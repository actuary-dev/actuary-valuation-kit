"""What a message means after the ones before it: "also lapses", "undo that", "same for savings".

A follow-up is read only when nothing in it is left over. Everything else is read as a request of
its own, and `forgotten` says when such a reading lost what the person wanted to keep."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from . import changes
from .language import (
    AMOUNT,
    BARE,
    CHANGING,
    DATE,
    DOWN,
    SEX,
    TIMES,
    UP,
    Ask,
    _amount,
    _measure,
    _product,
    _ranges,
    affirmed,
    plain,
    understand,
)
from .unused import in_words, left_out

Json = dict[str, Any]
SIZES = ("multiply_by", "add")
UNDO = re.compile(
    r"\b(?:go back to (?:what|how) (?:i|we|it) (?:had|was)(?: before)?"
    r"|undo|revert|take (?:that|it|this) back|go back(?: (?:one|1|a) step)?"
    r"|roll (?:it|that) back)\b"
)
ADDED = re.compile(
    r"^add (?!\d)|\b(?:also|too|as well|additionally|in addition|on top(?: of (?:that|it|this))?"
    r"|besides that|plus)\b"
)
TAKEN = re.compile(
    r"^(?:(?:show|run|give|value) (?:it|that|this)(?: to me| again)? (?=without))?"
    r"(?:without|drop|remove|leave out|take out|take off|skip|forget|lose|nothing on|no)\b(?! \d)"
)
KEPT = re.compile(r"^(?:just|only)\b")
SET = re.compile(r"^(?:make|set|change|put|have|let|with)\b")
SAME = re.compile(r"\b(?:same|all of them|those|that|them|it)\b")
RUN_IT = re.compile(r"^(?:run|do|value|start|try) (?:it|that|this|them)(?: now| then)?$")
FLIPPED = re.compile(r"\b(?:the )?(?:other way(?: round| around)?|opposite|reverse|inverse)\b")
SCALED = re.compile(
    r"\b(?:(double|twice)|(half|halve)|(triple|treble))\b(?: (?:of )?(?:it|that|this))?"
)
INSTEAD = re.compile(r"^(?:what|how) about\b")
WHICH = re.compile(
    r"^which (?:(?:one|1|run|of them|of the 2) )?(?:is|was|looks) "
    r"(?:better|worse|higher|lower|more profitable)$"
)
OVER_TIME = re.compile(
    r"^(?:show (?:it|that|this) )?(?:over time|by year|per year|year by year|over the years)$"
)
TOGETHER = re.compile(
    r"^(?:run |do |try )?(?:(?:all|both)(?: of (?:it|them))? )?"
    r"(?:together|combined|at once|at the same time)$"
)
APART = re.compile(
    r"^(?:run |do |try )?(?:each |them |all )*"
    r"(?:separately|one (?:at a time|by one)|on (?:its|their) own)$"
)
BARE_SIZE = re.compile(r"^\d+(?:\.\d+)?$")
WHOLE = re.compile(r"\b(?:all|every\w*|any|whole|both|unchanged|no|without|fresh|over)\b")
LEAD = re.compile(
    r"^(?:(?:and|now|then|ok|okay|so|but|please|sorry|actually|well|right|no|yes|hmm"
    r"|fine|great|thanks)\b[, ]*)+"
)
TAIL = re.compile(r"[, ]+(?:please|now|then|instead|again|thanks|though)$")
FILLER = set(
    "1 a about above actually again all amount amounts an and apply as at back be book books "
    "both but by cases change changes could do does for from go going have how i if in instead "
    "is it its just keep let like list look make me mean meant now of off on one only onward "
    "onwards or please policies policy portfolio product products rate rates rather run same "
    "say should show so sorry switch take than that the them then these they thing this those "
    "to try use value was we were what will with would year years".split()
)


@dataclass
class Follow:
    """A follow-up as a whole request, or the question to ask about it."""

    ask: Ask | None = None
    back: int = 0  # how many requests before this one are taken back
    question: str = ""
    buttons: list[str] = field(default_factory=list)


def _limits(change: Json) -> Json:
    return {k: v for k, v in change.items() if k not in SIZES and v is not None}


def _size(change: Json) -> Json:
    return {k: v for k, v in change.items() if k in SIZES and v is not None}


def _key(change: Json) -> tuple[Any, ...]:
    """A change in a form to compare: names as the engine knows them, sizes as numbers."""
    sizes = tuple(round(float(change.get(k) or 0), 9) for k in SIZES)
    held = _limits(change)
    name = changes.family(str(held.pop("assumption"))) or str(change["assumption"])
    return name, sizes, tuple(sorted((k, str(v).lower()) for k, v in held.items()))


def _only(text: str, *used: re.Pattern[str]) -> bool:
    """Whether nothing with a meaning is left after what was used."""
    for pattern in used:
        text = pattern.sub(" ", text)
    return set(re.findall(r"[a-z0-9.%']+", re.sub(r"§\d+§", " ", text))) <= FILLER


def _named(text: str) -> list[str]:
    return [name for name, words in changes.ALIASES.items() if re.search(words, text)]


def _names(families: Sequence[str]) -> list[re.Pattern[str]]:
    return [re.compile(rf"(?:{changes.ALIASES[name]})\w*(?: rates?)?") for name in families]


def _resized(change: Json, text: str) -> Json | None:
    """A change with the size in the text. A direction that is not said stays as it was."""
    name, limits = str(change["assumption"]), _limits(change)
    add, factor = change.get("add"), change.get("multiply_by")
    fell = float(add) < 0 if add is not None else float(factor or 1) < 1
    turned = bool(UP.search(text)) and fell or bool(DOWN.search(text)) and not fell
    if AMOUNT.search(text) or BARE.search(text) or TIMES.search(text):
        said = "" if UP.search(text) or DOWN.search(text) else " less" if fell else " more"
        size = _amount(text + said, name)
        return limits | size if size else None
    if scaled := SCALED.search(text):
        scale = 2.0 if scaled[1] else 0.5 if scaled[2] else 3.0
    else:
        scale = 1.0
    if FLIPPED.search(text) or turned:
        scale = -scale
    if scale == 1.0:
        return None
    if add is not None:
        return limits | {"add": round(add * scale, 10)}
    level = round(1 + (float(factor or 1) - 1) * scale, 10)
    return limits | {"multiply_by": level} if level > 0 else None


def _which(before: Ask, options: Sequence[list[Json]], products: Mapping[str, Json]) -> Follow:
    tool, held = before
    return Follow(
        question="Which change do you mean?",
        buttons=[in_words((tool, held | {"changes": new}), products) for new in options][:3],
    )


def _more(text: str, before: Ask, products: Mapping[str, Json]) -> Follow | None:
    """ "Also expenses up 3%": what is new comes beside what was there."""
    tool, held = before
    kept = [dict(change) for change in held.get("changes") or ()]
    rest = re.sub(r"\s+", " ", ADDED.sub(" ", text)).strip(" ,")
    rest = re.sub(r"^(?:and |now |with )+", "", rest)
    named = _named(rest)
    if not named:
        return None
    new = understand(rest, products)
    if new is not None and new[0] in CHANGING and new[1].get("changes"):
        if left_out(rest, [new], products, follows=True):
            return None
        fresh = [dict(change) for change in new[1]["changes"]]
    elif _only(rest, *_names(named)) and kept:
        sizes = {tuple(change.get(k) for k in SIZES) for change in kept}
        rates = {name in ("interest", "inflation") for name in named}
        alike = {change["assumption"] in ("interest", "inflation") for change in kept} == rates
        if len(sizes) > 1 or not alike:
            words = " and ".join(changes.FAMILIES[name][0].lower() for name in named)
            return Follow(
                question=f"By how much should {words} change?",
                buttons=[
                    in_words((tool, held | {"changes": kept + _sized(named, size)}), products)
                    for size in (
                        {"add": 0.01} if rates == {True} else {"multiply_by": 1.1},
                        {"add": -0.01} if rates == {True} else {"multiply_by": 0.9},
                    )
                ],
            )
        fresh = _sized(named, _size(kept[0]))
    else:
        return None
    again = [_limits(change) for change in fresh]
    whole = [change for change in kept if _limits(change) not in again] + fresh
    other = new[1].get("product") if new else None
    return Follow((tool, held | {"changes": whole} | ({"product": other} if other else {})))


def _sized(named: Sequence[str], size: Json) -> list[Json]:
    return [{"assumption": name, **size} for name in named]


def follow(text: str, past: Sequence[Ask], products: Mapping[str, Json]) -> Follow | None:
    """A follow-up of the requests in `past`, the latest one last, or None if it is not one."""
    said = plain(text)
    said = LEAD.sub("", said) or said
    if past and past[-1][0] == "propose_repeat" and (day := DATE.search(said)):
        if _only(said, DATE, re.compile(r"\b(?:end|date|month)\b")):  # "no, 28 February"
            return Follow(("propose_repeat", past[-1][1] | {"date": day[0].strip()}))
    turns = [place for place, (tool, _) in enumerate(past) if tool in CHANGING]
    if not turns:
        return None
    before = past[turns[-1]]
    tool, held = before
    kept = [dict(change) for change in held.get("changes") or ()]

    if UNDO.search(said):
        if not _only(said, UNDO, re.compile(r"\b(?:last|latest)\b")):
            return None
        older = [place for place in turns if past[place] != before]
        if not older:
            own = {"product": held["product"]} if held.get("product") else {}
            plainly = in_words(("propose_run", own), products)
            return Follow(
                question="There is no request before that one. Shall I value it as it is?",
                buttons=[plainly],
            )
        return Follow(past[older[-1]], back=len(past) - older[-1])
    if WHICH.search(said):
        return Follow(("compare_runs", {}))
    if RUN_IT.search(TAIL.sub("", said)):
        return Follow(before)

    if ADDED.search(said):
        return _more(said, before, products)
    ends = TAIL.sub("", said)
    if len(kept) > 1 and (TOGETHER.search(ends) or APART.search(ends)):
        other = "propose_run" if TOGETHER.search(ends) else "propose_sensitivities"
        return Follow((other, held))
    if past[-1] == before and BARE_SIZE.search(ends):  # "20 then"
        ends = f"{ends}%"
    marked, ranges = _ranges(affirmed(ends) if not TAKEN.search(ends) else ends)
    numbers = bool(AMOUNT.search(marked) or BARE.search(marked) or TIMES.search(marked))
    named = _named(marked)
    mine = [change for change in kept if changes.family(str(change["assumption"])) in named]

    if TAKEN.search(ends) and not numbers:
        everything = re.search(r"\bchanges$", ends) and not named
        if not (mine or (everything and kept)) or not _only(ends, TAKEN, *_names(named)):
            return None
        rest = [] if everything else [change for change in kept if change not in mine]
        return Follow((tool, held | {"changes": rest}))

    code = _product(ends, products)
    if code and not named and not numbers and not ranges:
        label = re.compile("|".join(re.escape(word) for word in _label(ends, code, products)))
        starts = re.match(r"(?:run|value)\b", ends) and not SAME.search(ends)
        if starts or not _only(ends, label):
            return None
        return Follow(
            (tool, {k: v for k, v in held.items() if k not in PLACES} | {"product": code})
        )
    if not kept:
        return None

    # "What about lapses?", "the same for lapses": the same size on another assumption.
    if named and not mine and not numbers and not ranges and past[-1] == before:
        if len(kept) > 1 or not _only(ends, INSTEAD, *_names(named)):
            return None
        return Follow((tool, held | {"changes": _sized(named, _size(kept[0]))}))

    # "What would that look like in the reserve?"
    measure = _measure(ends)
    if measure and not numbers and SAME.search(ends) and past[-1] == before:
        if _only(ends, re.compile(rf"\b{re.escape(measure)}\w*")):
            return Follow((tool, held | {"measure": measure}))

    if KEPT.search(ends) and mine and not numbers and not ranges and not SEX.search(ends):
        return Follow((tool, held | {"changes": mine})) if _only(ends, *_names(named)) else None

    sex = SEX.search(marked)
    if (ranges or sex) and not numbers and _only(marked, SEX, *_names(named)):
        extra: Json = {key: value for limits in ranges for key, value in limits.items()}
        if sex:
            extra["column"] = {"women": "female", "men": "male"}.get(sex[1], sex[1])
        if named and not mine:
            return None
        if len(mine or kept) > 1:
            each = [[c | extra if c is one else c for c in kept] for one in kept]
            return _which(before, [[c | extra for c in kept], *each], products)
        one = (mine or kept)[0]
        return Follow((tool, held | {"changes": [c | extra if c is one else c for c in kept]}))

    sizes = (AMOUNT, BARE, TIMES, UP, DOWN, FLIPPED, SCALED)
    if ranges or sex or not _only(marked, *sizes, *_names(named)):
        return None
    if named and not (mine and SET.search(ends)):
        return None  # a request of its own
    if len(mine or kept) > 1 and len({_key(change)[1] for change in mine or kept}) > 1:
        options = [_resized(one, marked) for one in kept]
        each = [
            [new if c is one else c for c in kept]
            for one, new in zip(kept, options, strict=True)
            if new
        ]
        return _which(before, each, products) if each else None
    resized = [_resized(change, marked) if change in (mine or kept) else change for change in kept]
    if None in resized:
        return None
    return Follow((tool, held | {"changes": resized}))


PLACES = ("product", "products", "book", "run_file")


def _label(text: str, code: str, products: Mapping[str, Json]) -> list[str]:
    """The words of a sentence that name a product, longest first."""
    words = text.split()
    spans = [" ".join(words[a:b]) for a in range(len(words)) for b in range(a + 1, len(words) + 1)]
    named = [span for span in spans if _product(span, products) == code]
    shortest = min((len(span.split()) for span in named), default=0)
    return [span for span in named if len(span.split()) == shortest] or ["§"]


def leaning(asks: list[Ask], text: str, past: Sequence[Ask]) -> list[Ask]:
    """What was said before and still holds: the product, and the figure that "it" means."""
    before = next((args for tool, args in reversed(past) if tool in CHANGING), {})
    if code := before.get("product"):
        asks = [
            (tool, given | {"product": code})
            if tool in ("propose_run", "propose_sensitivities")
            and not any(given.get(place) for place in PLACES)
            else (tool, given)
            for tool, given in asks
        ]
    said = LEAD.sub("", plain(text))
    if past and past[-1][0] in EXPLAINED and WHY.search(said) and not EARLIER.search(said):
        measure = _measure(said) or past[-1][1].get("measure")
        family = changes.family(re.sub(WHY, "", said))
        given = {"measure": measure, "change": family}
        reason: Ask = ("explain_reason", {key: value for key, value in given.items() if value})
        asks = [reason if tool == "explain_movement" else (tool, args) for tool, args in asks]
    if not past or not (measure := past[-1][1].get("measure")):
        return asks
    if not asks and OVER_TIME.search(said):
        return [("show_series", {"measure": measure})]
    if not re.search(r"\b(?:it|that|this)\b", said) or _measure(said):
        return asks
    return [
        (tool, given | {"measure": measure})
        if tool in MEASURED and not given.get("measure")
        else (tool, given)
        for tool, given in asks
    ]


# "Why?" after one of these asks for the reason of the change that was shown. Before that it asks
# what the change is made of.
EXPLAINED = (*CHANGING, "explain_movement", "explain_reason", "compare_runs", "largest_policies")
EARLIER = re.compile(r"\b(?:last|latest|previous|prior|before|since|between)\b")
WHY = re.compile(r"\bwhy\b|\bhow come\b|\bthe reasons?\b")
MEASURED = (
    *CHANGING,
    "trace_figure",
    "show_series",
    "explain_movement",
    "explain_reason",
    "largest_policies",
)


def forgotten(
    text: str, asks: Sequence[Ask], past: Sequence[Ask], products: Mapping[str, Json]
) -> str:
    """A word such as "too" that a reading ignores: what was there before is not in it."""
    said = plain(text)
    made = {_key(change) for _, args in asks for change in args.get("changes") or ()}
    word = ADDED.search(said) or UNDO.search(said) or re.search(r"\bsame\b", said)
    before = next((args for tool, args in reversed(past) if tool in CHANGING), None)
    if word is None or before is None or not any(tool in CHANGING for tool, _ in asks):
        return ""
    lost = {_key(change) for change in before.get("changes") or ()} - made
    return word[0].strip() if lost else ""


def drifted(
    text: str, asks: Sequence[Ask], past: Sequence[Ask], products: Mapping[str, Json]
) -> bool:
    """Whether a model's run loses or turns a change of the request before it, although nothing
    in the message asks for that."""
    before = next((args for tool, args in reversed(past) if tool in CHANGING), {})
    kept = list(before.get("changes") or ())
    made = [change for _, args in asks for change in args.get("changes") or ()]
    said = plain(text)
    if not kept or {_key(change) for change in made} == {_key(change) for change in kept}:
        return False
    alone = understand(said, products)
    read = (alone[1].get("changes") or []) if alone and alone[0] in CHANGING else []
    if alone and alone[0] == "propose_run" and alone[1].get("product") and not (read or made):
        return False  # "value term" is a request of its own
    if read and {_key(change) for change in read} == {_key(change) for change in made}:
        return False
    named, limits = _named(said), bool(_ranges(said)[1] or SEX.search(said))
    turning = UP.search(said) or DOWN.search(said) or FLIPPED.search(said)
    if not named and not limits and len(kept) > 1:
        return not WHOLE.search(said) or bool(made)
    for change in kept:
        name = _key(change)[0]
        new = [one for one in made if _key(one)[0] == name]
        if not new:
            if not named and not WHOLE.search(said):
                return True
            continue
        sizes = [(_key(change)[1], _key(one)[1]) for one in new]
        if not turning and all(_falling(a) != _falling(b) for a, b in sizes):
            return True
        narrower = _key(change)[2]
        if narrower and not any(_key(one)[2] for one in new) and not WHOLE.search(said):
            return True
    return False


def _falling(sizes: tuple[float, ...]) -> bool:
    factor, add = sizes
    return add < 0 or 0 < factor < 1


def agrees(asks: Sequence[Ask], meant: Ask) -> bool:
    """Whether proposals of a model are the request that a follow-up means."""
    made = {_key(change) for _, args in asks for change in args.get("changes") or ()}
    code = str(meant[1].get("product") or "")
    named = {
        str(args["product"]).upper().replace(" ", "_") for _, args in asks if args.get("product")
    }
    wanted = {_key(change) for change in meant[1].get("changes") or ()}
    return made == wanted and (not code or not named or code in named)
