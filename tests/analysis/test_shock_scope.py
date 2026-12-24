import json
from pathlib import Path

import numba
import polars as pl
import pytest

from avk.api import shock_scope
from avk.demo.generate import generate
from avk.products.registry import ProductRegistry
from avk.products.rider.factory import RiderFactory
from avk.runs.compile import product_ir
from avk.runs.operator.dictionary import formula
from avk.runtime.errors import ConfigError, OutputError

from .conftest import settings


def _constant(folder: Path, table: str, value: float) -> None:
    path = folder / "basis" / f"{table}.csv"
    pl.read_csv(path).with_columns(pl.lit(value).alias("value")).write_csv(path)


def _row(rows, *, side="direct", source="table", effect=None):
    found = rows.filter((pl.col("Side") == side) & (pl.col("Rate_Source") == source))
    if effect is not None:
        found = found.filter(pl.col("Effect_Measure") == effect)
    return found.row(0, named=True)


def test_neutral_windowed_inflation_shock_affects_no_policies(tmp_path):
    book = generate(tmp_path, "TERM", 15, 209)
    config = settings(
        book,
        "neutral.json",
        Cases=[
            {
                "Name": "neutral",
                "Shocks": {
                    "inflation": {
                        "Multiplicative": 1.0,
                        "Additive": 0,
                        "Start_Month": 2,
                        "End_Month": 2,
                    }
                },
            }
        ],
    )
    result = shock_scope(config)
    assert result.rows.select("Policies", "Affected_Policies").rows() == [(15, 0)]
    assert any("is neutral" in warning for warning in result.warnings)


def test_shock_scope_refuses_to_overwrite_its_run_file(tmp_path):
    generate(tmp_path, "TERM", 2, 209)
    config = settings(tmp_path / "cases.json", "shock_scope.json")
    original = config.read_bytes()
    with pytest.raises(OutputError, match="shock_scope.json.*input"):
        shock_scope(config, output=tmp_path)
    assert config.read_bytes() == original
    assert not (tmp_path / "shock_scope.csv").exists()


@pytest.fixture
def credit(tmp_path):
    generate(tmp_path, "CREDIT_LIFE", 2, 209)
    path = tmp_path / "policies.csv"
    pl.read_csv(path).with_columns(
        pl.lit("2025-12-01").alias("Policy start date"),
        pl.lit(5).alias("Policy Term (Years)"),
        pl.lit(240000.0).alias("Loan Amount"),
        pl.lit(0).alias("Reducing SA"),
    ).write_csv(path)
    for table, rate in {
        "mortality": 0.12,
        "mortality_loadings_credit_life": 1.0,
        "reinsurance_mortality_credit_life": 0.12,
        "lapse_rates_credit_life": 0.0,
    }.items():
        _constant(tmp_path, table, rate)
    return tmp_path / "cases.json"


def test_credit_flat_and_table(credit):
    path = credit.parent / "policies.csv"
    pl.read_csv(path).with_columns(pl.Series("Mortality Table Loading Flag", [0, 1])).write_csv(
        path
    )
    config = settings(
        credit,
        "mixed.json",
        Cases=[
            {
                "Name": "mortality",
                "Shocks": {"mortality": {"Multiplicative": 1.15, "Start_Month": 1, "End_Month": 2}},
            }
        ],
    )
    result = shock_scope(config, output=credit.parent / "scope")
    flat = _row(result.rows, source="flat", effect="death_benefits")
    table = _row(result.rows, effect="death_benefits")
    assert flat["Policies"] == table["Policies"] == 1
    assert flat["Affected_Policies"] == 0
    assert table["Affected_Policies"] == 1
    assert flat["Amount_At_Risk_Years"] == pytest.approx(240000 * (1 + 0.9982 ** (1 / 12)) / 12)
    expected = 240000 * (1 + 0.88 ** (1 / 12)) / 12
    assert table["Amount_At_Risk_Years"] == pytest.approx(expected)
    assert table["Affected_Amount_At_Risk_Years"] == pytest.approx(expected)
    assert table["Effect_Base"] == pytest.approx(240000 * (1 - 0.88 ** (2 / 12)))
    assert table["Effect_Shocked"] == pytest.approx(240000 * (1 - 0.862 ** (2 / 12)))
    assert _row(result.rows, side="ceded")["Affected_Policies"] == 2
    payload = json.loads((credit.parent / "scope/shock_scope.json").read_text())
    assert payload["rows"] == result.rows.to_dicts()
    assert payload["definitions"]
    assert (credit.parent / "scope/shock_scope.csv").is_file()


