"""Requests in plain English, understood without a model.

The parser covers what people ask most: a run, a run with changed assumptions, sensitivities,
comparisons, what moved, the policies behind it, and looking things up. It answers None when it
is not sure, so the assistant can say so instead of guessing.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from . import changes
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
}
AMOUNT = re.compile(
    r"(?P<sign>[+-])?\s*(?P<n>\d+(?:\.\d+)?)\s*"
    r"(?P<unit>%|percentage points?|percent|per cent|pct|points?|pp\b|bps?\b|basis points?)"
)
TIMES = re.compile(
    r"(?:\btimes|\bx|×|multipl\w+ by|factor of)\s*(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*(?:x\b|times)"
)
DOWN = re.compile(
    r"\b(down|lower\w*|less|fewer|decreas\w*|reduc\w*|cut\w*|drop\w*|fall\w*|fell|minus|smaller|off)\b"
)
BOTH = re.compile(r"up and down|down and up|both ways|plus (?:or|and) minus|\+/-|±|either way")
AGES = re.compile(
    r"\b(?:age[ds]?|people|lives|policyholders)?\s*(?:between|from|age[ds]?)\s+(\d{1,3})\s*(?:to|and|-|–)\s*(\d{1,3})"
    r"(?!\s*(?:%|percent|points?))"
)
AGE_SIDE = re.compile(
    r"\b(?:age[ds]?\s+)?(over|above|older than|under|below|younger than)"
    r"\s+(?:age\s+)?(\d{1,3})\b(?!\s*%)"
)
ONE_AGE = re.compile(r"\bage[ds]?\s+(\d{1,3})\b")
YEARS = re.compile(r"\b(?:policy\s+)?years?\s+(\d{1,2})\s*(?:to|and|-|–)\s*(\d{1,2})\b")
FIRST_YEARS = re.compile(r"\bfirst\s+(\d{1,2}|two|three|four|five|ten)?\s*(?:policy\s+)?years?\b")
FROM_YEAR = re.compile(r"\b(?:from|after)\s+(?:policy\s+)?year\s+(\d{1,2})\b")
ONE_YEAR = re.compile(r"\b(?:policy\s+)?year\s+(\d{1,2})\b")
COUNTS = {"two": 2, "three": 3, "four": 4, "five": 5, "ten": 10}
SEX = re.compile(r"\b(female|male|transgender|women|men)s?\b")
RUN_ID = re.compile(r"\b\d{8}-\d{6}-[0-9a-f]{4}\b")
READER = re.compile(
    r"\b(?:to|for|tell|show|brief|send) (?:(?:my|our|the|an?) )?"
    r"(cfo|ceo|cro|board|auditors?|regulator|management|boss|manager|chief actuary|committee"
    r"|colleagues?|team|client|reviewers?|finance team|directors?)\b"
)
SCREENS = {
    "home": "home", "workspace": "workspace", "books": "workspace", "setup": "setup",
    "product": "product", "assumptions": "assumptions", "policies": "policies",
    "import": "import", "results": "results", "compare": "compare", "audit": "audit",
    "packs": "packs", "builds": "builds", "builder": "builds", "operations": "operations",
    "ai": "ai", "ai settings": "ai", "providers": "ai",
}  # fmt: skip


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
        word = match[1] or "1"
        return mark({"from_year": 1, "to_year": COUNTS.get(word) or int(word)})

    text = YEARS.sub(lambda m: mark({"from_year": int(m[1]), "to_year": int(m[2])}), text)
    text = FIRST_YEARS.sub(first, text)
    text = FROM_YEAR.sub(lambda m: mark({"from_year": int(m[1]) + m[0].startswith("after")}), text)
    text = ONE_YEAR.sub(lambda m: mark({"from_year": int(m[1]), "to_year": int(m[1])}), text)
    text = AGES.sub(lambda m: mark({"from_age": int(m[1]), "to_age": int(m[2])}), text)
    text = AGE_SIDE.sub(side, text)
    text = ONE_AGE.sub(lambda m: mark({"from_age": int(m[1]), "to_age": int(m[1])}), text)
    return text, found


def _amount(text: str, name: str) -> Json | None:
    """How much, as the change model writes it."""
    down = DOWN.search(text) is not None
    if re.search(r"\b(doubl\w*|twice)\b", text):
        return {"multiply_by": 2.0}
    if re.search(r"\bhal(f|v\w+)\b", text):
        return {"multiply_by": 0.5}
    times = TIMES.search(text)
    if times:
        return {"multiply_by": float(times[1] or times[2])}
    match = AMOUNT.search(text)
    if match is None:
        return None
    size = float(match["n"])
    if match["sign"] == "-":
        down = True
    unit = match["unit"]
    if unit.startswith(("bp", "basis")):
        return {"add": round((-size if down else size) / 10_000, 10)}
    if unit.startswith(("point", "percentage", "pp")) or (
        # "Interest rates up 1%" means one point on the rate; the proposal says so.
        name in ("interest", "inflation") and size <= 5
    ):
        return {"add": round((-size if down else size) / 100, 10)}
    factor = round(1 + (-size if down else size) / 100, 10)
    return {"multiply_by": factor} if factor > 0 else None


def parse_changes(text: str) -> list[Json]:
    """Every assumption change in a sentence: "15% more deaths and lapses down 10%"."""
    text = text.lower()
    both = BOTH.search(text) is not None
    text = BOTH.sub(" up ", text)
    text, ranges = _ranges(text)
    found: list[Json] = []
    waiting: list[tuple[str, str]] = []
    for part in re.split(r"\band\b|\bthen\b|\bplus\b|\bwith\b|,|;|\.(?!\d)", text):
        name = changes.family(part)
        amount = _amount(part, name or "")
        if name is None and amount is not None and re.search(r"\brates?\b|\bbps?\b", part):
            name, amount = "interest", _amount(part, "interest")  # "rates +50bps"
        if name is None:
            continue
        if amount is None:  # "lapses and expenses up 10%"
            waiting.append((name, part))
            continue
        for each, words in [*waiting, (name, part)]:
            size = _amount(part, each)
            assert size is not None
            change: Json = {"assumption": each, **size}
            for marker in re.findall(r"§(\d+)§", words):
                change |= ranges[int(marker)]
            sex = SEX.search(words)
            if sex:
                change["column"] = {"women": "female", "men": "male"}.get(sex[1], sex[1])
            found.append(change)
            if both:
                other = {k: v for k, v in change.items() if k not in size}
                if "add" in size:
                    found.append(other | {"add": -size["add"]})
                elif size["multiply_by"] < 2:
                    found.append(other | {"multiply_by": round(2 - size["multiply_by"], 10)})
        waiting = []
    return found


def _product(text: str, products: Mapping[str, Json]) -> str | None:
    names = {code.lower().replace("_", " "): code for code in products}
    names |= {info["label"].lower(): code for code, info in products.items()}
    names |= {name: code for name, code in NICKNAMES.items() if code in products}
    plain = re.sub(r"[-_]", " ", text)
    plain = re.sub(r"\bthe term\b(?! (?:book|product|life|policies|run)\b)|\bterms\b", " ", plain)
    for name in sorted(names, key=len, reverse=True):
        if re.search(rf"\b{re.escape(name)}\b", plain):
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
    if re.search(r"\b(last|latest|previous) (two|2|pair)\b|\btwo runs\b", text):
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
    if named[0] in ("latest", "last") and named[1] in ("previous", "one before", "it", "before"):
        named = ["previous", "latest"]
    return {"run_a": named[0], "run_b": named[1]}


def _with(tool: str, **given: Any) -> Ask:
    return tool, {key: value for key, value in given.items() if value not in (None, [], {})}


def _report(said: str, measure: str | None) -> Ask | None:
    """Something to send to a person who was not there."""

    def has(pattern: str) -> bool:
        return re.search(pattern, said) is not None

    reader = READER.search(said)
    if not has(
        r"\bwrit\w+ (?:\w+ )?up\b|\bwrite[- ]?up\b|\breport\b|\bmemo\b|\bone[- ]pager\b"
    ) and not (reader and has(r"\b(?:explain|tell|write|say|show|summar\w+|send|brief|prepare)\b")):
        return None
    who = reader[1] if reader else ""
    if who != "management":
        who = who and f"the {who.upper() if len(who) == 3 else who}"
    named = has(r"\bpolicy (?:numbers?|ids?)\b|\bname the policies\b|\bwith .*\bpolicies\b")
    size = re.search(r"\b(\d{1,2}) (?:\w+ )?policies\b", said)
    if has(r"\b(?:without|no) (?:any )?polic"):
        named = False
    runs = _runs(said)
    moved = has(r"\bchang|\bmove|differ|increas|decreas|\bfell\b|\brose\b|\bris(?:e|en)\b|\bfall")
    return _with(
        "propose_report",
        about="change" if moved or runs else None,
        audience=who or None,
        measure=measure,
        policies=(int(size[1]) if size else 10) if named else None,
        **runs,
    )


def understand(text: str, products: Mapping[str, Json]) -> Ask | None:
    """The tool a request means, or None."""
    said = re.sub(r"\s+", " ", text.lower().replace("’", "'")).strip(" ?!.")
    if not said:
        return None
    product, measure = _product(said, products), _measure(said)

    def has(pattern: str) -> bool:
        return re.search(pattern, said) is not None

    if has(r"\b(build|create|design|make|add)\b.*\bproduct\b"):
        return "open_screen", {"screen": "builds"}
    if has(r"\b(?:import|upload|load|bring in|use)\b.*\b(?:policies|data|file|list|extract)\b"):
        return "open_screen", {"screen": "import"}
    if has(r"\b(demo|sample|example|invented|dummy|test data)\b"):
        size = re.search(r"\b(\d{2,4})\b", said.replace(",", ""))
        return _with(
            "propose_demo", product=product or "TERM", policies=int(size[1]) if size else None
        )
    if has(r"workbook|excel|spreadsheet|\bxlsx\b"):
        size = re.search(r"\b(\d{1,2}) (?:policies|policy)\b", said)
        named = re.search(r"\bpolic(?:y|ies) ((?:[a-z]*[-_]?\d+(?:, ?| and |\b))+)", said)
        ids = re.findall(r"[a-z]*[-_]?\d+", named[1]) if named else []
        first = int(size[1]) if size and not ids else None
        return _with("propose_workbook", policies=ids, first=first, product=product)
    asked = parse_changes(said)
    report = None if asked else _report(said, measure)
    if report:
        return report
    match = re.search(
        r"^(?:open|go to|take me to|show me)(?: the)? ([a-z ]+?)(?: page| screen)?$", said
    )
    if has(r"^(?:open|go to|show me) (?:it|that|this|(?:that|this|the) run)$"):
        return "open_screen", {"screen": "results"}
    if match and match[1] in SCREENS:
        return "open_screen", {"screen": SCREENS[match[1]]}
    asked = parse_changes(said)
    combined = has(r"\btogether\b|\bcombined\b|\binteract|\bat once\b|\bjoint")
    if (
        (len(asked) > 1 and has(r"\b(?:impacts?|effects?)\b|\btable\b"))
        or (len(asked) > 1 and combined and has(r"\beach\b|\balone\b|\bown\b|separate|interact"))
        or (
            not asked
            and has(
                r"\b(?:impacts?|effects?)\b.*\bassumptions?\b|\bassumptions?\b.*\b(?:impacts?|effects?)\b"
            )
        )
    ):
        return _with(
            "propose_impacts", changes=asked, products=_products(said, products), measure=measure
        )
    if has(r"\bsensi|tornado|stress test|what if .*\beach\b|one at a time|separately"):
        return _with("propose_sensitivities", changes=asked, product=product, measure=measure)
    if asked:
        if BOTH.search(said):
            return _with("propose_sensitivities", changes=asked, product=product, measure=measure)
        return _with("propose_run", changes=asked, product=product, measure=measure)
    if has(
        r"\b(which|largest|biggest|top)\b.*\bpolic(y|ies)\b|policies behind|\bmovers\b"
        r"|\bcontributors?\b"
    ):
        size = re.search(
            r"\b(?:top|which) (\d{1,2}|\w+)\b|\b(\d{1,2}|\w+) (?:largest|biggest|policies)", said
        )
        word = next((w for w in (size.groups() if size else ()) if w), "")
        count = int(word) if word.isdigit() else COUNTS.get(word)
        return _with("largest_policies", count=count, measure=measure, **_runs(said))
    if has(
        r"\bmove[ds]?\b|movement|\bhow (?:did|has|have) .*\bchanged?\b"
        r"|\bwhat (?:has )?changed|\bwhy\b|what (?:drove|caused)"
        r"|attribut|\breconcil|\bdriv(?:ers?|ing)\b|\bwalk\b"
        r"|bridge|explain the (?:change|difference)"
    ):
        return _with("explain_movement", measure=measure, **_runs(said))
    if has(r"\bparameters?\b"):
        named = re.search(
            r"(?:does|is|explain|about)(?: the)? (?:parameter )?(.+?)"
            r" (?:parameter )?(?:do|for|mean)$",
            said,
        )
        every = re.compile(r"\b(?:each|every|all|these|those|parameters?)\b")
        one = named[1] if named and not every.search(named[1]) else None
        return _with("explain_parameters", product=product, parameter=one)
    if has(r"\bhow (?:does|do)\b.*\bwork|\bwhat is this product\b|\babout this product\b"):
        if product or has(r"\b(?:product|this|it)\b"):
            return _with("describe_product", product=product)
    if has(r"\bcompare\b|comparison|\bdiff\b|side by side|\bdifferen(?:ce|t)\b|\bversus\b|\bvs\b"):
        return _with("compare_runs", measure=measure, **_runs(said))
    if has(
        r"\btrace\b|come from|formula|made (?:of|from|up)"
        r"|how do (?:we|you|i) (?:get|arrive)\b|how (?:is|was|do you|are) "
        r".*(?:calculated|worked out|computed|get)"
    ):
        return _with("trace_figure", measure=measure)
    if measure and has(
        r"over time|by (?:month|year)|each (?:month|year)|projection|\bchart\b|\bplot\b|\bgraph\b"
    ):
        return _with("show_series", measure=measure)
    if has(
        r"\b(show|see|what|display|view|list)\b.*\b(rates?|table|curve|assumptions?)\b"
        r"|^[a-z ]{3,30} (?:rates|table|curve|assumptions)$"
    ):
        name = changes.family(said)
        table = re.search(r"\b([a-z0-9]+(?:_[a-z0-9]+)+)\b", said)
        if table or name:
            return _with("show_table", table=table[1] if table else name, product=product)
        if product:
            return "describe_product", {"product": product}
    if has(
        r"^(please |can you |could you )?(run|value|revalue|rerun|start|do a (?:run|valuation))\b"
    ):
        return _with("propose_run", product=product, measure=measure)
    if has(r"\b(my|recent|latest|last|all|list|past|which|what)\b.*\bruns\b|^runs$"):
        return "list_runs", {}
    if has(r"\b(books?|workspaces?|portfolios?)\b"):
        return "list_books", {}
    if measure and has(
        r"^what(?:'?s| is| are| were) (?:the|our|my) .*\b(?:now|today|currently|at present)$"
    ):
        return "describe_run", {}
    if has(r"\b(results?|figures|summar\w+|last run|latest run|this run)\b"):
        found = RUN_ID.search(said)
        return _with("describe_run", run=found[0] if found else None)
    match = re.search(
        r"^(?:what (?:is|are|does)|define|explain|meaning of|tell me about|describe)"
        r"(?: an?| the)? (.+?)(?: mean| product)?$",
        said,
    )
    if match:
        if product and not measure:
            return "describe_product", {"product": product}
        return "explain_term", {"term": match[1]}
    return None
