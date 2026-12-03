"""Generate the repetitive UNIT_LINKED per-fund formulas and their totals."""

import argparse
import runpy
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE = Path("src/avk/products/unit_linked/fund_slots.py")

SLOT = '''

    def fund_{k}_allocation(self, t):
        """Fund {k}'s share of the allocation weights."""
        return if_(
            self.allocation_total(t) > 0,
            self.policy.Fund_{k}_Allocation / self.allocation_total(t),
            0,
        )

    def fund_{k}_equity_factor(self, t):
        """Valuation-date market movement of the carried slot."""
        return 1 - self.opening_equity_fall(t) * ({equity_weight})

    def fund_{k}_carried_value(self, t):
        """Prior closing value after the valuation-date shock."""
        return if_(
            self.opening_equity_fall(t) > 0,
            prev(self.fund_{k}_close, 0) * self.fund_{k}_equity_factor(t),
            prev(self.fund_{k}_close,
                 self.policy.Fund_{k}_Value * (self.policy.Policy_Status == 0)),
        )

    def fund_{k}_raw_open(self, t):
        """Opening active value of slot {k}, with rebalancing when due."""
        return if_(
            t == 0 or ((self.live(t) or self.maturity(t)) and self.A_begin(t) > 0),
            if_(
                self.rebalance(t),
                if_(self.opening_equity_fall(t) > 0,
                    self.carried_fund_total(t), prev(self.fund_close_total, 0))
                * self.fund_{k}_allocation(t),
                self.fund_{k}_carried_value(t),
            ),
            0,
        )

    def fund_{k}_strategy_member(self, t):
        """Whether slot {k} belongs to the strategy basket."""
        return self.policy.Strategy_Source_Slot == {k} or self.policy.Strategy_Target_{k} > 0

    def fund_{k}_strategy_weight(self, t):
        """Lifecycle target weight within the equity and debt basket."""
        return if_(
            self.policy.Strategy_Source_Slot == {k},
            self.strategy_share(t),
            (1 - self.strategy_share(t)) * self.policy.Strategy_Target_{k},
        )

    def fund_{k}_strategy_change(self, t):
        """Gross lifecycle target minus the opening value in slot {k}."""
        return if_(
            self.lifecycle_switch(t) and self.fund_{k}_strategy_member(t),
            self.strategy_value(t) * self.fund_{k}_strategy_weight(t) - self.fund_{k}_raw_open(t),
            0,
        )

    def fund_{k}_switch_out(self, t):
        """Value sold from slot {k}, before the switch charge."""
        return if_(
            self.stp_switch(t) and self.policy.Strategy_Source_Slot == {k},
            if_(
                self.policy.Strategy_Mode == 3,
                self.fund_{k}_raw_open(t) * self.strategy_share(t),
                min(self.policy.Strategy_Amount, self.fund_{k}_raw_open(t)),
            ),
            max(-self.fund_{k}_strategy_change(t), 0),
        )

    def fund_{k}_switch_weight(self, t):
        """Share of net switch proceeds invested in slot {k}."""
        return if_(
            self.lifecycle_switch(t),
            if_(self.lifecycle_demand(t) > 0,
                max(self.fund_{k}_strategy_change(t), 0) / self.lifecycle_demand(t), 0),
            self.policy.Strategy_Target_{k},
        )

    def fund_{k}_open(self, t):
        """Opening slot value after internal strategy transfers and their charge."""
        return if_(
            self.switch_out_total(t) > 0,
            self.fund_{k}_raw_open(t) - self.fund_{k}_switch_out(t)
            + self.switch_net_pp(t) * self.fund_{k}_switch_weight(t),
            self.fund_{k}_raw_open(t),
        )

    def fund_{k}_after_premium(self, t):
        """Slot {k} after crediting its share of allocated premiums."""
        return self.fund_{k}_open(t) + self.allocated_pp(t) * self.fund_{k}_allocation(t)

    def fund_{k}_carried_topup(self, t):
        """Prior tagged balance after the same market movement."""
        return if_(
            self.opening_equity_fall(t) > 0,
            prev(self.fund_{k}_topup_close, 0) * self.fund_{k}_equity_factor(t),
            prev(self.fund_{k}_topup_close,
                 self.policy.Fund_{k}_Topup_Value * (self.policy.Policy_Status == 0)),
        )

    def fund_{k}_topup_raw_open(self, t):
        """Opening tagged top-up balance, including its share of any rebalance."""
        return if_(
            self.policy.V_topup_on and (t == 0 or self.A_begin(t) > 0),
            if_(
                self.rebalance(t),
                if_(self.opening_equity_fall(t) > 0,
                    self.carried_topup_total(t), prev(self.topup_close_total, 0))
                * self.fund_{k}_allocation(t),
                self.fund_{k}_carried_topup(t),
            ),
            0,
        )

    def fund_{k}_topup_switch_out(self, t):
        """The portion of the sale made up of tagged top-up units."""
        return if_(
            self.fund_{k}_switch_out(t) > 0 and self.fund_{k}_raw_open(t) > 0,
            self.fund_{k}_switch_out(t)
            * (self.fund_{k}_topup_raw_open(t) / self.fund_{k}_raw_open(t)),
            0,
        )

    def fund_{k}_topup_open(self, t):
        """Opening tagged value after the same transfer and charge as other units."""
        return if_(
            self.switch_out_total(t) > 0 and self.policy.V_topup_on,
            self.fund_{k}_topup_raw_open(t) - self.fund_{k}_topup_switch_out(t)
            + self.switch_net_pp(t) * self.fund_{k}_switch_weight(t)
            * (self.topup_switch_out_total(t) / self.switch_out_total(t)),
            self.fund_{k}_topup_raw_open(t),
        )

    def fund_{k}_topup_after_premium(self, t):
        """Tagged top-up balance after buying new units."""
        return (
            self.fund_{k}_topup_open(t)
            + self.allocated_topup_pp(t) * self.fund_{k}_allocation(t)
        )

    def fund_{k}_withdrawable(self, t):
        """Slot value available for partial withdrawal."""
        return if_(
            self.topup_lock_active(t),
            max(self.fund_{k}_after_premium(t) - self.fund_{k}_topup_after_premium(t), 0),
            self.fund_{k}_after_premium(t),
        )

    def fund_{k}_withdrawal(self, t):
        """The withdrawal apportioned by the slot's unlocked holdings."""
        return if_(
            self.withdrawable_total(t) > 0,
            self.pw_pp(t) * (self.fund_{k}_withdrawable(t) / self.withdrawable_total(t)),
            0,
        )

    def fund_{k}_after_charges(self, t):
        """Slot {k} after its share of withdrawals and charges."""
        return if_(
            self.topup_lock_active(t),
            (self.fund_{k}_after_premium(t) - self.fund_{k}_withdrawal(t))
            * self.retention_after_withdrawal(t),
            self.fund_{k}_after_premium(t) * self.active_retention(t),
        )

    def fund_{k}_topup_after_charges(self, t):
        """Top-up units after deductions, valued at the opening price."""
        return self.fund_{k}_topup_after_premium(t) * if_(
            self.topup_lock_active(t), self.retention_after_withdrawal(t), self.active_retention(t)
        )

    def fund_{k}_market_return(self, t):
        """Monthly asset-mix return and fund alpha of slot {k}."""
        return ({asset_return}) + ((1 + self.policy.Fund_{k}_Alpha) ** (1 / 12) - 1)

    def fund_{k}_basis_return(self, t):
        """Gross investment return for slot {k}, before the state mask."""
        return self.fund_{k}_market_return(t)

    @on("reserving", overrides="fund_{k}_basis_return")
    def fund_{k}_reserving_growth_rate(self, t):
        """Slot {k}'s return including the reserving margin."""
        return (
            (1 + self.fund_{k}_market_return(t)) * self.fund_return_factor(t) - 1
        )

    @on("mc", overrides="fund_{k}_basis_return")
    def fund_{k}_mc_growth_rate(self, t):
        """Slot {k}'s certainty-equivalent or scenario-driven return."""
        return if_(
            self.mc_fund_return_source == 0,
            self.reference_forward[t],
            self.fund_{k}_market_return(t),
        )

    def fund_{k}_growth_rate(self, t):
        """Gross investment return for an invested active, paid-up or funded slot."""
        return self.fund_{k}_basis_return(t) * self.invested(t)


    def fund_{k}_additions(self, t):
        """Slot {k}'s share of the active anniversary additions."""
        return self.additions_pp(t) * if_(
            self.fund_after_charges_total(t) > 0,
            self.fund_{k}_after_charges(t) / self.fund_after_charges_total(t),
            self.fund_{k}_allocation(t),
        )

    def fund_{k}_grown(self, t):
        """Active slot {k} after growth, before its fund management charge."""
        return (self.fund_{k}_after_charges(t) + self.fund_{k}_additions(t)) * (
            1 + self.fund_{k}_growth_rate(t)
        )

    def fund_{k}_monthly_fmc(self, t):
        """Monthly FMC before the state mask."""
        return 1 - (1 - self.policy.Fund_{k}_FMC) ** (1 / 12)

    def fund_{k}_fmc_rate(self, t):
        """Monthly fund management charge rate for slot {k}."""
        return self.fund_{k}_monthly_fmc(t) * self.invested(t)

    def fund_{k}_fmc(self, t):
        """Fund management charge for active slot {k}."""
        return self.fund_{k}_grown(t) * self.fund_{k}_fmc_rate(t)

    def fund_{k}_residual_addition(self, t):
        """End-of-month residual credit allocated to active slot {k}."""
        return self.residual_addition_pp(t) * self.fund_{k}_allocation(t)

    def fund_{k}_close(self, t):
        """Closing active value of slot {k} before expected exits."""
        return self.fund_{k}_grown(t) - self.fund_{k}_fmc(t) + self.fund_{k}_residual_addition(t)

    def fund_{k}_topup_close(self, t):
        """Closing value of tagged top-up units before expected exits."""
        return self.fund_{k}_topup_after_charges(t) * (1 + self.fund_{k}_growth_rate(t)) * (
            1 - self.fund_{k}_fmc_rate(t)
        )

    def fund_{k}_highest_nav_on(self, t):
        """Whether slot {k} carries the variant's highest-NAV guarantee."""
        return (
            self.policy.V_highest_nav_start_month > 0
            and self.policy.Fund_{k}_Guarantee_Type == 1
        )

    def fund_{k}_nav_open(self, t):
        """Opening price per unit on this basis and scenario path."""
        return if_(
            self.opening_equity_fall(t) > 0,
            prev(self.fund_{k}_nav, self.policy.Fund_{k}_Unit_Price)
            * self.fund_{k}_equity_factor(t),
            prev(self.fund_{k}_nav, self.policy.Fund_{k}_Unit_Price),
        )

    def fund_{k}_nav(self, t):
        """Closing price per unit, with investment return net of FMC."""
        return if_(
            self.fund_{k}_highest_nav_on(t) or self.policy.V_topup_on,
            self.fund_{k}_nav_open(t)
            * (1 + self.fund_{k}_growth_rate(t))
            * (1 - self.fund_{k}_fmc_rate(t)),
            self.policy.Fund_{k}_Unit_Price,
        )

    def fund_{k}_topup_units(self, t):
        """Quantity of tagged top-up units held at month-end before exits."""
        return if_(self.fund_{k}_nav(t) > 0, self.fund_{k}_topup_close(t) / self.fund_{k}_nav(t), 0)

    def fund_{k}_highest_nav(self, t):
        """Highest unit price recorded in the contractual guarantee window."""
        return if_(
            self.fund_{k}_highest_nav_on(t),
            if_(
                self.live(t) and self.policy_month(t) >= self.policy.V_highest_nav_start_month,
                max(prev(self.fund_{k}_highest_nav, self.policy.Fund_{k}_Guaranteed_Price),
                    self.fund_{k}_nav(t)),
                prev(self.fund_{k}_highest_nav, self.policy.Fund_{k}_Guaranteed_Price),
            ),
            0,
        )

    def fund_{k}_nav_excess_per_unit(self, t):
        """The maturity-only shortfall per guaranteed unit."""
        return if_(
            self.maturity(t) and self.fund_{k}_highest_nav_on(t),
            max(self.fund_{k}_highest_nav(t) - self.fund_{k}_nav(t), 0),
            0,
        )

    def fund_{k}_nav_excess(self, t):
        """The shortfall on the active slot's units before expected maturity exits."""
        return if_(
            self.fund_{k}_nav_excess_per_unit(t) > 0 and self.fund_{k}_nav_open(t) > 0,
            self.fund_{k}_nav_excess_per_unit(t) * (
                (self.fund_{k}_after_charges(t) + self.fund_{k}_additions(t))
                / self.fund_{k}_nav_open(t)
                + if_(self.fund_{k}_nav(t) > 0,
                      self.fund_{k}_residual_addition(t) / self.fund_{k}_nav(t), 0)
            ),
            0,
        )
'''

