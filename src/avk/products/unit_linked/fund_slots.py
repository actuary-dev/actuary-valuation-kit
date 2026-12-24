"""Fund slot formulas, written once for slot `K` and repeated for every slot (`per_slot`)."""

from avk.model.lang import Component, if_, int_axis, keymap, on, param, prev, run_param, scen, table
from avk.products.unit_linked.slots import K, per_slot, slot_any, slot_sum

SLOTS = 5


@per_slot(SLOTS)
class FundSlots(Component):
    """Per-slot unit fund formulas and their policy totals."""

    REQUIRES = (
        "A_begin",
        "R_survival",
        "active_retention",
        "additions_pp",
        "allocated_pp",
        "invested",
        "live",
        "maturity",
        "rpu_retention",
        "to_rpu",
        "year_start",
        "allocated_topup_pp",
        "pw_pp",
        "retention_after_withdrawal",
        "topup_lock_active",
        "age",
        "policy_year",
        "policy_month",
        "residual_addition_pp",
    )
    fund_return_margin = param("fund_return_margin")
    mc_fund_return_source = param("mc_fund_return_source")
    equity_fall = run_param("equity_fall")
    reference_forward = scen("reference_forward")
    ret_eq_large = scen("ret_eq_large")
    ret_eq_mid = scen("ret_eq_mid")
    ret_eq_small = scen("ret_eq_small")
    ret_eq_global = scen("ret_eq_global")
    ret_gov_long = scen("ret_gov_long")
    ret_gov_short = scen("ret_gov_short")
    ret_corp_bond = scen("ret_corp_bond")
    ret_money_market = scen("ret_money_market")
    ret_gold = scen("ret_gold")
    ret_real_assets = scen("ret_real_assets")
    strategy_mode_data = table("ul_strategies/mode", axes=())
    strategy_source_slot_data = table("ul_strategies/source_slot", axes=())
    strategy_amount_data = table("ul_strategies/amount", axes=())
    strategy_target_1_data = table("ul_strategies/target_1", axes=())
    strategy_target_2_data = table("ul_strategies/target_2", axes=())
    strategy_target_3_data = table("ul_strategies/target_3", axes=())
    strategy_target_4_data = table("ul_strategies/target_4", axes=())
    strategy_target_5_data = table("ul_strategies/target_5", axes=())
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
            if_(
                self.policy.Strategy_Mode == 2, self.policy.Policy_Term - self.policy_year(t) + 1, 1
            ),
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

    def fund_K_allocation(self, t):
        """Fund K's share of the allocation weights."""
        return if_(
            self.allocation_total(t) > 0,
            self.policy.Fund_K_Allocation / self.allocation_total(t),
            0,
        )

    def fund_K_equity_factor(self, t):
        """Valuation-date market movement of the carried slot."""
        return 1 - self.opening_equity_fall(t) * (
            self.policy.Fund_K_W_eq_large
            + self.policy.Fund_K_W_eq_mid
            + self.policy.Fund_K_W_eq_small
            + self.policy.Fund_K_W_eq_global
        )

    def fund_K_carried_value(self, t):
        """Prior closing value after the valuation-date shock."""
        return if_(
            self.opening_equity_fall(t) > 0,
            prev(self.fund_K_close, 0) * self.fund_K_equity_factor(t),
            prev(self.fund_K_close, self.policy.Fund_K_Value * (self.policy.Policy_Status == 0)),
        )

    def fund_K_raw_open(self, t):
        """Opening active value of slot K, with rebalancing when due."""
        return if_(
            t == 0 or ((self.live(t) or self.maturity(t)) and self.A_begin(t) > 0),
            if_(
                self.rebalance(t),
                if_(
                    self.opening_equity_fall(t) > 0,
                    self.carried_fund_total(t),
                    prev(self.fund_close_total, 0),
                )
                * self.fund_K_allocation(t),
                self.fund_K_carried_value(t),
            ),
            0,
        )

    def fund_K_strategy_member(self, t):
        """Whether slot K belongs to the strategy basket."""
        return self.policy.Strategy_Source_Slot == K or self.policy.Strategy_Target_K > 0

    def fund_K_strategy_weight(self, t):
        """Lifecycle target weight within the equity and debt basket."""
        return if_(
            self.policy.Strategy_Source_Slot == K,
            self.strategy_share(t),
            (1 - self.strategy_share(t)) * self.policy.Strategy_Target_K,
        )

    def fund_K_strategy_change(self, t):
        """Gross lifecycle target minus the opening value in slot K."""
        return if_(
            self.lifecycle_switch(t) and self.fund_K_strategy_member(t),
            self.strategy_value(t) * self.fund_K_strategy_weight(t) - self.fund_K_raw_open(t),
            0,
        )

    def fund_K_switch_out(self, t):
        """Value sold from slot K, before the switch charge."""
        return if_(
            self.stp_switch(t) and self.policy.Strategy_Source_Slot == K,
            if_(
                self.policy.Strategy_Mode == 3,
                self.fund_K_raw_open(t) * self.strategy_share(t),
                min(self.policy.Strategy_Amount, self.fund_K_raw_open(t)),
            ),
            max(-self.fund_K_strategy_change(t), 0),
        )

    def fund_K_switch_weight(self, t):
        """Share of net switch proceeds invested in slot K."""
        return if_(
            self.lifecycle_switch(t),
            if_(
                self.lifecycle_demand(t) > 0,
                max(self.fund_K_strategy_change(t), 0) / self.lifecycle_demand(t),
                0,
            ),
            self.policy.Strategy_Target_K,
        )

    def fund_K_open(self, t):
        """Opening slot value after internal strategy transfers and their charge."""
        return if_(
            self.switch_out_total(t) > 0,
            self.fund_K_raw_open(t)
            - self.fund_K_switch_out(t)
            + self.switch_net_pp(t) * self.fund_K_switch_weight(t),
            self.fund_K_raw_open(t),
        )

    def fund_K_after_premium(self, t):
        """Slot K after crediting its share of allocated premiums."""
        return self.fund_K_open(t) + self.allocated_pp(t) * self.fund_K_allocation(t)

    def fund_K_carried_topup(self, t):
        """Prior tagged balance after the same market movement."""
        return if_(
            self.opening_equity_fall(t) > 0,
            prev(self.fund_K_topup_close, 0) * self.fund_K_equity_factor(t),
            prev(
                self.fund_K_topup_close,
                self.policy.Fund_K_Topup_Value * (self.policy.Policy_Status == 0),
            ),
        )

    def fund_K_topup_raw_open(self, t):
        """Opening tagged top-up balance, including its share of any rebalance."""
        return if_(
            self.policy.V_topup_on and (t == 0 or self.A_begin(t) > 0),
            if_(
                self.rebalance(t),
                if_(
                    self.opening_equity_fall(t) > 0,
                    self.carried_topup_total(t),
                    prev(self.topup_close_total, 0),
                )
                * self.fund_K_allocation(t),
                self.fund_K_carried_topup(t),
            ),
            0,
        )

    def fund_K_topup_switch_out(self, t):
        """The portion of the sale made up of tagged top-up units."""
        return if_(
            self.fund_K_switch_out(t) > 0 and self.fund_K_raw_open(t) > 0,
            self.fund_K_switch_out(t) * (self.fund_K_topup_raw_open(t) / self.fund_K_raw_open(t)),
            0,
        )

    def fund_K_topup_open(self, t):
        """Opening tagged value after the same transfer and charge as other units."""
        return if_(
            self.switch_out_total(t) > 0 and self.policy.V_topup_on,
            self.fund_K_topup_raw_open(t)
            - self.fund_K_topup_switch_out(t)
            + self.switch_net_pp(t)
            * self.fund_K_switch_weight(t)
            * (self.topup_switch_out_total(t) / self.switch_out_total(t)),
            self.fund_K_topup_raw_open(t),
        )

    def fund_K_topup_after_premium(self, t):
        """Tagged top-up balance after buying new units."""
        return self.fund_K_topup_open(t) + self.allocated_topup_pp(t) * self.fund_K_allocation(t)

    def fund_K_withdrawable(self, t):
        """Slot value available for partial withdrawal."""
        return if_(
            self.topup_lock_active(t),
            max(self.fund_K_after_premium(t) - self.fund_K_topup_after_premium(t), 0),
            self.fund_K_after_premium(t),
        )

    def fund_K_withdrawal(self, t):
        """The withdrawal apportioned by the slot's unlocked holdings."""
        return if_(
            self.withdrawable_total(t) > 0,
            self.pw_pp(t) * (self.fund_K_withdrawable(t) / self.withdrawable_total(t)),
            0,
        )

    def fund_K_after_charges(self, t):
        """Slot K after its share of withdrawals and charges."""
        return if_(
            self.topup_lock_active(t),
            (self.fund_K_after_premium(t) - self.fund_K_withdrawal(t))
            * self.retention_after_withdrawal(t),
            self.fund_K_after_premium(t) * self.active_retention(t),
        )

    def fund_K_topup_after_charges(self, t):
        """Top-up units after deductions, valued at the opening price."""
        return self.fund_K_topup_after_premium(t) * if_(
            self.topup_lock_active(t), self.retention_after_withdrawal(t), self.active_retention(t)
        )

    def fund_K_market_return(self, t):
        """Monthly asset-mix return and fund alpha of slot K."""
        return (
            self.policy.Fund_K_W_eq_large * self.ret_eq_large[t]
            + self.policy.Fund_K_W_eq_mid * self.ret_eq_mid[t]
            + self.policy.Fund_K_W_eq_small * self.ret_eq_small[t]
            + self.policy.Fund_K_W_eq_global * self.ret_eq_global[t]
            + self.policy.Fund_K_W_gov_long * self.ret_gov_long[t]
            + self.policy.Fund_K_W_gov_short * self.ret_gov_short[t]
            + self.policy.Fund_K_W_corp_bond * self.ret_corp_bond[t]
            + self.policy.Fund_K_W_money_market * self.ret_money_market[t]
            + self.policy.Fund_K_W_gold * self.ret_gold[t]
            + self.policy.Fund_K_W_real_assets * self.ret_real_assets[t]
        ) + ((1 + self.policy.Fund_K_Alpha) ** (1 / 12) - 1)

    def fund_K_basis_return(self, t):
        """Gross investment return for slot K, before the state mask."""
        return self.fund_K_market_return(t)

    @on("reserving", overrides="fund_K_basis_return")
    def fund_K_reserving_growth_rate(self, t):
        """Slot K's return including the reserving margin."""
        return (1 + self.fund_K_market_return(t)) * self.fund_return_factor(t) - 1

    @on("mc", overrides="fund_K_basis_return")
    def fund_K_mc_growth_rate(self, t):
        """Slot K's certainty-equivalent or scenario-driven return."""
        return if_(
            self.mc_fund_return_source == 0,
            self.reference_forward[t],
            self.fund_K_market_return(t),
        )

    def fund_K_growth_rate(self, t):
        """Gross investment return for an invested active, paid-up or funded slot."""
        return self.fund_K_basis_return(t) * self.invested(t)

    def fund_K_additions(self, t):
        """Slot K's share of the active anniversary additions."""
        return self.additions_pp(t) * if_(
            self.fund_after_charges_total(t) > 0,
            self.fund_K_after_charges(t) / self.fund_after_charges_total(t),
            self.fund_K_allocation(t),
        )

    def fund_K_grown(self, t):
        """Active slot K after growth, before its fund management charge."""
        return (self.fund_K_after_charges(t) + self.fund_K_additions(t)) * (
            1 + self.fund_K_growth_rate(t)
        )

    def fund_K_monthly_fmc(self, t):
        """Monthly FMC before the state mask."""
        return 1 - (1 - self.policy.Fund_K_FMC) ** (1 / 12)

    def fund_K_fmc_rate(self, t):
        """Monthly fund management charge rate for slot K."""
        return self.fund_K_monthly_fmc(t) * self.invested(t)

    def fund_K_fmc(self, t):
        """Fund management charge for active slot K."""
        return self.fund_K_grown(t) * self.fund_K_fmc_rate(t)

    def fund_K_residual_addition(self, t):
        """End-of-month residual credit allocated to active slot K."""
        return self.residual_addition_pp(t) * self.fund_K_allocation(t)

    def fund_K_close(self, t):
        """Closing active value of slot K before expected exits."""
        return self.fund_K_grown(t) - self.fund_K_fmc(t) + self.fund_K_residual_addition(t)

    def fund_K_topup_close(self, t):
        """Closing value of tagged top-up units before expected exits."""
        return (
            self.fund_K_topup_after_charges(t)
            * (1 + self.fund_K_growth_rate(t))
            * (1 - self.fund_K_fmc_rate(t))
        )

    def fund_K_highest_nav_on(self, t):
        """Whether slot K carries the variant's highest-NAV guarantee."""
        return self.policy.V_highest_nav_start_month > 0 and self.policy.Fund_K_Guarantee_Type == 1

    def fund_K_nav_open(self, t):
        """Opening price per unit on this basis and scenario path."""
        return if_(
            self.opening_equity_fall(t) > 0,
            prev(self.fund_K_nav, self.policy.Fund_K_Unit_Price) * self.fund_K_equity_factor(t),
            prev(self.fund_K_nav, self.policy.Fund_K_Unit_Price),
        )

    def fund_K_nav(self, t):
        """Closing price per unit, with investment return net of FMC."""
        return if_(
            self.fund_K_highest_nav_on(t) or self.policy.V_topup_on,
            self.fund_K_nav_open(t)
            * (1 + self.fund_K_growth_rate(t))
            * (1 - self.fund_K_fmc_rate(t)),
            self.policy.Fund_K_Unit_Price,
        )

    def fund_K_topup_units(self, t):
        """Quantity of tagged top-up units held at month-end before exits."""
        return if_(self.fund_K_nav(t) > 0, self.fund_K_topup_close(t) / self.fund_K_nav(t), 0)

    def fund_K_highest_nav(self, t):
        """Highest unit price recorded in the contractual guarantee window."""
        return if_(
            self.fund_K_highest_nav_on(t),
            if_(
                self.live(t) and self.policy_month(t) >= self.policy.V_highest_nav_start_month,
                max(
                    prev(self.fund_K_highest_nav, self.policy.Fund_K_Guaranteed_Price),
                    self.fund_K_nav(t),
                ),
                prev(self.fund_K_highest_nav, self.policy.Fund_K_Guaranteed_Price),
            ),
            0,
        )

    def fund_K_nav_excess_per_unit(self, t):
        """The maturity-only shortfall per guaranteed unit."""
        return if_(
            self.maturity(t) and self.fund_K_highest_nav_on(t),
            max(self.fund_K_highest_nav(t) - self.fund_K_nav(t), 0),
            0,
        )

    def fund_K_nav_excess(self, t):
        """The shortfall on the active slot's units before expected maturity exits."""
        return if_(
            self.fund_K_nav_excess_per_unit(t) > 0 and self.fund_K_nav_open(t) > 0,
            self.fund_K_nav_excess_per_unit(t)
            * (
                (self.fund_K_after_charges(t) + self.fund_K_additions(t)) / self.fund_K_nav_open(t)
                + if_(
                    self.fund_K_nav(t) > 0, self.fund_K_residual_addition(t) / self.fund_K_nav(t), 0
                )
            ),
            0,
        )

    def rpu_K_open(self, t):
        """Opening aggregate paid-up holding in slot K."""
        return if_(
            self.opening_equity_fall(t) > 0,
            prev(self.rpu_K_close, 0) * self.fund_K_equity_factor(t),
            prev(self.rpu_K_close, self.policy.Fund_K_Value * (self.policy.Policy_Status == 2)),
        )

    def rpu_K_after_charges(self, t):
        """Paid-up slot K after its proportional share of charges."""
        return self.rpu_K_open(t) * self.rpu_retention(t)

    def rpu_K_grown(self, t):
        """Paid-up slot K after its own investment return."""
        return self.rpu_K_after_charges(t) * (1 + self.fund_K_growth_rate(t))

    def rpu_K_fmc(self, t):
        """Fund management charge for paid-up slot K."""
        return self.rpu_K_grown(t) * self.fund_K_fmc_rate(t)

    def rpu_K_after_fmc(self, t):
        """Paid-up slot K after growth and all charges, before expected exits."""
        return self.rpu_K_grown(t) - self.rpu_K_fmc(t)

    def rpu_K_close(self, t):
        """Surviving paid-up slot K plus transfers from active units."""
        return self.rpu_K_after_fmc(t) * self.R_survival(t) + self.to_rpu(t) * self.fund_K_close(t)

    def rpu_K_nav_excess(self, t):
        """The shortfall on aggregate paid-up units before expected maturity exits."""
        return if_(
            self.fund_K_nav_excess_per_unit(t) > 0 and self.fund_K_nav_open(t) > 0,
            self.fund_K_nav_excess_per_unit(t)
            * (self.rpu_K_after_charges(t) / self.fund_K_nav_open(t)),
            0,
        )

    def highest_nav_on(self, t):
        """Whether any held slot carries a highest-NAV guarantee."""
        return slot_any(self.fund_K_highest_nav_on(t))

    def carried_fund_total(self, t):
        """Carried active funds."""
        return slot_sum(self.fund_K_carried_value(t))

    def carried_topup_total(self, t):
        """Carried tagged funds."""
        return slot_sum(self.fund_K_carried_topup(t))

    def nav_excess_A_pp(self, t):
        """Highest-NAV excess per active life."""
        return slot_sum(self.fund_K_nav_excess(t))

    def nav_excess_R(self, t):
        """Highest-NAV excess on aggregate opening paid-up lives."""
        return slot_sum(self.rpu_K_nav_excess(t))

    def strategy_value(self, t):
        """Opening value within the strategy basket."""
        return slot_sum(self.fund_K_raw_open(t) * self.fund_K_strategy_member(t))

    def lifecycle_demand(self, t):
        """Gross lifecycle purchases requested."""
        return slot_sum(max(self.fund_K_strategy_change(t), 0))

    def switch_out_total(self, t):
        """Gross sales from all slots."""
        return slot_sum(self.fund_K_switch_out(t))

    def topup_switch_out_total(self, t):
        """Tagged portion of gross sales."""
        return slot_sum(self.fund_K_topup_switch_out(t))

    def fund_fmc_total(self, t):
        """Total active FMC per life."""
        return slot_sum(self.fund_K_fmc(t))

    def rpu_open_total(self, t):
        """Total paid-up funds at the open stage."""
        return slot_sum(self.rpu_K_open(t))

    def rpu_fmc_total(self, t):
        """Total paid-up funds at the fmc stage."""
        return slot_sum(self.rpu_K_fmc(t))

    def rpu_after_fmc_total(self, t):
        """Total paid-up funds at the after fmc stage."""
        return slot_sum(self.rpu_K_after_fmc(t))

    def rpu_close_total(self, t):
        """Total paid-up funds at the close stage."""
        return slot_sum(self.rpu_K_close(t))

    def opening_unit_fund(self, t):
        """All non-DPF holdings at valuation."""
        return slot_sum(self.policy.Fund_K_Value) * (t == 0)

    def allocation_total(self, t):
        """Sum of policy allocation weights."""
        return slot_sum(self.policy.Fund_K_Allocation)

    def fund_open_total(self, t):
        """Total active fund at the open stage."""
        return slot_sum(self.fund_K_open(t))

    def fund_after_premium_total(self, t):
        """Total active fund at the after premium stage."""
        return slot_sum(self.fund_K_after_premium(t))

    def fund_after_charges_total(self, t):
        """Total active fund at the after charges stage."""
        return slot_sum(self.fund_K_after_charges(t))

    def fund_close_total(self, t):
        """Total active fund at the close stage."""
        return slot_sum(self.fund_K_close(t))

    def fund_growth_total(self, t):
        """Investment return credited to the active slots per life."""
        return slot_sum(
            (self.fund_K_after_charges(t) + self.fund_K_additions(t)) * self.fund_K_growth_rate(t)
        )

    def rpu_growth_total(self, t):
        """Investment return credited to the opening paid-up slots."""
        return slot_sum(self.rpu_K_after_charges(t) * self.fund_K_growth_rate(t))

    def topup_close_total(self, t):
        """Total tagged top-up fund at close."""
        return slot_sum(self.fund_K_topup_close(t))

    def withdrawable_total(self, t):
        """Unlocked active funds after premium."""
        return slot_sum(self.fund_K_withdrawable(t))


