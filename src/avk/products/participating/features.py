"""Field catalogue of the participating product and regulation tables, read from `fields.csv`.

The rule type and checker are the unit-linked ones (`FieldRule`, `check_rules`)."""

from avk.products.unit_linked.features import FieldRule, check_rules, read_rules

__all__ = [
    "BONUS_RATE_FIELDS",
    "BONUS_SCALE_FIELDS",
    "DECLARED_RATE_FIELDS",
    "FUND_MIX_FIELDS",
    "FieldRule",
    "GSV_SCALE_FIELDS",
    "REGULATION_FIELDS",
    "VARIANT_FIELDS",
    "check_rules",
]

_RULES = read_rules("avk.products.participating")
VARIANT_FIELDS = _RULES["variant"]
BONUS_RATE_FIELDS = _RULES["bonus_rate"]
(DERIVED_BONUS_RATE,) = _RULES["derived_bonus_rate"]
REGULATION_FIELDS = _RULES["regulation"]
FUND_MIX_FIELDS = _RULES["fund_mix"]
BONUS_SCALE_FIELDS = _RULES["bonus_scale"]
GSV_SCALE_FIELDS = _RULES["gsv_scale"]
DECLARED_RATE_FIELDS = _RULES["declared_rate"]
