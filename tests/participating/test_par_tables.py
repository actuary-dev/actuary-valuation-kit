"""Rules of the participating product and regulation tables, one mutation per rule."""

from dataclasses import replace

import numpy as np
import pytest

from avk.model.data import Axis
from avk.products.participating.validation import check_tables, parameter


def set_keyed(tables, name, key, field, value):
    table = tables[name]
    values = np.array(table.values)
    values[table.axes[0].keys.index(key), table.axes[1].keys.index(field)] = value
    return {**tables, name: replace(table, values=values)}


def set_year(tables, name, year, key, value):
    table = tables[name]
    values = np.array(table.values)
    values[year - table.axes[0].start, table.axes[1].keys.index(key)] = value
    return {**tables, name: replace(table, values=values)}


def rekey(tables, name, axis, keys):
    table = tables[name]
    old = table.axes[axis]
    axes = list(table.axes)
    axes[axis] = Axis(
        old.name, old.kind, old.start, old.size, old.below, old.above, keys, old.unknown
    )
    return {**tables, name: replace(table, axes=tuple(axes))}


def truncate_years(tables, name, years):
    table = tables[name]
    year = table.axes[0]
    axes = (replace(year, size=years), *table.axes[1:])
    return {**tables, name: replace(table, axes=axes, values=np.array(table.values)[:years])}


def test_demo_tables_pass(par_tables):
    assert check_tables(par_tables) == []
    assert parameter(par_tables, "investment_expense") == 0.002


E, P = "PAR_ENDOWMENT", "PAR_ENDOWMENT_PLUS"


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (
            lambda t: set_keyed(t, "par_variants", E, "ssv_basis", 3),
            "par_variants: ssv_basis must be one of [0, 1, 2]",
        ),
        (
            lambda t: set_keyed(t, "par_bonus_rates", P, "rate_be", 1.0),
            "par_bonus_rates: rate_be must be below 1",
        ),
        (
            lambda t: set_keyed(t, "par_regulation", "IRDAI_2024", "control_level", 0.5),
            "par_regulation: control_level must be at least 1",
        ),
        (
            lambda t: set_keyed(t, "par_fund_mix", "equity", "weight", 1.5),
            "par_fund_mix: weight must be at most 1",
        ),
        (
            lambda t: set_year(t, "par_bonus_scales/terminal_paid_up", 20, 0, -0.1),
            "par_bonus_scales: terminal_paid_up must be at least 0",
        ),
        (
            lambda t: set_year(t, "par_gsv_scales", 2, 0, 1.2),
            "par_gsv_scales: premium_rate must be at most 1",
        ),
        (
            lambda t: set_year(t, "par_declared_rates", 2010, 1, -0.01),
            "par_declared_rates: declared_rate must be at least 0",
        ),
        (
            lambda t: set_keyed(t, "par_variants", P, "variant_id", 0),
            "par_variants: variant_id must be unique",
        ),
        (
            lambda t: set_keyed(t, "par_variants", P, "regime_id", 7),
            "par_variants: regime_id must exist in par_regulation",
        ),
        (
            lambda t: rekey(t, "par_bonus_rates", 0, (E, "PAR_OTHER")),
            "par_bonus_rates: keys must be exactly the Product Variants of par_variants",
        ),
        (
            lambda t: rekey(t, "par_bonus_scales/terminal_in_force", 1, (0, 2)),
            "par_bonus_scales: keys must be exactly the variant_ids of par_variants",
        ),
        (
            lambda t: rekey(t, "par_declared_rates", 1, (0, 5)),
            "par_declared_rates: keys must be exactly the variant_ids of par_variants",
        ),
        (
            lambda t: rekey(t, "par_gsv_scales", 1, (3,)),
            "par_gsv_scales: keys must be exactly the regime_ids of par_regulation",
        ),
        (
            lambda t: set_keyed(t, "par_variants", E, "min_entry_age", 61),
            "par_variants: variant PAR_ENDOWMENT: min_entry_age must not exceed max_entry_age",
        ),
        (
            lambda t: set_keyed(t, "par_variants", P, "min_term", 26),
            "par_variants: variant PAR_ENDOWMENT_PLUS: min_term must not exceed max_term",
        ),
        (
            lambda t: set_keyed(t, "par_variants", P, "limited_ppt_2", 25),
            "par_variants: variant PAR_ENDOWMENT_PLUS: a limited premium term must be below "
            "max_term",
        ),
        (
            lambda t: set_keyed(t, "par_variants", E, "max_term", 41),
            "par_bonus_scales: the scales must cover every completed year up to max_term "
            "(variant PAR_ENDOWMENT)",
        ),
        (
            lambda t: set_year(t, "par_bonus_scales/terminal_in_force", 9, 0, 0.05),
            "par_bonus_scales: terminal rates must be nil below terminal_bonus_first_year "
            "(variant PAR_ENDOWMENT)",
        ),
        (
            lambda t: set_keyed(t, "par_regulation", "IRDAI_2024", "death_multiple_age_2", 61),
            "par_regulation: regime IRDAI_2024: death-multiple band ages must satisfy "
            "0 < death_multiple_age_2 <= death_multiple_age_3",
        ),
        (
            lambda t: set_keyed(t, "par_regulation", "IRDAI_2024", "shareholder_fraction", 0.1),
            "par_regulation: regime IRDAI_2024: shareholder_fraction must equal "
            "(1 - policyholder_share) / policyholder_share",
        ),
        (
            lambda t: truncate_years(t, "par_gsv_scales", 6),
            "par_gsv_scales: the scale must hold at least gsv_prescribed_years policy years "
            "(regime IRDAI_2024)",
        ),
        (
            lambda t: set_keyed(t, "par_fund_mix", "equity", "weight", 0.3),
            "par_fund_mix: weights must sum to 1",
        ),
        (
            lambda t: set_year(t, "par_fund_curves", 7, "par_fund_return", 0.08),
            "par_fund_curves: par_fund_return must equal the expected net return of "
            "par_fund_mix (sum of weight x expected_return less investment_expense) in every "
            "year",
        ),
    ],
)
def test_each_table_rule(par_tables, mutate, message):
    assert message in check_tables(mutate(par_tables))