@per_slot(SLOTS)
class FundedSlots(Component):
    """Per-slot rolls and totals for the FundedSlots state."""

    REQUIRES = (
        "deaths_pfb",
        "maturity",
        "pfb_allocated_premium",
        "pfb_retention",
        "fund_K_equity_factor",
        "fund_K_allocation",
        "fund_K_growth_rate",
        "fund_K_fmc_rate",
        "fund_K_close",
    )

    def pfb_K_open(self, t):
        """Opening funded value of slot K after any first-step equity fall."""
        return prev(self.pfb_K_close, 0) * self.fund_K_equity_factor(t)

    def pfb_K_after_premium(self, t):
        """Funded slot K plus its share of allocated base premium."""
        return self.pfb_K_open(t) + self.pfb_allocated_premium(t) * self.fund_K_allocation(t)

    def pfb_K_after_charges(self, t):
        """Funded slot K after its share of admin and guarantee deductions."""
        return self.pfb_K_after_premium(t) * self.pfb_retention(t)

    def pfb_K_growth(self, t):
        """Investment growth on funded slot K."""
        return self.pfb_K_after_charges(t) * self.fund_K_growth_rate(t)

    def pfb_K_grown(self, t):
        """Funded slot K after growth."""
        return self.pfb_K_after_charges(t) + self.pfb_K_growth(t)

    def pfb_K_fmc(self, t):
        """FMC on funded slot K."""
        return self.pfb_K_grown(t) * self.fund_K_fmc_rate(t)

    def pfb_K_after_fmc(self, t):
        """Funded slot K before maturities and transfers in."""
        return self.pfb_K_grown(t) - self.pfb_K_fmc(t)

    def pfb_K_close(self, t):
        """Funded slot K after maturity and new transfers from active lives."""
        return self.pfb_K_after_fmc(t) * (1 - self.maturity(t)) + (
            self.deaths_pfb(t) * self.fund_K_close(t)
        )

    def pfb_open_total(self, t):
        """Sum the open values across this state's slots."""
        return slot_sum(self.pfb_K_open(t))

    def pfb_after_premium_total(self, t):
        """Sum the after premium values across this state's slots."""
        return slot_sum(self.pfb_K_after_premium(t))

    def pfb_growth_total(self, t):
        """Sum the growth values across this state's slots."""
        return slot_sum(self.pfb_K_growth(t))

    def pfb_fmc_total(self, t):
        """Sum the fmc values across this state's slots."""
        return slot_sum(self.pfb_K_fmc(t))

    def pfb_after_fmc_total(self, t):
        """Sum the after fmc values across this state's slots."""
        return slot_sum(self.pfb_K_after_fmc(t))

    def pfb_close_total(self, t):
        """Sum the close values across this state's slots."""
        return slot_sum(self.pfb_K_close(t))


