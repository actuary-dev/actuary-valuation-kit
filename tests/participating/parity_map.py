"""Names and tolerance classes for participating monthly parity."""

from .oracle import BASES

MAP = {}

STATIC_BONUS_MAP = {
    "rb_rate_static": "annual_rate",
    "rb_open_static": "opening_bonus",
    "rb_vesting_static": "newly_vested",
    "rb_vested_static": "vested",
    "interim_bonus_static": "interim",
    "terminal_bonus_static": "terminal_bonus",
    "death_benefit_static": "death_benefit",
    "guaranteed_benefit_static": "guarantee",
    "maturity_benefit_static": "maturity_benefit",
}
ACTION_MAP = {
    "rb_rate_held": ("bonus", "declared_rate", "rate"),
    "bonus_experience": ("bonus", "experience", "value"),
    "rb_closed_form_dynamic": ("bonus", "dynamic_vested", "value"),
    "lapse_dyn_mult": ("decrements", "lapse_multiplier", "rate"),
    "as_expected": ("asset_share", "expected_share", "value"),
    "as_expected_value": ("asset_share", "expected_share", "value"),
}


def _register(sheet, columns, *, basis=None, prefix="", tolerance="value"):
    MAP.update(
        {(avk, basis): (sheet, prefix + oracle, tolerance) for avk, oracle in columns.items()}
    )


_register(
    "bonus",
    {
        "policy_month": "policy_month",
        "policy_year": "policy_year",
        "completed_years": "completed_years",
        "age": "age",
        "in_projection": "covered",
        "premium_due": "premium_due",
        "bonus_vests": "declaration",
        "maturity": "maturity",
    },
    tolerance="identifier",
)
_register(
    "bonus",
    {
        "instalments_paid": "instalments_paid",
        "premiums_paid": "cumulative_premiums",
        "paid_up_sum_assured": "reduced_sum_assured",
        "sa_on_death": "be_death_sum_assured",
    },
)
_register("bonus", {"paid_up_proportion": "paid_up_fraction"}, tolerance="rate")
_register("bonus", {"declarations": "be_declaration_count"}, tolerance="identifier")
_register("bonus", {"tb_rate": "be_terminal_rate"}, tolerance="rate")
_register(
    "surrender",
    {
        "gsv_premium_scale": "gsv_premium_scale",
        "gsv_bonus_scale": "gsv_bonus_scale",
    },
    tolerance="rate",
)
_register(
    "asset_share",
    {
        "unit_pup_pv": "paid_up_unit_pv",
        "as_acquisition": "acquisition",
        "as_maintenance": "maintenance",
    },
)
_register("paid_up", {"pup_tb_rate": "be_terminal_rate"}, tolerance="rate")
_register("decrements", {"q_monthly_be": "be_mortality_monthly"}, tolerance="decrement")

