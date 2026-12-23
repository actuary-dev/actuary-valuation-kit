"""Rider decrement checks on synthetic books, before projection."""

import json

import numpy as np
import polars as pl
import pytest

from avk.api import ConfigError, InputError, check, preflight, run
from avk.demo.generate import generate
from avk.inputs.validation import Stage

RIDERS = (
    ("ACCIDENTAL_DEATH_RIDER", None),
    ("CRITICAL_ILLNESS_RIDER", "critical_illness"),
    ("DISABILITY_RIDER", "disability"),
)
ADB = RIDERS[0][0]
LAPSE = "lapse_rates_term"


def _book(folder, product=ADB, *, rates=None, params=None, cases=None, policy=None, years=2):
    path = generate(folder, product, 1, 209)
    cfg = json.loads(path.read_text())
    locations = cfg["Inputs"]["Replace"]
    for name, rate in (rates or {}).items():
        file = locations[name]["Path"]
        expr = rate if isinstance(rate, pl.Expr) else pl.lit(rate)
        pl.read_csv(file).with_columns(expr.alias("value")).write_csv(file)
    file = locations["product_parameters"]["Path"]
    table = pl.read_csv(file)
    for name, value in (params or {}).items():
        table = table.with_columns(
            pl.when((pl.col("parameter") == name) & (pl.col("product") == product))
            .then(pl.lit(value))
            .otherwise(pl.col("value"))
            .alias("value")
        )
    table.write_csv(file)
    policies = folder / "policies.csv"
    fields = {
        "Policy Start Date": "2026-01-01",
        "Policy Term (Years)": 1,
        "Premium Payment Term": 1,
        "Premium Frequency": 12,
        "Age at Policy Start": 40,
        "Distribution Channel": 0,
        "Gender": "M",
        **(policy or {}),
    }
    pl.read_csv(policies).with_columns(
        pl.lit(value).alias(name) for name, value in fields.items()
    ).write_csv(policies)
    cfg["Projection_Term"] = years
    if cases is not None:
        cfg["Cases"] = cases
    path.write_text(json.dumps(cfg))
    return path


@pytest.mark.parametrize(("product", "_exit"), RIDERS)
@pytest.mark.parametrize(("rate", "table"), [("lapse", LAPSE), ("morbidity", "morbidity")])
def test_margin_above_one_is_rejected(tmp_path, product, _exit, rate, table):
    path = _book(tmp_path, product, rates={table: 0.95}, params={f"prudent_margin_{rate}": 0.2})
    message = f"{product}: reserving {rate} probability exceeds 1 after margins and shocks"
    with pytest.raises(InputError, match=message) as caught:
        check(path)
    assert "largest 1.14" in str(caught.value)
    assert f"{table} 0.95" in str(caught.value)
    assert f"prudent_margin_{rate} 0.2" in str(caught.value)
    [finding] = [f for f in caught.value.findings if f.code == "decrement.above_one"]
    assert (finding.table, finding.stage, finding.accepted) == (
        table,
        Stage.BASIS,
        "between 0 and 1",
    )
    assert finding.action and 0 < finding.count <= finding.total
    [sample] = finding.sample
    assert sample.policy_id is sample.row is None
    assert float(sample.observed) == pytest.approx(1.14)
    [failed] = preflight(path)
    assert not failed.ok and message in failed.message
    with pytest.raises(InputError, match=message):
        run(path)


@pytest.mark.parametrize(("product", "incidence"), RIDERS)
@pytest.mark.parametrize(("rate", "table"), [("lapse", LAPSE), ("morbidity", "morbidity")])
def test_exactly_one_conserves_active_lives(tmp_path, product, incidence, rate, table):
    path = _book(tmp_path, product, rates={table: 0.5}, params={f"prudent_margin_{rate}": 1.0})
    check(path)
    run(path)
    output = pl.read_csv(tmp_path / f"output/valuation/{product}_Base_aggregate_output.csv")
    for basis in ("reserving", "BE"):
        columns = {
            name: output[f"DECREMENTS_{name}_{basis}".upper()].to_numpy()
            for name in (
                "lives_so_begin",
                "deaths",
                "lapses",
                "maturities",
                "lives_so_end",
                *((incidence,) if incidence else ()),
            )
        }
        for values in columns.values():
            assert np.isfinite(values).all() and (values >= 0).all()
        opening = columns.pop("lives_so_begin")
        np.testing.assert_allclose(sum(columns.values()), opening, rtol=1e-12)
    event = "lapses" if rate == "lapse" else (incidence or "adb")
    assert output[f"DECREMENTS_{event}_RESERVING".upper()].max() > 0