def test_credit_all_flat(credit):
    result = shock_scope(credit)
    direct = _row(result.rows, source="flat", effect="death_benefits")
    ceded = _row(result.rows, side="ceded", effect="reins_premiums")
    assert direct["Affected_Policies"] == 0
    assert direct["Effect_Change"] == 0.0
    assert ceded["Affected_Policies"] == 2
    assert ceded["Effect_Change"] != 0.0
    assert any("2" in w and "does not move flat rates" in w for w in result.warnings)
    assert any("direct and ceded" in w for w in result.warnings)


@pytest.fixture
def term(tmp_path):
    generate(tmp_path, "TERM", 2, 209)
    path = tmp_path / "policies.csv"
    pl.read_csv(path).with_columns(
        pl.lit("2025-12-01").alias("Policy Start Date"),
        pl.lit(5).alias("Policy Term (Years)"),
        pl.lit(5).alias("Premium Payment Term"),
        pl.lit(240000.0).alias("Sum Assured"),
        pl.lit("NS").alias("Smoking Status"),
    ).write_csv(path)
    for table, rate in {
        "mortality": 0.12,
        "reinsurance_mortality": 0.12,
        "lapse_rates_term": 0.0,
    }.items():
        _constant(tmp_path, table, rate)
    return tmp_path / "cases.json"


def test_term_window_and_cap(term):
    config = settings(
        term,
        "window.json",
        Cases=[
            {
                "Name": "window",
                "Shocks": {
                    "mortality": {"Multiplicative": 1.15, "Start_Month": 13, "End_Month": 24}
                },
            }
        ],
    )
    rows = shock_scope(config).rows
    direct = _row(rows)
    expected = 2 * 240000 / 12 * sum(0.88 ** ((month - 1) / 12) for month in range(13, 25))
    assert direct["Amount_At_Risk_Years"] == pytest.approx(expected)
    for side in ("direct", "ceded"):
        assert _row(rows, side=side)["Affected_Policies"] == 2
        assert _row(rows, side=side)["Affected_Share"] == 1.0
    for table in ("mortality", "reinsurance_mortality"):
        _constant(term.parent, table, 1.0)
    capped = shock_scope(term)
    assert _row(capped.rows)["Amount_At_Risk_Years"] == 40000.0
    assert _row(capped.rows)["Affected_Policies"] == 0
    assert any("changes nothing" in w for w in capped.warnings)


def test_isolated_shocks_and_fallback(term):
    result = shock_scope(
        settings(
            term,
            "isolated.json",
            Cases=[
                {
                    "Name": "both",
                    "Shocks": {
                        "mortality": {"Multiplicative": 1.15},
                        "interest": {"Additive": 0.01},
                    },
                },
                {"Name": "neutral", "Shocks": {"mortality": {"Additive": 0, "Multiplicative": 1}}},
                {"Name": "exit", "Shocks": {}, "Mass_Lapse": 0.25},
                {"Name": "interest only", "Shocks": {"interest": {"Additive": 0.01}}},
            ],
        )
    )
    rows = result.rows
    both = rows.filter(pl.col("Case") == "both").drop("Case")
    assert both.filter(pl.col("Shock") == "mortality").equals(shock_scope(term).rows.drop("Case"))
    interest = both.filter(pl.col("Shock") == "interest")
    assert interest.equals(rows.filter(pl.col("Case") == "interest only").drop("Case"))
    for shock in ("interest", "mass_lapse"):
        row = _row(rows.filter(pl.col("Shock") == shock), side="all", source="all")
        assert row["Affected_Policies"] == row["Policies"] == 2
        assert row["Amount_At_Risk_Years"] is None
    assert any("is neutral" in w for w in result.warnings)
    assert rows.filter(pl.col("Case") == "neutral")["Affected_Policies"].max() == 0
    with pytest.raises(ConfigError, match="needs.*case"):
        shock_scope(term.with_name("valuation.json"))


