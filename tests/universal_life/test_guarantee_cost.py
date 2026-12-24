"""The crediting floor: dominance over the unfloored credit, and the paired floor on/off
valuation on identical seeded paths with its standard error and driving scenarios."""

import json
import math
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from avk.api import ConfigError, guarantee_cost, run

from .conftest import CODE, policy_row

HULL_WHITE = {
    "Source": "generator",
    "Generator": "HullWhiteRatesESG",
    "Settings": {
        "Scenarios": 16,
        "Seed": 7,
        "Measure": "risk_neutral",
        "Mean_Reversion": 0.05,
        "Volatility": 0.03,
    },
}


def random_book(count: int, seed: int) -> list[dict[str, object]]:
    """Varied invented policies: accounts, floors (negative to high), options, patterns,
    frequencies and durations."""
    rng = np.random.default_rng(seed)
    rows = []
    for i in range(count):
        rows.append(
            policy_row(
                f"R{i}",
                int(rng.integers(1, 200)),
                **{
                    "Account Value": float(np.round(rng.uniform(0, 50000))),
                    "Minimum Credited Rate": float(np.round(rng.uniform(-0.02, 0.05), 4)),
                    "Death Benefit Option": ["Level", "Increasing"][int(rng.integers(0, 2))],
                    "Premium Pattern": int(rng.integers(0, 4)),
                    "Premium Frequency": [1, 2, 4, 12][int(rng.integers(0, 4))],
                    "Planned Premium": float(rng.choice([0.0, 1200.0, 6000.0])),
                    "Age at Policy Start": int(rng.integers(25, 60)),
                },
            )
        )
    return rows


def stochastic(book, floor: float, **settings) -> pl.DataFrame:
    book.parameters(crediting_floor_applies=floor)
    frame = book.run(
        Inputs={**book.cfg["Inputs"], "Scenarios": HULL_WHITE},
        Output_path=str(book.folder / f"floor-{floor:g}"),
        **settings,
    )
    return frame.with_columns(pl.col("Scenario").cast(pl.String)).sort(
        "Scenario", "Policy_Number", "Projection_Step"
    )


def test_floor_credit_dominates_the_unfloored_credit(book):
    """All else equal, interest credited with the floor is at least the interest without it
    when the account before crediting is positive: in month 1 both projections hold the same
    balance, and in every later month the floored account is at least the unfloored one."""
    book.policies(random_book(30, 3))
    on = stochastic(book, 1.0)
    off = stochastic(book, 0.0)
    assert on.select("Scenario", "Policy_Number", "Projection_Step").equals(
        off.select("Scenario", "Policy_Number", "Projection_Step")
    )
    first = pl.col("Projection_Step") == 1
    pre = on.filter(first).select(
        (
            pl.col("LEDGER_ACCOUNT_BEGIN_PP")
            + pl.col("LEDGER_ACCOUNT_DEPOSIT_PP")
            - pl.col("LEDGER_ACCOUNT_CHARGE_PP")
        ).alias("balance")
    )["balance"]
    same = off.filter(first).select(
        pl.col("LEDGER_ACCOUNT_BEGIN_PP")
        + pl.col("LEDGER_ACCOUNT_DEPOSIT_PP")
        - pl.col("LEDGER_ACCOUNT_CHARGE_PP")
    )
    assert (pre.to_numpy() == same.to_series().to_numpy()).all()
    credit_on = on.filter(first)["LEDGER_ACCOUNT_CREDIT_PP"].to_numpy()
    credit_off = off.filter(first)["LEDGER_ACCOUNT_CREDIT_PP"].to_numpy()
    positive = pre.to_numpy() > 0
    assert (credit_on[positive] >= credit_off[positive]).all()
    binds = on.filter(first)["CONTRACT_FLOOR_BINDS"].to_numpy() == 1
    assert (binds & positive).sum() > 10  # the property is exercised, not vacuous
    assert (credit_on[binds & positive] > credit_off[binds & positive]).all()
    assert (credit_on[~binds] == credit_off[~binds]).all()
    # Every month: the floor's credit is never negative, the credited rate never below the
    # declared rate, and (by induction) the floored account never below the unfloored one.
    assert on["CONTRACT_FLOOR_CREDIT"].min() >= 0
    assert off["CONTRACT_FLOOR_CREDIT"].abs().max() == 0
    in_term = on.filter(pl.col("CONTRACT_DECLARED_RATE") != 0)
    assert (in_term["CONTRACT_CREDITED_RATE"] >= in_term["CONTRACT_DECLARED_RATE"]).all()
    assert (
        on["LEDGER_ACCOUNT_END_PP"].to_numpy() >= off["LEDGER_ACCOUNT_END_PP"].to_numpy() - 1e-9
    ).all()
    assert (off["CONTRACT_FLOOR_BINDS"] == 0).all()
    assert on["CONTRACT_DECLARED_RATE"].min() < -0.005  # negative declared rates occur


