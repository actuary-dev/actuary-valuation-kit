"""Participating family ports, constants and the field catalogue."""

import inspect

import polars as pl
import pytest

from avk.inputs.public_formats import field_name
from avk.model import lang
from avk.model.compiler import build_ir
from avk.model.ir import DefinitionError
from avk.products.participating import bindings, features, formulas
from avk.products.participating.features import FieldRule, check_rules

P5_BONUS_FIELDS = (
    "dynamic_bonus",
    "rule_sensitivity",
    "rule_max_cut",
    "rule_max_rise",
    "rule_rate_floor",
    "rule_rate_cap",
    "rule_rate_step",
    "dynamic_lapses",
)
P5_PARAMETERS = (
    "dyn_lapse_cut_slope",
    "dyn_lapse_rise_slope",
    "dyn_lapse_mult_floor",
    "dyn_lapse_mult_cap",
)


def test_dynamic_action_fields_are_in_the_catalogue():
    assert set(P5_BONUS_FIELDS) <= {rule.name for rule in features.BONUS_RATE_FIELDS}
    assert set(P5_PARAMETERS) <= set(formulas.PARAMETERS)
    assert set(P5_PARAMETERS).isdisjoint(bindings.PARAMETER_DEFAULTS)


PORTS = (
    "premium_income",
    "acquisition_cost",
    "expense_outgo",
    "benefit_outgo",
    "guaranteed_benefit",
    "asset_share",
    "coverage_units",
)
CATALOGUES = (
    features.VARIANT_FIELDS,
    features.BONUS_RATE_FIELDS,
    features.REGULATION_FIELDS,
    features.FUND_MIX_FIELDS,
    features.BONUS_SCALE_FIELDS,
    features.GSV_SCALE_FIELDS,
    features.DECLARED_RATE_FIELDS,
)


def test_family_ports_are_abstract():
    assert set(lang.ParticipatingProduct.__abstractmethods__) == set(PORTS)
    assert inspect.isabstract(lang.ParticipatingProduct)


class MissingAssetShare(lang.ParticipatingProduct):
    CODE, LABEL, BASES, FIELDS = "X", "X", ("be",), ("Sum_Assured",)

    def premium_income(self, t):
        return 0.0

    def acquisition_cost(self, t):
        return 0.0

    def expense_outgo(self, t):
        return 0.0

    def benefit_outgo(self, t):
        return 0.0

    def guaranteed_benefit(self, t):
        return self.policy.Sum_Assured

    def coverage_units(self, t):
        return 0.0


def test_unimplemented_port_is_refused():
    with pytest.raises(DefinitionError, match="ParticipatingProduct.asset_share"):
        build_ir(MissingAssetShare, bases=("be",))


def test_constants():
    assert bindings.CODE == "PARTICIPATING"
    assert bindings.POLICY_TABLE == "policies_par"
    assert bindings.STATUSES == (0, 1, 2)
    assert bindings.BASES == ("reserving", "be", "mc")
    assert set(bindings.MODES) == set(bindings.PREMIUM_FREQUENCIES)
    assert len(bindings.POLICY_COLUMNS) == len(set(bindings.POLICY_COLUMNS)) == 35
    assert len(formulas.PARAMETERS) == len(set(formulas.PARAMETERS))
    assert len(bindings.TABLES) == len(set(bindings.TABLES))


@pytest.mark.parametrize("rules", CATALOGUES)
def test_rule_names_unique_and_public(rules):
    names = [rule.name for rule in rules]
    assert len(names) == len(set(names))
    assert all(isinstance(rule, FieldRule) and rule.meaning for rule in rules)
    assert all(field_name(name) == name for name in names)


def test_variant_fields_carry_modes_and_limited_terms():
    names = {rule.name for rule in features.VARIANT_FIELDS}
    for mode in bindings.MODES.values():
        assert {f"modal_factor_{mode}", f"min_premium_{mode}"} <= names
    for k in range(1, bindings.LIMITED_TERM_SLOTS + 1):
        assert f"limited_ppt_{k}" in names


def frame(rules, value):
    return pl.DataFrame({rule.name: [value] for rule in rules})


def test_check_rules_boundaries_and_breaches():
    rules = (
        features.FieldRule("p", "multiple", None, 0.0, None, False, True, "positive"),
        *[r for r in features.BONUS_RATE_FIELDS if r.name in ("rate_be", "bonus_mode")],
        *[
            r
            for r in features.REGULATION_FIELDS
            if r.name in ("policyholder_share", "control_level")
        ],
    )
    ok = pl.DataFrame(
        {"p": [1e-9], "rate_be": [0.0], "bonus_mode": [1.0], "policyholder_share": [1.0]}
        | {"control_level": [1.0]}
    )
    assert check_rules(ok, rules, "t") == []
    bad = pl.DataFrame(
        {"p": [0.0], "rate_be": [1.0], "bonus_mode": [2.0], "policyholder_share": [0.0]}
        | {"control_level": [0.99]}
    )
    assert check_rules(bad, rules, "t") == [
        "t: p must exceed 0",
        "t: rate_be must be below 1",
        "t: bonus_mode must be one of [0, 1]",
        "t: policyholder_share must exceed 0",
        "t: control_level must be at least 1",
    ]
    assert check_rules(pl.DataFrame({"p": [1.0]}), rules[:2], "t") == ["t: missing field rate_be"]
