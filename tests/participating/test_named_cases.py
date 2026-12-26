"""Named cases of a participating run against the independent model, on all three bases."""

import pytest

from avk.runs.cases import Case, Shock

from .conftest import VALUATION
from .oracle_inputs import oracle_basis
from .p2a_parity import compare_book

# The size of a stress in the independent model, and the same change written as a case.
CASES = {
    "deaths up": (1, "mortality", lambda size: Shock(0, 1 + size)),
    "more deaths in the first year": (2, "mortality", lambda size: Shock(size, 1, 0, 12)),
    "lapses up": (3, "lapse", lambda size: Shock(0, 1 + size)),
    "lapses down": (4, "lapse", lambda size: Shock(0, 1 - size)),
    "expenses up": (5, "expense", lambda size: Shock(0, 1 + size)),
    "inflation up": (6, "inflation", lambda size: Shock(size, 1)),
    "shares down": (7, "equity", lambda size: Shock(size, 1)),
}


@pytest.mark.parametrize("valuation", [False, True], ids=["cash flows", "value"])
@pytest.mark.parametrize("name", CASES)
def test_a_named_case_matches_the_independent_model(
    par_run, par_case, par_projection, parity_rows, tmp_path, name, valuation
):
    stress, channel, shock = CASES[name]
    folder = par_run.parent / "basis"
    size = oracle_basis(folder, parity_rows[0], VALUATION).stress_sizes[stress - 1]
    report = par_case(parity_rows)
    grids = par_projection(report=report, case=Case(name, {channel: shock(size)}))
    compared = compare_book(
        tmp_path,
        grids,
        parity_rows,
        folder,
        VALUATION,
        report.scenarios,
        0,
        stress=stress,
        valuation=valuation,
    )
    assert {column.partition("@")[2] for column in compared} >= {"reserving", "be", "mc"}
    assert not valuation or "net_outgo@be" in compared
