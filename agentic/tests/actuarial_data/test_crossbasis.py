"""Hand-calculated cross-basis movement bridge (plan sections 7 and 9.2)."""

from avk_agents.analytics.crossbasis import bridge, mapping_registry
from avk_agents.analytics.registry import ANALYTICS
from avk_agents.semantic.registry import capabilities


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
    assert rows["Market-risk growth"].sii == 7
    assert (rows["Unexplained"].ifrs, rows["Unexplained"].sii) == (2, 1)
    assert set(mapping_registry().products) == set(capabilities().products)
    assert ANALYTICS["crossbasis.bridge"].function is bridge