@pytest.mark.parametrize("rate", ["mortality", "lapse", "morbidity"])
def test_negative_margin_is_rejected(tmp_path, rate):
    param = f"prudent_margin_{rate}"
    path = _book(tmp_path, params={param: -1.5})
    with pytest.raises(
        InputError, match=rf"{ADB}: reserving {rate} probability is below 0.*{param}"
    ):
        check(path)


def test_negative_mortality_proportion_is_named(tmp_path):
    path = _book(tmp_path, params={"Qx Mortality Proportion": -0.5})
    with pytest.raises(
        InputError, match=rf"{ADB}: .*mortality probability is below 0.*Qx Mortality Proportion"
    ):
        check(path)


@pytest.mark.parametrize(("rate", "table"), [("lapse", LAPSE), ("morbidity", "morbidity")])
def test_case_shock_is_checked_with_the_margin(tmp_path, rate, table):
    path = _book(
        tmp_path,
        rates={table: 0.7},
        params={f"prudent_margin_{rate}": 0.05},
        cases=[{"Name": "increase", "Shocks": {rate: {"Multiplicative": 1.5}}}],
    )
    with pytest.raises(
        ConfigError, match=rf"increase: {ADB}: reserving {rate} probability exceeds 1"
    ) as caught:
        check(path)
    assert "largest 1.05" in str(caught.value) and f"{rate} multiplier 1.5" in str(caught.value)


def test_unreachable_channel_does_not_block(tmp_path):
    high = pl.when(pl.col("channel") == 1).then(0.95).otherwise(pl.col("value"))
    options = {"rates": {LAPSE: high}, "params": {"prudent_margin_lapse": 0.2}}
    check(_book(tmp_path / "unused", **options))
    with pytest.raises(InputError, match="channel 1"):
        check(_book(tmp_path / "used", policy={"Distribution Channel": 1}, **options))


def test_lapses_start_after_policy_month_one(tmp_path):
    path = _book(
        tmp_path,
        rates={LAPSE: 0.95},
        params={"prudent_margin_lapse": 0.2},
        policy={"Policy Start Date": "2026-11-01"},
        years=1,
    )
    check(path)


def _high(where):
    return {
        "rates": {"morbidity": pl.when(where).then(0.95).otherwise(pl.col("value"))},
        "params": {"prudent_margin_morbidity": 0.2},
    }


@pytest.mark.parametrize(
    ("high", "policy", "cell"),
    [
        (pl.col("age") == 42, {"Age at Policy Start": 41}, "gender Male, age 42"),
        (pl.col("field").str.ends_with("_female"), {"Gender": "F"}, "gender Female"),
    ],
)
def test_unreachable_morbidity_cell_does_not_block(tmp_path, high, policy, cell):
    check(_book(tmp_path / "unused", **_high(high)))
    with pytest.raises(InputError, match=cell):
        check(_book(tmp_path / "used", policy=policy, **_high(high)))


@pytest.mark.parametrize(
    ("high", "policy"),
    [
        (41, {}),  # reached in the second year, after a one-year term
        (41, {"Age at Policy Start": 42, "Policy Start Date": "2026-04-01"}),  # before issue
    ],
    ids=["after-term", "before-issue"],
)
def test_a_rate_projected_without_a_life_is_checked(tmp_path, high, policy):
    # The rate is undefined there, and it made the reserve of the whole policy blank.
    with pytest.raises(InputError, match=f"age {high}"):
        check(_book(tmp_path, policy=policy, **_high(pl.col("age") == high)))


@pytest.mark.parametrize(("product", "stock"), RIDERS)
def test_a_lapse_rate_after_the_term_blocks_only_a_claim_stock(tmp_path, product, stock):
    high = pl.when(pl.col("year") == 2).then(0.95).otherwise(pl.col("value"))
    params = {"prudent_margin_lapse": 0.2, "lapses_after_payment_term": 1}
    path = _book(tmp_path, product, rates={LAPSE: high}, params=params)
    if stock:
        with pytest.raises(InputError, match="policy year 2"):
            check(path)
        return
    run(path)
    output = pl.read_csv(tmp_path / f"output/valuation/{product}_Base_aggregate_output.csv")
    assert output["DECREMENTS_LIVES_SO_END_RESERVING"].null_count() == 0


@pytest.mark.parametrize(("product", "_exit"), RIDERS)
def test_unchanged_demo_passes(tmp_path, product, _exit):
    check(generate(tmp_path, product, 2, 209))
