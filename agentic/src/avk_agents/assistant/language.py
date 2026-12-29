"""Requests in plain English, understood without a model.

The parser covers what people ask most: a run, a run with changed assumptions, sensitivities,
comparisons, what moved, the policies behind it, and looking things up. Words point to tools with
a weight (`CUES`). Where none is sure, `guesses` gives the likely ones, so that the assistant can
ask instead of guessing.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from . import changes, reserves
from .cards import WORDS, Json

Ask = tuple[str, Json]  # a tool and its arguments

EXAMPLES = (
    "Run term with 15% more deaths",
    "Compare the last two runs",
    "What moved?",
    "Try the standard sensitivities",
    "Which policies changed most?",
)
NICKNAMES = {
    "ulip": "UNIT_LINKED",
    "unit linked": "UNIT_LINKED",
    "with profits": "PARTICIPATING",
    "critical illness": "CRITICAL_ILLNESS_RIDER",
    "accidental death": "ACCIDENTAL_DEATH_RIDER",
    "non par": "NONPAR_SAVINGS",
    "savings": "NONPAR_SAVINGS",
    "annuity": "IMMEDIATE_ANNUITY",
    "annuities": "IMMEDIATE_ANNUITY",
    "united states term": "US_TERM",
    "united states level term": "US_TERM",
    "us level term": "US_TERM",
    "united states whole life": "US_WHOLE_LIFE",
    "myga": "US_FIXED_ANNUITY",
    "multi year guaranteed annuity": "US_FIXED_ANNUITY",
    **{
        f"{country} {name}": code
        for country in ("us", "american", "united states")
        for name, code in (
            ("universal life", "US_UNIVERSAL_LIFE"),
            ("fixed annuity", "US_FIXED_ANNUITY"),
            ("income annuity", "US_INCOME_ANNUITY"),
            ("spia", "US_INCOME_ANNUITY"),
            ("single premium immediate annuity", "US_INCOME_ANNUITY"),
        )
    },
}
AMOUNT = re.compile(
    r"(?P<sign>[+-])?\s*(?P<n>\d+(?:\.\d+)?)\s*"
    r"(?P<unit>%|percentage points?|percent|per cent|pct|points?|pp\b|bps?\b|basis points?)"
)
TIMES = re.compile(
    r"(?:\btimes|\bx|×|multipl\w+ by|factor of)\s*(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*(?:x\b|times)"
)
WORDS_OF_SIZE = (
    (re.compile(r"\b(?:doubl\w*|twice)\b"), 2.0),
    (re.compile(r"\b(?:tripl\w*|treb\w*)\b"), 3.0),
    (re.compile(r"\bhal(?:f|v\w+)\b"), 0.5),
)
IN_POINTS = ("interest", "inflation")  # rates that people change by points, not by a share
# "+10" and "up 10": without a unit it is a percentage, except for interest and inflation.
BARE = re.compile(
    r"(?:(?<![\w.])(?P<sign>[+-])|\b(?:up|down)(?: by)? )(?P<n>\d+(?:\.\d+)?)(?![\w.%-])"
)
# "to 90% of current", "at 110%": the new level, not the change.
SOME_OF = (
    r" (?:policyholders|customers|people|clients|members|lives|policies|men|women|them|us|business"
    r"|book|portfolio)\b"
)
LEVEL = re.compile(
    r"\b(?:to|at|equals?|=)\s+(\d+(?:\.\d+)?)\s*(?:%|percent|per cent|pct)"
    r"|(\d+(?:\.\d+)?)\s*(?:%|percent|per cent|pct) of\b"
    rf"(?!(?: (?:the|our|all|my|these|those))*{SOME_OF})"
)
DOWN = re.compile(
    r"\b(down|lower\w*|less|fewer|decreas\w*|reduc\w*|cut\w*|drop\w*|fall\w*|fell|minus|smaller|off"
    r"|lighter|lighten\w*|cheaper|better|improv\w*|declin\w*|slower|saving|save[sd]?)\b"
)
UP = re.compile(
    r"\b(?:up|higher|more|increas\w*|rais\w*|ris(?:e|es|ing)|plus|heavier|worse\w*|dearer|bump\w*"
    r"|grow\w*|jump\w*|climb\w*|faster|extra|add\w*|go(?:es)? up)\b|\+|(?<=%) on\b"
)
BOTH = re.compile(r"up and down|down and up|both ways|plus (?:or|and) minus|\+/-|±|either way")
AGES = re.compile(
    r"\b(?:age[ds]?|people|lives|policyholders)?\s*(?:between|from|age[ds]?)\s+(\d{1,3})\s*(?:to"
    r"|and|-|–)\s*(\d{1,3})(?!\d)(?!\s*(?:%|percent|points?))"
)
AGE_SIDE = re.compile(
    r"\b(?:age[ds]?\s+)?(over|above|older than|under|below|younger than)"
    r"\s+(?:age\s+)?(\d{1,3})\b(?!\s*%)"
)
# "ages 60+", "60 and over", "aged 40 or younger": the age itself is included.
AGE_OPEN = re.compile(
    r"\bage[ds]?\s+(\d{1,3})\s*(?:\+|plus\b|onwards?\b|upwards?\b)"
    r"|\b(?:age[ds]?\s+)?(\d{1,3})\s+(?:and|or)\s+(over|above|older|upwards?|under|below|younger)\b"
)
ONE_AGE = re.compile(r"\bage[ds]?\s+(\d{1,3})\b")
YEARS = re.compile(r"\b(?:policy\s+)?years?\s+(\d{1,2})\s*(?:to|and|-|–)\s*(\d{1,2})\b")
FIRST_YEARS = re.compile(r"\bfirst\s+(\d{1,2})?\s*(?:policy\s+)?years?\b")
FROM_YEAR = re.compile(r"\b(?:from|after)\s+(?:policy\s+)?year\s+(\d{1,2})\b")
ONE_YEAR = re.compile(r"\b(?:policy\s+)?year\s+(\d{1,2})\b")
NUMBERS = {
    word: str(n)
    for n, word in enumerate(
        "two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
        "sixteen seventeen eighteen nineteen twenty".split(),
        2,
    )
} | {"thirty": "30", "forty": "40", "fifty": "50", "sixty": "60", "seventy": "70"}
PARTS = {"half": "50", "third": "33.3333", "quarter": "25", "fifth": "20", "tenth": "10"}
_PART = "|".join(PARTS)
AGAIN = re.compile(
    rf"\b(?:by |up )?(?:(?:an? |one )?(?:({_PART})) )?as (?:many|much|high)((?: \w+){{0,2}})"
    r" again\b"
    rf"|\b(?:by |up )?({_PART}) again as (?:many|much|high)\b"
)
# What a person rules out: "but not lapses", "leave expenses alone", "except for women".
_END = (
    r"(?=$|[,;:]|\.(?!\d)|\bbut\b|\bjust\b"
    r"|\band (?:then |also )?(?:raise|increase|lower|reduce|cut|run|show|value|deaths?|mortality"
    r"|lapses?|expenses?|interest|\d))"
)
_SAME = r"(?:the same|unchanged|constant|fixed|flat|alone|as (?:is|it is|they are))"
RULED_OUT = re.compile(
    # "lapses do not change", "lapses stay the same"
    r"\b[\w-]+(?: rates?)? (?:(?:do|does|did|should|must)(?: not|n't)"
    r" (?:chang|mov|budg|ris|fall)\w*"
    rf"|(?:stay|remain|is|are|be|held|kept)s? {_SAME}\b|stays?(?= and\b| but\b|,|$))|"
    r"\b(?:but |and )?(?:(?:do|does|did|should|would|must|please do) not|\w+n't|never|not"
    r"|without|no|except(?:ing)?(?: for)?|excluding|exclude|apart from|other than|rather than"
    r"|instead of|unless"
    r"|(?:leav(?:e|ing)|keep(?:ing)?|hold(?:ing)?)(?= .*\b(?:alone|unchanged|constant|fixed|flat"
    r"|the same|as (?:is|it|they|before))\b)"
    r"|(?:leav|tak)(?:e|ing) out|omit(?:ting)?|ignor(?:e|ing)|skip(?:ping)?"
    r"|nothing|none|neither|nor)"
    rf"\b.*?{_END}"
)
PARTED = re.compile(
    r"\band\b|\bor\b|\bthen\b|\bplus\b|\bwith\b|\bwhile\b|\bwhereas\b|,|;|:|\.(?!\d)"
)
SEX = re.compile(r"\b(female|male|transgender|women|men)s?\b")
RUN_ID = re.compile(r"\b\d{8}-\d{6}-[0-9a-f]{4}\b")
_MONTH = (
    r"(?:january|february|march|april|may|june|july|august|september|october|november|december"
    r"|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)"
)
DATE = re.compile(
    r"\b\d{4}-\d{1,2}-\d{1,2}\b|\b\d{1,2}[/.]\d{1,2}[/.]\d{4}\b"
    rf"|\b\d{{1,2}}(?:st|nd|rd|th)? (?:of )?{_MONTH}\b(?:,? \d{{4}})?"
    rf"|\b{_MONTH} \d{{1,2}}(?:st|nd|rd|th)?\b,?(?: \d{{4}})?|\b{_MONTH} \d{{4}}\b"
    rf"|(?<=\bfor ){_MONTH}\b|(?<=\bof ){_MONTH}\b|(?<=\bin ){_MONTH}\b|(?<=\bat ){_MONTH}\b"
)
READER = re.compile(
    r"\b(?:to|for|tell|show|brief|send) (?:(?:my|our|the|an?) )?"
    r"(cfo|ceo|cro|coo|board|auditors?|regulators?|management|boss|manager|chief actuary"
    r"|(?:audit |risk |executive )?committee|audit file|investors?|shareholders?"
    r"|colleagues?|(?:finance |audit |pricing )?team|client|reviewers?"
    r"|(?:finance |managing |board )?directors?)\b"
)
SCREENS = {
    "home": "home", "workspace": "workspace", "books": "workspace", "setup": "setup",
    "product": "product", "assumptions": "assumptions", "policies": "policies",
    "import": "import", "results": "results", "compare": "compare", "audit": "audit",
    "packs": "packs", "builds": "builds", "builder": "builds", "operations": "operations",
    "ai": "ai", "ai settings": "ai", "providers": "ai", "run setup": "setup",
    "review packs": "packs", "review pack": "packs", "audit workbook": "audit",
}  # fmt: skip


# "Which settings are not used?" asks for a list and rules nothing out.
UNREAD = (
    r"\b(?:unused|unread)\b[^,;]*?\bsettings?\b"
    r"|\bsettings?\b[^,;]*?(?:\bunused|\bunread|(?:\bnot|\bnever|\bnothing|n't) (?:\w+ ){0,3}"
    r"(?:used?|uses|reads?))\b"
    r"|(?:\bnot|\bnever|n't) (?:use|read)\b[^,;]*?\bsettings?\b"
)


def plain(text: str) -> str:
    """Lower case, with the numbers people write as words written as figures."""
    said = re.sub(r"\s+", " ", text.lower().replace("’", "'").replace("–", "-")).strip(" ?!.")
    said = re.sub(UNREAD, "unused settings", said)
    said = re.sub(rf"\b(?:{'|'.join(NUMBERS)})\b", lambda m: NUMBERS[m[0]], said)
    # "Half as many again" is one and a half times as many; "as many again" is twice as many.
    said = re.sub(
        rf"\b([2-9]) ({_PART})s\b", lambda m: f"{float(PARTS[m[2]]) * int(m[1]):.6g}%", said
    )
    said = AGAIN.sub(
        lambda m: (
            f"{1 + float(PARTS[m[1] or m[3]]) / 100 if m[1] or m[3] else 2:.6g} times{m[2] or ''}"
        ),
        said,
    )
    said = re.sub(r"\b(?:one|1|(\d+)) and a half times\b", lambda m: f"{m[1] or 1}.5 times", said)
    said = re.sub(r"\b(\d+)-?fold\b", r"\1 times", said)
    said = re.sub(r"\byear one\b", "year 1", said)
    said = re.sub(r"\bone(?= (?:%|percent|per cent|percentage|basis|points?\b))", "1", said)
    # "half a percent", "a quarter point", "half of one percent"
    said = re.sub(
        r"\b(?:a )?(half|quarter|tenth)(?: of)?(?: an?| 1)? (percent\w*(?: points?)?|per cent"
        r"|points?)\b",
        lambda m: f"{float(PARTS[m[1]]) / 100:g} {m[2]}",
        said,
    )
    # "a fifth off", "to a third"; "once a quarter" is a time and "a third party" is none.
    said = re.sub(
        rf"(?<!once )(?<!per )(?<!every )(?<!each )\b(?:a|one) ({_PART.replace('half|', '')})\b"
        r"(?! (?:party|year|time|run|option|end|point|percent|of an?\b|as\b|again))",
        lambda m: f"{PARTS[m[1]]}%",
        said,
    )
    # "up a quarter", "by half", "a third more"; "last quarter" is a time.
    return re.sub(
        r"\b((?:by|up|down) (?:a |one )?)(half|third|quarter|fifth|tenth)\b"
        r"|\b(?:a |one )(third|quarter|fifth|tenth)(?= (?:more|fewer|less|higher|lower|heavier"
        r"|lighter)\b)",
        lambda m: f"{'' if m[3] else m[1].split()[0] + ' '}{PARTS[m[2] or m[3]]}%",
        said,
    )


def affirmed(said: str) -> str:
    """A sentence without what the person rules out."""
    return RULED_OUT.sub(" , ", said)


def _ranges(text: str) -> tuple[str, list[Json]]:
    """Age and year ranges out of the sentence, each replaced by a marker."""
    found: list[Json] = []

    def mark(values: Json) -> str:
        found.append(values)
        return f" §{len(found) - 1}§ "

    def side(match: re.Match[str]) -> str:
        age = int(match[2])
        inside = match[1] in ("over", "above", "older than")
        # "over 60" starts at 61; "under 40" ends at 39.
        return mark({"from_age": age + 1} if inside else {"to_age": age - 1})

    def first(match: re.Match[str]) -> str:
        return mark({"from_year": 1, "to_year": int(match[1] or 1)})

    def beyond(match: re.Match[str]) -> str:
        younger = (match[3] or "") in ("under", "below", "younger")
        return mark({"to_age" if younger else "from_age": int(match[1] or match[2])})

    text = YEARS.sub(lambda m: mark({"from_year": int(m[1]), "to_year": int(m[2])}), text)
    text = FIRST_YEARS.sub(first, text)
    text = FROM_YEAR.sub(lambda m: mark({"from_year": int(m[1]) + m[0].startswith("after")}), text)
    text = ONE_YEAR.sub(lambda m: mark({"from_year": int(m[1]), "to_year": int(m[1])}), text)
    text = AGES.sub(lambda m: mark({"from_age": int(m[1]), "to_age": int(m[2])}), text)
    text = AGE_OPEN.sub(beyond, text)
    text = AGE_SIDE.sub(side, text)
    text = ONE_AGE.sub(lambda m: mark({"from_age": int(m[1]), "to_age": int(m[1])}), text)
    return text, found


def _falls(text: str, spot: int) -> bool | None:
    """Whether the direction word nearest to a place in the text points down."""
    near = [
        (min(abs(match.start() - spot), abs(match.end() - spot)), down)
        for words, down in ((UP, False), (DOWN, True))
        for match in words.finditer(text)
    ]
    return min(near)[1] if near else None


def sex_of(found: re.Match[str]) -> str:
    """The column of a table for a match of `SEX`."""
    return {"women": "female", "men": "male"}.get(found[1], found[1])


def changes_in(asks: Sequence[Ask]) -> list[Json]:
    """Every change that some requests hold."""
    return [dict(change) for _, given in asks for change in given.get("changes") or ()]


def _amount(text: str, name: str, before: str = "") -> Json | None:
    """How much, as the change model writes it. `before` holds the words that named it."""
    for words, factor in WORDS_OF_SIZE:
        if words.search(text):
            some = rf"\bhalf(?: of)?(?: (?:the|our|all|my|these|those))*{SOME_OF}"
            # Half of the customers is a share of them, not half the rate.
            return None if factor < 1 and re.search(some, text) else {"multiply_by": factor}
    times = TIMES.search(text)
    if re.search(r"\btimes (?:more|higher|greater|less|lower|fewer)\b", text):
        return None  # three times more: three or four times as many?
    if times:
        return {"multiply_by": float(times[1] or times[2])}
    points = name in IN_POINTS
    level = LEVEL.search(text)
    if level and level[2] and (UP.search(text) or DOWN.search(text)):
        level = None  # "cut 10% of expenses" takes 10% off
    if level:
        size = float(level[1] or level[2])
        # "Lapses to 5%" may be the rate itself or a change: the person is asked.
        sure = not points and (50 <= size <= 500 or level[2] or " of " in text[level.end() - 1 :])
        return {"multiply_by": round(size / 100, 10)} if sure and size else None
    match = AMOUNT.search(text)
    if match is None:
        match = None if points else BARE.search(text)
        if match is None or float(match["n"]) > 100:
            return None
        unit = "%"
    else:
        unit = match["unit"]
    size = float(match["n"])
    down = _falls(text, match.start("n"))
    if down is None:
        down = _falls(before, len(before))
    if match["sign"]:
        down = match["sign"] == "-"
    if down is None:
        return None  # "a 10% change in lapses": up or down?
    if unit.startswith(("bp", "basis")):
        return {"add": round((-size if down else size) / 10_000, 10)}
    if unit.startswith(("point", "percentage", "pp")) or (
        # "Interest rates up 1%" means one point on the rate; the proposal says so.
        points and size <= 5
    ):
        return {"add": round((-size if down else size) / 100, 10)}
    factor = round(1 + (-size if down else size) / 100, 10)
    return {"multiply_by": factor} if factor > 0 else None


def read_changes(text: str) -> tuple[list[Json], list[str]]:
    """Every assumption change in a sentence, and the parts with an amount that fit none."""
    text = affirmed(plain(text))
    both = BOTH.search(text) is not None
    text = BOTH.sub(" up ", text)
    text, ranges = _ranges(text)
    found: list[Json] = []
    loose: list[str] = []
    waiting: list[tuple[str, str]] = []
    led = ""  # "raise lapses by 10% and expenses by 5%": the first word holds for both
    for part in PARTED.split(text):
        name = changes.family(part)
        amount = _amount(part, name or "", " ".join([led, *(words for _, words in waiting)]))
        if name is None and amount is not None and re.search(r"\brates?\b|\bbps?\b", part):
            name, amount = "interest", _amount(part, "interest")  # "rates +50bps"
        if "persisten" in part:  # fewer lapses, by an amount that does not carry over
            amount = None
        sized = amount is not None or bool(AMOUNT.search(part) or TIMES.search(part))
        if name is not None and amount is None and not sized:  # "lapses and expenses up 10%"
            waiting.append((name, part))
            continue
        led = part if UP.search(part) or DOWN.search(part) else led
        if amount is None or (name is None and not waiting):
            if sized:
                loose.append(part.strip())
            continue
        for each, words in [*waiting, *([(name, part)] if name else [])]:
            size = _amount(part, each, f"{led} {words}")
            if size is None:
                loose.append(part.strip())
                continue
            change: Json = {"assumption": each, **size}
            for marker in re.findall(r"§(\d+)§", words if name else words + part):
                change |= ranges[int(marker)]
            if sex := SEX.search(words):
                change["column"] = sex_of(sex)
            found.append(change)
            if both:
                other = {k: v for k, v in change.items() if k not in size}
                if "add" in size:
                    found.append(other | {"add": -size["add"]})
                elif size["multiply_by"] < 2:
                    found.append(other | {"multiply_by": round(2 - size["multiply_by"], 10)})
        waiting = []
    if len(found) == 1 and len(ranges) == 1:  # "lapses up 10%, but only in year 1"
        found[0] |= ranges[0]
    return found, loose


def parse_changes(text: str) -> list[Json]:
    """Every assumption change in a sentence: "15% more deaths and lapses down 10%"."""
    return read_changes(text)[0]


def _product(text: str, products: Mapping[str, Json]) -> str | None:
    names = {code.lower().replace("_", " "): code for code in products}
    names |= {info["label"].lower(): code for code, info in products.items()}
    names |= {name: code for name, code in NICKNAMES.items() if code in products}
    text = re.sub(r"(?<=\w)[-_](?=\d)", "_", text)  # TERM_NPR_2 is no TERM_NPR
    names |= {re.sub(r" (?=\d)", "_", name): code for name, code in names.items()}
    plain = re.sub(r"-|_(?!\d)", " ", re.sub(r"\bu\.s\.", "us", text))
    plain = re.sub(r"\b(show|give|tell|send|let) us\b", r"\1", plain)  # not the country
    plain = re.sub(
        r"\b(?:policy|premium|payment|benefit|long|short|medium|remaining|whole|full) term\b",
        " ",
        plain,
    )
    plain = re.sub(r"\bthe term\b(?! (?:book|product|life|policies|run)\b)|\bterms\b", " ", plain)
    for name in sorted(names, key=len, reverse=True):
        if re.search(rf"\b{re.escape(name)}s?\b", plain):
            return names[name]
    return None


def _products(text: str, products: Mapping[str, Json]) -> list[str]:
    """Every product a sentence names, or `all`."""
    if re.search(r"\b(?:all|every|each)(?: (?:my|our|the|of))*(?: \w+)? products?\b", text):
        return ["all"]
    found: list[str] = []
    for part in re.split(r",|;|\band\b|\bfor\b|\bon\b|\bof\b", text):
        code = _product(part, products)
        if code and code not in found:
            found.append(code)
    return found


def _measure(text: str) -> str | None:
    for pattern, _ in WORDS:
        match = re.search(pattern, text)
        if match:
            return match[0]
    return None


def _runs(text: str) -> Json:
    """The two runs a comparison names. Nothing when it means the open or the last two."""
    ids = RUN_ID.findall(text)
    if len(ids) == 2:
        return {"run_a": ids[0], "run_b": ids[1]}
    if re.search(r"\b(last|latest|previous|most recent) (2|pair)\b|\b2 runs\b", text):
        return {"run_a": "previous", "run_b": "latest"}
    match = re.search(
        r"(?:compare|between|put)\s+(.+?)\s+(?:with|to|and|against|versus|vs\.?)\s+(.+?)"
        r"(?: side by side)?[?.]*$",
        text,
    )
    if not match:
        return {}
    named = []
    for part in match.groups():
        part = re.sub(r"^(the|my|run)\s+|\s+(run|one)$", "", part.strip().strip("\"'"))
        if part in ("latest", "last", "newest", "this"):
            part = "latest"
        named.append(part.removeprefix("run ").strip())
    if any(len(name.split()) > 6 for name in named):  # a sentence, not a name
        return {"run_b": ids[0]} if ids else {}
    if named[0] in ("latest", "last") and named[1] in ("previous", "one before", "it", "before"):
        named = ["previous", "latest"]
    return {"run_a": named[0], "run_b": named[1]}


def _with(tool: str, **given: Any) -> Ask:
    return tool, {key: value for key, value in given.items() if value not in (None, [], {})}


# (tool, weight, needs, words). 4 is sure, 3 is enough when nothing else is as likely, less is a
# hint. `needs` is what must also be in the sentence: a measure, an assumption or a product.
SURE, LIKELY, HINT = 4, 3, 1
CHANGING = ("propose_run", "propose_sensitivities", "propose_impacts")
LOOK = (
    r"\b(?:show|see|what|which|display|view|list|inspect|look|pull|check|open|give|read|find"
    r"|is|are)\b"
)
CUES: tuple[tuple[str, int, str, str], ...] = (
    ("policy_columns", SURE, "", r"\b(?:which|what|list|show)\b.*\bcolumns?\b.*\b(?:needs?|needed"
     r"|requires?|required|policy|policies|product|import|file)\b|\bpolicy(?: file)? columns\b"),
    ("builds", SURE, "", r"\b(?:build|create|design|make|add)\b.*\bproduct\b"
     r"|\bwrite\b.*\b(?:new|own|a) .*\bproduct\b"),
    ("import", SURE, "", r"\b(?:import|upload|load|bring in)\b.*\b(?:policies|data|file|list"
     r"|extract)\b"
     r"|\buse\b.*\b(?:my|our) .*\b(?:policies|data|file|list|extract)\b"),
    ("propose_repeat", SURE, "", r"\b(?:same|repeat|redo|again|run|value|use|with)\b.*\bfile#\d"
     r"|^(?:repeat|redo) (?:the |my )?(?:last|latest|previous) (?:run|valuation)\b"
     r"|^repeat \d{8}-\d{6}|\b(?:repeat|redo|same as|again)\b.*\bbook#\d|"
     r"\b(?:same|repeat|again|redo|re-?run|roll\w*)\b.*\b(?:last|previous|prior|this|next)"
     r" (?:month|quarter|year|period|close|closing|valuation|time)(?:'s|s)?\b|\broll(?:ed"
     r"|ing)?[- ]?forward\b"
     r"|\b(?:repeat|redo|re-?run|run|value|valuation|same|again)\b.*\b(?:new|updated|latest|fresh"
     r"|different"
     r"|this month's|this quarter's|january|february|march|april|may|june|july|august|september"
     r"|october|november|december) (?:\w+ )?(?:polic(?:y|ies)|extract|in-?force|data|file|list"
     r"|date|month end)\b"
     r"|\bas (?:we|i) did (?:last|in)\b|\bmonth[- ]end run\b"),
    ("check_run", SURE, "", r"\b(?:odd|oddit\w+|strange|unusual|weird|suspicious|anomal\w+"
     r"|outliers?|sanity|implausible"
     r"|plausib\w+|red flags?|fishy|peculiar|abnormal|unexpected)\b|\bsense[- ]?check"
     r"|\breasonable\b|\b(?:rely on|trust|believe|confident in) (?:it|this|that|these|those|the)\b"
     r"|\b(?:look|looks|looking|seem|seems) (?:\w+ )?(?:right|ok|okay|off|wrong|sensible|fine"
     r"|good)\b"),
    ("check_run", SURE, "", r"\bunused settings\b"),
    ("check_run", LIKELY, "", r"\b(?:wrong|mistakes?|errors?|problems?|issues?|warnings?"
     r"|concerns?|worr\w+|trust|reliable"
     r"|missing|data quality|quality check|gone wrong)\b"),
    ("propose_workbook", SURE, "", r"workbook|excel|spreadsheet|\bxlsx?\b"
     r"|\bre-?calculate\b.*\b(?:myself|polic)"
     r"|\bby hand\b|\blive formulas?\b"),
    ("propose_demo", SURE, "", r"\b(?:make|create|generate|start|try|use|value|run|need|want"
     r"|set up|load|with)\b"
     r".*\b(?:demo|sample|example|invented|dummy|made[- ]up|test)"
     r" ?(?:data|book|policies|portfolio)?\b(?!-\d)"
     r"|\b(?:show|see|give)(?: me)? (?:an?|some|the) (?:demo|sample|example)\b"
     r"|^(?:demo|sample|example|test|dummy)(?: \w+)?(?: (?:book|data|policies|portfolio))?$"
     r"|\b(?:don't|do not|haven't|have no|no|without|not) (?:have |got )*(?:any |my |our |own "
     r"|real )*"
     r"(?:data|policies|book|portfolio|files?)\b.*\b(?:see|try|show|play|start|how|works?)\b"),
    ("propose_report", SURE, "", r"\bwrit\w+ (?:\w+ )?up\b|\bwrite[- ]?up\b|\breport\b|\bmemo\b"
     r"|\bone[- ]pager\b"
     r"|\bdocument (?:this|the|it|that|my|our)\b|\bfile note\b|\bput (?:something|it|this|that"
     r"|\w+ words) together\b"
     r"|\b(?:briefing|board paper|presentation|hand-?out)\b"),
    ("propose_report", LIKELY, "", r"\b(?:board|committee) (?:meeting|pack|paper)"
     r"|\b(?:draft|prepare|write)\b.*\b(?:runs?|results?|numbers|figures|changes?|movement"
     r"|valuation|something|this|that|it|summary|note|for)\b"),
    ("propose_sensitivities", SURE, "", r"\bsensi|tornado|stress test"
     r"|\b(?:usual|standard|normal|regular) (?:stress|shock|scenario|test)\w*|what if .*\beach\b"
     r"|one at a time|separately"),
    ("propose_sensitivities", LIKELY, "", r"\b(?:biggest|main|key|top|largest"
     r"|greatest) (?:\w+ )?(?:risks?|exposures?)\b"
     r"|\brisks?\b.*\b(?:biggest|main|most|worst)\b|\bmost exposed\b"
     r"|\bwhich assumptions? (?:matter|drive|hurt)"
     r"|\bmatters? (?:the )?most\b|\bstress(?:es|ed|ing)?\b|\bhurts? (?:us )?(?:the )?most\b"),
    ("largest_policies", SURE, "", r"\b(?:which|largest|biggest|top|name|worst"
     r"|most)\b.*\bpolic(?:y|ies)\b"
     r"|\bpolicies (?:are |were |that are )?(?:behind|drive|drives|driving|drove|changed|moved)"
     r"|\bmovers\b"
     r"|\bcontributors?\b"
     r"|\bindividual policies\b"),
    ("explain_movement", SURE, "", r"\bmove[ds]?\b|movement|\bhow (?:did|has|have) .*\bchanged?\b"
     r"|\bwhat(?:'s| is| was| were| has| have| did)?(?: been)? changed|\bwhy\b|what (?:drove"
     r"|caused|made|pushed)"
     r"|\bhow come\b|\bthe reasons?\b|attribut|\breconcil"
     r"|\bdriv(?:ers?|ing)\b|\bwalk\b|\bbridge|explain the (?:change"
     r"|difference|rise|fall|increase"
     r"|decrease|drop|jump)|\banaly\w+ of (?:the )?(?:change|movement|surplus)|\b(?:reasons?"
     r"|causes?) (?:for|of|behind)\b"
     r"|\bwhat happened to\b|\bbreak ?down (?:of )?the (?:change|movement|difference)"),
    ("explain_movement", LIKELY, "", r"\b(?:up|down|higher|lower|worse|better|more|less"
     r"|increas\w*|decreas\w*|fell|rose"
     r"|dropp\w+|jump\w*)\b.*\b(?:last|before|previous|prior|since)\b|\bwhat happened\b"
     r"|\bchanges? since\b"
     r"|\bwhat's different\b"),
    ("explain_parameters", SURE, "", r"\bparameters?\b"),
    ("explain_term", SURE, "", r"\bmean(?:s|ing)?\b|\bdefin(?:e|ition)|\bstands? for\b"),
    ("describe_product", SURE, "", r"\bwhat is this product\b"
     r"|\b(?:about|explain|describe) this product\b"
     r"|\b(?:which|what) (?:\w+ )?(?:assumptions?|inputs?|basis) (?:went|go|goes|are used"
     r"|were used|was used|does|do|did"
     r"|have been|is used|feed)\b|\bhow (?:does|do) (?:this|the|it"
     r"|these)\b.*\bproducts?\b.*\bwork"),
    ("describe_product", LIKELY, "", r"\bpays? out\b|\bpays? (?:the )?(?:customer|policyholder)"
     r"|\bbenefits?\b"
     r"|\b(?:does|do|is) (?:this|the|it)\b.*\bcover(?:s|ed)?\b|\bcontract\b"),
    ("describe_product", SURE, "product", r"\bhow (?:does|do)\b.*\bworks?\b|\bin (?:simple"
     r"|plain) (?:terms|words|english)\b"),
    ("describe_product", LIKELY, "product", r"^(?:what (?:is|are|does)|define|explain"
     r"|tell me about|describe)\b"
     r"|\bassumptions?\b"),
    ("compare_runs", SURE, "", r"\bcompar|\bdiff\b|side by side|next to each other|\balongside\b"
     r"|\bversus\b|\bvs\b"
     r"|\bdifferences? between\b|\bagainst\b|\bdifferen(?:ce|t)\b"),
    ("trace_figure", SURE, "", r"\btrace\b|comes? from|\bformulas?\b|made (?:of|from|up)"
     r"|\bderiv\w+|\bbuild-?up\b"
     r"|how do (?:we|you|i) (?:get|arrive)\b|how (?:is|was|do you|are|were) .*(?:calculated"
     r"|worked out|computed|get|built)"
     r"|\bgoes into\b|\bgo into\b"),
    ("show_series", SURE, "measure", r"over (?:time|the (?:years|term|life|projection))"
     r"|by (?:month|year)|each (?:month|year)"
     r"|projection|\bchart\b|\bplot\b|\bgraph\b|\brun-?off\b|\bemerg\w*|\bprofile\b|\bpattern\b"
     r"|\btiming\b"
     r"|\bdevelop\w*|\bper year\b|\byear by year\b|\bfuture path\b|^when\b"),
    ("show_table", SURE, "family", LOOK + r".*\b(?:rates?|table|curve|assumptions?|basis)\b"
     r"|^[a-z ]{3,30} (?:rates|table|curve|assumptions)$|\bby (?:age|policy year|duration)\b"),
    ("show_table", LIKELY, "family", r"\b(?:show|see|display|view|inspect|look at|pull up)\b"),
    ("show_table", SURE, "", LOOK + r".*\b[a-z0-9]+(?:_[a-z0-9]+)+\b"),
    ("propose_run", SURE, "", r"^(?:please |can you |could you |i (?:want|need|would like) to "
     r"|let's |now )?"
     r"(?:run|value|revalue|rerun|re-run|start|do an? (?:run|valuation))\b(?!-)"),
    ("list_runs", SURE, "", r"^(?:runs|history)$|\b(?:my|recent|latest|last|all|list|past|which"
     r"|what|every|previous|earlier)\b"
     r".*\b(?:runs|valuations)\b|\bwhat (?:did|have) (?:i|we) (?:already )?(?:run|ran|valued?"
     r"|done)\b"
     r"|\b(?:runs|valuations?) (?:so far|done|performed|to date|history)\b"),
    ("list_books", SURE, "", r"^(?:my |our |the )?(?:books?|workspaces?|portfolios?)$"
     r"|\b(?:list|show|which|what|my|our|all)\b.*\b(?:books|workspaces|portfolios)\b"),
    ("list_books", HINT, "", r"\b(?:books?|workspaces?|portfolios?)\b"),
    ("describe_run", SURE, "measure", r"^what(?:'?s| is| are| were) (?:the|our|my) .*\b(?:now"
     r"|today|currently|at present)$"
     r"|^how (?:much|big|high|large|low)\b|^what(?:'s| are| were) (?:the|our|my) [\w ]{3,40}$"),
    ("describe_run", LIKELY, "", r"\b(?:results?|figures|summar\w+|headlines?|key numbers"
     r"|bottom line|outcome"
     r"|the numbers)\b|\bmak(?:e|ing) (?:any )?money\b|\bprofitable\b|\bhow (?:did|are"
     r"|have) (?:we|it) (?:do|doing|done|go)\b"
     r"|\b(?:did|has|was)\b.*\b(?:alter|chang|adjust|edit|touch)\w*\b.*\b(?:this|last"
     r"|latest) (?:run|valuation)\b"),
    ("describe_run", SURE, "", r"^(?:the |my |show )*(?:last|latest) (?:run|valuation)$"),
    ("describe_run", 2, "", r"\b(?:last|latest|this|that|the) (?:run|valuation)\b"
     r"|\d{8}-\d{6}-[0-9a-f]{4}"),
)  # fmt: skip
# How each tool is asked for in words that the cues above are sure of. {m} is the measure.
OFFERS = {
    "propose_repeat": "Repeat the last run with a new policy file",
    "check_run": "Is anything odd in this run?",
    "propose_demo": "Make a demo book",
    "propose_workbook": "Make a workbook for 5 policies",
    "propose_report": "Write this up",
    "propose_sensitivities": "Try the standard sensitivities",
    "largest_policies": "Which policies changed most?",
    "explain_movement": "What moved {m}?",
    "describe_product": "How does this product work?",
    "compare_runs": "Compare the last two runs",
    "trace_figure": "How is {m} calculated?",
    "show_series": "Show {m} over time",
    "show_table": "Show the {f} rates",
    "propose_run": "Run the book as it is",
    "list_runs": "List my runs",
    "list_books": "List my books",
    "describe_run": "Show the results of the last run",
    "import": "Import my policies",
    "builds": "Build a new product",
}


def _weights(said: str, products: Mapping[str, Json]) -> dict[str, int]:
    there = {
        "": True,
        "measure": _measure(said) is not None,
        "family": changes.family(said) is not None,
        "product": _product(said, products) is not None,
    }
    found: dict[str, int] = {}
    for tool, weight, needs, words in CUES:
        if there[needs] and weight > found.get(tool, 0) and re.search(words, said):
            found[tool] = weight
    if _reader(said):
        spoken = re.search(
            r"\b(?:explain|tell|write|say|show|summar\w+|send|brief|prepare|need|draft"
            r"|give)\b",
            said,
        )
        found["propose_report"] = max(found.get("propose_report", 0), SURE if spoken else 2)
    return found


def guesses(text: str, products: Mapping[str, Json]) -> list[str]:
    """What a sentence may mean, likeliest first, each in words that are understood."""
    said = plain(text)
    found = _weights(said, products)
    measure, family = _measure(said), changes.family(said)
    if measure:
        for tool in ("explain_movement", "show_series", "trace_figure"):
            found.setdefault(tool, 1)
    if family in ("mortality", "morbidity", "lapse", "interest"):
        found.setdefault("show_table", 1)
    order = sorted((tool for tool in found if tool in OFFERS), key=lambda tool: -found[tool])
    figure = f"the {measure}" if measure else "the result"
    return [OFFERS[tool].format(m=figure, f=family or "mortality") for tool in order][:3]


def _reader(said: str) -> str:
    match = READER.search(said)
    if match is None:
        return ""
    who = match[1]
    return who if who == "management" else f"the {who.upper() if len(who) == 3 else who}"


def _count(said: str) -> int | None:
    match = re.search(r"(?<![\w.-])(\d{1,2})(?![\w.%-])(?! (?:runs|months|years))", said)
    return int(match[1]) if match and int(match[1]) else None


def _filled(tool: str, said: str, products: Mapping[str, Json]) -> Ask | None:
    """The arguments a sentence gives a tool. None if it lacks one the tool needs."""

    def has(pattern: str) -> bool:
        return re.search(pattern, said) is not None

    product, measure, family = _product(said, products), _measure(said), changes.family(said)
    if tool in ("builds", "import"):
        return "open_screen", {"screen": tool}
    if tool == "propose_demo":
        size = re.search(r"\b(\d{2,4})\b", said.replace(",", ""))
        return _with(tool, product=product or "TERM", policies=int(size[1]) if size else None)
    if tool == "propose_workbook":
        named = re.search(
            r"\bpolic(?:y|ies) (?:numbers? )?((?:[a-z]*[-_]?\d+(?:, ?| and |\b))+)", said
        ) or re.search(r"\bfor ((?:[a-z]+[-_]?\d+(?:, ?| and |\b))+)", said)
        ids = re.findall(r"[a-z]*[-_]?\d+", named[1]) if named else []
        return _with(tool, policies=ids, first=None if ids else _count(said), product=product)
    if tool == "propose_report":
        named = re.search(
            r"\bpolicy (?:numbers?|ids?)\b|\bname the policies\b|\bwith .*\bpolicies\b", said
        )
        if has(r"\b(?:without|no) (?:any )?polic"):
            named = None
        runs = _runs(said)
        moved = has(
            r"\bchang|\bmove|differ|increas|decreas|\bfell\b|\brose\b|\bris(?:e|en)\b|\bfall"
        )
        return _with(
            tool,
            about="change" if moved or runs else None,
            audience=_reader(said) or None,
            measure=measure,
            policies=(_count(said) or 10) if named else None,
            **runs,
        )
    if tool == "propose_repeat":
        day = DATE.search(said)
        return _with(tool, date=day[0].strip() if day else None)
    if tool == "check_run":
        return _with(tool, unread=True if has(r"\bunused settings\b") else None)
    if tool == "largest_policies":
        return _with(tool, count=_count(said), measure=measure, **_runs(said))
    if tool in ("explain_movement", "compare_runs"):
        return _with(tool, measure=measure, **_runs(said))
    if tool == "explain_parameters":
        match = re.search(
            r"(?:does|is|explain|about)(?: the)? (?:parameter )?(.+?)"
            r" (?:parameter )?(?:do|for|mean|affect|change|control)$",
            said,
        )
        every = re.compile(r"\b(?:each|every|all|these|those|parameters?)\b")
        one = match[1] if match and not every.search(match[1]) else None
        return _with(tool, product=product, parameter=one)
    if tool == "explain_term":
        match = re.search(
            r"^(?:what (?:is|are|does|do)|what's|define|explain|(?:the )?meaning of|tell me about"
            r"|describe)"
            r"(?: an?| the)? [\"']?(.+?)[\"']?(?: means?| stands? for| product)?"
            r"(?: in (?:simple|plain) (?:terms|words|english))?$",
            said,
        )
        # "what does this product promise the customer" is a question, not a term
        long = match and (
            match[1].count(" ") > 3 or re.search(r"\b(?:this|that|our|my|it|last)\b", match[1])
        )
        return (tool, {"term": match[1]}) if match and not long else None
    if tool == "show_table":
        table = re.search(r"\b([a-z0-9]+(?:_[a-z0-9]+)+)\b", said)
        name = table[1] if table else family
        return _with(tool, table=name, product=product) if name else None
    if tool in ("trace_figure", "show_series"):
        return _with(tool, measure=measure)
    if tool in CHANGING:
        return _with(tool, product=product, measure=measure)
    if tool in ("describe_product", "policy_columns"):
        return _with(tool, product=product)
    return tool, {}


# The figures of a run as they are, or a workbook that works some policies out again.
EXPORTED = (
    r"\b(?:export|download|save|get|give|send|put|open)\b.*\b(?:results?|run|figures|numbers"
    r"|tables?|outputs?)\b"
)
BY_HAND = r"polic|formula|calculat|\baudit|\bcheck\b|\bworkings?\b"


def understand(text: str, products: Mapping[str, Json]) -> Ask | None:
    """The tool a request means, or None when it is not sure."""
    said = plain(text)
    if not said:
        return None

    def has(pattern: str) -> bool:
        return re.search(pattern, said) is not None

    if has(r"^(?:open|go to|show me) (?:it|that|this|(?:that|this|the) run)$"):
        return "open_screen", {"screen": "results"}
    if has(r"\bexcel\b|\bspreadsheet\b") and has(EXPORTED) and not has(BY_HAND):
        return "open_screen", {"screen": "results", "export": True}
    if has(r"\bmy own (?:\w+ )?(?:file|list)\b"):
        return "open_screen", {"screen": "import"}
    match = re.search(
        r"^(?:open|go to|take me to|bring up|show me|where (?:is|are|do i find|can i find))"
        r"(?: the| my)? ([a-z ]+?)(?: page| screen)?$",
        said,
    )
    if match and match[1] in SCREENS:
        return "open_screen", {"screen": SCREENS[match[1]]}
    if has(r"\b(?:connect|add|set up|use|choose)\b.*\b(?:ai|model|api key|provider)\b"):
        return "open_screen", {"screen": "ai"}
    if reserves.DETERMINISTIC_EXCLUSION.search(said):
        return _with("explain_term", term=said, product=_product(said, products))
    if re.fullmatch(
        r"(?:what (?:is|does)|what's|explain|define) (?:the )?"
        r"(?:value (?:with|without) the guarantee|guarantee account)(?: mean)?",
        said,
    ):
        return _filled("explain_term", said, products)
    if reserves.LATER_MONTH.search(said) and has(
        r"^(?:what (?:is|was|will be)|what's) (?:the )?(?:net premium reserve|npr|reserve)\b"
    ):
        return _with("explain_term", term=said)
    found = _weights(said, products)
    asked, loose = read_changes(said)
    if loose:
        return None  # half of a request is not the request
    kept = affirmed(said)
    measure, product = _measure(kept), _product(kept, products)
    combined = has(r"\btogether\b|\bcombined\b|\binteract|\bat once\b|\bjoint")
    combined |= has(r"\bas well\b|\btoo$|\balso\b") and has(r"\beach\b|\bown\b|separate")
    each = has(r"\beach\b|\bown\b|separate|interact|\bitself\b") or (
        re.search(r"\balone\b", kept) is not None
    )
    effect = r"\b(?:impacts?|effects?)\b"
    if (len(asked) > 1 and (each if combined else has(rf"{effect}|\btable\b"))) or (
        not asked and has(rf"{effect}.*\bassumptions?\b|\bassumptions?\b.*{effect}")
    ):
        return _with(
            "propose_impacts", changes=asked, products=_products(said, products), measure=measure
        )
    if asked:
        choice = len(asked) > 1 and has(r"\bor\b|\bworse\b.*[,:]")
        # "Deaths up 10% against deaths down 10%" can only be two runs.
        choice |= len(
            {
                tuple(sorted(change.keys() - {"multiply_by", "add"})) + (change["assumption"],)
                for change in asked
            }
        ) < len(asked)
        several = choice or found.get("propose_sensitivities") == SURE or BOTH.search(said)
        tool = "propose_sensitivities" if several else "propose_run"
        return _with(tool, changes=asked, product=product, measure=measure)
    if "explain_term" not in found and has(
        r"^(?:what (?:is|are|does)|what's|define|explain|tell me about|describe)"
        r"(?: an?| the)? (?:[\w-]+ ?){1,5}$"
    ):
        # "What is a discount rate": the word, not the rates in the table.
        found["explain_term"] = SURE if has(r"^what(?: is|'s) an? ") else 2 if found else LIKELY
    if found.get("propose_sensitivities") == LIKELY and changes.family(said):
        return None  # "lapse stress": by how much?
    if found.get("show_series") == SURE and has(r"\bover (?:time|the (?:years|term|life))\b"):
        found.pop("explain_movement", None)  # "how reserves move over the years"
    best = max(found.values(), default=0)
    if best < LIKELY:
        return None
    first = [tool for tool, *_ in CUES if found.get(tool) == best]  # the order settles sure ones
    if best < SURE and len(set(first)) > 1:
        return None
    whole = first[0] in ("propose_report", "propose_demo", "propose_workbook")
    return _filled(first[0], said if whole else kept, products)