RPU_SLOT = '''

    def rpu_{k}_open(self, t):
        """Opening aggregate paid-up holding in slot {k}."""
        return if_(
            self.opening_equity_fall(t) > 0,
            prev(self.rpu_{k}_close, 0) * self.fund_{k}_equity_factor(t),
            prev(self.rpu_{k}_close, self.policy.Fund_{k}_Value * (self.policy.Policy_Status == 2)),
        )

    def rpu_{k}_after_charges(self, t):
        """Paid-up slot {k} after its proportional share of charges."""
        return self.rpu_{k}_open(t) * self.rpu_retention(t)

    def rpu_{k}_grown(self, t):
        """Paid-up slot {k} after its own investment return."""
        return self.rpu_{k}_after_charges(t) * (1 + self.fund_{k}_growth_rate(t))

    def rpu_{k}_fmc(self, t):
        """Fund management charge for paid-up slot {k}."""
        return self.rpu_{k}_grown(t) * self.fund_{k}_fmc_rate(t)

    def rpu_{k}_after_fmc(self, t):
        """Paid-up slot {k} after growth and all charges, before expected exits."""
        return self.rpu_{k}_grown(t) - self.rpu_{k}_fmc(t)

    def rpu_{k}_close(self, t):
        """Surviving paid-up slot {k} plus transfers from active units."""
        return (
            self.rpu_{k}_after_fmc(t) * self.R_survival(t)
            + self.to_rpu(t) * self.fund_{k}_close(t)
        )

    def rpu_{k}_nav_excess(self, t):
        """The shortfall on aggregate paid-up units before expected maturity exits."""
        return if_(
            self.fund_{k}_nav_excess_per_unit(t) > 0 and self.fund_{k}_nav_open(t) > 0,
            self.fund_{k}_nav_excess_per_unit(t)
            * (self.rpu_{k}_after_charges(t) / self.fund_{k}_nav_open(t)),
            0,
        )
'''