for basis in BASES:
    population = "be" if basis == "mc" else basis
    _register(
        "surrender", {"gsv_pp": "guaranteed", "paid_up_benefit_pp": "paid_up_benefit"}, basis=basis
    )
    _register(
        "asset_share",
        {
            "ssv_comparator": "paid_up_comparator",
            "as_premium": "premium",
            "as_commission": "commission",
            "as_claim_expense": "claim_expense",
            "as_spread": "cost_spread",
        },
        basis=basis,
    )
    _register(
        "asset_share",
        {
            "as_q_death": "death_probability",
            "as_q_surrender": "surrender_probability",
            "as_q_lapse": "lapse_probability",
            "as_q_maturity": "maturity_probability",
        },
        basis=basis,
        tolerance="decrement",
    )
    _register(
        "bonus",
        {"rb_rate": "annual_rate"},
        basis=basis,
        prefix=f"{basis}_",
        tolerance="rate",
    )
    _register(
        "bonus",
        {
            "rb_open": "opening_bonus",
            "rb_vesting": "newly_vested",
            "rb_vested": "vested",
            "interim_bonus": "interim",
            "terminal_bonus": "terminal_bonus",
            "death_benefit": "death_benefit",
            "maturity_benefit": "maturity_benefit",
            "guaranteed_benefit": "guarantee",
            "rb_closed_form": "closed_form",
        },
        basis=basis,
        prefix=f"{basis}_",
    )
    _register(
        "decrements",
        {
            "q_annual": "mortality_annual",
            "q_monthly": "mortality_monthly",
            "lapse_annual": "lapse_annual",
            "lapse_per_instalment": "lapse_per_instalment",
            "pup_surrender_monthly": "paid_up_lapse_monthly",
            "deaths_active": "active_deaths",
            "deaths_paid_up": "paid_up_deaths",
            "lapses_nv": "lapse_nil",
            "surrenders_active": "active_surrenders",
            "conversions": "conversion",
            "surrenders_paid_up": "paid_up_surrenders",
            "maturities_active": "active_maturities",
            "maturities_paid_up": "paid_up_maturities",
            "active_end": "active",
            "paid_up_end": "paid_up",
            "in_force_end": "closing_lives",
            "exits_cumulative": "cumulative_exits",
            "decrement_identity": "exhaustiveness",
        },
        basis=basis,
        prefix=f"{population}_",
        tolerance="decrement",
    )
    _register(
        "paid_up",
        {
            "pup_sa_stock": "sa_stock",
            "pup_rb_stock": "bonus_stock",
            "pup_sa_pp": "sum_assured",
            "pup_rb_pp": "vested",
            "pup_sa_open": "opening_sa",
            "pup_rb_open": "opening_vested",
            "pup_premiums_open": "opening_premiums",
            "pup_death_payable": "death_payable",
            "pup_maturity_payable": "maturity_payable",
        },
        basis=basis,
        prefix=f"{population}_",
    )
    _register(
        "cashflows_" + basis,
        {"disc_rate": "monthly_rate", "discount_factor": "discount_factor"},
        basis=basis,
        tolerance="rate",
    )
    _register(
        "bonus_cost",
        {
            "unit_pv": "unit_guarantee",
            "bonus_cost_pp": "policyholder_cost",
            "sh_transfer_pp": "shareholder_transfer",
            "fund_cost_pp": "fund_cost",
        },
        basis=basis,
        prefix=f"{basis}_",
    )
    benefit_basis = "be" if basis == "reserving" else basis
    _register(
        "bonus",
        {
            "as_death_benefit": "death_benefit",
            "as_guarantee": "guarantee",
            "as_maturity_benefit": "maturity_benefit",
        },
        basis=basis,
        prefix=f"{benefit_basis}_",
    )

_register(
    "bonus_cost",
    {"ten_pct_transfer": "ten_percent_transfer", "ten_pct_gap": "ten_percent_shortfall"},
    basis="be",
)
_register(
    "surrender",
    {"sv_binding": "binding", "ssv_below_paid_up_pv": "comparator_check"},
    basis="be",
    tolerance="identifier",
)
_register("asset_share", {"fund_return": "fund_return"}, basis="be", tolerance="rate")
_register("cashflows_mc", {"fund_return": "monthly_rate"}, basis="mc", tolerance="rate")
for basis in ("reserving", "be"):
    _register("paid_up", {"pup_sv_payable": "surrender_payable"}, basis=basis, prefix=f"{basis}_")

_register(
    "asset_share",
    {
        "as_open": "opening",
        "as_bonus_cost": "bonus_cost",
        "as_sh_transfer": "shareholder_transfer",
        "as_fund_cost": "total_bonus_cost",
        "as_after_premium": "after_premium",
        "as_after_commission": "after_commission",
        "as_after_acquisition": "after_acquisition",
        "as_claim": "claim_point",
        "ssv_pp": "special_sv",
        "sv_pp": "surrender_value",
        "as_death_paid": "deaths_paid",
        "as_released_death": "share_released_at_death",
        "as_cost_death": "death_cost",
        "as_surrender_paid": "surrenders_paid",
        "as_released_surrender": "share_released_at_surrender",
        "as_cost_surrender": "surrender_cost",
        "as_released_lapse": "share_released_at_lapse",
        "as_cost_lapse": "lapse_cost",
        "as_capital_proxy": "capital_proxy",
        "as_cost_of_capital": "capital_cost",
        "as_after_death": "after_death",
        "as_after_surrender": "after_surrender",
        "as_after_lapse": "after_lapse",
        "as_after_claim_expense": "after_claim_expense",
        "as_after_transfer": "after_transfer",
        "as_before_return": "before_return",
        "as_investment_income": "investment_income",
        "as_tax": "tax",
        "as_after_return": "after_return",
        "as_close": "closing",
        "asset_share": "closing",
        "as_recon": "ladder_residual",
        "as_maturity_payment": "maturity_paid",
        "as_cost_maturity": "maturity_cost",
        "as_estate_absorbs": "estate_absorption",
    },
    basis="be",
)

