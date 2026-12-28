"""What a message asks for when no model is connected: its wishes, or the question to ask back.

`language.understand` reads one plain request. This adds what a conversation needs: words typed
wrongly, two wishes in one message, and short messages that lean on the one before.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from . import changes
from .cards import Json
from .following import agrees, drifted, follow, forgotten, leaning
from .language import (
    AMOUNT,
    CHANGING,
    DOWN,
    EXAMPLES,
    IN_POINTS,
    LEVEL,
    NICKNAMES,
    SOME_OF,
    UP,
    Ask,
    _measure,
    affirmed,
    changes_in,
    guesses,
    parse_changes,
    plain,
    read_changes,
    understand,
)
from .reading import listed
from .specs import SPECS
from .unused import RANGE, SMALL, Left, added, in_words, left_out, untold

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
FIRST = (
    r"(?:what|which|why|how|is|are|can|could|please|write|draft|summari[sz]e|repeat|"
    + VERBS.replace(" ", "|")
    + r")\b"
)
_THEN = (
    r"(?:(?:and|then|also|next|finally|lastly|afterwards|after (?:that|this|which)"
    r"|(?:when|once) (?:that|it|this) is (?:done|finished))\b,?\s+)"
)
NEXT_WISH = re.compile(
    rf"(?:[;.?!]+\s+{_THEN}*|,?\s+{_THEN}+|,\s+(?=compare|show|tell|explain|write))(?={FIRST})",
    re.I,
)
LISTED = re.compile(r"(?:^|\n)\s*(?:\d{1,2}[.)]|[-*•])\s+")
NUMBERED = re.compile(r"\s+\d[.)]\s+")
YES = re.compile(
    r"^(?:yes|yep|ok|okay|sure|approved?|confirm(?:ed)?|go(?: ahead)?|do it|proceed|run it now)\b"
    r"(?:[ ,]+(?:please|go ahead|do it|run it|then|thanks))*$"
)
NO = re.compile(
    r"^(?:no|nope|cancel|stop|decline)\b(?:[ ,]+(?:it|that|this|please|thanks|thank you|now))*$"
)
_CLOSED = (
    r"thanks|thank you|thx|cheers|forget (?:it|that)|never ?mind|leave it|stop(?: it)?"
    r"|cancel(?: it| that)?|that is all|that's all"
)
CLOSING = re.compile(  # "great, thanks" ends a subject; "ok" alone may answer a question
    rf"^(?=.*\b(?:{_CLOSED})\b)"
    rf"(?:(?:{_CLOSED}|ok|okay|great|good|nice|perfect|fine|many|no)\b[, ]*)+$"
)
LEANING = re.compile(
    r"^(?:and|actually|no|what about|how about|same|now|also|but|make it|try|only|just|instead"
    r"|again|or)\b"
    r"|\b(?:instead|it again|same again)$"
)
ANOTHER = re.compile(
    r"^(?:run|do|try|value|repeat)?\s*(?:it|that|this|the same)?\s*again$"
    r"|^repeat(?: (?:it|that|this))?$"
)
WELCOME = (
    "I value life policies, change assumptions such as deaths, lapses or interest, and "
    "show what moved a result. You see each run before it starts, and approve it."
)
UNSURE = "What would you like to do?"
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
    # "Why don't we try more deaths" and "don't worry, just value term" ask for it.
    r"|^(?:why not|(?:why don't|couldn't|can't) (?:we|you)|(?:don't worry|no worries|never mind),?)"
    r" (?:just )?(?=(?:run|try|value|do|show|compare|raise|increase|lower|reduce|cut|set|write)\b)"
)
RUNS = ("propose_run", "propose_sensitivities")
SHORT = 4  # words in an answer to a question
LOOKED = ("compare_runs", "explain_movement", "explain_reason", "largest_policies")


@dataclass
class Heard:
    asks: list[Ask] = field(default_factory=list)
    note: str = ""  # which words were read as others
    question: str = ""  # what to ask back when there is nothing to do yet
    buttons: list[str] = field(default_factory=list)  # answers to it, each a whole request
    read: str = ""  # the message with typing mistakes read as other words
    lost: bool = False  # the person wants to know what the assistant is for
    back: int = 0  # how many earlier requests are taken back


# A name with one of these before it is spoken of, not asked for.
SPOKEN_OF = re.compile(
    r"\b(?:report|write|wrote|explain|compare|versus|vs|against|between|results?|about|open|trace|why"
    r"|moved|odd|wrong|document|workbook|summar\w+|called|named|delete|rename)\b"
)
FILE = re.compile(
    r"[\"'“‘](?P<quoted>[^\"'“”‘’]+\.(?:csv|parquet|xlsx?|txt))[\"'”’]"
    r"|(?P<path>(?:\b[a-z]:[\\/]|(?<!\S)/)[^\"'<>|*?]*?\.(?:csv|parquet|xlsx?|txt))\b"
    r"|(?<!\S)(?P<name>[^\s\"'\\/]+\.(?:csv|parquet|xlsx?|txt))\b",
    re.I,
)
MAKING = re.compile(r"\b(?:make|create|generate|build|new)\b")


def unlisted(text: str) -> str:
    """A list of requests as sentences: "1. value term 2. compare" is no 1 and 2."""
    if re.match(r"\s*1[.)]\s", text):
        text = NUMBERED.sub("; ", text)
    return LISTED.sub("; ", text).lstrip("; ")


def _files(text: str) -> tuple[str, dict[str, Json]]:
    """Replace the files a message names, as they were typed, by markers."""
    held: dict[str, Json] = {}

    def mark(match: re.Match[str]) -> str:
        name = f"file#{len(held)}"
        held[name] = {"file": match["quoted"] or match["path"] or match["name"]}
        return name

    return FILE.sub(mark, text), held


def set_aside(
    said: str, names: Mapping[str, Json], products: Mapping[str, Json]
) -> tuple[str, dict[str, Json]]:
    """Replace the names of runs and books, so that no word in a name is read as a request.

    A run is replaced by its id and a book by a marker. A name that is also a request, such as
    "Deaths up 10%", or a plain word stays unless it is quoted or clearly spoken of."""
    codes = {info["label"].lower() for info in products.values()}
    codes |= {code.lower().replace("_", " ") for code in products} | set(NICKNAMES)
    held: dict[str, Json] = {}
    for label in sorted(names, key=len, reverse=True):
        name, meant = label.lower().strip(), names[label]
        quoted = rf"[\"'“‘]{re.escape(name)}[\"'”’]"
        bare = rf"(?<![\w-])(?<![\d%] ){re.escape(name)}(?![\w%-])"  # not in "10% more deaths"
        if not name or not re.search(rf"{quoted}|{bare}", said):
            continue
        if not re.search(quoted, said):
            request = changes.family(name) or _measure(name) or understand(name, products)
            is_book = not meant.get("named_run")
            if len(name) < 3 or name in codes or (is_book and MAKING.search(said)):
                continue
            if request and not is_book and not SPOKEN_OF.search(re.sub(bare, " ", said)):
                continue
            if " " not in name and not re.search(
                rf"\brun {re.escape(name)}\b|\b{re.escape(name)} run\b", said
            ):
                continue
        mark = meant["run"] if meant.get("named_run") else f"book#{len(held)}"
        held[mark] = meant | {"name": label}
        said = re.sub(rf"{quoted}|{bare}", mark, said)
    return said, held


def _marked(
    text: str, names: Mapping[str, Json], products: Mapping[str, Json]
) -> tuple[str, dict[str, Json]]:
    """A message in lower case, with markers for the files, runs and books it names."""
    text, files = _files(unlisted(text))
    said = re.sub(r"\s+", " ", text.lower().replace("’", "'")).strip(" ?!.")
    said, held = set_aside(said, names, products)
    return said, held | files


def _settled(asks: list[Ask], held: Mapping[str, Json], said: str) -> list[Ask]:
    """Give each request the runs, books and files that were set aside."""
    if not held:
        return asks
    done = []
    files = [meant["file"] for meant in held.values() if "file" in meant]
    source = re.search(r"\b(?:with|from|using|use|on|to) (?:\w+ ){0,4}(book#\d+)", said)
    held = {mark: meant for mark, meant in held.items() if "file" not in meant}
    for tool, given in asks:
        takes = SPECS[tool][0].model_fields
        given = {k: v for k, v in given.items() if not (isinstance(v, str) and v in held)} | {
            k: held[v]["run"] for k, v in given.items() if isinstance(v, str) and v in held
        }
        if tool == "propose_repeat":
            if files or source:
                given["policies"] = files[0] if files else held[source[1]]["name"]  # type: ignore[index]
            held = {k: v for k, v in held.items() if source is None or k != source[1]}
        meant = next(iter(held.values()), {})
        run = meant.get("run")
        if "book" in takes and meant:
            given.setdefault("book", meant["book"])
        elif "run_b" in takes and run and not {"run_a", "run_b"} & given.keys():
            given["run_b"] = run
        elif "run" in takes and run:
            given.setdefault("run", run)
        done.append((tool, {key: value for key, value in given.items() if value is not None}))
    return done


def _corrected(
    text: str, products: Mapping[str, Json], alike: float = 0.74
) -> tuple[str, dict[str, str]]:
    names = {word for info in products.values() for word in info["label"].lower().split()}
    known = [*KNOWN, *names, *(word for name in NICKNAMES for word in name.split())]
    found: dict[str, str] = {}

    def word(match: re.Match[str]) -> str:
        typed = match[0]
        if (
            {typed, typed.removesuffix("s")} & {*known, *SMALL}
            or changes.family(typed)
            or _measure(typed)
        ):
            return typed
        if UP.fullmatch(typed) or DOWN.fullmatch(typed):
            return typed
        near: list[str] = difflib.get_close_matches(typed, known, n=1, cutoff=alike)
        if not near or near[0][0] != typed[0]:
            return typed
        found[typed] = near[0]
        return near[0]

    return re.sub(r"(?<![\w-])[a-z]{4,}(?![\w#-])", word, text), found


def _follow(text: str, last: Ask | None) -> Ask | None:
    """A short message read as the request before it, about something else."""
    if last is None:
        return None
    tool, held = last
    family, measure = changes.family(text), _measure(text)
    if ANOTHER.search(text):
        return last if tool in RUNS else None
    if not LEANING.search(text):
        return None
    if tool == "show_table" and family:
        return tool, held | {"table": family}
    if measure and tool not in RUNS:
        return tool, held | {"measure": measure}
    return None


def _plural(family: str) -> str:
    """An assumption as a person says it."""
    words = {"interest": "interest rates", "mortality": "deaths", "morbidity": "illness"}
    return (words | {"lapse": "lapses", "expense": "expenses"}).get(family, family)


def _sizes(family: str, text: str, size: str = "") -> list[str]:
    """Whole requests that say how much one assumption changes."""
    label = _plural(family).capitalize()
    down, up = bool(DOWN.search(text)), bool(UP.search(text))
    if family == "lapse" and "persisten" in text:  # more people stay when fewer lapse
        down, up = up, down
        if re.search(r"\b(?:worse\w*|better|improv\w*)\b", text):
            down, up = "worse" not in text, "worse" in text
    way, other = ("down", "up") if down and not up else ("up", "down")
    if size:
        options = [f"{way} {size}", f"{other} {size}"]
    elif family in IN_POINTS:
        options = ["up 1%", "down 1%"] if not (down or up) else [f"{way} 0.5%", f"{way} 1%"]
    elif family == "equity":
        options = ["down 20%", "down 40%"]
    else:
        options = [f"{way} 10%", f"{way} 20%", f"{way} 50%"]
    measure = _measure(text)
    return [f"{label} {option}{f', on {measure}' if measure else ''}" for option in options]


def _missing(text: str, last: Ask | None, products: Mapping[str, Json]) -> tuple[str, list[str]]:
    """The one question that would complete a request, and answers to choose from."""
    if YES.search(text) or NO.search(text):
        if last is not None and not last[0].startswith("propose_"):
            return f"Nothing is waiting for your approval. {UNSURE}", []
        return (
            "Use the buttons on the proposal to approve, change or decline it. "
            "Words in the chat never start anything."
        ), []
    text = plain(text)
    _, loose = read_changes(text)
    if re.search(r"\bclaims?\b", text) and (loose or UP.search(text) or DOWN.search(text)):
        both = [re.sub(r"\bclaims?\b", word, text) for word in ("deaths", "illness")]
        if all(parse_changes(each) and not read_changes(each)[1] for each in both):
            return "Do you mean deaths or illness?", [each.capitalize() for each in both]
        return "Do you mean deaths or illness?", ["Deaths up 10%", "Illness up 10%"]
    family = changes.family(text)
    name = _plural(family or "").capitalize()
    amount = AMOUNT.search(text)
    size = f"{amount['n']}{amount['unit']}" if amount else ""
    if family == "lapse" and "persisten" in text:
        return "Persistency is set through the lapse rates. Which change do you mean?", _sizes(
            family, text, size
        )
    span = RANGE.search(text)
    if family and span and float(span[1]) > 0:  # a new level, which can be reached in two ways
        low, high = float(span[1]), float(span[2])
        way = "up" if high > low else "down"
        points = f"{way} {changes.number(abs(high - low))} percentage points"
        share = f"{way} {changes.number(abs(high / low - 1) * 100)}%"
        options = [points] if family in IN_POINTS else [share, points]
        ask = "I change rates by an amount. Is this the one you mean?"
        return ask, [f"{name} {option}" for option in options]
    more = re.search(r"(\d+(?:\.\d+)?) times (?:more|higher|greater)", text)
    if family and more:
        n = float(more[1])
        return f"Is that {more[1]} times as many, or {n + 1:g} times as many?", [
            f"{name} times {each:g}" for each in (n, n + 1)
        ]
    if family in IN_POINTS and loose and amount and LEVEL.search(text):
        way = "down" if DOWN.search(text) else "up"
        part = float(amount["n"]) / 100 * (-1 if way == "down" else 1)
        return f"Is that {size} of the rate, or {amount['n']} percentage points?", [
            f"{name} times {1 + part:g}",
            f"{name} {way} {amount['n']} percentage points",
        ]
    if family and loose and amount and not (UP.search(text) or DOWN.search(text)):
        if re.search(r"%|percent|half", text) and re.search(SOME_OF, text):
            return (
                "I change how often it happens, not how many people it happens to. "
                "Which change do you mean?"
            ), _sizes(family, text)
        if not LEVEL.search(text):
            return f"Up or down by {size}?", _sizes(family, text, size)
    if family and loose and LEVEL.search(text):
        return f"Do you mean a change of {size}?", _sizes(family, text, size)
    about = r"chang|adjust|shock|stress|flex|what if|what happens|suppose|assume|imagine|\blot\b"
    if (
        family
        and not amount
        and (re.search(about, text) or UP.search(text) or DOWN.search(text) or "demic" in text)
    ):
        return f"By how much should {_plural(family)} change?", _sizes(family, text)
    if amount and not family:
        up = "down" if DOWN.search(text) else "up"
        return "Which assumption should change by that?", [
            f"{each} {up} {size}" for each in ("Deaths", "Lapses", "Expenses")
        ]
    likely = guesses(text, products)
    if likely:
        ask = "Which of these do you mean?" if len(likely) > 1 else "Do you mean this?"
        return ask, likely
    if last and last[0] in RUNS and last[1].get("changes"):
        family = changes.family(last[1]["changes"][0]["assumption"]) or "mortality"
        return f"By how much should {_plural(family)} change?", _sizes(family, text)
    return UNSURE, []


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


def hear(
    text: str,
    products: Mapping[str, Json],
    past: Sequence[Ask] = (),
    names: Mapping[str, Json] | None = None,
    opened: str = "",
) -> Heard:
    """The requests in a message. `past` holds the requests before it in the conversation, the
    latest one last. `opened` is the message before, when it was answered with a question.
    `names` are the runs and books there are: `{"run": id, "book": id, "named_run": bool}`."""
    said, held = _marked(text, names or {}, products)
    if opened and len(said.split()) <= SHORT and not YES.search(said) and not HELP.search(said):
        whole = hear(f"{opened} {text}", products, past, names)
        if whole.asks:
            return whole
    if meant := follow(said, past, products):
        asks = _settled([meant.ask], held, said) if meant.ask else []
        return Heard(asks, question=meant.question, buttons=meant.buttons, back=meant.back)
    last = past[-1] if past else None
    heard = _heard(text, said, products, last)
    heard.asks = leaning(heard.asks, said, past)
    if heard.asks:
        left = left_out(heard.read or said, heard.asks, products, follows=last is not None)
        if left and not heard.read:  # a typing mistake is no unused word
            corrected, words = _corrected(said, products, 0.85)
            again = _asks(COURTESY.sub("", corrected), products, last)
            if again and not left_out(corrected, again, products, follows=last is not None):
                heard, left = Heard(again, note=_read_as(words)), Left()
        if not left and (word := forgotten(said, heard.asks, past)):
            left.words.append(word)
        if left:
            question, buttons = ask_about(left, heard.asks, products, heard.read or said)
            return Heard(question=question, buttons=buttons)
        if left.noted:
            heard.note += f"I did not use {quoted(left.noted)}. "
    heard.asks = _settled(heard.asks, held, said)
    return heard


def held_back(
    text: str,
    asks: list[Ask],
    products: Mapping[str, Json],
    names: Mapping[str, Json],
    past: Sequence[Ask] = (),
    follows: bool = False,
    earlier: str = "",
) -> tuple[Left, str, list[str]] | None:
    """The check of `hear` on requests that a model made of a message: what they leave out, the
    question to the person, and its buttons."""
    said, _ = _marked(text, names, products)
    said = COURTESY.sub("", said) or said
    others = [ask for ask in asks if ask[0] not in SPECS]
    asks = [ask for ask in asks if ask[0] in SPECS]
    if others:  # what one of them holds is not left out by the other
        left = untold(said, others, products)
        if asks and left:
            rest = left_out(said, asks, products, by_model=True, follows=follows).words
            left.words = [words for words in left.words if words in rest]
        if not left:
            return None
        return (
            left,
            f"I did not use {quoted(left.words)}. Say in a few words how it should count, "
            "or leave it out.",
            [f"Leave out {' and '.join(left.words)}"],
        )
    if CLOSING.search(said):
        return Left([said]), f"Nothing was started. {UNSURE}", []
    meant = follow(said, past, products)
    if meant is not None and all(ask[0] == "propose_run" for ask in asks):
        if meant.ask is None:
            return Left([said]), meant.question, meant.buttons
        if meant.ask[0] == "propose_run":
            if agrees(asks, meant.ask):
                return None
            return Left([said]), "Do you mean this?", [in_words(meant.ask, products)]
    left = left_out(said, asks, products, by_model=True, follows=follows)
    if left:  # a typing mistake is no unused word
        left = min(
            left,
            left_out(_corrected(said, products)[0], asks, products, by_model=True, follows=follows),
            key=lambda found: len(found.words),
        )
    if not left and (word := forgotten(said, asks, past)):
        left.words.append(word)
    if not left and drifted(said, asks, past, products):
        before = next(ask for ask in reversed(past) if ask[0] in CHANGING)
        buttons = [in_words(ask, products) for ask in (*asks, before)]
        return Left([said]), "Which of these do you mean?", list(dict.fromkeys(buttons))[:3]
    if not left:
        strange, unsized = added(said, asks, earlier)
        if strange:
            families = [changes.family(str(change["assumption"])) for change in strange]
            what = listed([changes.FAMILIES[f][0].lower() if f else "this" for f in families])
            kept = [
                (tool, given | {"changes": [c for c in given["changes"] if c not in strange]})
                for tool, given in asks
                if tool == "propose_run"
            ]
            buttons = [in_words(ask, products) for ask in (*kept, *asks) if ask[1].get("changes")]
            return (
                Left([said]),
                f"You did not ask to change {what}. Which do you mean?",
                buttons[:3],
            )
        if unsized:
            question, buttons = _missing(said, past[-1] if past else None, products)
            return Left([said]), question, buttons
    return (left, *ask_about(left, asks, products, said)) if left else None


def _read_as(words: Mapping[str, str]) -> str:
    read = ", ".join(f'"{wrong}" as "{meant}"' for wrong, meant in words.items())
    return f"I read {read}. "


def quoted(words: list[str]) -> str:
    return " and ".join(f'"{word}"' for word in words[:4])


def ask_about(
    left: Left, asks: list[Ask], products: Mapping[str, Json], said: str
) -> tuple[str, list[str]]:
    """One question about the words a reading did not use, and requests that would answer it."""
    whole = [in_words(ask, products) for ask in asks]
    held = changes_in(asks)
    options = whole if len(whole) == 1 and not left.mixed else []
    if left.day and not held:
        options = [f"Run the same as last time at {left.day}"]
    if left.way and len(held) == 1 and held[0].get("multiply_by") is not None:
        factor = 2 - held[0]["multiply_by"]
        if factor > 0:  # the same size the other way
            tool, given = asks[0]
            other = given | {"changes": [held[0] | {"multiply_by": round(factor, 10)}]}
            options = [*options, in_words((tool, other), products)]
    sure = []
    for option in options:  # a button is only offered when it is understood in full
        again = _asks(option.lower(), products, None) if option else []
        if again and not left_out(option.lower(), again, products):
            sure.append(option)
    if not sure:
        sure = guesses(affirmed(plain(said)), products) or list(EXAMPLES[:2])
        return f"I did not use {quoted(left.words)}. What would you like instead?", sure
    if left.day and not held:
        return f"What is on screen is not for {left.day}. Do you want a new run for it?", sure
    if len(sure) > 1:
        return f"I am not sure how to read {quoted(left.words)}. Which do you mean?", sure
    return f"I cannot use {quoted(left.words)}. Do you want this without it?", sure


def _heard(typed: str, said: str, products: Mapping[str, Json], last: Ask | None) -> Heard:
    said = COURTESY.sub("", said) or said
    if HELP.search(said):
        return Heard(question=WELCOME, lost=True)
    if YES.search(said):
        return Heard(question=_missing(said, last, products)[0])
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
            return Heard(asks, read=corrected, note=_read_as(words))
    if asks:
        for tool, given in asks:  # a policy's name keeps the letters as they were typed
            if tool == "propose_workbook" and "policies" in given:
                spelled = {word.lower(): word for word in re.findall(r"[\w-]+", typed)}
                given["policies"] = [spelled.get(name, name) for name in given["policies"]]
        return Heard(asks)
    clear = words and (changes.family(corrected) or _measure(corrected))
    question, buttons = _missing(corrected if clear else said, last, products)
    return Heard(question=question, buttons=buttons)