@per_slot(SLOTS)
class SettlementSlots(Component):
    """Per-slot rolls and totals for the SettlementSlots state."""

    REQUIRES = (
        "maturities_A",
        "maturity",
        "maturity_share_R",
        "q_settle",
        "settle_due",
        "settle_elect",
        "settle_live",
        "settle_remaining",
        "fund_K_equity_factor",
        "fund_K_basis_return",
        "fund_K_monthly_fmc",
        "fund_K_close",
        "rpu_K_after_fmc",
        "pfb_K_after_fmc",
    )

    def stl_K_open(self, t):
        """Opening settlement value of slot K after any first-step equity fall."""
        return prev(self.stl_K_close, 0) * self.fund_K_equity_factor(t)

    def stl_K_growth(self, t):
        """Growth on the carried settlement units in slot K."""
        return self.stl_K_open(t) * self.fund_K_basis_return(t) * self.settle_live(t)

    def stl_K_grown(self, t):
        """Settlement slot K after investment growth."""
        return self.stl_K_open(t) + self.stl_K_growth(t)

    def stl_K_fmc(self, t):
        """FMC on the carried settlement units in slot K."""
        return self.stl_K_grown(t) * self.fund_K_monthly_fmc(t) * self.settle_live(t)

    def stl_K_after_fmc(self, t):
        """Settlement slot K before claims and transfers in."""
        return self.stl_K_grown(t) - self.stl_K_fmc(t)

    def stl_K_death(self, t):
        """Settlement slot K's share paid to deaths."""
        return self.stl_K_after_fmc(t) * self.q_settle(t)

    def stl_K_surviving(self, t):
        """Settlement slot K remaining after deaths."""
        return self.stl_K_after_fmc(t) - self.stl_K_death(t)

    def stl_K_inflow(self, t):
        """Maturity units elected into settlement slot K."""
        return self.settle_elect(t) * (
            self.fund_K_close(t) * self.maturities_A(t)
            + self.rpu_K_after_fmc(t) * self.maturity_share_R(t)
            + self.pfb_K_after_fmc(t) * self.maturity(t)
        )

    def stl_K_first(self, t):
        """First instalment paid from slot K, in the maturity payment month."""
        return self.stl_K_inflow(t) / max(self.policy.V_settlement_instalments, 1)

    def stl_K_later(self, t):
        """Scheduled instalment from the surviving carried balance in slot K."""
        return self.stl_K_surviving(t) * self.settle_due(t) / self.settle_remaining(t)

    def stl_K_close(self, t):
        """Settlement slot K after the instalment and death payouts."""
        return (
            self.stl_K_surviving(t)
            - self.stl_K_later(t)
            + self.stl_K_inflow(t)
            - self.stl_K_first(t)
        )

    def stl_open_total(self, t):
        """Sum the open values across this state's slots."""
        return slot_sum(self.stl_K_open(t))

    def stl_growth_total(self, t):
        """Sum the growth values across this state's slots."""
        return slot_sum(self.stl_K_growth(t))

    def stl_fmc_total(self, t):
        """Sum the fmc values across this state's slots."""
        return slot_sum(self.stl_K_fmc(t))

    def stl_inflow_total(self, t):
        """Sum the inflow values across this state's slots."""
        return slot_sum(self.stl_K_inflow(t))

    def stl_death_total(self, t):
        """Sum the death values across this state's slots."""
        return slot_sum(self.stl_K_death(t))

    def stl_first_total(self, t):
        """Sum the first values across this state's slots."""
        return slot_sum(self.stl_K_first(t))

    def stl_later_total(self, t):
        """Sum the later values across this state's slots."""
        return slot_sum(self.stl_K_later(t))

    def stl_close_total(self, t):
        """Sum the close values across this state's slots."""
        return slot_sum(self.stl_K_close(t))