for basis, prefix in (("reserving", "central_"), ("mc", "mc_")):
    _register(
        "asset_share",
        {
            "as_open": "opening",
            "as_claim": "claim_point",
            "sv_pp": "surrender",
            "as_total_cost": "cost",
            "as_close": "closing",
            "asset_share": "closing",
        },
        basis=basis,
        prefix=prefix,
    )

P5_HELPERS = {
    **dict.fromkeys(
        (
            "rb_rate_static",
            "rb_open_static",
            "rb_vesting_static",
            "rb_vested_static",
            "interim_bonus_static",
            "terminal_bonus_static",
            "death_benefit_static",
            "guaranteed_benefit_static",
            "maturity_benefit_static",
            "as_bonus_cost_static",
        ),
        "P5 tests verify the static shadow against the base-rate projection.",
    ),
    **dict.fromkeys(
        (
            "as_src_active",
            "as_src_lives",
            "as_src_deaths",
            "as_src_surrenders",
            "as_src_lapses",
            "as_src_maturities",
            "upv_flow_source",
            "upv_lives_source",
            "gsv_vested_bonus",
        ),
        "P5 checks the source selection through the compared benefits and probabilities.",
    ),
    **dict.fromkeys(
        (
            "bonus_experience",
            "rb_rate_prior",
            "rb_rate_declared",
            "rb_rate_held_value",
            "rb_rate_held",
            "rb_rate_applied",
            "rb_growth_index",
            "rb_closed_form_dynamic",
            "bonus_ref_return",
            "as_expected_value",
            "as_expected",
            "bonus_cut",
            "lapse_dyn_mult",
        ),
        "P5 compares the dynamic declarations and reference asset share.",
    ),
    "rb_rate_target": "Derived from the compared base rate and investment experience.",
    "rb_rate_change": "Bounded and quantised change exercised by the anniversary hand cases.",
    "as_expected_before": "Reference balance before earnings in the two-month hand case.",
}


_HELPERS = {
    **P5_HELPERS,
    "term_months": "Static prepared term, covered in the clock tests.",
    "ppt_months": "Static prepared payment term, covered in the clock tests.",
    "paid_up_status": "Static prepared status, covered in the clock tests.",
    "rb_rate_basis": "Rate input selection, covered by the basis and mode tests.",
    "mortality_age": "Mortality lookup age, covered by the setback and clamp tests.",
    "q_base": "Intermediate un-margined mortality feeding the compared annual rate.",
    "lapse_factor": "Intermediate multiplier feeding the compared lapse rates.",
    "before_paid_up_years": "Boundary helper covered by the discontinuance-split test.",
    "active_begin": "Previous closing population, with initial lives tested independently.",
    "paid_up_begin": "Previous closing population, with initial lives tested independently.",
    "discontinuing": "Shared rate-area intermediate leading to three compared decrements.",
    "active_before_maturity": "Sum of compared closing active lives and active maturities.",
    "paid_up_before_maturity": "Sum of compared closing paid-up lives and paid-up maturities.",
    "exits": "Monthly increment to the compared cumulative exits.",
    "active_share": "Opening mix used in the compared premium and declaration cost.",
    "pup_entry_bonus": "Input to the reconciled paid-up stock.",
    "pup_retention": "Input to the independently reconstructed paid-up stock.",
    "pup_open_fraction": "Opening stock average divided by basic sum assured.",
    "net_fund_return_annual": "Fund mix input to the compared monthly returns.",
    "annual_discount_rate": "Annual rate input to the compared discount factor.",
    "unit_pv_flow": "Monthly sum independently rebuilt in the unit guarantee test.",
    "gsv_prescribed_year": "GSV lookup year covered by the scale tests.",
    "gsv_prescribed_rate": "GSV lookup rate covered by the scale tests.",
    "ssv_first_special_step": "Diagnostic computed independently in the surrender tests.",
    "pup_sv_payable": "MC uses best-estimate paid-up averages and its own claim point.",
    "as_equity_loss": "First-month shock tested directly on the monthly fund returns.",
    "as_inflation": "Expense inflation included in the compared expenses.",
    "as_expense_factor": "Expense multiplier included in the compared expenses.",
    "as_active_share": "Best-estimate opening mix included in the compared premium.",
    "as_open_lives": "Best-estimate opening lives used in the compared conditional exits.",
    "as_surviving_fraction": "Reciprocal denominator of the compared cost spread.",
    "as_total_cost": "On BE all individual costs are compared.",
    "ten_pct_transfer": "Published on BE and checked independently on all bases.",
    "ten_pct_gap": "The oracle exposes this comparator on BE, with all bases checked directly.",
}