@pytest.fixture
def stochastic_run(book, demo_folder):
    rows = pl.read_csv(demo_folder / "policies.csv").head(12).to_dicts()
    book.policies(rows + [policy_row("FLOOR3", **{"Minimum Credited Rate": 0.03})])
    return book.run_file(
        Inputs={**book.cfg["Inputs"], "Scenarios": HULL_WHITE}, Output_seriatim_cf_flag=0
    )


def test_paired_cost_is_the_mean_path_difference_with_its_standard_error(stochastic_run, tmp_path):
    cost = guarantee_cost(stochastic_run, output=tmp_path / "cost", top=4)
    folder = tmp_path / "cost"
    # Re-derive from each projection's own aggregate output.
    legs = {}
    for leg in ("floor_on", "floor_off"):
        frame = pl.read_csv(folder / leg / f"{CODE}_Base_aggregate_output.csv")
        legs[leg] = frame.filter(pl.col("Projection_Step") == 0).sort("Scenario")
    assert legs["floor_on"]["Scenario"].to_list() == list(range(1, 17))
    assert legs["floor_off"]["Scenario"].to_list() == list(range(1, 17))
    paths = (
        -legs["floor_on"]["MCEV_BEL_BE"].to_numpy() + legs["floor_off"]["MCEV_BEL_BE"].to_numpy()
    )
    assert cost.scenarios == 16 and cost.measure == "risk_neutral"
    assert cost.cost == pytest.approx(paths.mean(), rel=1e-12)
    assert cost.standard_error == pytest.approx(paths.std(ddof=1) / math.sqrt(16), rel=1e-9)
    assert cost.liability_with_floor - cost.liability_without_floor == pytest.approx(
        cost.cost, rel=1e-9
    )
    assert np.allclose(cost.paths["Guarantee_Cost"].to_numpy(), paths, rtol=1e-12, atol=1e-6)
    assert cost.cost > 0 and (paths >= 0).all()
    # Drivers: the largest contributions, in order, with their cumulative share.
    drivers = cost.drivers
    assert drivers.height == 4
    assert (
        drivers["Contribution"].to_list()
        == sorted(cost.paths["Contribution"].to_list(), reverse=True)[:4]
    )
    assert drivers["Cumulative_Share"].to_list() == pytest.approx(
        np.cumsum(drivers["Share_Of_Cost"].to_numpy()).tolist()
    )
    assert cost.paths["Share_Of_Cost"].sum() == pytest.approx(1.0, rel=1e-12)
    assert {"roi_average_10y", "roi_lowest_12m", "Floor_Binding_Months"} <= set(cost.paths.columns)
    # Low-return paths drive the cost.
    correlation = np.corrcoef(cost.paths["roi_average_10y"], cost.paths["Guarantee_Cost"])[0, 1]
    assert correlation < 0
    summary = json.loads((folder / "guarantee_cost_summary.json").read_text())
    assert summary["cost"] == cost.cost and summary["liability"] == "MCEV_BEL_BE"
    assert any("dynamic lapse" in note for note in cost.notes)
    assert pl.read_csv(folder / "guarantee_cost_drivers.csv").height == 4


