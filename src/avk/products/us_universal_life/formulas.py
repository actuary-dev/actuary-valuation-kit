"""The no-lapse account supplements the ordinary universal life ledger."""

from avk.model.lang import (
    Component,
    SavingsProduct,
    by_basis,
    clip,
    if_,
    int_axis,
    keymap,
    nxt,
    override,
    param,
    prev,
    table,
)
from avk.products.common.cashflows import NetCashflows
from avk.products.common.ledger import AccountLedger
from avk.products.common.lives import LivesAndExits
from avk.products.common.mcev import MarketConsistentValue
from avk.products.common.profit import OpeningReserveProfit, ProfitSignature
from avk.products.common.reserves import PolicyReserves
from avk.products.common.sharing import shares
from avk.products.common.solvency import SolvencyCapital
from avk.products.savings.formulas import Unreinsured
from avk.products.universal_life.formulas import (
    FlexiblePremiumAccount,
    UniversalLife,
    UniversalLifeBenefits,
    UniversalLifeCashflows,
    UniversalLifeDecrements,
)

AGE = (
    int_axis("age", below="error", above="clamp"),
    keymap("Risk_Class", unknown="error", above="error"),
)
CHANNEL = (
    int_axis("policy_year", below="clamp", above="clamp"),
    keymap("Distribution_Channel", unknown="error", above="error"),
)


class Guarantee(Component):
    REQUIRES = (
        "account_deposit",
        "policy_month",
        "policy_year",
        "age",
        "in_term",
        "surrender_value_pp",
        "charge_shortfall",
        "surrenders",
    )
    guarantee_rates = table("guarantee_coi_rates_us_universal_life", axes=AGE)
    guarantee_load = param("guarantee_premium_load")
    guarantee_interest = param("guarantee_interest_rate")
    guarantee_table = table(
        "guarantee_lapses_us_universal_life", value="Surrender Rate", axes=CHANNEL
    )
    guarantee_margin = by_basis(reserving=param("prudent_margin_guarantee_lapse"), be=0.0)

    def guarantee_period(self, t):
        """One during the months covered by the no-lapse guarantee."""
        return self.in_term(t) * (self.policy_month(t) <= 12 * self.policy.Guarantee_Term)

    def guarantee_balance(self, t):
        """Guarantee account after the net deposit and monthly charge."""
        return (
            prev(self.guarantee_account, 0.0)
            + self.account_deposit(t) * (1 - self.guarantee_load)
            - self.policy.Guarantee_Monthly_Charge
        )

    def guarantee_left(self, t):
        """Guarantee account after insurance costs and before interest."""
        return self.guarantee_balance(t) - if_(
            self.policy.Death_Benefit_Option == 1,
            self.policy.Face_Amount,
            max(self.policy.Face_Amount - max(self.guarantee_balance(t), 0.0), 0.0),
        ) * (self.guarantee_rates[self.age(t), self.policy.Risk_Class] / 12)

    def guarantee_account(self, t):
        """The signed guarantee balance. It earns interest even in deficit."""
        return if_(
            t == 0,
            self.policy.Guarantee_Account,
            self.guarantee_period(t)
            * self.guarantee_left(t)
            * (1 + self.guarantee_interest) ** (1 / 12),
        )

    def guarantee_holds(self, t):
        """One if the guarantee protects the policy. Ignore deficits below half a cent."""
        return if_(
            t == 0,
            (self.policy_month(t) > 0)
            * (self.policy_month(t) <= 12 * self.policy.Guarantee_Term)
            * (self.policy.Guarantee_Account > -0.005),
            self.guarantee_period(t) * (self.guarantee_left(t) > -0.005),
        )

    def waived_charges(self, t):
        """Unpaid charges forgiven while the guarantee holds, per policy."""
        return self.guarantee_holds(t) * self.charge_shortfall(t)

    def guarantee_only(self, t):
        """Use the special lapse table while protected with no surrender value."""
        return self.guarantee_holds(t) * (self.surrender_value_pp(t) == 0)

    def guarantee_lapses(self, t):
        """Voluntary exits at the guarantee lapse rate."""
        return self.guarantee_only(t) * self.surrenders(t)

    def ordinary_lapses(self, t):
        """Voluntary exits at the ordinary surrender rate."""
        return self.surrenders(t) - self.guarantee_lapses(t)


