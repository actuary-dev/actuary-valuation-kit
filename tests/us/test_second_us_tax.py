"""Compare the five hand examples with the US policy account, month by month."""

from types import SimpleNamespace

import numpy as np
import pytest

from avk.assumptions.models import TabularAssumption
from avk.model.data import Axis, Table
from avk.products.universal_life import formulas
from avk.products.us_universal_life import formulas as us_formulas
from avk.products.us_universal_life.factory import TaxBenefitFactory
from avk.products.us_universal_life.formulas import TaxBenefit, UsUniversalLife
from avk.testing.parity import CLASS_RULES
from tests.us import second_us_tax_examples as examples
from tests.us.second_us_tax import second_tax


def factors(inputs, term):
    q = np.asarray(inputs["q"])
    ages = Axis("age", "int", inputs["q_start_age"], len(q), "error", "clamp", (), None)
    risk = Axis("sex", "keymap", None, 4, None, "error", (0, 1, 2, 3), "error")
    source = TabularAssumption(
        table=Table("mortality", (ages, risk), np.repeat(q[:, None], 4, axis=1), {}),
        units="probability",
        fractional_age="floor",
        below="error",
        above="clamp",
        unknown="error",
    )
    rate = inputs["i"] if inputs["method"] == "cash_value_test" else None
    table = TaxBenefitFactory(rate, None).factors(source).table
    # Give the formula the same attained-age indexing and upper clamp as the engine.
    start = table.axes[0].start
    ages_to_project = np.arange(inputs["issue_age"] + term)
    return table.values.take(ages_to_project - start, axis=0, mode="clip")


def compare_account(inputs):
    expected = second_tax(inputs)
    taxed = inputs.get("method", "none") != "none"
    account = TaxBenefit() if taxed else UsUniversalLife()
    flow = np.asarray(inputs["net_cash_flow"])
    first = inputs.get("first_month", 1)
    account.policy = SimpleNamespace(
        Duration_in_Months=first - 1,
        Policy_Term=(first + len(flow) - 2) // 12 + 1,
        Age_at_Entry=inputs["issue_age"],
        Face_Amount=inputs["F"],
        Death_Benefit_Option=int(inputs.get("cover") == "increasing"),
        Risk_Class=0,
    )
    # The examples supply monthly prices, even within a single age. Keep one life in force.
    c = np.broadcast_to(inputs["c"], flow.shape)
    j = np.broadcast_to(inputs["j"], flow.shape)
    balance = inputs["A"]
    account.account_begin = lambda t: balance
    account.account_deposit = lambda t: max(flow[t - 1], 0)
    account.policy_fee_charge = lambda t: max(-flow[t - 1], 0)
    account.premium_load_charge = lambda t: 0
    account.coi_rate = lambda t: 12 * c[t - 1]
    account.account_crediting_rate = lambda t: j[t - 1]
    account.lives_begin = lambda t: 1
    if taxed:
        account.factors = factors(inputs, account.policy.Policy_Term)

    rows = []
    for t in range(1, len(flow) + 1):
        end = account.account_end(t)
        rows.append(
            (
                account.age(t),
                account.tax_factor(t) if taxed else 1,
                account.net_amount_at_risk(t),
                account.coi_charge(t),
                end,
                account.death_benefit_pp(t),
                account.tax_raised(t) if taxed else False,
            )
        )
        balance = end

    age, factor, risk, charge, closing, death, raised = np.asarray(rows).T
    np.testing.assert_array_equal(age, expected["x"])
    np.testing.assert_array_equal(raised, expected["TAX_BENEFIT_RAISED"])
    np.testing.assert_allclose(factor, expected["TAX_FACTOR"], rtol=CLASS_RULES["rate"][0])
    relative, scaled = CLASS_RULES["value"]
    for name, actual in (
        ("R_charge", risk),
        ("insurance_charge", charge),
        ("A", closing),
        ("D", death),
        ("R", death - closing),
    ):
        target = expected[name]
        np.testing.assert_allclose(
            actual, target, rtol=relative, atol=scaled * np.max(abs(target)), err_msg=name
        )
    return expected


@pytest.mark.parametrize("method", ["corridor", "cash_value_test"])
@pytest.mark.parametrize(
    "example",
    [
        examples.test_level_cover_after_fee,
        examples.test_increasing_cover_crosses_policy_anniversary,
        examples.test_cash_value_recursion_stops_at_age_100,
        examples.test_corridor_endpoints_and_negative_cash_value_rate,
        examples.test_empty_account_and_later_funding,
    ],
)
def test_second_us_tax(monkeypatch, example, method):
    # Supply the scalar conditional normally emitted by the formula compiler.
    for module in (formulas, us_formulas):
        monkeypatch.setattr(module, "if_", lambda condition, yes, no: yes if condition else no)
    monkeypatch.setattr(examples, "second_tax", compare_account)
    example(method)