HEADER = '''"""Fund slot formulas generated by scripts/generate_ul_fund_slots.py."""

from avk.model.lang import Component, if_, int_axis, keymap, on, param, prev, run_param, scen, table

SLOTS = {count}


class FundSlots(Component):
    """Per-slot unit fund formulas and their policy totals."""

    REQUIRES = (
        "A_begin", "R_survival", "active_retention", "additions_pp", "allocated_pp",
        "invested", "live", "maturity", "rpu_retention", "to_rpu", "year_start",
        "allocated_topup_pp", "pw_pp", "retention_after_withdrawal", "topup_lock_active",
        "age", "policy_year", "policy_month", "residual_addition_pp",
    )
    fund_return_margin = param("fund_return_margin")
    mc_fund_return_source = param("mc_fund_return_source")
    equity_fall = run_param("equity_fall")
    reference_forward = scen("reference_forward")
{scenarios}
{static_strategies}
    strategy_share_data = table(
        "ul_strategies/share",
        axes=(
            int_axis("strategy_year", below="clamp", above="clamp"),
            keymap("Strategy_Id", unknown="error", above="error"),
        ),
    )

    def fund_return_factor(self, t):
        """Monthly factor for the signed reserving fund return margin."""
        return (1 + self.fund_return_margin) ** (1 / 12)

    def opening_equity_fall(self, t):
        """One-off proportional fall before the first month's transactions."""
        return if_(t == 1, self.equity_fall, 0)

    def rebalance(self, t):
        """Rebalance at the start of the policy year when target weights exist."""
        return (
            self.policy.Strategy_Mode == 0
            and self.policy.V_auto_rebalance
            and self.year_start(t)
            and self.allocation_total(t) > 0
        )

    def lifecycle_switch(self, t):
        """Update lifecycle allocation at the first step and policy-year starts."""
        return (self.policy.Strategy_Mode == 1 or self.policy.Strategy_Mode == 2) and (
            (t == 1 or self.year_start(t)) and self.live(t) and self.A_begin(t) > 0
        )

    def stp_switch(self, t):
        """A monthly transfer while active and inside the term."""
        return self.policy.Strategy_Mode >= 3 and self.live(t) and self.A_begin(t) > 0

    def strategy_year(self, t):
        """The age or remaining-term index of the lifecycle schedule."""
        return if_(
            self.policy.Strategy_Mode == 1,
            self.age(t) + 1,
            if_(self.policy.Strategy_Mode == 2,
                self.policy.Policy_Term - self.policy_year(t) + 1, 1),
        )

    def strategy_share(self, t):
        """The lifecycle schedule at the current index or the level STP fraction."""
        return self.strategy_share_data[self.strategy_year(t), self.policy.Strategy_Id]

    def switch_charge_pp(self, t):
        """The charge funded from the month's gross internal switch."""
        return min(self.policy.V_switch_charge, self.switch_out_total(t))

    def switch_net_pp(self, t):
        """Proceeds of the month's switch available for reinvestment."""
        return self.switch_out_total(t) - self.switch_charge_pp(t)
'''

