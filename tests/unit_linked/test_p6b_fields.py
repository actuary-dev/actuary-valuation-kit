"""Required variant fields and policy compatibility rules for P6b."""

import hashlib
import json

import polars as pl
import pytest
from conftest import holding, policy
from test_validation import changed

from avk.demo.generate import generate
from avk.products.unit_linked import features
from avk.products.unit_linked.validation import check_policies_against_tables, check_tables
from avk.runs.check import check
from avk.runtime.errors import InputError


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("pfb_on", 2, "must be one of [0, 1]"),
        ("pfb_sar_rate", -0.1, "must be at least 0"),
        ("pfb_sar_rate", 1, "must be below 1"),
        ("settlement_on", 2, "must be one of [0, 1]"),
        ("settlement_instalments", 0, "must be at least 1"),
        ("settlement_instalments", 1.5, "must be an integer"),
        ("settlement_frequency", 3, "must be one of [1, 2, 4, 12]"),
        ("settlement_take_up", -0.1, "must be at least 0"),
        ("settlement_take_up", 1.1, "must be at most 1"),
        ("pension_on", 2, "must be one of [0, 1]"),
        ("pension_commutation_fraction", -0.1, "must be at least 0"),
        ("pension_commutation_fraction", 1.1, "must be at most 1"),
    ],
)
def test_field_rules(field, value, message):
    rules = tuple(rule for rule in features.VARIANT_FIELDS if rule.name == field)
    assert features.check_rules(pl.DataFrame({field: [value]}), rules, "ul_variants") == [
        f"ul_variants: {field} {message}"
    ]


def test_missing_pfb_flag_is_rejected():
    rules = tuple(rule for rule in features.VARIANT_FIELDS if rule.name == "pfb_on")
    assert features.check_rules(pl.DataFrame(), rules, "ul_variants") == [
        "ul_variants: missing field pfb_on"
    ]


@pytest.mark.parametrize(
    ("variant", "field", "value", "message"),
    [
        ("ULIP_SINGLE", "pfb_on", 1, "pfb_on requires single_premium 0"),
        ("ULIP_WEALTH_T2", "pfb_on", 1, "pfb_on requires death_benefit_type 1"),
        ("ULIP_PENSION", "pfb_on", 1, "pfb_on is incompatible with pension_on"),
        ("ULIP_PENSION", "gmmb_on", 0, "pension_on requires gmmb_on 1"),
        ("ULIP_PENSION", "pw_allowed", 1, "pension_on requires pw_allowed 0"),
        ("ULIP_PENSION", "rpu_mode", 2, "pension_on requires rpu_mode 1"),
        ("ULIP_PENSION", "settlement_on", 1, "settlement_on is incompatible with pension_on"),
        (
            "ULIP_SETTLEMENT",
            "settlement_instalments",
            1,
            "settlement_on requires at least 2 instalments",
        ),
    ],
)
def test_variant_compatibility(ul_tables, variant, field, value, message):
    tables = changed(ul_tables, "ul_variants", variant, field, value)
    assert f"ul_variants: variant {variant}: {message}" in check_tables(tables)


def test_pfb_highest_nav_fund_is_rejected(ul_tables):
    policies = pl.DataFrame([policy("F", "ULIP_CHILD_PFB")])
    holdings = pl.DataFrame([holding("F", "GT_HIGHEST_NAV", 1000, 1.0)])
    assert check_policies_against_tables(policies, holdings, ul_tables) == [
        "policy_funds_ul: pfb_on is incompatible with a highest-NAV fund"
    ]


def test_pension_may_have_no_sum_assured(ul_tables):
    policies = pl.DataFrame([policy("P", "ULIP_PENSION", **{"Sum Assured": 0.0})])
    holdings = pl.DataFrame([holding("P", "EQ_LARGE_CAP", 1000, 1.0)])
    assert check_policies_against_tables(policies, holdings, ul_tables) == []


def test_settlement_horizon_includes_the_last_instalment(tmp_path):
    path = generate(tmp_path, "UNIT_LINKED", 1, 209)
    pl.DataFrame([policy("S", "ULIP_SETTLEMENT")]).write_csv(tmp_path / "policies.csv")
    pl.DataFrame([holding("S", "EQ_LARGE_CAP", 1000, 1.0)]).write_csv(tmp_path / "policy_funds.csv")
    config = json.loads(path.read_text())
    config["Projection_Term"] = 18
    path.write_text(json.dumps(config))
    with pytest.raises(InputError) as error:
        check(path)
    assert str(error.value) == "policies_ul: settlement period extends beyond Projection_Term"
    config["Projection_Term"] = 19
    path.write_text(json.dumps(config))
    assert check(path).points.frame.height == 1


def test_horizon_rejects_last_payment_one_step_past_the_grid(tmp_path):
    path = generate(tmp_path, "UNIT_LINKED", 1, 209)
    row = policy(
        "S",
        "ULIP_SETTLEMENT",
        **{
            "Policy Start Date": "2017-01-01",
            "Status Date": "2017-01-01",
            "Age at Policy Start": 31,
            "Policy Term (Years)": 10,
            "Premium Payment Term (Years)": 10,
        },
    )
    pl.DataFrame([row]).write_csv(tmp_path / "policies.csv")
    pl.DataFrame([holding("S", "EQ_LARGE_CAP", 1000, 1.0)]).write_csv(tmp_path / "policy_funds.csv")
    config = json.loads(path.read_text())
    config["Projection_Term"] = 5  # grid 0..59, while the last instalment is at step 60
    path.write_text(json.dumps(config))
    with pytest.raises(InputError, match="settlement period extends beyond Projection_Term"):
        check(path)


def test_demo_variants_keep_original_seed_209_policy_bytes(tmp_path):
    path = generate(tmp_path, "UNIT_LINKED", 10000, 209)
    digest = hashlib.sha256((path.parent / "policies.csv").read_bytes()).hexdigest()
    assert digest == "5079012c1ecabe56e0e0daef7a12a40e0d545a9115a5ff4372bef4e022fceeb6"
