import json
import math

import numpy as np
import pytest

from avk.assumptions.context import ScenarioVariable
from avk.assumptions.models import InterestCurveAssumption
from avk.esg.deterministic import DeterministicCurveESG
from avk.esg.short_rate import (
    HullWhiteRatesESG,
    MonthlyScheme,
    convexity,
    integral_variance,
)
from avk.inputs.formats import key_axis
from avk.model.data import Table
from avk.runtime.errors import InputError

YEARS = 31
HORIZON = 360
# The six rate variables with the timing rules the products declare. A valuation in month
# 7 with a fiscal year from month 4 has three elapsed months, so the fiscal rules shift.
VARIABLES = (
    ScenarioVariable("roi", "rates", "roi", "lag", months=1),
    ScenarioVariable("vroi", "rates", "vroi", "lag", months=1),
    ScenarioVariable("reference_forward", "rates", "forward", "lag", months=1),
    ScenarioVariable(
        "ifrs_current", "ifrs", "current", "fiscal_lag", months=13, fiscal_start_month=4
    ),
    ScenarioVariable("ifrs_locked_in", "ifrs", "locked", "fiscal_lead", fiscal_start_month=4),
    ScenarioVariable("ifrs_reference_forward", "ifrs", "forward", "lag"),
)
SETTINGS = {
    "Scenarios": 6,
    "Seed": 2026,
    "Measure": "risk_neutral",
    "Mean_Reversion": 0.05,
    "Volatility": 0.01,
}


def _curve(name, fields, values):
    table = Table(
        name,
        (key_axis("year", tuple(range(YEARS))), key_axis("field", fields)),
        np.asarray(values, dtype=np.float64),
        {"sha256": f"invented {name}"},
    )
    return InterestCurveAssumption(
        table=table,
        kind="annual_curve",
        valuation_month=7,
        units="annual_effective",
        fractional_age="not_applicable",
        below="error",
        above="error",
        unknown="error",
    )


def _curves(reference):
    reference = np.asarray(reference, dtype=np.float64)
    return {
        "rates": _curve(
            "rates",
            ("roi", "vroi", "forward"),
            np.column_stack([reference + 0.005, reference - 0.004, reference]),
        ),
        "ifrs": _curve(
            "ifrs",
            ("current", "locked", "forward"),
            np.column_stack([reference - 0.001, np.full(YEARS, 0.035), reference]),
        ),
    }


@pytest.fixture
def curves():
    # An invented upward-sloping curve from 1% towards 4%.
    return _curves(0.01 + 0.03 * -np.expm1(-np.arange(YEARS) / 8))


def _generate(curves, horizon=HORIZON, **options):
    return HullWhiteRatesESG(VARIABLES, SETTINGS | options).generate(curves, horizon)


def _bits(values):
    return np.ascontiguousarray(values).view(np.uint64)


def test_deferred_paths_keep_independent_unit_ids(curves):
    generator = HullWhiteRatesESG(VARIABLES, SETTINGS)
    full = generator.generate(curves, HORIZON)
    deferred = generator.generate_deferred(curves, HORIZON)
    assert full.units == deferred.units == (0, 1, 2, 3, 4, 5)
    tile = deferred.tile(1, 4)
    assert tile.units == (1, 2, 3)
    assert tile.ids == full.ids[1:4]
    assert tile.seeds == full.seeds[1:4]
    assert deferred.provenance == full.provenance == tile.provenance
    np.testing.assert_array_equal(deferred.weights, full.weights)
    for name, values in full.variables.items():
        np.testing.assert_array_equal(_bits(tile.variables[name]), _bits(values[1:4]))


def _discount_factors(scenarios):
    return np.cumprod(1 / (1 + scenarios.variables["reference_forward"]), axis=1)


def test_zero_volatility_reproduces_deterministic_rates_and_placement(curves):
    baseline = DeterministicCurveESG(VARIABLES).generate(curves, HORIZON)
    for options in ({}, {"Measure": "real_world", "Market_Price_Of_Risk": 0.4}):
        generated = _generate(curves, Volatility=0, **options)
        assert generated.variables.keys() == baseline.variables.keys()
        for name, values in baseline.variables.items():
            expected = np.repeat(values, SETTINGS["Scenarios"], axis=0)
            np.testing.assert_array_equal(_bits(generated.variables[name]), _bits(expected))
    np.testing.assert_array_equal(
        _discount_factors(generated), np.repeat(_discount_factors(baseline), 6, axis=0)
    )


def test_locked_in_bases_stay_deterministic_while_rates_move(curves):
    baseline = DeterministicCurveESG(VARIABLES).generate(curves, HORIZON)
    generated = _generate(curves)
    for name in ("ifrs_locked_in", "ifrs_reference_forward"):
        np.testing.assert_array_equal(
            generated.variables[name], np.repeat(baseline.variables[name], 6, axis=0)
        )
    for name in ("roi", "vroi", "reference_forward", "ifrs_current"):
        values = generated.variables[name]
        moved = values != baseline.variables[name]
        # Unplaced months stay zero and every placed month moves on every path.
        placed = baseline.variables[name][0] != 0
        assert moved[:, placed].all() and not moved[:, ~placed].any()


