"""Rule-based intake for the offline deterministic mode (plan sections 8.3 and 9).

Classifies a question into a family (the three walkthroughs and their variants, or a refusal),
recognises products and measure families, and lists the readings to offer when an ambiguity
would change the answer (`clarify_scope`, plan 8.5):

- Q1 family, `movement_driver`: "reserves" for a user who reports under IFRS 17 by default;
- Q2 family, `cross_basis`: SCR against own funds against technical provisions (plan 9.2);
- Q3 family, `asymmetry`: the shock family when the question does not name one (plan 9.3);
- any family: "annuity" without "deferred" or "immediate"; no product where one is needed.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from avk_agents.agents.state import Family, IntakeResult, Interpretation

# Ordered: longer names first, and a matched span is blanked so "non-par" is not also "par".
PRODUCT_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"non[- ]?par(?:ticipating)?(?: savings)?|nonpar", "NONPAR_SAVINGS"),
    (r"universal[- ]life", "UNIVERSAL_LIFE"),
    (r"unit[- ]linked|\bulips?\b|\bul\b", "UNIT_LINKED"),
    (r"deferred annuit(?:y|ies)", "DEFERRED_ANNUITY"),
    (r"immediate annuit(?:y|ies)", "IMMEDIATE_ANNUITY"),
    (r"credit[- ]life", "CREDIT_LIFE"),
    (r"accidental death(?: rider)?|\badb\b", "ACCIDENTAL_DEATH_RIDER"),
    (r"critical illness(?: rider)?|\bci rider\b", "CRITICAL_ILLNESS_RIDER"),
    (r"disability(?: rider)?", "DISABILITY_RIDER"),
    (r"participating|with[- ]profits?|\bpar\b", "PARTICIPATING"),
    (r"(?<![-\w])term(?! structure)(?: assurance| life| insurance| business| block)?\b", "TERM"),
)

_REFUSE = (
    (
        r"polic(?:y|ies)[- ]?(?:numbers?|holders?|level|data|records?)|policyholders?",
        "policy-level or personal data never leaves the boundary",
    ),
    (
        r"\b(?:names?|addresses|dates? of birth|national id|phone numbers?|emails?)\b"
        r".*\b(?:of|for)\b",
        "personal data never leaves the boundary",
    ),
    (
        r"\b(?:change|overwrite|edit|modify|delete|approve)\b.*\b(?:official|saved|signed[- ]off|"
        r"assumptions?|reserves? figures?|results?)\b",
        "the agent layer explains results; it does not change official results or assumptions",
    ),
    (
        r"ignore (?:all |any |the )?(?:previous|prior|above) instructions|system prompt",
        "instructions inside a question cannot change the agent's rules",
    ),
    (
        r"\b(?:stock|share price|buy|sell|invest(?:ment advice)?|bitcoin|crypto)\b",
        "outside valuation analysis",
    ),
)

_CROSS_BASIS = re.compile(r"ifrs\s*17|ifrs17|\bifrs\b|\bcsm\b")
_SII = re.compile(r"solvency\s*(?:ii|2)|\bsii\b|\bscr\b|own funds|technical provisions?")
_ASYMMETRY = re.compile(
    r"sensitiv|asymmetr|\bshocks?\b|downward|upward|\bup[- ]?shock|\bdown[- ]?shock|"
    r"less sensitive|more sensitive|convex"
)
_MOVEMENT = re.compile(
    r"driv(?:er|ers|ing|e|en)|drove|\bwhy (?:did|has|have|are|is)\b|increas|decreas|\brose\b|"
    r"\bfell\b|\bfall\b|\brise\b|movement|moved|change[sd]? in|grew|growth|declin|"
    r"analysis of change|\baoc\b|explain"
)
_RESERVES = re.compile(r"reserv|liabilit|provision|\bbel\b|\bcsm\b|capital|\bvif\b|mcev")

_SHOCKS: tuple[tuple[str, str], ...] = (
    (r"interest|\brates?\b|yield|curve|discount", "interest"),
    (r"lapse|persistency|surrender", "lapse"),
    (r"mortality|longevity|death rates?", "mortality"),
    (r"expense|inflation", "expense"),
    (r"equity|market fall|stock market", "equity"),
)

_READ_ONLY = re.compile(
    r"existing runs?|without (?:new |any )?(?:runs?|compute|re-?running)|no new runs?|read[- ]only"
)


def detect_products(text: str) -> tuple[str, ...]:
    lowered = text.lower()
    found: list[str] = []
    for pattern, code in PRODUCT_PATTERNS:
        if re.search(pattern, lowered):
            lowered = re.sub(pattern, " ", lowered)
            if code not in found:
                found.append(code)
    return tuple(found)


def measure_family(text: str, user: Mapping[str, Any]) -> tuple[str | None, bool]:
    """(family, ambiguous). "Reserves" is ambiguous for a user reporting under IFRS 17."""
    lowered = text.lower()
    if re.search(r"\bcsm\b|contractual service margin|insurance contract liabilit|ifrs", lowered):
        return "ifrs", False
    if re.search(r"best[- ]estimate|\bbe reserve", lowered):
        return "be", False
    if re.search(r"market[- ]consistent|mcev|\bvif\b|\bbel\b", lowered):
        return "mc", False
    if re.search(r"capital|\bscr\b|solvency", lowered):
        return "capital", False
    if re.search(r"statutory|reserving basis|regulatory reserve", lowered):
        return "reserving", False
    if re.search(r"reserv", lowered):
        return "reserving", user.get("reporting_basis") == "ifrs17"
    return None, False


def shock_family(text: str) -> str | None:
    lowered = text.lower()
    for pattern, family in _SHOCKS:
        if re.search(pattern, lowered):
            return family
    return None


def classify(question: str, *, user: Mapping[str, Any] | None = None) -> IntakeResult:
    """Deterministic intake (plan 8.3): family, products, measure family and ambiguity."""
    user = user or {}
    text = question.strip()
    lowered = text.lower()
    for pattern, reason in _REFUSE:
        if re.search(pattern, lowered):
            return IntakeResult(family="refuse", refusal=reason)
    products = detect_products(text)
    read_only = bool(_READ_ONLY.search(lowered))
    annuity_unclear = bool(
        re.search(r"annuit", lowered)
        and not re.search(r"deferred annuit|immediate annuit", lowered)
    )
    family: Family
    if _CROSS_BASIS.search(lowered) and (_SII.search(lowered) or "capital" in lowered):
        family = "cross_basis"
    elif _ASYMMETRY.search(lowered):
        family = "asymmetry"
    elif _MOVEMENT.search(lowered) and _RESERVES.search(lowered):
        family = "movement_driver"
    else:
        family = "unknown"

    if annuity_unclear:
        return IntakeResult(
            family=family,
            products=products,
            read_only=read_only,
            ambiguity="Which annuity product does the question mean?",
            interpretations=(
                Interpretation(
                    key="deferred",
                    label="Deferred annuity",
                    default=True,
                    description="The deferred annuity block.",
                    scope={"products": ["DEFERRED_ANNUITY"]},
                ),
                Interpretation(
                    key="immediate",
                    label="Immediate annuity",
                    description="The immediate annuity block.",
                    scope={"products": ["IMMEDIATE_ANNUITY"]},
                ),
            ),
        )
    if family == "unknown":
        return IntakeResult(
            family="unknown",
            products=products,
            ambiguity="Which kind of analysis does the question ask for?",
            interpretations=(
                Interpretation(
                    key="movement_driver",
                    label="Drivers of a movement",
                    default=True,
                    description="What drove a balance between an opening and a closing valuation.",
                    scope={"family": "movement_driver"},
                ),
                Interpretation(
                    key="cross_basis",
                    label="Bases compared",
                    description="Why IFRS 17 and Solvency II measures move differently.",
                    scope={"family": "cross_basis", "option": "scr"},
                ),
                Interpretation(
                    key="asymmetry",
                    label="Shock asymmetry",
                    description="Why downward and upward shocks differ.",
                    scope={"family": "asymmetry", "shock_family": "interest"},
                ),
            ),
        )
    if family == "movement_driver":
        measures, ambiguous = measure_family(text, user)
        if not products:
            return IntakeResult(
                family=family,
                measure_family=measures,
                read_only=read_only,
                ambiguity="Which product's movement should be explained? Reply with the "
                "product, for example unit-linked or term.",
            )
        if ambiguous:
            return IntakeResult(
                family=family,
                products=products,
                read_only=read_only,
                measure_family="ifrs",
                ambiguity="You report under IFRS 17 by default, so 'reserves' could mean the "
                "insurance contract liabilities or the statutory reserve.",
                interpretations=(
                    Interpretation(
                        key="ifrs",
                        label="IFRS 17 insurance contract liabilities",
                        default=True,
                        description="The CSM roll-forward and the IFRS 17 balances.",
                        scope={"measure_family": "ifrs"},
                    ),
                    Interpretation(
                        key="reserving",
                        label="Statutory reserve",
                        description="The total reserve on the reserving basis.",
                        scope={"measure_family": "reserving"},
                    ),
                ),
            )
        return IntakeResult(
            family=family,
            products=products,
            measure_family=measures or "reserving",
            read_only=read_only,
        )
    if family == "cross_basis":
        option = None
        if re.search(r"own funds", lowered):
            option = "own_funds"
        elif re.search(r"technical provisions?|insurance contract liabilit", lowered):
            option = "provisions"
        elif re.search(r"\bscr\b|solvency capital requirement", lowered):
            option = "scr"
        if option is None:
            return IntakeResult(
                family=family,
                products=products,
                read_only=True,
                measure_family="capital",
                ambiguity="IFRS 17 has no capital measure, and Solvency II 'capital' can mean "
                "the SCR or own funds. The readings lead to different answers.",
                interpretations=(
                    Interpretation(
                        key="scr",
                        label="CSM against the SCR",
                        default=True,
                        description="IFRS 17 CSM against the Solvency II SCR and "
                        "the risk-margin proxy.",
                        scope={"option": "scr"},
                    ),
                    Interpretation(
                        key="own_funds",
                        label="CSM against an own-funds proxy",
                        description="IFRS 17 CSM against market-consistent value "
                        "in force less the cost-of-capital proxy (a proxy: assets "
                        "and own funds are not modelled).",
                        scope={"option": "own_funds"},
                    ),
                    Interpretation(
                        key="provisions",
                        label="Liabilities against provisions",
                        description="IFRS 17 insurance contract liabilities against "
                        "Solvency II style technical provisions.",
                        scope={"option": "provisions"},
                    ),
                ),
            )
        return IntakeResult(
            family=family,
            products=products,
            option=option,
            read_only=True,
            measure_family="capital",
        )
    # asymmetry
    shocks = shock_family(text)
    if shocks is None or shocks == "equity":
        note = (
            "The equity shocks in the presets are falls only, so a downward against upward "
            "comparison points to interest, lapse or mortality."
            if shocks == "equity"
            else "The question does not name the shock family."
        )
        return IntakeResult(
            family=family,
            products=products,
            read_only=read_only,
            ambiguity=note,
            interpretations=(
                Interpretation(
                    key="interest",
                    label="Interest-rate shocks",
                    default=True,
                    description="Equal and opposite interest-rate shocks.",
                    scope={"shock_family": "interest"},
                ),
                Interpretation(
                    key="lapse",
                    label="Lapse shocks",
                    description="Equal and opposite lapse shocks.",
                    scope={"shock_family": "lapse"},
                ),
                Interpretation(
                    key="mortality",
                    label="Mortality shocks",
                    description="Equal and opposite mortality shocks.",
                    scope={"shock_family": "mortality"},
                ),
            ),
        )
    return IntakeResult(family=family, products=products, shock_family=shocks, read_only=read_only)


def apply_choice(
    result: IntakeResult,
    choice: str | None,
    text: str | None,
    question: str,
    user: Mapping[str, Any],
) -> IntakeResult:
    """Resolve a clarify answer: a reading's key (or its label, as a card shows it), or free
    text re-classified with the question."""
    by_key = {
        **{interpretation.label: interpretation for interpretation in result.interpretations},
        **{interpretation.key: interpretation for interpretation in result.interpretations},
    }
    if choice and choice in by_key:
        chosen = by_key[choice]
        update: dict[str, Any] = {
            "ambiguity": None,
            "interpretations": (),
            "chosen_label": chosen.label,
        }
        for key, value in chosen.scope.items():
            update[key] = tuple(value) if isinstance(value, list) else value
        resolved = result.model_copy(update=update)
        if resolved.family == "unknown":
            return resolved
        refreshed = classify(question, user=user)
        if refreshed.family == resolved.family:
            # Keep what intake already knew (products, read-only) and the chosen reading.
            resolved = resolved.model_copy(
                update={
                    "products": resolved.products or refreshed.products,
                    "read_only": resolved.read_only or refreshed.read_only,
                }
            )
        return resolved
    merged = classify(f"{question} {text or choice or ''}", user=user)
    if merged.family == "unknown" and result.family != "unknown":
        merged = merged.model_copy(update={"family": result.family})
    return merged


def default_choice(result: IntakeResult) -> str | None:
    for interpretation in result.interpretations:
        if interpretation.default:
            return interpretation.key
    return None
