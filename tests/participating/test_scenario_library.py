import numpy as np
import polars as pl
import pytest

from avk.cli import main
from avk.esg.participating import par_scenarios
from avk.esg.supplied import SuppliedScenarios
from avk.inputs.par_scenario_paths import read_paths
from avk.products.participating.factory import SCENARIOS
from avk.runtime.errors import InputError


def test_library_formulas_and_parquet_round_trip(par_run, par_case, tmp_path):
    output = tmp_path / "paths.parquet"
    assert main(["scenarios", "participating", str(par_run), str(output)]) == 0
    base = par_case().scenarios
    horizon = base.variables["par_fund_return"].shape[1]
    library = SuppliedScenarios(output, SCENARIOS, {"Measure": "deterministic"}).generate(
        {}, horizon
    )
    assert library.provenance["central_id"] == "1"
    assert library.ids == tuple(map(str, range(1, 9)))
    np.testing.assert_array_equal(library.weights, np.full(8, 0.125))

    central = base.variables["par_fund_return"][0]
    np.testing.assert_allclose(library.variables["par_fund_return"][0], central, rtol=1e-12)
    paths = read_paths(pl.read_csv(par_run.parent / "basis/par_scenario_paths.csv"))
    recovery = [
        paths[0],
        {
            "id": 7,
            "name": "Crash",
            "kind": "crash",
            "size": 0.25,
            "recovery_years": 5,
            "expense_inflation_add": None,
        },
    ]
    crash = par_scenarios(
        base, recovery, gross_return=0.08, equity_weight=0.3, investment_expense=0.002
    )

    def monthly(annual):
        return (1 + annual) ** (1 / 12) - 1

    assert crash.variables["par_fund_return"][1, [0, 1, 2, 61, 62]] == pytest.approx(
        [0, -0.075, monthly(0.093), monthly(0.093), monthly(0.078)]
    )
    # The demo has a 25% equity allocation and 7.65% central net return.
    expected = [0.0765, 0.084, 0.069, 0.0765, 0.045, 0.084, 0.069, 0.0815]
    np.testing.assert_allclose(
        library.variables["par_fund_return"][:, 62],
        [monthly(rate) for rate in expected],
        rtol=1e-12,
    )
    assert library.variables["expense_inflation_add"][-1, 1] == pytest.approx(monthly(0.02))
    assert not library.variables["expense_inflation_add"][:, 0].any()
    for name in ("roi", "vroi", "reference_forward"):
        np.testing.assert_array_equal(
            library.variables[name], np.repeat(base.variables[name], 8, axis=0)
        )


@pytest.mark.parametrize(
    ("kind", "message"),
    [("unknown", "unknown kind"), ("crash", "requires size")],
)
def test_rejects_invalid_path_definition(kind, message):
    rows = pl.DataFrame(
        {
            "id": [1, 2],
            "name": ["Central", "Other"],
            "kind": ["central", kind],
            "size": [None, None],
            "recovery_years": [None, None],
            "expense_inflation_add": [None, None],
        }
    )
    with pytest.raises(InputError, match=message):
        read_paths(rows)