TOTALS = (
    ("carried_fund_total", "self.fund_{k}_carried_value(t)", "Carried active funds.", ""),
    ("carried_topup_total", "self.fund_{k}_carried_topup(t)", "Carried tagged funds.", ""),
    ("nav_excess_A_pp", "self.fund_{k}_nav_excess(t)", "Highest-NAV excess per active life.", ""),
    (
        "nav_excess_R",
        "self.rpu_{k}_nav_excess(t)",
        "Highest-NAV excess on aggregate opening paid-up lives.",
        "",
    ),
    (
        "strategy_value",
        "self.fund_{k}_raw_open(t) * self.fund_{k}_strategy_member(t)",
        "Opening value within the strategy basket.",
        "",
    ),
    (
        "lifecycle_demand",
        "max(self.fund_{k}_strategy_change(t), 0)",
        "Gross lifecycle purchases requested.",
        "",
    ),
    ("switch_out_total", "self.fund_{k}_switch_out(t)", "Gross sales from all slots.", ""),
    (
        "topup_switch_out_total",
        "self.fund_{k}_topup_switch_out(t)",
        "Tagged portion of gross sales.",
        "",
    ),
    ("fund_fmc_total", "self.fund_{k}_fmc(t)", "Total active FMC per life.", ""),
    ("rpu_open_total", "self.rpu_{k}_open(t)", "Total paid-up funds at the open stage.", ""),
    ("rpu_fmc_total", "self.rpu_{k}_fmc(t)", "Total paid-up funds at the fmc stage.", ""),
    (
        "rpu_after_fmc_total",
        "self.rpu_{k}_after_fmc(t)",
        "Total paid-up funds at the after fmc stage.",
        "",
    ),
    ("rpu_close_total", "self.rpu_{k}_close(t)", "Total paid-up funds at the close stage.", ""),
    (
        "opening_unit_fund",
        "self.policy.Fund_{k}_Value",
        "All non-DPF holdings at valuation.",
        " * (t == 0)",
    ),
    (
        "allocation_total",
        "self.policy.Fund_{k}_Allocation",
        "Sum of policy allocation weights.",
        "",
    ),
    ("fund_open_total", "self.fund_{k}_open(t)", "Total active fund at the open stage.", ""),
    (
        "fund_after_premium_total",
        "self.fund_{k}_after_premium(t)",
        "Total active fund at the after premium stage.",
        "",
    ),
    (
        "fund_after_charges_total",
        "self.fund_{k}_after_charges(t)",
        "Total active fund at the after charges stage.",
        "",
    ),
    ("fund_close_total", "self.fund_{k}_close(t)", "Total active fund at the close stage.", ""),
    (
        "fund_growth_total",
        "(self.fund_{k}_after_charges(t) + self.fund_{k}_additions(t))"
        " * self.fund_{k}_growth_rate(t)",
        "Investment return credited to the active slots per life.",
        "",
    ),
    (
        "rpu_growth_total",
        "self.rpu_{k}_after_charges(t) * self.fund_{k}_growth_rate(t)",
        "Investment return credited to the opening paid-up slots.",
        "",
    ),
    ("topup_close_total", "self.fund_{k}_topup_close(t)", "Total tagged top-up fund at close.", ""),
    (
        "withdrawable_total",
        "self.fund_{k}_withdrawable(t)",
        "Unlocked active funds after premium.",
        "",
    ),
)


