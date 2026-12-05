"""Participating model-point preparation: hand-computed fields for every status and mode."""

from dataclasses import dataclass, replace
from datetime import date

import numpy as np
import polars as pl
import pytest

from avk.products.participating import features
from avk.products.participating.bindings import CODE, POLICY_TABLE
from avk.products.participating.formulas import (
    BONUS_FEATURES,
    FIELDS,
    INTEGER_FIELDS,
    REGIME_FIELDS,
    VARIANT_FEATURES,
)
from avk.products.participating.preparation import ParticipatingModelPointAdapter
from avk.runtime.errors import ConfigError, InputError

from .conftest import VALUATION, valid_book


@dataclass(frozen=True)
class Config:
    valuation_date: date = VALUATION
    projection_term: int = 31
    run_type: str = "Valuation"
    products_to_run: tuple[str, ...] = (CODE,)


VALUATION_RUN = Config()


def prepare(tables, book=None, config=VALUATION_RUN):
    adapter = ParticipatingModelPointAdapter(CODE, POLICY_TABLE, tables, FIELDS)
    return adapter.prepare(valid_book() if book is None else book, config)


def test_field_contract_matches_the_catalogue():
    assert VARIANT_FEATURES == tuple(
        r.name for r in features.VARIANT_FIELDS if r.name not in ("variant_id", "regime_id")
    )
    assert BONUS_FEATURES == tuple(r.name for r in features.BONUS_RATE_FIELDS)
    assert REGIME_FIELDS == tuple(
        r.name
        for r in features.REGULATION_FIELDS
        if r.name != "regime_id" and not r.name.startswith("death_multiple")
    )
    assert len(FIELDS) == len(set(FIELDS)) == 33 + 25 + 16 + 12 + 2 + 2
    assert set(INTEGER_FIELDS) <= set(FIELDS)


@pytest.fixture(scope="module")
def points(par_tables):
    result = prepare(par_tables)
    return result.frame.with_columns(pl.col("Policy_Number").alias("number"))


def row(points, number):
    return points.filter(pl.col("number") == number).row(0, named=True)


def test_fields_and_types(points):
    for name in FIELDS:
        expected = pl.Int64 if name in INTEGER_FIELDS else pl.Float64
        assert points.schema[name] == expected, name
        assert points[name].null_count() == 0, name


@pytest.mark.parametrize(
    ("number", "expected"),
    [
        (
            "PAR01",
            {
                "Duration_in_Months": 0,
                "Variant_Id": 0,
                "Regime_Id": 0,
                "Age_at_Entry": 35,
                "Policy_Term_Months": 240,
                "Premium_Term_Months": 240,
                "Instalment_Gap": 12,
                "Modal_Factor": 1.0,
                "Instalment_Premium": 90000.0,
                "Instalments_Payable": 20,
                "Paid_Up_Proportion": 0.0,
                "Is_Paid_Up": 0,
                "Is_Revived": 0,
                "Gender_Code": 0,
                "Smoker_Code": 0,
                "Mortality_Column": 0,
                "Death_Benefit_Multiple": 7.0,
            },
        ),
        ("PAR02", {"Duration_in_Months": 18, "Gender_Code": 1, "Instalments_Paid": 2}),
        (
            "PAR03",
            {
                "Duration_in_Months": 72,
                "Premium_Frequency": 12,
                "Instalment_Gap": 1,
                "Modal_Factor": 1.05,
                "Instalment_Premium": 60000.0 * 1.05 / 12,
                "Instalments_Payable": 240,
                "Smoker_Code": 1,
                "Paid_Up_Proportion": 72 / 240,
            },
        ),
        (
            "PAR04",
            {
                "Duration_in_Months": 144,
                "Premium_Payment_Term": 10,
                "Premium_Term_Months": 120,
                "Instalments_Payable": 10,
                "Paid_Up_Proportion": 1.0,
            },
        ),
        (
            "PAR05",
            {
                "Policy_Status": 1.0,
                "Is_Paid_Up": 1,
                "Paid_Up_Sum_Assured": 192000.0,
                "Paid_Up_Proportion": 0.2,
            },
        ),
        ("PAR06", {"Policy_Status": 2.0, "Is_Revived": 1, "Is_Paid_Up": 0}),
        (
            "PAR07",
            {
                "Variant_Id": 1,
                "Premium_Frequency": 2,
                "Instalment_Gap": 6,
                "Modal_Factor": 1.025,
                "Instalment_Premium": 134000.0 * 1.025 / 2,
                "Distribution_Channel": 1,
                "V_ssv_basis": 2.0,
                "B_rate_be": 0.0375,
                "B_coverage_unit_basis": 1.0,
            },
        ),
        (
            "PAR08",
            {
                "Duration_in_Months": 180,
                "Instalment_Gap": 3,
                "Modal_Factor": 1.03,
                "Flat_Extra": 1.5,
                "Flat_Extra_Term_Months": 60,
                "EMR": 1.5,
                "Age_at_Entry": 42,
            },
        ),
    ],
)
def test_hand_computed_fields(points, number, expected):
    actual = row(points, number)
    for name, value in expected.items():
        assert actual[name] == pytest.approx(value, rel=1e-15, abs=0), name


def test_variant_bonus_regime_and_fund_fields(points):
    first = row(points, "PAR01")
    assert first["V_terminal_bonus_first_year"] == 10.0
    assert first["V_limited_ppt_4"] == 12.0
    assert first["B_rate_reserving"] == 0.0255
    assert first["R_paid_up_years"] == 2.0
    assert first["R_shareholder_fraction"] == pytest.approx(1 / 9, rel=1e-15)
    assert first["R_gsv_prescribed_years"] == 7.0
    assert first["F_equity_weight"] == 0.25
    assert first["F_expected_return"] == pytest.approx(0.0785, rel=1e-15)


def test_death_benefit_multiple_by_entry_age_band(par_tables):
    table = par_tables["par_regulation"]
    values = np.array(table.values)
    fields = table.axes[1].keys
    for name, value in (
        ("death_multiple_age_2", 36),
        ("death_multiple_2", 6.0),
        ("death_multiple_age_3", 40),
        ("death_multiple_3", 5.0),
    ):
        values[0, fields.index(name)] = value
    tables = {**par_tables, "par_regulation": replace(table, values=values)}
    points = prepare(tables).frame
    multiples = dict(zip(points["Policy_Number"], points["Death_Benefit_Multiple"], strict=True))
    ages = dict(zip(points["Policy_Number"], points["Age_at_Entry"], strict=True))
    for number, age in ages.items():
        assert multiples[number] == (5.0 if age >= 40 else 6.0 if age >= 36 else 7.0)
    assert {multiples[n] for n in ages} == {5.0, 6.0, 7.0}


def test_other_run_types_and_failing_rules_are_rejected(par_tables):
    with pytest.raises(ConfigError, match="PARTICIPATING supports Valuation, Sensitivities"):
        prepare(par_tables, config=Config(run_type="Illustration"))
    book = valid_book().with_columns(pl.lit(1.0).alias("Paid Up Sum Assured"))
    with pytest.raises(InputError, match="Paid Up Sum Assured must equal"):
        prepare(par_tables, book)
