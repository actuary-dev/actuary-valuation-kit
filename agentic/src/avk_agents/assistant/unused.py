"""Which words of a request its reading left out.

A second look at a request, from the other side: not "what does this sentence mean" but "is each
word that carries meaning found in what the tool was given". It reads only the sentence and the
tool's arguments, so a model's proposal goes through the same check as the parser's.

Words that carry meaning are amounts, directions, products, dates, what a person rules out, the
assumptions they name, and limits such as "smokers". Where one is left, nothing is proposed.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence, Set
from dataclasses import dataclass, field
from typing import Any

from . import changes, repeating
from .cards import WORDS, Json, NotFound
from .language import (
    CHANGING,
    CUES,
    DATE,
    DOWN,
    IN_POINTS,
    LEVEL,
    NICKNAMES,
    NUMBERS,
    PARTED,
    RULED_OUT,
    RUN_ID,
    SEX,
    UP,
    WORDS_OF_SIZE,
    Ask,
    _products,
    changes_in,
    plain,
)

ASKS_FOR_CHANGES = re.compile(
    r"\b(?:stress\w*|shock\w*|sensi\w*|scenarios?|what if|adjust\w*|flex\w*|worst case|best case)\b"
)
ONLY = re.compile(
    r"\b(?:only|just) (?:in|for|on|to|from|during|until|among|within)\b(?: [\w-]+){1,3}"
)
YEARS = re.compile(
    r"(?<!by )(?<!by policy )(?<!per )(?<!over the )\b(?:(?:policy |calendar )?years?|months?)\b"
)
COMPARES = ("explain_movement", "explain_reason", "compare_runs", "largest_policies")
LOOKS_BACK = ("list_runs", "propose_report", *COMPARES)
CLAUSE = re.compile(rf"{PARTED.pattern}|\bif\b|\bwhen\b")
NUMBER = re.compile(r"(?<![\w#.])\d+(?:,\d{3})*(?:\.\d+)?")
UNIT = re.compile(
    r"\s*(?:(?P<points>percentage points?|points?\b|pp\b)|(?P<bps>bps?\b|basis points?)"
    r"|(?P<percent>%|percent\b|per cent\b|pct\b)|(?P<times>x\b|times\b))"
)
BY_TIMES = re.compile(r"(?:\btimes|\bx|×|multipl\w+ by|factor of)\s*$")
POINTS = re.compile(r"[\d.]+ (?:percentage |basis )?(?:points?|pp|bps)\b")
AS_LEVEL = re.compile(r"\b(?:to|at|equals?|=)\s*$")
RANGE = re.compile(
    r"\bfrom (\d+(?:\.\d+)?)\s*(?:%|percent|points?)?\s*to (\d+(?:\.\d+)?)\s*(?:%|percent|points?)?"
)
RELATIVE = re.compile(
    r"\b(?:january|february|april|june|july|august|september|october|november|december)\b"
    r"|\b(?:last|previous|prior|this|next|coming) (?:month|quarter|year|week)(?:'s|s)?(?: end)?\b"
    r"|\byesterday\b|(?<!meeting )\btomorrow\b"
    r"|\b(?:19|20)\d\d\b(?!\s*(?:%|percent|per cent|bps|points?|times|x\b|polic|people))"
    r"|\b(?:month|quarter|year)[- ]end\b"
)
TYPED_AGAIN = re.compile(r"\b(?:\w+ )?as (?:many|much|high)\b.*?\bagain\b|\b\w+ again as \w+")
AGAIN = re.compile(r"\bas (?:many|much|high)\b.*\bagain\b|\bmore again\b")
# Words such as "up" and "more" that say nothing about an assumption here.
NOT_A_WAY = re.compile(
    r"(?<=%) on\b"
    r"|\b(?:break|broken|write|written|set|show|pull) (?:it |this |that )?(?:up|down)\b"
    r"|\bup to\b|\bmore (?:detail\w*|about|information|on)\b|\b(?:tell|show) me more\b"
    r"|\brun-?off\b|\badd(?:ing)? (?:to|up)\b|\bwhich is (?:better|worse)\b"
)
# Ruled out without a loss: everything that is not named stays as it is.
THE_REST = re.compile(
    r"\b(?:leav\w+|keep\w*|hold\w*|with)? ?(?:all |the )?(?:the )?"
    r"(?:rest|everything|others?|all else|else|other \w+)\b.{0,12}"
    r"\b(?:alone|unchanged|as (?:it|they) (?:is|are|was|were)|as is|constant|equal|the same"
    r"|fixed|flat)\b"
    r"|\bnothing else\b|\bno other changes?\b|\bnot only\b|\bwhy (?:not|don't we|\w+n't)\b"
    r"|\b(?:can|could|would|is|are|do|does|did)n't (?:you|we|it|they)\b|\bcan't (?:you|we)\b"
    r"|\bdon't (?:worry|mind)\b|\bnot sure\b|\bno (?:rush|hurry|problem)\b|\bwhether or not\b"
)
# "Without lapses" takes them out of the model; "without changing lapses" does not.
TAKEN_OUT = re.compile(
    r"\b(?:without|no) (?:any |the )?(?!\w*(?:chang|touch|mov|rais|increas|alter))"
)
AS_IT_IS = re.compile(
    r"\b(?:no|without|with no) (?:\w+ )?chang\w+\b(?! (?:to|in|on|of) )|\bunchanged\b"
    r"|\bnothing changed\b"
    r"|\b(?:do not|don't|without) chang\w+ (?:anything|any\w*(?: \w+)?)\b"
)
# What may stand beside an assumption that is ruled out.
BESIDE = re.compile(
    r"\b(?:but|and|do|does|did|should|would|must|please|not|\w+n't|never|without|no|except\w*|for"
    r"|excluding|exclude|apart|from|other|than|rather|instead|of|unless|leav\w+|keep\w*|hold\w*"
    r"|stays?|remains?|held|kept|flat|includ\w*|count\w*|assum\w*|appl\w*|ignor\w+|skip\w*|neither|nor|none|touch\w*|chang\w*|mov\w*|alone|unchanged|as|is|are|they"
    r"|it|same|constant|fixed|rates?|any|the|our|my|to|in|on|at|a|an|this|time|"
    r"assumptions?|either|too|please|where|were|up|down|rais\w*|increas\w*|lower\w*)\b"
)
LIMIT = re.compile(
    r"\b(?:non[- ]?)?smok(?:ers?|ing)\b|\b(?:new|existing) (?:business|policies|customers)\b"
    r"|\b(?:agency|broker|bancassurance|direct|online) (?:channel|business|policies|sales)\b"
    r"|\bchannel \w+|\bpolicies (?:over|above|under|below) \S+"
    r"|\b(?:renewal|acquisition|initial|maintenance|fixed|variable|claims?) (?=expenses?|costs?)"
    r"|\bper[- ]policy (?=expenses?|costs?)|\b(?:elderly|older|younger|old|young|pensioners?)\b"
    r"|\b(?:early|later|final) years?\b|\b(?:short|long)[- ](?:term|run)\b|\b(?:gradual\w*"
    r"|temporar\w*|permanent\w*|(?<!at )once(?! (?:that|it|this) is)|one[- ]off)\b"
    # Not a share of the rates: money, a yearly drift, or the other kind of percentage.
    r"|[$£€₹]|\b(?:per|a|each) policy\b|\b\d+(?:k|m|mn|bn)\b"
    r"|\b(?:each|every|per|a) year\b|\bannually\b|\byear on year\b"
    r"|\brelative\b|\babsolute\b|\bmultiplicative\b|\badditive\b"
    # About a size that is not one number.
    r"|\bbetween \d+|(?<!from )(?<![\d.])\d+(?:\.\d+)?%? (?:to|-|or) \d+(?:\.\d+)?%"
    r"|\bat (?:least|most)\b|\bmore than\b"
    r"|\bless than\b|\bup to \d+|\bmax\w*\b|\bmin(?:imum)?\b|\bcap(?:ped)?\b"
    # Against, or on top of, something the reading does not know.
    r"|\bthe other way\b|\bopposite\b|\brevers\w+|\bvice versa\b|\banother\b|\bfurther\b"
    r"|\bon top\b|\bback (?:up|down|to)\b|\bper (?:mille|thousand|1000)\b|‰"
    r"|\bannuit\w+|\bendowments?\b|\bwhole (?:of )?life\b|\bpensions?\b|\briders?\b"
)
SMALL = set(
    "onward onwards least terms term "
    "a about above actual actually affect affects after afternoon afterwards again all alone "
    "along alright also amount an and any anyone anything apiece applied apply applying are "
    "as asap assume assumed assuming assumption assumptions at away back bad base "
    "basically basis be been before being best better between big bit book books boss both bps "
    "business but by calculate can case cases change changes check cheers clients colleague "
    "combined company compare compared compares comparing comparison compute consequence "
    "consequences could curious current currently customer customers detail did "
    "different do does doing done each effect effects either else end engine enough entire even "
    "evening every everybody everyone everyone's everything exactly existing expect expected fact "
    "factor far few figure figures first follow following for force fresh from full "
    "further general get give go going good great group had happen happens has have having head "
    "hello help her here hi his hit how however hurt hurts i i'd i'll idea if imagine impact "
    "impacts in input inputs instead interested into is it it's its itself jointly "
    "just keep kind kindly know last latest leave leaves leaving left let let's level levels "
    "liabilities like line little lives ll long long-term look looking looks lot love make many "
    "march matter matters may maybe me mean members might mind model moment month more morning "
    "most move moved much my myself near need new next no normal not nothing now number "
    "numbers of off ok okay on once one only open or order other our out outcome over "
    "overall own parallel part parts pct people per percent percentage perform perhaps place plan "
    "plain simple risk english finally lastly "
    "please pls point policies policy policyholders portfolio possible prepare present previous "
    "produce product products project purposes put quarter quick quickly rate rates rather re "
    "really reason relative required rerun respect respectively result results return returns "
    "revalue right run running runs same save saves say scale scaled scenario see seem sees sensi "
    "sensis sensitive sensitivities sensitivity set sets setting shift shifted shock "
    "shocked shocks should show shows side simple simply simultaneously single size so some "
    "somebody someone something soon standard start still straight stressed stresses such suppose "
    "supposing sure take team tell telling tells term test than thanks that that's the their them "
    "then there there's these they thing things think this those through thx time times to today "
    "today's together too tool total try trying turn two under until up us use using usual "
    "valuation value values very view want was way we we'd we'll week well were what what's when "
    "where whether which while who whole why will with within without wonder wondering words work "
    "world worry worse would year years yes yet you you'd your".split()
)
# Words of one tool that say nothing against another.
SHARED = set(
    "age aged ages already behind bring brings build builds built curve curves explain file files "
    "come comes future "
    "gone investment movement movements since stress stresses stressed summarise summarize "
    "table tables walk walks".split()
)
TOOL_WORDS = {
    tool: {
        word
        for name, _, _, pattern in CUES
        if name == tool
        for word in re.findall(r"[a-z]{3,}", re.sub(r"\\[a-zA-Z]", " ", pattern))
    }
    for tool in {cue[0] for cue in CUES}
}
TOOL_WORDS["propose_report"].add("name")  # "and name the policies"
TOOL_WORDS["explain_reason"] = TOOL_WORDS["explain_movement"]


SOURCES = (
    *changes.ALIASES.values(),
    *(pattern for pattern, _ in WORDS),
    UP.pattern,
    DOWN.pattern,
    SEX.pattern,
    *(words.pattern for words, _ in WORDS_OF_SIZE),
)
FRACTION = re.compile(
    r"(?<!last )(?<!this )(?<!next )(?<!per )\b(?:thirds?|fifths?|tenths?)\b(?! part)"
)


UNTOUCHED = re.compile(
    r"\bleav\w+ .*\b(?:alone|unchanged|as (?:it|they) (?:is|are))\b|\b(?:chang|touch)\w*"
)


@dataclass
class Left:
    """Words with a meaning that the reading does not hold."""

    words: list[str] = field(default_factory=list)  # nothing may be proposed while one is left
    noted: list[str] = field(default_factory=list)  # said beside the answer
    way: bool = False  # what is left is a direction against the change
    mixed: bool = False  # a second change is left, so the first may have its size
    day: str = ""  # a date that is left

    def __bool__(self) -> bool:
        return bool(self.words)


def _near(a: float | None, b: float) -> bool:
    return a is not None and math.isclose(a, b, abs_tol=5e-5)


def _up(change: Json) -> bool:
    factor = change.get("multiply_by")
    return factor > 1 if factor is not None else (change.get("add") or 0) > 0


def families(text: str) -> Set[str]:
    """The assumptions a text names: a set that keeps the order of `ALIASES`."""
    return {name: 0 for name, words in changes.ALIASES.items() if re.search(words, text)}.keys()


def _numbers(said: str) -> Iterator[tuple[re.Match[str], float, str, str]]:
    """Each number: its place, its value, the kind of its unit, and both as they are written."""
    for match in NUMBER.finditer(said):
        unit = UNIT.match(said, match.end())
        kind = (unit.lastgroup or "") if unit else ""
        yield match, float(match[0].replace(",", "")), kind, match[0] + (unit[0] if unit else "")


def _meant(change: Json) -> str:
    """The assumption a change is about, also when it names a table."""
    name = str(change.get("assumption") or "")
    return changes.family(name.replace("_", " ")) or name


def _holds(args: Json) -> set[float]:
    """The whole numbers a tool was given, other than the size of a change."""
    found: set[float] = set()

    def look(key: str, value: Any) -> None:
        if isinstance(value, Mapping):
            for name, held in value.items():
                look(name, held)
        elif isinstance(value, list | tuple):
            for held in value:
                look(key, held)
        elif isinstance(value, bool) or value is None or key in ("multiply_by", "add"):
            return
        elif isinstance(value, int | float):
            found.add(float(value))
            if key.endswith("_age"):  # "over 60" starts at 61
                found.add(float(value) + (1 if key == "to_age" else -1))
        else:
            found.update(float(n) for n in re.findall(r"\d+", str(value)))

    look("", args)
    return found


def _sized(said: str, at: re.Match[str], given: Sequence[Json]) -> bool:
    """Whether a change has the size, and the kind of size, that a number in the sentence says."""
    value = float(at[0].replace(",", ""))
    before, after = said[: at.start()], said[at.end() :]
    unit = UNIT.match(after)
    kind = unit.lastgroup if unit else ""
    rest = after[unit.end() :] if unit else after
    if BY_TIMES.search(before):
        kind = "times"
    if kind == "times" and re.match(r"\s+(?:more|higher|greater|less|lower|fewer)\b", rest):
        return False  # "three times more" is read as three or as four times
    here = _around(said, at.start())
    level = AS_LEVEL.search(before) is not None or (
        LEVEL.match(said, at.start()) is not None
        and kind == "percent"
        and not (UP.search(here) or DOWN.search(here))  # "cut 10% of expenses"
    )
    for change in given:
        factor, add = change.get("multiply_by"), change.get("add")
        if kind == "times":
            right = _near(factor, value)
        elif kind == "bps":
            right = add is not None and _near(abs(add), value / 1e4)
        elif kind == "points":
            right = add is not None and _near(abs(add), value / 100)
        elif level:
            right = _near(factor, value / 100) or (not kind and _near(factor, value))
        else:
            points = _meant(change) in IN_POINTS
            right = (
                _near(factor, 1 + value / 100)
                or _near(factor, 1 - value / 100)
                or (points and add is not None and _near(abs(add), value / 100))
            )
        if right:
            return True
    return False


def _amounts(said: str, given: list[Json], held: set[float]) -> Iterator[str]:
    """Numbers that are neither the size of a change nor another argument."""
    for match in RANGE.finditer(said):  # "from 10% to 15%"
        first, last = float(match[1]), float(match[2])
        if any(
            _near(change.get("multiply_by"), last / first if first else 0)
            or _near(change.get("add"), (last - first) / 100)
            for change in given
        ):
            said = said.replace(match[0], " " * len(match[0]))
    for match, value, kind, written in _numbers(said):
        if not kind and value in held:
            continue
        clause = _around(said, match.start())
        named = families(clause)
        near = [change for change in given if not named or _meant(change) in named]
        if not _sized(said, match, near):
            yield written.strip()
    for words, factor in WORDS_OF_SIZE:
        size = words.search(said)
        if size and not any(_near(change.get("multiply_by"), factor) for change in given):
            yield size[0]
    again = AGAIN.search(said)
    if again:
        yield again[0]


def _around(said: str, spot: int) -> str:
    """The part of the sentence that a place is in."""
    start = max((m.end() for m in CLAUSE.finditer(said) if m.end() <= spot), default=0)
    end = min((m.start() for m in CLAUSE.finditer(said) if m.start() >= spot), default=len(said))
    return said[start:end]


def _ways(said: str, given: list[Json]) -> Iterator[str]:
    """Direction words that no change follows."""
    said = NOT_A_WAY.sub(" ", said)
    for part in CLAUSE.split(said):
        named = families(part)
        if "persisten" in part or not (named or NUMBER.search(part)):
            continue
        near = [change for change in given if not named or _meant(change) in named] or given
        for words, up in ((UP, True), (DOWN, False)):
            for match in words.finditer(part):
                if not any(_up(change) == up for change in near):
                    yield match[0]


def _dates(said: str, asks: Sequence[Ask]) -> Iterator[tuple[str, bool]]:
    """Dates that no tool was given, and whether it is enough to say so."""
    days = [str(given["date"]) for tool, given in asks if given.get("date")]
    repeats = any(tool == "propose_repeat" for tool, _ in asks)
    back = all(tool in LOOKS_BACK for tool, _ in asks)
    starts = any(tool.startswith("propose_") for tool, _ in asks)
    for match in DATE.finditer(said):
        try:
            meant = repeating.valuation_date(match[0], "2025-12-31")
            same = [repeating.valuation_date(day, "2025-12-31") for day in days]
        except NotFound:
            continue  # the tool refuses a date that does not exist
        dated = re.search(r"\d{4}", match[0]) is not None
        if not any(
            day and meant and day[0 if dated else 4 :] == meant[0 if dated else 4 :] for day in same
        ):
            yield match[0], back
    for match in RELATIVE.finditer(DATE.sub(" ", said)):
        if match[0].startswith("this month") and all(tool in LOOKS_BACK for tool, _ in asks):
            continue  # the latest run is what these tools read
        if re.match(r"(?:last|previous|prior) month", match[0]) and all(
            tool in COMPARES for tool, _ in asks
        ):
            continue  # and they compare it with the run before
        if not repeats:  # "this year" is what a result on screen is about
            now = not starts and match[0].startswith(("this", "coming"))
            yield match[0], back or now


def _ruled_out(
    said: str,
    asks: Sequence[Ask],
    given: list[Json],
    codes: set[str],
    products: Mapping[str, Json],
) -> Iterator[str]:
    """What the person rules out and the reading does not honour."""
    used = {_meant(change) for change in given}
    tools = {tool for tool, _ in asks}
    for match in RULED_OUT.finditer(said):
        words = match[0].strip()
        if re.fullmatch(
            r"without (?:the )?guarantee|"
            r"(?:leave out|omit|skip|exclude) (?:the )?deterministic reserve",
            words,
        ) and any(
            tool == "explain_term" and words in str(args.get("term") or "") for tool, args in asks
        ):
            continue
        if "propose_demo" in tools and re.search(r"\b(?:data|polic|book|portfolio|file)", words):
            continue
        if "propose_report" in tools and re.search(r"\bpolic(?:y|ies)\b", words):
            if any(args.get("policies") for tool, args in asks if tool == "propose_report"):
                yield words
            continue
        others = {code for code in _products(words, products) if code != "all"}
        if others and codes and not others & codes and not families(words):
            continue  # "for unit linked, not term"
        named, rest = families(words), words
        if not given and UNTOUCHED.search(words):
            continue  # "leave expenses alone", and nothing is changed
        against = [up for way, up in ((UP, True), (DOWN, False)) if way.search(words)]
        if given and against and not named and not NUMBER.search(words):
            if all(_up(change) not in against for change in given):
                continue  # "not going down, going up 6%"
        for family in named:
            rest = re.sub(changes.ALIASES[family], " ", rest)
        if named and not named & used:  # "not 5% more expenses"
            rest = DOWN.sub(
                " ", UP.sub(" ", re.sub(rf"{NUMBER.pattern}(?:{UNIT.pattern})?", " ", rest))
            )
        elif re.search(r"\b(?:later|other|earlier|remaining) (?:years?|ages?)\b", rest) and any(
            {"from_year", "to_year", "from_age", "to_age"} & change.keys() for change in given
        ):
            continue  # what a limited change leaves as it is
        amount = NUMBER.search(rest)
        if amount and given and not named and not _sized(rest, amount, given):  # "not 10% but 20%"
            rest = re.sub(rf"{NUMBER.pattern}(?:{UNIT.pattern})?", " ", rest)
            named = {""}
        beside = re.sub(r"[^a-z0-9]+|\b[a-z]\b|\bies\b", "", BESIDE.sub(" ", rest))
        gone = given == [] or TAKEN_OUT.match(re.sub(r"^(?:but|and|with) ", "", words)) is not None
        if gone and "change" in words:
            gone = False
        if not named or named & used or gone or len(beside) > 2:
            yield words


def _limits(said: str, given: list[Json]) -> Iterator[str]:
    """Parts of the book or the term that no change is limited to."""
    for match in LIMIT.finditer(said):
        yield match[0].strip()
    if (
        given
        and re.search(r"\bagain\b", said)
        and not re.search(
            r"\b(?:run|value|try|do|rerun|revalue|repeat|start|show|calculate|go)\b.*\bagain\b",
            said,
        )
    ):
        yield "again"
    ranged = {key for change in given for key, value in change.items() if value is not None}
    sex = SEX.search(said)
    if sex and "column" not in ranged:
        yield sex[0]
    if re.search(r"\bage[ds]?\b", said) and not {"from_age", "to_age"} & ranged:
        yield "age"
    if (years := YEARS.search(said)) and not {"from_year", "to_year"} & ranged:
        yield years[0]
    if (only := ONLY.search(said)) and not ranged - {"assumption", "multiply_by", "add"}:
        yield only[0]


def _unnamed(said: str, codes: set[str], products: Mapping[str, Json]) -> str:
    """The sentence without the names of the products that the reading holds."""
    for code in codes & products.keys():
        names = [name for name, known in NICKNAMES.items() if known == code]
        for name in (str(products[code]["label"]).lower(), *names):
            said = said.replace(name, " ")
    return said


def _strange(said: str, tools: set[str], by_model: bool) -> Iterator[str]:
    """Words that are not of the tools in use: they may ask for something else.

    Before a change or an invented book is proposed, that is every word nobody here knows, so
    that no other product is offered for one that is not here. For the other tools it is
    the words of another tool, such as "report" in what was read as a repeat. A model understands
    more words than the parser, so of its readings only the words that may limit a change, as in
    "for the reinsured policies", are asked about."""
    changing = bool(tools & set(CHANGING))
    strict = changing or "propose_demo" in tools
    if (by_model and not strict) or "open_screen" in tools:
        return
    own = SMALL | SHARED
    for tool in {*tools, *(CHANGING if changing else ())}:
        own |= TOOL_WORDS.get(tool, set())
    others = set().union(*(words for tool, words in TOOL_WORDS.items() if tool not in tools))
    for named in (*changes.ALIASES.values(), *(pattern for pattern, _ in WORDS)):
        said = re.sub(named, " # ", said)  # "stock market" is one name of two words
    limits = r"\b(?:for|in|among|within|across|outside|during) (?:the |our |all |only )*"
    for word in re.findall(rf"{limits if by_model else ''}(?<![\w#%])([a-z][a-z'-]+)", said):
        if not _known(word, own) and (strict or _of(word, others)):
            yield word


def _of(word: str, known: set[str]) -> bool:
    word = word.strip("'").removesuffix("'s")
    stems = {word, *(word.removesuffix(end) for end in ("s", "es", "ed", "ing", "d", "ly", "er"))}
    return bool(stems & known) or any(len(k) > 4 and word.startswith(k) for k in known)


def _known(word: str, own: set[str]) -> bool:
    return len(word) < 3 or _of(word, own) or any(re.search(known, word) for known in SOURCES)


def _undirected(said: str) -> Iterator[str]:
    """Sizes in a sentence that does not say up or down: "a 10% change in lapses"."""
    if UP.search(said) or DOWN.search(said) or RANGE.search(said):
        return
    for match, _, kind, written in _numbers(said):
        before = said[: match.start()]
        if (
            kind in ("percent", "points", "bps")
            and not re.search(r"[-+]\s*$", before)
            and not (
                kind == "percent" and (AS_LEVEL.search(before) or LEVEL.match(said, match.start()))
            )
        ):
            yield written


def changes_nothing(asks: Sequence[Ask]) -> bool:
    return not any(tool.startswith("propose_") or tool in LOOKS_BACK for tool, _ in asks)


def left_out(
    text: str,
    asks: Sequence[Ask],
    products: Mapping[str, Json],
    *,
    by_model: bool = False,
    follows: bool = False,
) -> Left:
    """What a reading of a request does not use. Names of runs and books are set aside before.

    `follows` is true where an earlier message may have said what this one leaves open."""
    said = plain(text)
    said = RUN_ID.sub(
        " ", re.sub(r"\b(?:book|file)#\d+|\bifrs[- ]?17\b|\bsolvency (?:2|ii)\b", " ", said)
    )
    given = changes_in(asks)
    back = any(tool in LOOKS_BACK for tool, _ in asks)
    changing = any(tool in CHANGING for tool, _ in asks)
    starts = any(tool.startswith("propose_") for tool, _ in asks)
    left = Left()

    said = re.sub(
        r"^(?:no|nope|nah|not that)\b(?:,| (?=(?:make|it|try|i|that)\b))",
        "",
        THE_REST.sub(" ", said),
    )
    if not given or not changing:
        said = AS_IT_IS.sub(" ", said)
    elif as_is := AS_IT_IS.search(said):
        left.words.append(as_is[0])
        said = AS_IT_IS.sub(" ", said)

    codes = {str(args["product"]) for _, args in asks if args.get("product")}
    codes |= {str(code) for _, args in asks for code in args.get("products") or ()}
    codes = {code.upper().replace(" ", "_") for code in codes}
    ruled = list(_ruled_out(said, asks, given, codes, products))
    for words in ruled:  # "don't run anything, just compare" is honoured by comparing
        about = re.search(r"\b(?:run|new|chang\w*|touch\w*|start\w*)\b", words)
        (left.noted if about and not starts else left.words).append(words)
    said = RULED_OUT.sub(" , ", said)

    for words, enough in _dates(said, asks):
        (left.noted if enough else left.words).append(words)
        if not enough and DATE.search(words):
            left.day = words
    said = RELATIVE.sub(" ", DATE.sub(" ", said))

    named = [code for code in _products(said, products) if code != "all"]
    takes = any("product" in args or tool in CHANGING for tool, args in asks)
    if "ALL" not in codes:
        if "all" in _products(said, products) and changing:
            left.words.append("all products")
        missed = [str(products[code]["label"]) for code in named if code not in codes]
        (left.words if takes or not back else left.noted).extend(missed)

    if back:
        said = re.sub(
            r"\b(?:last |latest |previous )?2\b(?: (?:\w+ )?(?:runs|valuations|sets)\b)?", " ", said
        )
    elif len(given) != 2 and (both := re.search(r"\bboth\b(?! (?:ways|directions)\b)", said)):
        left.words.append(both[0])
    held = {number for _, args in asks for number in _holds(args)}
    amounts = list(dict.fromkeys(_amounts(said, given, held)))
    asks_for_change = bool(families(said)) and bool(UP.search(said) or DOWN.search(said))
    (left.words if starts or asks_for_change else left.noted).extend(amounts)
    left.words += [match[0] for match in FRACTION.finditer(said)]
    if any(tool == "describe_run" for tool, _ in asks):
        left.words += re.findall(r"\b(?:when|where)\b", said)
    if (runs := re.search(r"\b2 (?:\w+ )?runs\b", said)) and changes_nothing(asks):
        left.words.append(runs[0])  # what is shown is of one run

    if changing:
        # Expenses mix amounts and shares, so points on them have no meaning.
        if any(_meant(change) == "expense" and change.get("add") is not None for change in given):
            left.words.append(next((m[0] for m in POINTS.finditer(said)), "points"))
        ways = list(dict.fromkeys(_ways(said, given)))
        if given and not ways and not follows:
            ways = list(_undirected(said))
        left.way = bool(ways) and not left.words
        left.words += ways
        measure = " ".join(str(args.get("measure") or "") for _, args in asks).lower()
        spoken = said.replace(measure, " ") if measure.strip() else said
        used = {_meant(change) for change in given}
        others = sorted(families(spoken) - used)
        left.mixed = bool(others) and bool(amounts or ways)
        for family in others:
            found = re.search(changes.ALIASES[family], spoken)
            assert found is not None
            left.words.append(re.search(r"^\w*", spoken[found.start() :])[0] or family)  # type: ignore[index]
        if not given and (asked := ASKS_FOR_CHANGES.search(said)):
            if any(tool == "propose_run" for tool, _ in asks):
                left.words.append(asked[0])
        left.words += _limits(_unnamed(said, codes, products), given)
    left.words += _strange(_unnamed(said, codes, products), {tool for tool, _ in asks}, by_model)

    left.words = [  # "only in year 1" says "1" and "year" as well
        words
        for words in left.words
        if not any(
            re.search(rf"\b{re.escape(words)}\b", more) for more in left.words if more != words
        )
    ]
    left.words = [_as_typed(words, text) for words in dict.fromkeys(left.words)]
    left.noted = [_as_typed(words, text) for words in left.noted]
    left.noted = [words for words in dict.fromkeys(left.noted) if words not in left.words]
    return left


def added(text: str, asks: Sequence[Ask], earlier: str) -> tuple[list[Json], list[Json]]:
    """Changes in a model's run that nobody asked for: on an assumption that was not named, and
    of a size that was not given. `earlier` is what was said in the conversation before."""
    said, before = plain(text), plain(earlier)
    named = families(said)
    known = named or families(before)
    figures = {value for _, value, *_ in _numbers(f"{said} ; {before}")}
    in_words = SIZE_IN_WORDS.search(said) or SIZE_IN_WORDS.search(before)
    strange, unsized = [], []
    for tool, args in asks:
        for change in args.get("changes") or () if tool == "propose_run" else ():
            factor, points = change.get("multiply_by"), change.get("add")
            sizes = (
                [float(factor), float(factor) * 100, abs(float(factor) - 1) * 100]
                if factor is not None
                else [abs(float(points or 0)) * scale for scale in (1, 100, 10_000)]
            )
            if known and _meant(change) not in known:  # a model may know words that we do not
                strange.append(change)
            elif not in_words and not any(_near(size, n) for size in sizes for n in figures):
                unsized.append(change)
    return strange, unsized


SIZE_IN_WORDS = re.compile(r"\b(?:doubl\w*|twice|tripl\w*|trebl\w*|hal(?:f|v\w+)|quarter|third)\b")
LEAVE_IT = re.compile(r"^(?:please )?(?:leave|take) out\b|^(?:drop|omit|ignore|skip)\b")
ONE_PART = re.compile(
    r"\b(?:non[- ]?)?smokers?\b|\bage[ds]?\b|\b(?:renewal|initial|claims?) (?=expenses?)"
)
METHOD = re.compile(r"\b(?:gross|net)\b")
WORD = re.compile(r"[a-z0-9.]+")


def untold(text: str, asks: Sequence[Ask], products: Mapping[str, Json]) -> Left:
    """The same look at a tool that takes a brief in words, or settings by name, not changes.

    What the person said must be in the brief, or in the setting of that name: 20 in
    `mortality_margin` for "20% on deaths"."""
    said = THE_REST.sub(" ", plain(text))
    briefs = plain(" ; ".join(str(args["brief"]) for _, args in asks if args.get("brief")))
    settings = {
        name: value
        for _, args in asks
        for name, value in args.items()
        if name not in ("brief", "build")
    }
    shown = f"{briefs} ; {plain(' ; '.join(v for v in settings.values() if isinstance(v, str)))}"
    left = Left()

    def of(family: str) -> list[Any]:
        found = []
        for name, value in settings.items():
            about = families(name.replace("_", " "))
            if family in (about & {"inflation"} or about):  # expense_inflation is inflation
                found.append(value)
        return found

    def sizes(values: Iterable[Any]) -> set[float]:
        return {
            abs(float(value))
            for value in values
            if isinstance(value, int | float) and not isinstance(value, bool)
        }

    told = {value for _, value, *_ in _numbers(briefs)}
    if LEAVE_IT.search(said):  # the answer to the question below
        for family in families(said):
            left.words += [family for value in of(family) if value]
        return left

    negated = " ".join(match[0] for match in RULED_OUT.finditer(briefs))
    for match in RULED_OUT.finditer(said):
        named = families(match[0])
        if named and settings and not any(value for family in named for value in of(family)):
            continue
        content = {word for word in WORD.findall(BESIDE.sub(" ", match[0])) if len(word) > 1}
        if "floor" in settings and settings["floor"] != "none":
            content -= {"below", "negative", "zero"}
        if not content <= set(WORD.findall(negated)):
            left.words.append(match[0].strip())
    said = RULED_OUT.sub(" , ", said)

    for part in CLAUSE.split(NOT_A_WAY.sub(" ", said)):
        named = families(part)
        for family in named:
            values = of(family)
            if family not in families(briefs) and not any(v is not None for v in values):
                found = re.search(changes.ALIASES[family], part)
                left.words.append(found[0].strip() if found else family)
            for words, sign in ((UP, 1), (DOWN, -1)):
                signed = [value for value in values if isinstance(value, float) and value]
                if (way := words.search(part)) and signed and all(v * sign < 0 for v in signed):
                    left.words.append(way[0])
        # "20% on deaths" must be the margin on deaths, not one on expenses.
        held = told | sizes(of(*named) if len(named) == 1 else settings.values())
        for _, value, kind, written in _numbers(part):
            if (
                value in held
                or (kind in ("times", "") and any(_near(abs(value - 1) * 100, n) for n in held))
                or (kind == "bps" and value / 100 in held)
            ):
                continue
            left.words.append(written.strip())
    left.words += [match[0] for match in DATE.finditer(said) if match[0] not in briefs]
    if briefs:
        for words in (UP, DOWN):
            way = words.search(NOT_A_WAY.sub(" ", said))
            if way and not words.search(briefs):
                left.words.append(way[0])
    for pattern in (ONE_PART, SEX, METHOD, FRACTION):
        left.words += [m[0] for m in pattern.finditer(said) if m[0] not in shown]
    codes = {str(value).upper() for value in settings.values()} | set(_products(briefs, products))
    left.words += [
        str(products[code]["label"])
        for code in _products(said, products)
        if code != "all" and code not in codes
    ]
    left.words = [_as_typed(words, text) for words in dict.fromkeys(left.words)]
    return left


def _as_typed(words: str, text: str) -> str:
    """The person's own words for a number that was read in digits."""
    text = text.lower()
    if words in text:
        return words
    if again := TYPED_AGAIN.search(text):
        return again[0]
    for name, digits in NUMBERS.items():
        spelled = re.sub(rf"\b{digits}\b", name, words)
        if spelled in text:
            return spelled
    return words