@shares(
    UniversalLifeDecrements, FlexiblePremiumAccount, UniversalLifeBenefits, UniversalLifeCashflows
)
class UsAccount(Component):
    REQUIRES = ("guarantee_only", "guarantee_holds")
    CODE = "US_UNIVERSAL_LIFE"
    LABEL = "United States universal life with a no-lapse guarantee"
    RESERVE_FIELDS = (
        "NPR_with_guarantee",
        "NPR_without_guarantee",
        "NPR_guarantee_funded",
        "NPR_funding_gap",
        "NPR_lapse_rate",
        "NPR_contract_funded",
        "NPR_contract_need",
        "NPR_guarantee_full",
        "NPR_guarantee_level",
        "NPR_guarantee_premium",
        "NPR_contract_premium",
        "NPR_insurance_floor",
        "NPR_cash_value",
        "NPR_guarantee_ratio",
        "NPR_contract_ratio",
        "NPR_guarantee_benefits",
        "NPR_contract_benefits",
        "NPR_guarantee_allowance",
        "NPR_contract_allowance",
        "NPR_contract_net_premiums",
        "NPR_before_floors",
    )
    FIELDS = (
        *UniversalLife.FIELDS,
        "Risk_Class",
        "Mortality_Rating",
        "Guarantee_Term",
        "Guarantee_Monthly_Charge",
        "Guarantee_Account",
        *RESERVE_FIELDS,
        "NPR",
    )

    mortality = table("us_mortality", axes=AGE)
    coi_rates = table("coi_rates_us_universal_life", axes=AGE)
    maximum_rates = table("maximum_coi_rates_us_universal_life", axes=AGE)
    maximum_load = param("maximum_premium_load")
    maximum_fee = param("maximum_monthly_fee")
    valuation_rates = table("us_valuation_rates", axes=())
    valuation_mortality = table("us_valuation_mortality", axes=AGE)
    surrender_table = table(
        "surrender_rates_us_universal_life", value="Surrender Rate", axes=CHANNEL
    )
    surrender_charges = table(
        "surrender_charges_us_universal_life", value="Surrender Charge", axes=CHANNEL
    )
    commission = table("commissions_us_universal_life", value="Commission Rates", axes=CHANNEL)
    premium_pattern = table(
        "premium_patterns_us_universal_life",
        value="Premium Fraction",
        axes=UniversalLife.premium_pattern.axes,
    )
    initial_expense_rates = table("expenses_us_universal_life", axes=())
    renewal_expense_rates = table("expenses_us_universal_life/renewal", axes=())

    @override
    def grace_months(self, t):
        """The guarantee restarts the grace period."""
        return if_(
            t == 0,
            self.policy.Grace_Months,
            if_(
                self.charge_shortfall(t) > 0 and self.guarantee_holds(t) == 0,
                prev(self.grace_months, 0.0) + 1,
                0.0,
            ),
        )

    @override
    def coi_rate(self, t):
        """Current insurance rate for the attained age and risk class."""
        return self.coi_rates[self.age(t), self.policy.Risk_Class] * self.in_term(t)

    @override
    def mortality_rate(self, t):
        """Rated annual mortality by attained age, sex and smoking status."""
        return min(
            clip(
                (self.mortality[self.age(t), self.policy.Risk_Class] + self.mortality_add[t])
                * self.mortality_mult[t],
                0.0,
                1.0,
            )
            * self.policy.Mortality_Rating
            * (1 + self.mad_mortality)
            * (self.policy_month(t) > 0),
            1.0,
        )

    def base_surrender_rate(self, t):
        """Annual lapse rate before shocks and margins."""
        return if_(
            self.guarantee_only(t),
            self.guarantee_table[self.policy_year(t), self.policy.Distribution_Channel],
            self.surrender_table[self.policy_year(t), self.policy.Distribution_Channel],
        )

    @override
    def surrender_rate(self, t):
        """Annual surrender rate with the margin for the selected table."""
        return (
            clip(
                (self.base_surrender_rate(t) + self.lapse_add[t]) * self.lapse_mult[t],
                max(0.0, self.base_surrender_rate(t) - self.lapse_maximum_decrease[t]),
                1.0,
            )
            * (1 + if_(self.guarantee_only(t), self.guarantee_margin, self.mad_lapse))
            * (self.policy_month(t) > 0)
            * (self.policy_month(t) < self.term_months(t))
            * if_(
                self.lapses_after_payment_term,
                1.0,
                self.policy_month(t) <= self.policy.Premium_Payment_Term * 12,
            )
        )