def test_driven_variables_keep_their_spread_and_timing(curves):
    generated = _generate(curves)
    growth = 1 + generated.variables["reference_forward"]
    baseline = DeterministicCurveESG(VARIABLES).generate(curves, HORIZON).variables
    factor = growth / (1 + baseline["reference_forward"])
    for name in ("roi", "vroi"):
        ratio = (1 + generated.variables[name]) / (1 + baseline[name])
        np.testing.assert_allclose(ratio, factor, rtol=1e-14)
    # ifrs_current shows the factor of curve month t - 10 at month t (13 less 3 elapsed).
    current = (1 + generated.variables["ifrs_current"][:, 10:]) / (
        1 + baseline["ifrs_current"][:, 10:]
    )
    np.testing.assert_allclose(current, factor[:, 1 : HORIZON - 9], rtol=1e-14)


def test_risk_neutral_discount_factors_match_the_curve_within_the_sampling_interval(curves):
    # Predeclared: 2,000 paths; the mean pathwise discount factor lies within four
    # standard errors of the curve's discount factor at each maturity.
    scenarios = _generate(curves, Scenarios=2000, Volatility=0.012)
    expected = _discount_factors(DeterministicCurveESG(VARIABLES).generate(curves, HORIZON))[0]
    factors = _discount_factors(scenarios)
    for years in (1, 5, 10, 20, 30):
        month = 12 * years - 1
        sample = factors[:, month]
        error = sample.std(ddof=1) / math.sqrt(len(sample))
        assert abs(sample.mean() - expected[month]) <= 4 * error, years
        assert error > 0


@pytest.mark.parametrize("mean_reversion", [0.0, 1e-9, 0.05, 0.3, 2.0])
def test_monthly_scheme_is_exact_so_discretisation_adds_no_bias(mean_reversion):
    # Propagate the covariance of the factor and its running integral through the
    # monthly scheme: it matches the continuous-time variance, and the convexity term is
    # half of it, so E[exp(-integral)] equals the curve's discount factor exactly.
    sigma = 0.01
    scheme = MonthlyScheme.build(mean_reversion, sigma, 0.0)
    transition = np.array([[scheme.decay, 0.0], [scheme.slope, 1.0]])
    root = np.array([[scheme.l00, 0.0], [scheme.l10, scheme.l11]])
    covariance = np.zeros((2, 2))
    adjustment = convexity(mean_reversion, sigma, HORIZON)
    for month in range(1, HORIZON + 1):
        covariance = transition @ covariance @ transition.T + root @ root.T
        if month % 60 == 0:
            exact = integral_variance(mean_reversion, sigma, month / 12)
            assert covariance[1, 1] == pytest.approx(exact, rel=1e-12)
            bias = math.expm1(covariance[1, 1] / 2 - math.fsum(adjustment[:month]))
            assert abs(bias) < 1e-14


def test_admissible_negative_rates_are_kept(curves):
    negative = _curves(np.full(YEARS, -0.005))
    generated = _generate(negative, Scenarios=20, Volatility=0.004)
    rates = generated.variables["reference_forward"][:, 1:]
    assert (rates[:, 0] < 0).all() and (rates > 0).any()
    assert np.isfinite(rates).all() and (rates > -1).all()


def test_rates_at_or_below_minus_one_are_rejected(curves):
    with pytest.raises(InputError, match="roi is not finite or not above -1 in scenario"):
        _generate(curves, Scenarios=2, Volatility=1e5)


def test_paths_depend_only_on_seed_and_id(curves):
    full = _generate(curves, Scenarios=300)
    tile = _generate(curves, Scenarios=3, First_Scenario=257)
    assert tile.ids == ("257", "258", "259")
    for name, values in full.variables.items():
        np.testing.assert_array_equal(_bits(tile.variables[name]), _bits(values[256:259]))
    assert _generate(curves, Seed=2027).variables["roi"][0, 1] != full.variables["roi"][0, 1]


def test_first_month_follows_the_published_seed_recipe(curves):
    generator = HullWhiteRatesESG(VARIABLES, SETTINGS | {"First_Scenario": 41})
    sequence = np.random.SeedSequence(SETTINGS["Seed"], spawn_key=(42,))
    draws = np.random.Generator(np.random.PCG64(sequence)).standard_normal((2, 2))
    scheme = MonthlyScheme.build(0.05, 0.01, 0.0)
    expected = scheme.l10 * draws[0, 0] + scheme.l11 * draws[0, 1]
    expected += convexity(0.05, 0.01, 1)[0]
    assert generator.factor(2)[1, 0] == expected