def p5_label(label):
    return label.partition("@")[0] in P5_HELPERS


_COLLAPSED = frozenset(
    {
        "as_after_premium",
        "as_after_commission",
        "as_after_acquisition",
        "as_death_paid",
        "as_released_death",
        "as_cost_death",
        "as_surrender_paid",
        "as_released_surrender",
        "as_cost_surrender",
        "as_released_lapse",
        "as_cost_lapse",
        "as_capital_proxy",
        "as_cost_of_capital",
        "as_after_death",
        "as_after_surrender",
        "as_after_lapse",
        "as_after_claim_expense",
        "as_after_transfer",
        "as_before_return",
        "as_investment_income",
        "as_tax",
        "as_after_return",
        "as_recon",
        "as_maturity_payment",
        "as_cost_maturity",
        "as_estate_absorbs",
        "as_bonus_cost",
        "as_sh_transfer",
        "as_fund_cost",
        "ssv_pp",
        "sv_binding",
        "ssv_below_paid_up_pv",
        "fund_return",
    }
)


def unmapped_reason(name, basis):
    if name in _COLLAPSED and basis in ("reserving", "mc"):
        return "Reconstructed from the oracle's central and market-consistent paths."
    if name in IFRS17_MAP or name in IFRS17_DERIVED:
        return "Compared with the live IFRS 17 sheet or its source arithmetic in P4."
    return _HELPERS.get(name) or _VALUATION_HELPERS.get(name) or _SUPPORTABILITY_COLUMNS.get(name)


P2A_KEYS = frozenset(MAP)

for basis in BASES:
    sheet = f"cashflows_{basis}"
    _register(sheet, {"cf_inflation": "inflation_factor"}, basis=basis, tolerance="rate")
    _register(sheet, {"lives_serviced": "lives_serviced"}, basis=basis, tolerance="decrement")
    _register(
        sheet,
        {
            "premium_income": "premium",
            "commission": "commission",
            "acquisition_expense": "acquisition",
            "maintenance_expense": "maintenance",
            "claim_expense_outgo": "claim_expense",
            "death_outgo": "death",
            "maturity_outgo": "maturity",
            "surrender_outgo": "surrender",
            "bonus_vesting_if": "bonus_vested",
            "sh_transfer_if": "shareholder_transfer",
            "start_net": "start_outgo",
            "start_interest": "start_interest",
            "end_net": "end_outgo",
            "net_outgo": "discountable_outgo",
            "liability_if": "liability",
            "liability_pp": "liability_per_policy",
            "liability_summed": "liability_sum",
        },
        basis=basis,
    )