def test_identical_paths_give_zero_cost_when_the_floor_never_binds(book, tmp_path):
    """Every floor far below any declared rate: the two projections differ only in the
    switch, so on identical paths every path's cost is exactly zero."""
    rows = [policy_row(f"P{i}", 13 * i + 1, **{"Minimum Credited Rate": -0.45}) for i in range(4)]
    book.policies(rows)
    path = book.run_file(Inputs={**book.cfg["Inputs"], "Scenarios": HULL_WHITE})
    cost = guarantee_cost(path, output=tmp_path / "zero")
    assert (cost.paths["Guarantee_Cost"] == 0).all()
    assert cost.cost == 0 and cost.standard_error == 0
    assert (cost.paths["Floor_Binding_Months"] == 0).all()


def test_deterministic_run_gives_the_intrinsic_value(book, tmp_path):
    book.policies(
        [
            policy_row("BINDS", **{"Minimum Credited Rate": 0.03}),
            policy_row("FREE", **{"Minimum Credited Rate": 0.01}),
        ]
    )
    cost = guarantee_cost(book.run_file(), output=tmp_path / "det")
    assert cost.scenarios == 1 and cost.standard_error is None
    assert cost.paths["Scenario"].to_list() == ["deterministic"]
    assert cost.cost > 0
    assert "intrinsic" in cost.notes[0]
    # Only the policy whose floor binds on the flat 2.5% declared rate contributes.
    free = guarantee_cost(
        book.policies([policy_row("FREE", **{"Minimum Credited Rate": 0.01})]).run_file(),
        output=tmp_path / "free",
    )
    assert free.cost == 0


def test_real_world_paths_are_labelled(stochastic_run, tmp_path):
    cfg = json.loads(Path(stochastic_run).read_text())
    settings = cfg["Inputs"]["Scenarios"]["Settings"]
    settings.update({"Measure": "real_world", "Market_Price_Of_Risk": 0.1, "Scenarios": 4})
    path = tmp_path / "real.json"
    path.write_text(json.dumps(cfg))
    cost = guarantee_cost(path, output=tmp_path / "real")
    assert cost.measure == "real_world"
    assert "not a market price" in cost.notes[0]


def test_guarantee_cost_refuses_other_runs(book, demo_folder, tmp_path):
    book.policies([policy_row("P")])
    cases = book.run_file(Cases=[{"Name": "up", "Shocks": {"lapse": {"Multiplicative": 1.5}}}])
    with pytest.raises(ConfigError, match="without Cases"):
        guarantee_cost(cases, output=tmp_path / "x")
    with pytest.raises(ConfigError, match="top"):
        guarantee_cost(book.run_file(), output=tmp_path / "y", top=0)


def test_product_without_a_floor_is_refused(tmp_path):
    from avk.demo.generate import generate

    path = generate(tmp_path, "NONPAR_SAVINGS", 4, 209)
    with pytest.raises(ConfigError, match="crediting floor switch"):
        guarantee_cost(path, output=tmp_path / "x")


def test_cli_prints_the_cost(stochastic_run, tmp_path, capsys):
    from avk.cli import main

    assert main(["guarantee-cost", str(stochastic_run), "--output", str(tmp_path / "c")]) == 0
    printed = capsys.readouterr().out
    assert "guarantee cost over 16 risk_neutral paths" in printed
    assert "standard error" in printed and "driving scenarios" in printed
    assert "from 16 independent paths" in printed
    run(stochastic_run)  # the run file itself still runs with the floor as configured


def test_path_features_read_tile_by_tile(stochastic_run, monkeypatch):
    """A generated set is read a tile at a time; the features equal the whole set's."""
    from avk.api import check
    from avk.esg.base import DeferredScenarios
    from avk.model.data import ScenarioSet
    from avk.runs import guarantee_cost as module

    scenarios = check(stochastic_run).scenarios
    assert isinstance(scenarios, DeferredScenarios)
    monkeypatch.setattr(module, "FEATURE_TILE", 5)  # 16 paths: tiles of 5, 5, 5 and 1
    tiled = module._path_features(scenarios)
    whole = module._path_features(
        ScenarioSet(
            dict(scenarios.variables), scenarios.ids, scenarios.weights, scenarios.measure, {}
        )
    )
    for name in ("roi_average_10y", "roi_lowest_12m"):
        assert np.array_equal(tiled[name], whole[name])
        assert len(tiled[name]) == 16