def test_real_world_shifts_every_path_by_the_market_price_of_risk_drift(curves):
    risk_neutral = HullWhiteRatesESG(VARIABLES, SETTINGS)
    options = {"Measure": "real_world", "Market_Price_Of_Risk": 0.3}
    real_world = HullWhiteRatesESG(VARIABLES, SETTINGS | options)
    neutral = HullWhiteRatesESG(VARIABLES, SETTINGS | options | {"Market_Price_Of_Risk": 0})
    np.testing.assert_array_equal(neutral.factor(HORIZON), risk_neutral.factor(HORIZON))
    shift = (real_world.factor(HORIZON) - risk_neutral.factor(HORIZON)).sum(axis=1)
    # The factor's real-world mean is mu * t * (1 - exp(-a t)) / (a t) with mu = -0.3 * 0.01;
    # its integral over 30 years is mu / a * (T - (1 - exp(-a T)) / a).
    a, years, mu = 0.05, HORIZON / 12, -0.3 * 0.01
    expected = mu / a * (years + math.expm1(-a * years) / a)
    np.testing.assert_allclose(shift, expected, rtol=1e-10)
    assert real_world.generate(curves, HORIZON).measure == "real_world"


def test_output_ids_weights_seeds_and_provenance(curves):
    generated = _generate(curves, First_Scenario=11, Scenarios=4)
    assert generated.ids == ("11", "12", "13", "14")
    np.testing.assert_array_equal(generated.weights, np.full(4, 0.25))
    assert generated.seeds == (2026,) * 4
    assert generated.measure == "risk_neutral"
    assert generated.provenance["generator"] == "HullWhiteRatesESG"
    assert generated.provenance["rates"] == "invented rates"
    settings = json.loads(generated.provenance["settings"])
    assert settings["Reference"] == "reference_forward"
    assert settings["Variables"] == ["roi", "vroi", "reference_forward", "ifrs_current"]
    assert "Market_Price_Of_Risk" not in settings


def test_selected_variables_and_reference(curves):
    variables = (*VARIABLES, ScenarioVariable("short", "rates", "forward", "lag", months=1))
    generator = HullWhiteRatesESG(
        variables, SETTINGS | {"Reference": "short", "Variables": ["short", "roi"]}
    )
    generated = generator.generate(curves, HORIZON)
    baseline = DeterministicCurveESG(variables).generate(curves, HORIZON).variables
    np.testing.assert_array_equal(
        generated.variables["reference_forward"], np.repeat(baseline["reference_forward"], 6, 0)
    )
    assert (generated.variables["roi"][:, 1:] != baseline["roi"][:, 1:]).all()


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"Extra": 1}, r"unknown Settings \['Extra'\]"),
        ({"Seed": None}, r"missing Settings \['Seed'\]"),
        ({"Seed": -1}, "Seed must be an integer >= 0"),
        ({"Scenarios": 0}, "Scenarios must be an integer >= 1"),
        ({"Scenarios": True}, "Scenarios must be an integer"),
        ({"First_Scenario": 0}, "First_Scenario must be an integer >= 1"),
        ({"First_Scenario": 2**63 - 5}, "scenario ids must not exceed"),
        ({"Measure": "deterministic"}, "Measure must be risk_neutral or real_world"),
        ({"Volatility": -0.01}, "Volatility must be a finite number >= 0"),
        ({"Volatility": float("nan")}, "Volatility must be a finite number"),
        ({"Mean_Reversion": "0.1"}, "Mean_Reversion must be a finite number"),
        ({"Mean_Reversion": 10**400}, "Mean_Reversion must be a finite number"),
        ({"Market_Price_Of_Risk": 0.1}, "allowed only under real_world"),
        ({"Measure": "real_world"}, "Market_Price_Of_Risk is required under real_world"),
        ({"Reference": "missing"}, "Reference must name a declared variable"),
        ({"Reference": "ifrs_current"}, "must use one-month lag timing"),
        ({"Variables": "roi"}, "Variables must list"),
        ({"Variables": []}, "Variables must list"),
        ({"Variables": ["roi", "roi"]}, "Variables must be unique"),
        ({"Variables": ["reference_forward", "x"]}, r"undeclared variables \['x'\]"),
        ({"Variables": ["roi"]}, "must include the Reference"),
        (
            {"Variables": ["reference_forward", "ifrs_locked_in"]},
            "keep their locked-in deterministic basis",
        ),
    ],
)
def test_settings_are_validated(options, message):
    settings = {key: value for key, value in (SETTINGS | options).items() if value is not None}
    with pytest.raises(InputError, match=message):
        HullWhiteRatesESG(VARIABLES, settings)


def test_driven_rates_never_lead_the_month_they_cover(curves):
    lead = ScenarioVariable("lead", "rates", "roi", "fiscal_lead", fiscal_start_month=4)
    same = ScenarioVariable("same", "rates", "roi", "lag")
    with pytest.raises(InputError, match="fiscal_lead timing"):
        HullWhiteRatesESG(
            (*VARIABLES, lead), SETTINGS | {"Variables": ["reference_forward", "lead"]}
        )
    generator = HullWhiteRatesESG(
        (*VARIABLES, same), SETTINGS | {"Variables": ["reference_forward", "same"]}
    )
    with pytest.raises(InputError, match="same timing places a driven rate before"):
        generator.generate(curves, HORIZON)