_register("reserve", {"res_in_force": "in_force"}, tolerance="decrement")
_register("reserve", {"res_rate": "monthly_rate"}, tolerance="rate")
_register("reserve", {"reserve_floor_code": "binding"}, tolerance="identifier")
_register(
    "reserve",
    {
        "res_net_outgo": "outgo",
        "res_unfloored_if": "unfloored_liability",
        "res_raw_if": "raw_liability",
        "res_raw_pp": "raw_reserve",
        "res_floor_sv": "surrender_floor",
        "res_floor_paid_up": "paid_up_floor",
        "reserve_pp": "reserve",
        "res_held_if": "reserve_in_force",
        "res_floor_adjustment": "floor_adjustment",
        "res_rolled_forward": "rolled_reserve",
        "res_roll_overshoot": "floor_strain",
        "sar_raw_pp": "unfloored_risk",
        "sar_pp": "sum_at_risk",
    },
)
_register("par_fund", {"pf_return": "fund_return"}, tolerance="rate")
_register("par_fund", {"pf_in_force": "in_force"}, tolerance="decrement")
_register(
    "par_fund",
    {
        "asset_shares_if": "asset_shares",
        "fund_assets": "fund_assets",
        "estate": "estate",
        "fund_identity": "fund_residual",
        "res_open_held": "opening_reserve",
        "res_interest": "reserve_interest",
        "net_outgo_be": "actual_outgo",
        "res_close_held": "closing_reserve",
        "surplus_arising": "surplus",
        "population_scale": "population_scale",
        "surplus_mortality": "mortality_surplus",
        "surplus_surrender": "surrender_surplus",
        "surplus_maturity": "maturity_surplus",
        "surplus_expense": "expense_surplus",
        "surplus_investment": "investment_surplus",
        "surplus_transfer": "transfer_surplus",
        "surplus_flooring": "floor_release",
        "surplus_residual": "surplus_residual",
        "ph_distribution": "policyholder_distribution",
        "sh_transfer_fund": "shareholder_transfer",
        "fund_cost_total": "fund_distribution",
        "estate_ratio": "relative_estate",
    },
)
_register("asset_share", {"estate_absorbed_pp": "estate_absorption"})
_register(
    "solvency",
    {
        "rsm_reserve_part_pp": "reserve_charge",
        "rsm_sar_part_pp": "risk_charge",
        "rsm_pp": "requirement",
        "rsm_if": "requirement_in_force",
        "capital_pp": "held",
        "capital_if": "held_in_force",
        "capital_proxy_gap": "proxy_difference",
        "profit_transfer": "shareholder_transfer",
        "capital_interest": "interest_on_capital",
        "profit_before_tax": "profit_before_tax",
        "tax_loss_bf": "loss_brought_forward",
        "tax_relief_used": "relief_used",
        "taxable_profit": "taxable_profit",
        "tax_loss_cf": "loss_carried_forward",
        "shareholder_tax": "tax",
        "profit_after_tax": "profit_after_tax",
        "contingency_appropriation": "contingency",
        "profit_after_appropriation": "profit_after_contingency",
        "capital_increase": "capital_movement",
        "distributable_profit": "distributable",
        "distributable_discounted": "discounted_profit",
    },
)
_register("mcev", {"mc_in_force": "in_force"}, tolerance="decrement")
_register("mcev", {"mc_v": "discount_factor"}, tolerance="rate")
_register("cashflows_mc", {"mc_rate": "monthly_rate"}, tolerance="rate")
_register(
    "mcev",
    {
        "mcev_transfer": "shareholder_transfer",
        "mcev_transfer_tax": "transfer_tax",
        "mcev_transfer_after_tax": "transfer_after_tax",
        "pvfp_flow": "profit_pv",
        "mcev_capital": "capital_held",
        "capital_movement": "capital_movement",
        "capital_movement_disc": "movement_pv",
        "capital_rf_return": "risk_free_interest",
        "capital_rf_tax": "interest_tax",
        "capital_expense": "investment_expense",
        "frictional_flow": "friction",
        "frictional_disc": "friction_pv",
        "nh_driver": "risk_driver",
        "direct_flow": "direct_cashflow",
        "direct_disc": "direct_pv",
        "anw": "capital_held",
    },
)

FLOOR_CODES = {"n/a": 0, "GPV": 1, "SurrenderValue": 2, "PaidUpValue": 3, "Zero": 4}
P2B_KEYS = frozenset(MAP) - P2A_KEYS

_VALUATION_HELPERS = {
    "cf_expense_mult": "Input multiplier assessed through cashflow expenses and stress isolation.",
    "pv_net_from": "Backward recurrence checked through the compared liability.",
    "pv_net_disc_from": "Discounted running total checked through the compared liability sum.",
    "benefit_outgo": "Sum of the three separately compared benefit cashflows.",
    "acquisition_cost": "Sum of the separately compared commission and acquisition expense.",
    "expense_outgo": "Alias of the compared maintenance expense.",
    "coverage_units": "Live IFRS 17 coverage on the variant's selected service basis.",
    "res_roll": "One-step reserve component checked through raw and rolled reserves.",
    "res_closed": "Maturity boundary tested in the reserve floor suite.",
    "guarantee_cost_maturity_pp": "Guarantee shortfall used by the switch and pinned by hand.",
    "shareholder_guarantee_cost": "Switch-off contribution pinned by hand.",
    "mc_guarantee_cost": "Switch-off contribution pinned by hand on the MC path.",
    "vif_trad_from": "Discounted subtotal checked through traditional VIF.",
    "vif_traditional": "Valuation headline and discounted profit checks.",
    "capital_rf_return_disc": "Rebuilt from the oracle's discount factor and interest flow.",
    "nh_driver_t1": "Month-one driver carried through the grid.",
    "nh_capital_t1": "Explicit flat plus proportional input checked in the MCEV tests.",
    "nh_requirement": "Compare after normalising both step-one capital amounts.",
    "crnhr_flow": "Compare after normalising both step-one capital amounts.",
    "crnhr_disc": "Compare after normalising both step-one capital amounts.",
    "pvfp_from": "Discounted subtotal checked through PVFP.",
    "frictional_cost_from": "Discounted subtotal checked through frictional cost.",
    "crnhr_from": "Discounted subtotal checked through normalised CRNHR.",
    "pv_capital_movements_from": "Discounted subtotal checked through capital movements.",
    "pv_capital_rf_return_from": "Discounted subtotal checked through capital returns.",
    "direct_value_from": "Discounted subtotal checked through direct value.",
    "pvfp": "Valuation headline and remaining discounted oracle flows.",
    "frictional_cost": "Valuation headline and remaining discounted oracle flows.",
    "crnhr": "Compare after normalising both step-one capital amounts.",
    "pv_capital_movements": "Valuation headline and remaining discounted oracle flows.",
    "pv_capital_rf_return": "Valuation headline and remaining discounted oracle flows.",
    "direct_value": "Valuation headline and remaining discounted oracle flows.",
    "vif_before_tvog": "Compare before CRNHR in the ratio run and directly in the flat run.",
    "mcev_before_tvog": "Compare before CRNHR in the ratio run and directly in the flat run.",
    "vnb_before_tvog": "Checked at issue with the valuation headline in the MCEV tests.",
    "in_force_begin": "Sum of the compared opening populations.",
    "vested_bonus_if": "Product of the compared vested bonus and closing active population.",
    "asset_share_if": "Product of the compared closing asset share and closing population.",
    "bonus_cost_if": "Oracle policyholder declaration cost on the closing active population.",
    "bonus_fund_cost_if": "Oracle total declaration cost on the closing active population.",
    "sar_if": "Product of the compared sum at risk and reserving population.",
    "annualised_premium": "Explicit contract input.",
    "sum_assured": "Explicit contract input.",
}