@shares(OpeningReserveProfit)
class UsUniversalLife(
    UsAccount,
    Guarantee,
    LivesAndExits,
    AccountLedger,
    Unreinsured,
    NetCashflows,
    PolicyReserves,
    ProfitSignature,
    SolvencyCapital,
    MarketConsistentValue,
    SavingsProduct,
):
    BASES = UniversalLife.BASES
    interest_curve = UniversalLife.interest_curve
    ifrs_curve = UniversalLife.ifrs_curve

    def outgo_at_start(self, t):
        """Expenses and commissions less receipts at the start of the month."""
        return (
            self.commissions(t)
            + self.initial_expense(t)
            + self.renewal_expenses(t)
            - self.premiums(t)
        )

    def outgo_at_end(self, t):
        """Benefits and claim expenses at the end of the month."""
        return self.benefit_outgo(t) + self.claim_expenses(t)

    def net_premium_reserve(self, t):
        """VM-20 net premium reserve at the valuation date only (step 0)."""
        return self.policy.NPR * (t == 0) * (self.policy_month(t) > 0)

    def npr_with_guarantee(self, t):
        """Value with the guarantee at step 0 only."""
        return self.policy.NPR_with_guarantee

    def npr_without_guarantee(self, t):
        """Value without the guarantee at step 0 only."""
        return self.policy.NPR_without_guarantee

    def npr_guarantee_funded(self, t):
        """Paid share of the full guarantee requirement at step 0 only."""
        return self.policy.NPR_guarantee_funded

    def npr_funding_gap(self, t):
        """Guarantee funding gap at step 0 only."""
        return self.policy.NPR_funding_gap

    def npr_lapse_rate(self, t):
        """Annual valuation lapse rate at step 0 only."""
        return self.policy.NPR_lapse_rate

    def npr_contract_funded(self, t):
        """Funded share of the contract requirement at step 0 only."""
        return self.policy.NPR_contract_funded

    def npr_contract_need(self, t):
        """Contract account needed with future premiums at step 0 only."""
        return self.policy.NPR_contract_need

    def npr_guarantee_full(self, t):
        """Guarantee account needed without further payments at step 0 only."""
        return self.policy.NPR_guarantee_full

    def npr_guarantee_level(self, t):
        """Guarantee account with level payments at step 0 only."""
        return self.policy.NPR_guarantee_level

    def npr_guarantee_premium(self, t):
        """Level annual guarantee premium at step 0 only."""
        return self.policy.NPR_guarantee_premium

    def npr_contract_premium(self, t):
        """Level annual contract premium at step 0 only."""
        return self.policy.NPR_contract_premium

    def npr_insurance_floor(self, t):
        """One month of prescribed insurance cost at step 0 only."""
        return self.policy.NPR_insurance_floor

    def npr_cash_value(self, t):
        """Cash surrender value at step 0 only."""
        return self.policy.NPR_cash_value

    def npr_guarantee_ratio(self, t):
        """Guarantee net premium ratio at step 0 only."""
        return self.policy.NPR_guarantee_ratio

    def npr_contract_ratio(self, t):
        """Contract net premium ratio at step 0 only."""
        return self.policy.NPR_contract_ratio

    def npr_guarantee_benefits(self, t):
        """Present value of guaranteed death benefits at step 0 only."""
        return self.policy.NPR_guarantee_benefits

    def npr_contract_benefits(self, t):
        """Contract benefit value including maturity at step 0 only."""
        return self.policy.NPR_contract_benefits

    def npr_guarantee_allowance(self, t):
        """Remaining guarantee expense allowance at step 0 only."""
        return self.policy.NPR_guarantee_allowance

    def npr_contract_allowance(self, t):
        """Remaining contract expense allowance at step 0 only."""
        return self.policy.NPR_contract_allowance

    def npr_contract_net_premiums(self, t):
        """Present value of remaining contract net premiums at step 0 only."""
        return self.policy.NPR_contract_net_premiums

    def npr_before_floors(self, t):
        """Larger applicable value before floors at step 0 only."""
        return self.policy.NPR_before_floors


