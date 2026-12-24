"""Hand-calculated cross-basis movement bridge (plan sections 7 and 9.2)."""

import pytest

from avk_agents.analytics.crossbasis import bridge, diversification, mapping_registry
from avk_agents.analytics.registry import ANALYTICS
from avk_agents.semantic.registry import capabilities, load


def test_bridge_residuals_close_each_basis_independently() -> None:
    # IFRS 100 + 4 + 1 - 15 + 2 = 92. SCR 50 + 2 + 3 + 4 + 1 = 60.
    rows = {
        row.line: row
        for row in bridge(
            {"opening": 100, "new_business": 4, "interest": 1, "release": -15, "closing": 92},
            {
                "opening": 50,
                "new_business": 2,
                "market_equity": 3,
                "market_interest": 4,
                "closing": 60,
            },
        )
    }
    assert rows["Release"].sii is None
    assert rows["Market risk"].sii == 7
    assert rows["Life underwriting risk"].sii is None  # no module of the line was supplied
    assert (rows["Unexplained"].ifrs, rows["Unexplained"].sii) == (2, 1)
    assert set(mapping_registry().products) == set(capabilities().products)
    assert ANALYTICS["crossbasis.bridge"].function is bridge


def test_diversification_is_combined_capital_less_the_modules() -> None:
    # Combined 90 against modules 40 + 30 + 50 = 120: diversification is 90 - 120 = -30.
    assert diversification(90.0, [40.0, 30.0, 50.0]) == -30.0
    assert ANALYTICS["crossbasis.diversification"].tolerance == "value"
    with pytest.raises(ValueError, match="module"):
        diversification(90.0, [])


def test_capital_modules_close_the_solvency_ii_side_by_the_engine_identity() -> None:
    """Total 100 -> 103 (+3), combined 92 -> 94 (+2), operational 8 -> 9 (+1).

    Module movements: mortality -1, lapse -4, expense +0.5, catastrophe +0.5 (life -4);
    equity +6, interest +1 (market +7). Diversification moves by the combined capital's
    movement less the modules': 2 - (-4 + 7) = -1. The lines add to -4 + 7 - 1 + 1 = 3, the
    capital movement, so nothing is unexplained: total = combined + operational.
    """
    sii = {
        "opening": 100.0,
        "life_mortality": -1.0,
        "life_lapse": -4.0,
        "life_expense": 0.5,
        "life_catastrophe": 0.5,
        "market_equity": 6.0,
        "market_interest": 1.0,
        "diversification": diversification(2.0, [-1.0, -4.0, 0.5, 0.5, 6.0, 1.0]),
        "operational": 1.0,
        "closing": 103.0,
    }
    rows = {row.line: row for row in bridge({"opening": 1.0, "closing": 1.0}, sii)}
    assert rows["Life underwriting risk"].sii == -4.0
    assert rows["Market risk"].sii == 7.0
    assert rows["Diversification"].sii == -1.0
    assert rows["Operational risk"].sii == 1.0
    assert rows["Unexplained"].sii == 0.0
    # Without the diversification line its -1 stays unexplained: no line is forced to close.
    del sii["diversification"]
    rows = {row.line: row for row in bridge({"opening": 1.0, "closing": 1.0}, sii)}
    assert rows["Diversification"].sii is None
    assert rows["Unexplained"].sii == -1.0


def test_semantic_module_sets_match_the_bridge_keys() -> None:
    """Every module a diversification measure correlates names a module line of the bridge."""
    layer, mapping = load(), mapping_registry()
    lines = {key for row in mapping.bridge if row.match == "any" for key in row.sii}
    keyed = [m for m in layer.measures.values() if m.function == "crossbasis.diversification"]
    covered: set[str] = set()
    for measure in keyed:
        assert measure.inputs[0] == "capital.combined"
        assert {mapping.sii_keys[key] for key in measure.inputs[1:]} <= lines, measure.key
        assert mapping.sii_keys[measure.key] == "diversification"
        assert measure.products != "any"
        covered.update(measure.products)
    capital = {
        p for p in capabilities().products if "StressCapital" in capabilities().product(p).run_types
    }
    assert covered == capital