PFB_SLOT = '''

    def pfb_{k}_open(self, t):
        """Opening funded value of slot {k} after any first-step equity fall."""
        return prev(self.pfb_{k}_close, 0) * self.fund_{k}_equity_factor(t)

    def pfb_{k}_after_premium(self, t):
        """Funded slot {k} plus its share of allocated base premium."""
        return self.pfb_{k}_open(t) + self.pfb_allocated_premium(t) * self.fund_{k}_allocation(t)

    def pfb_{k}_after_charges(self, t):
        """Funded slot {k} after its share of admin and guarantee deductions."""
        return self.pfb_{k}_after_premium(t) * self.pfb_retention(t)

    def pfb_{k}_growth(self, t):
        """Investment growth on funded slot {k}."""
        return self.pfb_{k}_after_charges(t) * self.fund_{k}_growth_rate(t)

    def pfb_{k}_grown(self, t):
        """Funded slot {k} after growth."""
        return self.pfb_{k}_after_charges(t) + self.pfb_{k}_growth(t)

    def pfb_{k}_fmc(self, t):
        """FMC on funded slot {k}."""
        return self.pfb_{k}_grown(t) * self.fund_{k}_fmc_rate(t)

    def pfb_{k}_after_fmc(self, t):
        """Funded slot {k} before maturities and transfers in."""
        return self.pfb_{k}_grown(t) - self.pfb_{k}_fmc(t)

    def pfb_{k}_close(self, t):
        """Funded slot {k} after maturity and new transfers from active lives."""
        return self.pfb_{k}_after_fmc(t) * (1 - self.maturity(t)) + (
            self.deaths_pfb(t) * self.fund_{k}_close(t)
        )
'''