@pytest.fixture
def antithetic_run(book):
    book.policies([policy_row("P", **{"Minimum Credited Rate": 0.03})])
    (book.folder / "assets.csv").write_text("variable,volatility\nroi,0.16\n")
    (book.folder / "correlations.csv").write_text("risk,other,value\nroi,roi,1\n")
    scenarios = {
        "Source": "generator",
        "Generator": "MultiAssetLognormalESG",
        "Settings": {
            "Scenarios": 4,
            "Seed": 7,
            "Measure": "risk_neutral",
            "Risk_Free": "reference_forward",
            "Assets": "assets.csv",
            "Correlations": "correlations.csv",
            "Antithetic": True,
        },
    }
    return book.run_file(Inputs={**book.cfg["Inputs"], "Scenarios": scenarios})


def _two_pair_error(values):
    first = (values[0] + values[1]) / 2
    second = (values[2] + values[3]) / 2
    return abs(second - first) / 2


def test_antithetic_guarantee_cost_uses_pair_means(antithetic_run, tmp_path, capsys):
    from avk.cli import main

    folder = tmp_path / "paired"
    assert main(["guarantee-cost", str(antithetic_run), "--output", str(folder)]) == 0
    printed = capsys.readouterr().out
    liabilities = []
    for leg in ("floor_on", "floor_off"):
        frame = pl.read_csv(folder / leg / f"{CODE}_Base_aggregate_output.csv")
        at_valuation = frame.filter(pl.col("Projection_Step") == 0).sort("Scenario")
        assert at_valuation["Scenario"].to_list() == [1, 2, 3, 4]
        liabilities.append(-at_valuation["MCEV_BEL_BE"].to_numpy())
    on, off = liabilities
    expected = _two_pair_error(on - off)
    assert expected > 0
    summary = json.loads((folder / "guarantee_cost_summary.json").read_text())
    assert summary["standard_error"] == pytest.approx(expected, rel=1e-12)
    assert summary["standard_error_with_floor"] == pytest.approx(_two_pair_error(on), rel=1e-12)
    assert summary["standard_error_without_floor"] == pytest.approx(_two_pair_error(off), rel=1e-12)
    assert summary["independent_units"] == 2 and summary["paths_per_unit"] == 2
    assert summary["standard_error_reason"] is None
    paths = pl.read_csv(folder / "guarantee_cost_paths.csv")
    assert paths.columns[-1] == "Simulation_Unit"
    assert paths["Simulation_Unit"].to_list() == [0, 0, 1, 1]
    assert "guarantee cost over 4 risk_neutral paths" in printed
    assert f"standard error {expected:,.2f} from 2 independent pairs" in printed


def test_supplied_guarantee_cost_uses_only_stated_design(antithetic_run, tmp_path):
    from avk.api import check
    from avk.esg.library import write_parquet
    from avk.model.data import ScenarioSet

    generated = check(antithetic_run).scenarios
    assert generated is not None
    legacy = ScenarioSet(
        generated.variables,
        generated.ids,
        generated.weights,
        generated.measure,
        generated.provenance,
        generated.seeds,
    )
    parquet = write_parquet(legacy, tmp_path / "legacy.parquet")
    config = json.loads(antithetic_run.read_text())
    settings = {"Measure": "risk_neutral"}
    config["Inputs"]["Scenarios"] = {
        "Source": "parquet",
        "Path": str(parquet),
        "Settings": settings,
    }
    path = tmp_path / "supplied.json"
    path.write_text(json.dumps(config))
    unstated = guarantee_cost(path, output=tmp_path / "unstated")
    assert unstated.standard_error is None
    assert unstated.standard_error_reason in unstated.notes
    assert "Paths_Per_Unit" in unstated.standard_error_reason
    assert "avk.paths_per_unit" in unstated.standard_error_reason
    assert unstated.paths.schema["Simulation_Unit"] == pl.Int64
    assert unstated.paths["Simulation_Unit"].null_count() == 4

    settings["Paths_Per_Unit"] = 2
    path.write_text(json.dumps(config))
    stated = guarantee_cost(path, output=tmp_path / "stated")
    assert stated.cost == unstated.cost
    assert stated.standard_error == pytest.approx(
        _two_pair_error(unstated.paths["Guarantee_Cost"].to_numpy()), rel=1e-12
    )
    assert stated.paths["Simulation_Unit"].to_list() == [0, 0, 1, 1]
