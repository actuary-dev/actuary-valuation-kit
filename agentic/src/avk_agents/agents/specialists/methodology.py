"""Methodology researcher: offline recipes (plan sections 6.3 and 8.3).

Returns citations only, never numbers: definition findings whose sentences cite a passage. Each
finding carries topics in its id (`-floor`, `-x1`, ...), so the synthesiser can attach its
citation to the numeric findings on the same topic (A10). Regulation comes from the licensed
corpus when it holds the citation; otherwise the recipe falls back to the repository's own
documentation, and says so when nothing can be cited.
"""

from __future__ import annotations

from avk_agents.agents.gateway import ToolCallFailed
from avk_agents.agents.specialists.base import Work
from avk_agents.agents.text import DIGIT, cite, phrase
from avk_agents.schemas.docs import FormulaLineage, Passage

# (regime, citation, topic, statement) for the cross-basis mechanisms (plan 9.2).
REGULATORY: tuple[tuple[str, str, str, str], ...] = (
    (
        "ifrs17",
        "paragraph 44",
        "x1",
        "Under IFRS 17 the CSM is released to profit as service is provided, measured by "
        "coverage units",
    ),
    (
        "ifrs17",
        "paragraph B96",
        "x2",
        "Under IFRS 17 changes in fulfilment cash flows that relate to future service adjust the "
        "CSM rather than profit or loss",
    ),
    (
        "solvency_ii",
        "Delegated Regulation 2015/35 Article 37",
        "x4",
        "The Solvency II risk margin is a cost-of-capital amount over all the stresses, market "
        "risk included",
    ),
    (
        "solvency_ii",
        "Directive 2009/138/EC Article 101",
        "x5",
        "The Solvency II capital requirement covers market risk, so it can grow with exposure to "
        "fund values",
    ),
    (
        "solvency_ii",
        "Directive 2009/138/EC Article 77d",
        "x6",
        "The volatility adjustment changes the Solvency II discount curve",
    ),
)


async def search(work: Work, query: str, *, regulation: bool = False) -> Passage | None:
    scope = ["engine", "product", "regulation"] if regulation else ["engine", "product"]
    passages: list[Passage] = await work.docs(
        "search_methodology", query=query, scope=scope, product=work.product or None, k=1
    )
    return passages[0] if passages else None


def define(work: Work, statement: str, passage: Passage | None, topic: str) -> None:
    if passage is None:
        work.caveat(
            f"No passage was found to cite for: {statement[:1].lower()}{statement[1:]}.",
            topic=topic,
        )
        return
    work.finding(
        f"{statement} {cite(passage.passage_id)}.",
        citations=(passage.passage_id,),
        kind="definition",
        topic=topic,
    )


def formula_column(work: Work, measure: str) -> str | None:
    """`CASHFLOWS_GF_RESERVE_HELD_RESERVING` -> `gf_reserve_held` (the formula's column)."""
    semantic = work.run.runtime.semantic
    found = semantic.measures.get(measure)
    if found is None or found.column is None:
        return None
    column = found.column.removeprefix("CASHFLOWS_")
    for suffix in ("_RESERVING", "_BE", "_MC"):
        column = column.removesuffix(suffix)
    return column.lower()


async def lineage(work: Work, column: str, topic: str, passage: Passage | None) -> None:
    try:
        found: FormulaLineage = await work.docs(
            "explain_formula", product=work.product, column=column, depth=2
        )
    except ToolCallFailed:
        return
    parts = [d for d in found.dependencies if d.depth == 1 and d.kind != "builtin"]
    labels = [phrase(d.label or d.name.replace("_", " ")) for d in parts]
    names = list(dict.fromkeys(label for label in labels if not DIGIT.search(label)))
    whole = phrase(found.label or column.replace("_", " "))
    if not names or passage is None:
        return
    work.finding(
        f"The formula for the {whole} combines {', '.join(names)} {cite(passage.passage_id)}.",
        citations=(passage.passage_id,),
        kind="definition",
        topic=topic,
    )


async def _floor_lineage(work: Work, passage: Passage | None) -> None:
    """The formula lineage of the product's first floor measure, where it has one."""
    semantic = work.run.runtime.semantic
    floors = [
        m
        for m in semantic.measures.values()
        if m.function == "floors.bite" and m.applies_to(work.product) and m.products != "any"
    ]
    if floors:
        held = formula_column(work, floors[0].inputs[0])
        if held is not None:
            await lineage(work, held, "floor", passage)


async def lineage_reserves(work: Work) -> None:
    headline = work.task.inputs.get("headline", "")
    semantic = work.run.runtime.semantic
    label = semantic.measures[headline].label if headline in semantic.measures else headline
    guide = await search(work, f"{label} components floors")
    split = semantic.measures["ul.unit_reserve"].applies_to(work.product)
    define(
        work,
        "The product guide defines the reserve components"
        + (
            ", the unit and non-unit split and the floor rules" if split else " and the floor rules"
        ),
        guide,
        "reserve-unit",
    )
    await _floor_lineage(work, guide)


async def lineage_ifrs(work: Work) -> None:
    passage = await search(work, "contractual service margin roll-forward release coverage units")
    define(
        work,
        "The CSM roll-forward records new business, interest accretion, experience, "
        "assumption changes and the release, with the release stored as a negative movement",
        passage,
        "csm",
    )


async def lineage_capital(work: Work) -> None:
    passage = await search(work, "stress capital modules aggregation diversification")
    define(
        work,
        "Capital is the aggregate of the stress modules after diversification, with "
        "an operational-risk charge",
        passage,
        "capital",
    )


async def lineage_asymmetry(work: Work) -> None:
    passage = await search(work, "floors guarantees dynamic lapse non-linear shocks")
    define(
        work,
        "Floors, guarantees and dynamic lapse bounds make the response to a shock "
        "depend on its direction",
        passage,
        "floor-ladder-n3-n4",
    )
    await _floor_lineage(work, passage)


async def crossbasis_citations(work: Work) -> None:
    for regime, citation, topic, statement in REGULATORY:
        passage: Passage | None
        try:
            passage = await work.docs("get_regulatory_reference", regime=regime, citation=citation)
        except ToolCallFailed as failed:
            if failed.error.code not in ("not_found", "unavailable"):
                raise
            passage = await search(work, statement, regulation=True)
        define(work, statement, passage, topic)