SETTLEMENT_SLOT = '''

    def stl_{k}_open(self, t):
        """Opening settlement value of slot {k} after any first-step equity fall."""
        return prev(self.stl_{k}_close, 0) * self.fund_{k}_equity_factor(t)

    def stl_{k}_growth(self, t):
        """Growth on the carried settlement units in slot {k}."""
        return self.stl_{k}_open(t) * self.fund_{k}_basis_return(t) * self.settle_live(t)

    def stl_{k}_grown(self, t):
        """Settlement slot {k} after investment growth."""
        return self.stl_{k}_open(t) + self.stl_{k}_growth(t)

    def stl_{k}_fmc(self, t):
        """FMC on the carried settlement units in slot {k}."""
        return self.stl_{k}_grown(t) * self.fund_{k}_monthly_fmc(t) * self.settle_live(t)

    def stl_{k}_after_fmc(self, t):
        """Settlement slot {k} before claims and transfers in."""
        return self.stl_{k}_grown(t) - self.stl_{k}_fmc(t)

    def stl_{k}_death(self, t):
        """Settlement slot {k}'s share paid to deaths."""
        return self.stl_{k}_after_fmc(t) * self.q_settle(t)

    def stl_{k}_surviving(self, t):
        """Settlement slot {k} remaining after deaths."""
        return self.stl_{k}_after_fmc(t) - self.stl_{k}_death(t)

    def stl_{k}_inflow(self, t):
        """Maturity units elected into settlement slot {k}."""
        return self.settle_elect(t) * (
            self.fund_{k}_close(t) * self.maturities_A(t)
            + self.rpu_{k}_after_fmc(t) * self.maturity_share_R(t)
            + self.pfb_{k}_after_fmc(t) * self.maturity(t)
        )

    def stl_{k}_first(self, t):
        """First instalment paid from slot {k}, in the maturity payment month."""
        return self.stl_{k}_inflow(t) / max(self.policy.V_settlement_instalments, 1)

    def stl_{k}_later(self, t):
        """Scheduled instalment from the surviving carried balance in slot {k}."""
        return self.stl_{k}_surviving(t) * self.settle_due(t) / self.settle_remaining(t)

    def stl_{k}_close(self, t):
        """Settlement slot {k} after the instalment and death payouts."""
        return (
            self.stl_{k}_surviving(t) - self.stl_{k}_later(t)
            + self.stl_{k}_inflow(t) - self.stl_{k}_first(t)
        )
'''