@pytest.mark.parametrize(
    "code",
    [
        "TERM",
        "CREDIT_LIFE",
        "ACCIDENTAL_DEATH_RIDER",
        "CRITICAL_ILLNESS_RIDER",
        "DISABILITY_RIDER",
    ],
)
def test_channels_cover_direct_formula_reads(code):
    factory = ProductRegistry.default().for_code(code)
    assert {"mortality", "lapse"} <= factory.shock_channels.keys()
    quantities = product_ir(factory.definition()).quantities
    for shock in ("mortality", "morbidity", "lapse"):
        parameters = (f"{shock}_add", f"{shock}_mult")
        seen = set()
        for quantity in quantities:
            if quantity.basis not in (None, "be") or quantity.name in parameters:
                continue
            found = formula(factory, quantity.name, quantity.basis)
            assert found is not None
            if any(parameter in found.expression for parameter in parameters):
                seen.add(quantity.name)
        assert seen == {channel.rate for channel in factory.shock_channels.get(shock, ())}


def test_scope_is_bitwise_stable(tmp_path):
    generate(tmp_path, "TERM", 1100, 209)
    config = tmp_path / "cases.json"
    before = numba.get_num_threads()
    try:
        numba.set_num_threads(1)
        first = shock_scope(settings(config, "small.json", Batch_Size=1024, Projection_Term=2))
        numba.set_num_threads(4)
        second = shock_scope(settings(config, "large.json", Batch_Size=4096, Projection_Term=2))
    finally:
        numba.set_num_threads(before)
    assert first.rows.write_csv() == second.rows.write_csv()
    assert first.warnings == second.warnings


def test_months_before_cover_starts_are_not_exposed(term):
    """Cover from March 2026 is not at risk in January, the first month after the valuation."""
    policies = term.parent / "policies.csv"
    start = pl.lit("2026-03-01").alias("Policy Start Date")
    pl.read_csv(policies).with_columns(start).write_csv(policies)
    shock = {"Multiplicative": 1.5, "Start_Month": 1, "End_Month": 1}
    config = settings(term, "january.json", Cases=[{"Name": "jan", "Shocks": {"mortality": shock}}])
    for row in shock_scope(config).rows.iter_rows(named=True):
        assert (row["Policies"], row["Amount_At_Risk_Years"]) == (0, 0.0)
        assert row["Affected_Share"] is None


def test_an_undefined_shocked_cashflow_is_reported(tmp_path, monkeypatch):
    """Adding 100% to morbidity takes the loaded rate above one. The ceded premium is then
    undefined for the five policies on cover in January (the sixth starts in February), and its
    total of zero is not a saving. The rider's own check refuses such a rate, so it is switched
    off here: the report must not depend on every product having one."""
    monkeypatch.setattr(RiderFactory, "decrement_issues", lambda *args: [])
    book = generate(tmp_path, "CRITICAL_ILLNESS_RIDER", 6, 209)
    shock = {"Additive": 1.0, "Start_Month": 1, "End_Month": 1}
    config = settings(book, "high.json", Cases=[{"Name": "high", "Shocks": {"morbidity": shock}}])
    result = shock_scope(config)
    assert _row(result.rows, side="ceded")["Effect_Shocked"] == 0.0
    assert any("reins_premiums is undefined for 5 policies" in w for w in result.warnings)


def test_a_side_with_fixed_rates_can_still_have_other_cashflows(term):
    """Ceded mortality is already at its cap. A shock to direct deaths in months 1 and 2 leaves
    fewer lives in month 2, so the ceded premium changes although its rate does not."""
    _constant(term.parent, "reinsurance_mortality", 1.0)
    shock = {"Multiplicative": 2.0, "Start_Month": 1, "End_Month": 2}
    config = settings(term, "two.json", Cases=[{"Name": "two", "Shocks": {"mortality": shock}}])
    result = shock_scope(config)
    row = _row(result.rows, side="ceded")
    assert row["Affected_Policies"] == 0 and row["Effect_Change"] < 0
    (warning,) = (w for w in result.warnings if "no ceded rate" in w)
    assert "lives" in warning