def _change(change: Json) -> str:
    """One change in words that are read back as the same change."""
    name = str(change["assumption"])
    label = {"mortality": "Deaths", "morbidity": "Illness"}.get(name) or (
        changes.FAMILIES[name][0] if name in changes.FAMILIES else name
    )
    if change.get("multiply_by") is not None:
        factor = float(change["multiply_by"])
        size = f"{'up' if factor > 1 else 'down'} {changes.number(abs(factor - 1) * 100)}%"
    else:
        add = float(change.get("add") or 0)
        points = changes.number(abs(add) * 100)
        size = f"{'up' if add > 0 else 'down'} {points} percentage points"
    low, high = change.get("from_age"), change.get("to_age")
    text = f"{label} {size}"
    if change.get("column"):
        text += f" for {str(change['column']).lower()}"
    if low is not None or high is not None:
        text += f" for ages {low or 0} to {high or 120}"
    first, last = change.get("from_year"), change.get("to_year")
    if first is not None and last is not None:
        text += f" in policy years {first} to {last}"
    elif first is not None:
        text += f" from policy year {first}"
    return text


def in_words(ask: Ask, products: Mapping[str, Json]) -> str:
    """A reading as a plain request, for a button. Empty when there are no such words."""
    tool, args = ask
    if tool not in CHANGING:
        return ""
    held = args.get("changes") or []
    names = [args["product"]] if args.get("product") else list(args.get("products") or [])
    labels = [str(products[code]["label"]).lower() for code in names if code in products]
    whose = f" for {' and '.join(labels)}" if labels else ""
    measure = f" on {args['measure']}" if args.get("measure") else ""
    if not held:
        plainly = f"Value {labels[0] if labels else 'it'} with no changes"
        return plainly if tool == "propose_run" else ""
    said = " and ".join(_change(change) for change in held)
    lead = {"propose_run": "", "propose_impacts": "Impact of "}.get(tool, "Separately: ")
    said = f"{lead}{said if not lead else said[0].lower() + said[1:]}{whose}{measure}"
    return said[0].upper() + said[1:].lower()