class GaapGuarantee(UsUniversalLife):
    """Discount each contract before combining policies with different crediting floors."""

    def credit_discount(self, t):
        return prev(self.credit_discount, 1.0) / (1 + self.account_crediting_rate(t))

    def discounted_excess(self, t):
        return (
            self.death_benefits(t)
            * (self.account_end(t) == 0)
            * self.guarantee_holds(t)
            * self.credit_discount(t)
        )

    def discounted_charges(self, t):
        return self.account_charge_in_force(t) * prev(self.credit_discount, 1.0) + (
            self.account_end(t)
            * self.surrender_charge_rate(t)
            * self.surrenders(t)
            * self.credit_discount(t)
        )

    def discounted_principal(self, t):
        return (
            (self.account_begin(t) + self.account_deposit(t) - self.account_charge(t))
            * self.lives_begin(t)
            * self.credit_discount(t)
        )

    def discounted_credit(self, t):
        return self.account_credit_in_force(t) * self.credit_discount(t)

    def insurance_in_force(self, t):
        return self.policy.Face_Amount * self.lives_begin(t)


class TaxBenefit(UsUniversalLife):
    """Section 7702 on the policy and guarantee accounts."""

    factors = table(
        "us_tax_factors", axes=(int_axis("tax_age", below="error", above="clamp"), AGE[1])
    )
    option_benefit = UniversalLifeBenefits.death_benefit_pp

    def tax_age(self, t):
        """Opening age at valuation and age during each projected policy month."""
        return if_(t == 0, self.policy.Age_at_Entry + self.policy_month(t) // 12, self.age(t))

    def tax_factor(self, t):
        """Minimum death benefit per dollar before surrender charges."""
        return self.factors[self.tax_age(t), self.policy.Risk_Class]

    def charge_balance(self, t):
        """Policy account after the load and fee, before insurance."""
        return max(
            self.account_begin(t)
            + self.account_deposit(t)
            - self.premium_load_charge(t)
            - self.policy_fee_charge(t),
            0.0,
        )

    @override
    def net_amount_at_risk(self, t):
        """Apply both cover rules to the same balance after the load and fee."""
        return max(
            if_(
                self.policy.Death_Benefit_Option == 1,
                self.policy.Face_Amount,
                max(self.policy.Face_Amount - self.charge_balance(t), 0.0),
            ),
            (self.tax_factor(t) - 1) * self.charge_balance(t),
        ) * self.in_term(t)

    @override
    def guarantee_left(self, t):
        """Charge the guarantee account on its own amount at risk."""
        return self.guarantee_balance(t) - max(
            if_(
                self.policy.Death_Benefit_Option == 1,
                self.policy.Face_Amount,
                self.policy.Face_Amount - max(self.guarantee_balance(t), 0.0),
            ),
            max(self.tax_factor(t) - 1, 0.0) * max(self.guarantee_balance(t), 0.0),
        ) * (self.guarantee_rates[self.age(t), self.policy.Risk_Class] / 12)

    @override
    def death_benefit_pp(self, t):
        """Death benefit after applying the minimum to the closing account."""
        return max(self.option_benefit(t), self.tax_factor(t) * self.account_end(t))

    def tax_raised(self, t):
        """One when the minimum raises the benefit of a policy still in force."""
        return (
            (self.policy_month(t) > 0)
            * (self.policy_month(t) <= self.term_months(t))
            * (self.lives_begin(t) > 0)
            * (self.death_benefit_pp(t) > self.option_benefit(t))
        )

    def tax_ever_raised(self, t):
        """One if the minimum raises the benefit this month or later."""
        return max(self.tax_raised(t), nxt(self.tax_ever_raised, 0.0))