def state_slots(
    name: str,
    prefix: str,
    template: str,
    stages: tuple[str, ...],
    requires: tuple[str, ...],
    slots: range,
) -> str:
    source = (
        f'\n\nclass {name}(Component):\n    """Per-slot rolls and totals for the {name} state."""\n'
    )
    source += "\n    REQUIRES = (\n"
    source += "".join(
        f'        "{port}",\n'
        for field in requires
        for port in (tuple(field.format(k=k) for k in slots) if "{k}" in field else (field,))
    )
    source += "    )\n"
    source += "".join(template.format(k=k) for k in slots)
    for stage in stages:
        total = " + ".join(f"self.{prefix}_{k}_{stage}(t)" for k in slots)
        source += f'''
    def {prefix}_{stage}_total(self, t):
        """Sum the {stage.replace("_", " ")} values across this state's slots."""
        return {total}
'''
    return source


def render(count: int, assets: tuple[str, ...]) -> str:
    slots = range(1, count + 1)
    scenarios = "\n".join(f'    ret_{asset} = scen("ret_{asset}")' for asset in assets)
    static_fields = ("mode", "source_slot", "amount", *(f"target_{k}" for k in slots))
    static_strategies = "\n".join(
        f'    strategy_{name}_data = table("ul_strategies/{name}", axes=())'
        for name in static_fields
    )
    source = HEADER.format(count=count, scenarios=scenarios, static_strategies=static_strategies)
    for k in slots:
        asset_return = " + ".join(
            f"self.policy.Fund_{k}_W_{asset} * self.ret_{asset}[t]" for asset in assets
        )
        equity_weight = " + ".join(
            f"self.policy.Fund_{k}_W_{asset}" for asset in assets if asset.startswith("eq_")
        )
        source += SLOT.format(k=k, asset_return=asset_return, equity_weight=equity_weight)
        source += RPU_SLOT.format(k=k)
    guaranteed = " or ".join(f"self.fund_{k}_highest_nav_on(t)" for k in slots)
    source += f'''
    def highest_nav_on(self, t):
        """Whether any held slot carries a highest-NAV guarantee."""
        return {guaranteed}
'''
    for name, term, doc, factor in TOTALS:
        total = " + ".join(term.format(k=k) for k in slots)
        source += f'''
    def {name}(self, t):
        """{doc}"""
        return ({total}){factor}
'''
    source += state_slots(
        "FundedSlots",
        "pfb",
        PFB_SLOT,
        ("open", "after_premium", "growth", "fmc", "after_fmc", "close"),
        (
            "deaths_pfb",
            "maturity",
            "pfb_allocated_premium",
            "pfb_retention",
            "fund_{k}_equity_factor",
            "fund_{k}_allocation",
            "fund_{k}_growth_rate",
            "fund_{k}_fmc_rate",
            "fund_{k}_close",
        ),
        slots,
    )
    source += state_slots(
        "SettlementSlots",
        "stl",
        SETTLEMENT_SLOT,
        ("open", "growth", "fmc", "inflow", "death", "first", "later", "close"),
        (
            "maturities_A",
            "maturity",
            "maturity_share_R",
            "q_settle",
            "settle_due",
            "settle_elect",
            "settle_live",
            "settle_remaining",
            "fund_{k}_equity_factor",
            "fund_{k}_basis_return",
            "fund_{k}_monthly_fmc",
            "fund_{k}_close",
            "rpu_{k}_after_fmc",
            "pfb_{k}_after_fmc",
        ),
        slots,
    )
    result = subprocess.run(
        ["ruff", "format", "--stdin-filename", str(MODULE), "-"],
        input=source,
        text=True,
        capture_output=True,
        check=True,
    )
    return result.stdout


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    target = ROOT / MODULE
    bindings = runpy.run_path(str(target.with_name("bindings.py")))
    expected = render(bindings["MAX_FUND_SLOTS"], bindings["ASSET_CLASSES"])
    if args.check:
        if not target.exists() or target.read_text(encoding="utf-8") != expected:
            print(
                f"{MODULE.as_posix()} is stale. "
                "Run uv run python scripts/generate_ul_fund_slots.py."
            )
            return 1
        print(f"{MODULE.as_posix()} is current.")
    else:
        target.write_text(expected, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
