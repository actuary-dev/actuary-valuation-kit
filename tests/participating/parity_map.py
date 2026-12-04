"""Names and tolerance classes for the P2a monthly comparison."""

from .oracle import BASES

MAP = {}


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
_register("surrender", {"gsv_pp": "guaranteed", "paid_up_benefit_pp": "paid_up_benefit"})
_register(
    "asset_share",
    {
        "unit_pup_pv": "paid_up_unit_pv",
        "ssv_comparator": "paid_up_comparator",
        "as_premium": "premium",
        "as_commission": "commission",
        "as_acquisition": "acquisition",
        "as_maintenance": "maintenance",
        "as_claim_expense": "claim_expense",
        "as_spread": "cost_spread",
    },
)
_register(
    "asset_share",
    {
        "as_q_death": "death_probability",
        "as_q_surrender": "surrender_probability",
        "as_q_lapse": "lapse_probability",
        "as_q_maturity": "maturity_probability",
    },
    tolerance="decrement",
)
_register("paid_up", {"pup_tb_rate": "be_terminal_rate"}, tolerance="rate")
_register("decrements", {"q_monthly_be": "be_mortality_monthly"}, tolerance="decrement")

for basis in BASES:
    population = "be" if basis == "mc" else basis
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

_HELPERS = {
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
    return _HELPERS.get(name)