def valuation_label(label):
    name, _, basis = label.partition("@")
    return (name, basis or None) in P2B_KEYS or name in _VALUATION_HELPERS


_SUPPORTABILITY_COLUMNS = {
    "as_claim_at_maturity": "Compared with the maturity claim-point sample.",
    "payout_at_maturity": "Compared with the contractual payout and the hand maturity case.",
    "guarantee_at_maturity": "Compared with sum assured and vested bonus at maturity.",
    "payout_ratio": "Compared against the BE and MC oracle maturity ratios.",
    "cost_of_guarantee": "Compared against the maturity guarantee shortfalls.",
    "cost_of_smoothing": "Compared against the signed smoothing costs.",
    "cost_of_guarantee_pct": "Compared against the oracle's ratio of shortfall to asset share.",
    "payout_within_target": "Count reconciles with the P10 oracle flags.",
    "supportable_rate_base": "Growth multiple checked through the inverse compound rate.",
    "supportable_rate_closed_form": "Compared with the oracle's inverse compound rate.",
    "discounted_guarantee_flow": "Weighted maturity amount checked through discounted TVOG.",
    "discounted_guarantee_from": "Backward carry checked through the discounted maturity cost.",
    "discounted_guarantee_cost": "Discounted and probability-weighted oracle shortfall.",
}


def supportability_label(label):
    return label.partition("@")[0] in _SUPPORTABILITY_COLUMNS


IFRS17_MAP = {
    "i17_outgo": "outgo",
    "i17_fcf": "fulfilment_cashflows",
    "i17_fcf_direct": "fulfilment_sum",
    "i17_fcf_unwind": "fulfilment_unwind",
    "nf_requirement": "risk_requirement",
    "ra_charge": "risk_charge",
    "risk_adjustment": "risk_adjustment",
    "ra_unwind": "risk_unwind",
    "ra_release": "risk_release",
    "benefit_measure": "benefit_measure",
    "coverage_units": "coverage_units",
    "remaining_units_pv": "remaining_units_pv",
    "release_fraction": "release_fraction",
    "opening_csm": "opening_csm",
    "variable_fee_change": "variable_fee_change",
    "csm_before_release": "csm_before_release",
    "csm_release": "csm_release",
    "csm": "csm",
    "opening_loss": "opening_loss",
    "loss_component": "loss",
    "lrc": "remaining_coverage",
    "investment_component": "investment_component",
    "claims_and_expenses": "claims_and_expenses",
    "claims_in_revenue": "claims_in_revenue",
    "insurance_revenue": "revenue",
    "service_expense": "service_expense",
    "service_result": "service_result",
    "finance_expense": "finance_expense",
}
IFRS17_DERIVED = {
    "i17_rf",
    "i17_pv_outgo_from",
    "i17_reinsurance",
    "nf_capital_t1",
    "ra_monthly_rate",
    "recognition_margin",
    "profitability_code",
}


def ifrs17_label(label):
    return label.partition("@")[0] in IFRS17_MAP.keys() | IFRS17_DERIVED
