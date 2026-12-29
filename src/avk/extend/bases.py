"""Turn the description of a reserving basis into readable formulas.

A description is a small TOML file: the method (net or gross premium), a discount rate rule,
margins, expenses, a Zillmer allowance and a floor. The basis projects its own lives and present
values beside the product's two bases, so none of the product's existing results moves unless
the description makes it the held reserve. Every number becomes a product parameter: the
description gives its value, and a run's `product_parameters` may replace it. The basis is
prescribed: shocks and stresses do not move it.
"""

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from string import Template
from typing import Any

from avk.model.lang import Binding
from avk.products.registry import ProductRegistry
from avk.runtime.errors import ConfigError

METHODS = ("net premium", "gross premium")
FLOORS = ("zero", "surrender value", "none")
CURVES = ("vroi", "roi")
SETTINGS: Mapping[str, tuple[str, ...]] = {
    "": ("name", "key", "method", "floor", "held", "reinsurance", "capital"),
    "interest": ("rate", "curve", "margin", "minimum"),
    "mortality": ("margin",),
    "lapse": ("include", "margin"),
    "expenses": ("include", "margin", "commission", "inflation"),
    "zillmer": ("rate",),
    "benefits": ("death", "maturity"),
}


@dataclass(frozen=True)
class Product:
    """The unshocked per-policy formulas of a product that a basis can be added to.

    `self.[table]` is the name that the product's own formulas give to a table or parameter.
    `{month}` is the policy month: from the valuation date on, or counted from the start of
    the policy when the net premium is worked out. A table is read there through a second
    binding (`start_tables`), because each binding names the column that indexes it."""

    mortality: str
    start_mortality: str
    amount: str  # what a Zillmer allowance is a share of
    death: str
    maturity: str
    lapse: str
    surrender: str
    commission: str
    initial: str
    renewal: str
    claim: str  # expense for one unit of death benefit; "0.0" when none
    death_from_start: str | None = None  # where the projected column needs the policy's account
    claim_on_maturity: bool = False
    reinsurer: str = ""  # the reinsurer's annual death rate; empty when nothing is ceded
    # name in the formulas -> table, indexing column and key
    start_tables: Mapping[str, tuple[str, str, str]] = field(
        default_factory=lambda: {"mortality": ("mortality", "age", "Gender_Code")}
    )


_START_RATE = "self.{key}_start_mortality[self.{key}_start_age(t), self.policy.Gender_Code]"
_MODAL = "self.policy.Premium_Amount * self.modal_factor(t)"
_PAID = (
    f"{_MODAL} * min(({{month}} - 1) // (12 / self.policy.Premium_Frequency) + 1, "
    "self.policy.Premium_Payment_Term * self.policy.Premium_Frequency)"
)
_INITIAL = (
    "(self.policy.initial_fixed_expense_rate + self.policy.initial_percent_prem_expense_rate * "
    "self.policy.Premium_Amount + self.policy.initial_percent_sa_expense_rate * "
    "{amount}) * (self.policy_month(t) == 1)"
)
_RENEWAL = (
    "(self.policy.renewal_fixed_expense + self.policy.renewal_percent_prem_expense_rate * "
    "self.policy.Premium_Amount * if_(self.[renewal_premium_expense_after_payment_term], 1.0, "
    "self.policy_month(t) <= self.policy.Premium_Payment_Term * 12)) / 12 * "
    "(self.policy_year(t) > 1)"
)
_AFTER_TERM = (
    "if_(self.[lapses_after_payment_term], 1.0, "
    "self.policy_month(t) <= self.policy.Premium_Payment_Term * 12)"
)
ANNUITY = "IMMEDIATE_ANNUITY"  # its basis is written in `avk.extend.annuity_basis`
PRODUCTS: Mapping[str, Product] = {
    "TERM": Product(
        mortality="self.[mortality][self.age(t), self.policy.Gender_Code] * self.policy.EMR",
        start_mortality=f"{_START_RATE} * self.policy.EMR",
        amount="self.policy.Sum_Assured",
        death="self.policy.Sum_Assured",
        maturity="0.0",
        lapse=(
            "1 - (1 - self.[lapse_rates_term]"
            "[self.policy_year(t), self.policy.Distribution_Channel] * "
            f"self.lapse_due(t) * (1 + self.{{key}}_lapse_margin) * {_AFTER_TERM}) ** "
            "(1 / self.policy.Premium_Frequency)"
        ),
        surrender="0.0",
        commission="self.commission_rate(t)",
        initial=_INITIAL.replace("{amount}", "self.policy.Sum_Assured"),
        renewal=_RENEWAL,
        claim="self.policy.claim_expense_percent / 100",
        reinsurer=(
            "self.[reinsurance_mortality][self.age(t), self.policy.Gender_Code] * "
            "self.policy.reins_EMR"
        ),
    ),
    "NONPAR_SAVINGS": Product(
        mortality="self.[mortality][self.age(t), self.policy.Gender_Code]",
        start_mortality=_START_RATE,
        amount="self.policy.Maturity_Sum_Assured",
        death="self.death_benefit_pp(t)",
        maturity="self.maturity_benefit_pp(t)",
        lapse=(
            "1 - (1 - min(self.[surrender_rates_nonpar_savings]"
            "[self.policy_year(t), self.policy.Distribution_Channel] "
            f"* (1 + self.{{key}}_lapse_margin) * (self.policy_month(t) < self.term_months(t)) * "
            f"{_AFTER_TERM}, 1.0)) ** (1 / 12)"
        ),
        surrender="self.surrender_value_pp(t)",
        commission="self.commission_rate(t)",
        initial=_INITIAL.replace("{amount}", "self.policy.Maturity_Sum_Assured"),
        renewal=_RENEWAL,
        claim="self.policy.claim_expense_rate",
        claim_on_maturity=True,
        death_from_start=(
            f"max(self.policy.Death_Sum_Assured, max(self.[death_benefit_premium_multiple], "
            "self.{key}_start_surrender[self.{key}_start_year(t), "
            f"self.policy.Premium_Payment_Term]) * {_PAID})"
        ),
        start_tables={
            "mortality": ("mortality", "age", "Gender_Code"),
            "surrender": ("surrender_values_nonpar_savings", "year", "Premium_Payment_Term"),
        },
    ),
}

DESCRIBED = (*PRODUCTS, ANNUITY)


@dataclass(frozen=True)
class Basis:
    """A validated description."""

    name: str
    key: str
    method: str
    floor: str
    held: bool
    curve: str | None
    lapses: bool
    expenses: bool
    commission: bool
    benefits: Mapping[str, str]
    parameters: Mapping[str, float] = field(default_factory=dict)
    reinsurance: bool = False  # the reserve is after reinsurance; before it is a result too
    capital: bool = False  # the required capital if this basis were the reserve held

    @property
    def net(self) -> bool:
        return self.method == METHODS[0]


def read_basis(path: str | Path, base: str = "") -> Basis:
    """A description from its file, as the product `base` can carry it when that is given."""
    try:
        basis = parse_basis(tomllib.loads(Path(path).read_text(encoding="utf-8")))
        return fitted(basis, base) if base else basis
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as error:
        raise ConfigError(f"Cannot read the basis {path}: {error}") from error


def unsaid(text: str, base: str) -> str:
    """What a new description leaves open: it counts expenses and does not say how fast they rise.
    No rise would be taken then, so the reserve would be too low and nobody would know."""
    try:
        parts = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return ""  # reading the description says what is wrong with it
    expenses = parts.get("expenses", {})
    if parts.get("method") != "gross premium" or not isinstance(expenses, dict):
        return ""
    if expenses.get("include") is False or "inflation" in expenses:
        return ""
    return (
        "The basis does not say how fast expenses rise, and no rise would make its reserve too low. "
        f"The expenses of {base} itself rise by its input for inflation, 0.025 a year in the "
        "example. Write inflation under [expenses], 0 only if none is wanted"
    )


def parse_basis(content: Mapping[str, Any]) -> Basis:
    """Validate a description; every problem is told with the setting to change."""
    parts: dict[str, Mapping[str, Any]] = {"": {}}
    for name, value in content.items():
        if isinstance(value, Mapping):
            parts[name] = value
        else:
            parts[""] = {**parts[""], name: value}
    for part, values in parts.items():
        if part not in SETTINGS:
            raise ConfigError(
                f"Basis: [{part}] is not known. Use {', '.join(filter(None, SETTINGS))}"
            )
        for name in values:
            if name not in SETTINGS[part]:
                where = f"[{part}] {name}" if part else name
                raise ConfigError(f"Basis: {where} is not known. Use {', '.join(SETTINGS[part])}")

    def choice(name: str, allowed: tuple[str, ...], default: str | None = None) -> str:
        value = parts[""].get(name, default)
        if value not in allowed:
            raise ConfigError(f"Basis: {name} must be one of {', '.join(allowed)}")
        return str(value)

    def number(
        part: str, name: str, low: float, high: float, default: float | None = None
    ) -> float:
        value = parts.get(part, {}).get(name, default)
        if (
            isinstance(value, bool)
            or not isinstance(value, int | float)
            or not low <= value <= high
        ):
            raise ConfigError(f"Basis: [{part}] {name} must be a number from {low:g} to {high:g}")
        return float(value)

    def yes(part: str, name: str, default: bool) -> bool:
        value = parts.get(part, {}).get(name, default)
        if not isinstance(value, bool):
            raise ConfigError(f"Basis: {f'[{part}] ' if part else ''}{name} must be true or false")
        return value

    title, key = parts[""].get("name"), parts[""].get("key")
    if not isinstance(title, str) or not re.fullmatch(r"[\w ,.()%/-]{3,80}", title):
        raise ConfigError(
            "Basis: name must be a few plain words, for example Statutory net premium"
        )
    if not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9]{1,11}", key):
        raise ConfigError("Basis: key must be 2 to 12 small letters and digits, for example npr")
    method = choice("method", METHODS)
    net = method == METHODS[0]
    interest, parameters = parts.get("interest", {}), {}
    curve = interest.get("curve")
    if (curve is None) == ("rate" not in interest):
        raise ConfigError("Basis: [interest] needs either rate or curve")
    if curve is None:
        if "margin" in interest or "minimum" in interest:
            raise ConfigError("Basis: [interest] margin and minimum belong to a curve")
        parameters["interest_rate"] = number("interest", "rate", -0.05, 0.5)
    else:
        if net:
            raise ConfigError("Basis: a net premium needs a level [interest] rate, not a curve")
        if curve not in CURVES:
            raise ConfigError(f"Basis: [interest] curve must be one of {', '.join(CURVES)}")
        parameters["interest_margin"] = number("interest", "margin", -0.2, 0.2, 0.0)
        parameters["interest_minimum"] = number("interest", "minimum", -0.05, 0.5, -0.05)
    parameters["mortality_margin"] = number("mortality", "margin", -1.0, 10.0, 0.0)
    if net and ("lapse" in parts or "expenses" in parts):
        raise ConfigError("Basis: a net premium reserve has no lapses and no expenses")
    if not net and "zillmer" in parts:
        raise ConfigError("Basis: a Zillmer allowance belongs to a net premium reserve")
    lapses = not net and yes("lapse", "include", True)
    expenses = not net and yes("expenses", "include", True)
    if lapses:
        parameters["lapse_margin"] = number("lapse", "margin", -1.0, 10.0, 0.0)
    if expenses:
        parameters["expense_margin"] = number("expenses", "margin", -1.0, 10.0, 0.0)
        parameters["expense_inflation"] = number("expenses", "inflation", -0.1, 0.5, 0.0)
    if net:
        parameters["zillmer_rate"] = number("zillmer", "rate", 0.0, 0.2, 0.0)
    benefits = {}
    for part, text in parts.get("benefits", {}).items():
        if not isinstance(text, str) or not text.strip() or "\n" in text:
            raise ConfigError(f"Basis: [benefits] {part} must be one formula")
        benefits[part] = text.strip()
    return Basis(
        name=title,
        key=key,
        method=method,
        floor=choice("floor", FLOORS, "zero"),
        held=yes("", "held", False),
        curve=curve,
        lapses=lapses,
        expenses=expenses,
        commission=expenses and yes("expenses", "commission", True),
        benefits=benefits,
        parameters={f"{key}_{item}": value for item, value in parameters.items()},
        reinsurance=yes("", "reinsurance", False),
        capital=yes("", "capital", False),
    )


COMMON = '''"""$name: a $method reserve beside the product's own bases.

Each policy starts as one life at the valuation date. Premiums and expenses fall at the start
of a month, claims and maturities at its end. The reserve is reported at the end of the month.
Shocks and stresses do not move this basis.
"""

from avk.model.lang import $imports


class $cls(Component):
    """$name."""

    REQUIRES = ($requires)
$bindings

    def ${k}_interest(self, t):
        """The month's interest rate; none at the valuation instant."""
        return ($interest) * (t > 0)

    def ${k}_mortality(self, t):
        """The annual death rate of the table with the margin, never above 1."""
        return min(
            $mortality
            * (1 + self.${k}_mortality_margin),
            1.0,
        )

    def ${k}_q(self, t):
        """The month's death rate."""
        return (1 - (1 - self.${k}_mortality(t)) ** (1 / 12)) * (t > 0) * (self.policy_month(t) > 0)

    def ${k}_w(self, t):
        """$lapse_told"""
        return $lapse

    def ${k}_death(self, t):
        """The benefit of a death in the month."""
        return $death

    def ${k}_matured(self, t):
        """The benefit of a policy that reaches the end of its term."""
        return $maturity

    def ${k}_opening(self, t):
        """Lives at the start of the month."""
        return prev(self.${k}_closing, 1.0)

    def ${k}_survivors(self, t):
        """Lives after the month's deaths and lapses, before any maturity."""
        return self.${k}_opening(t) * (1 - self.${k}_q(t)) * (1 - self.${k}_w(t))

    def ${k}_closing(self, t):
        """Lives still insured at the end of the month."""
        return self.${k}_survivors(t) * (1 - self.maturity(t))

    def ${k}_benefits(self, t):
        """Benefits paid at the end of the month$claims_told."""
        return (
            self.${k}_opening(t) * self.${k}_q(t) * self.${k}_death(t)$claim_death
$surrenders            + self.${k}_survivors(t)
            * self.maturity(t)
            * self.${k}_matured(t)$claim_maturity
        ) * (t > 0)

    def ${k}_pv_benefits(self, t):
        """Value at the start of the month of this and all later benefits."""
        return (nxt(self.${k}_pv_benefits, 0.0) + self.${k}_benefits(t)) / (
            1 + self.${k}_interest(t)
        )

    def ${k}_instalment(self, t):
        """The instalment due at the start of the month for an annual premium of 1."""
        return (
            self.modal_factor(t)
            * if_(
                self.policy.Premium_Frequency == 12,
                1,
                self.policy_month(t) % (12 / self.policy.Premium_Frequency) == 1,
            )
            * (t > 0)
            * (self.policy_month(t) > 0)
            * (self.policy_month(t) <= self.policy.Premium_Payment_Term * 12)
        )

    def ${k}_pv_instalments(self, t):
        """Value at the start of the month of an annual premium of 1, paid as in the contract."""
        return self.${k}_opening(t) * self.${k}_instalment(t) + nxt(
            self.${k}_pv_instalments, 0.0
        ) / (1 + self.${k}_interest(t))
'''

NET = '''
    # The net premium: the same lives, benefits and instalments counted from the start of the
    # policy. In these columns month t is policy month t.

    def ${k}_start_year(self, t):
        """The policy year of policy month t; the first year at the valuation instant."""
        return (max(t, 1) - 1) // 12 + 1

    def ${k}_start_age(self, t):
        """The age in policy month t."""
        return self.policy.Age_at_Entry + self.${k}_start_year(t) - 1

    def ${k}_start_rate(self, t):
        """The annual death rate in policy month t, with the margin, never above 1."""
        return min(
            $start_mortality
            * (1 + self.${k}_mortality_margin),
            1.0,
        )

    def ${k}_start_q(self, t):
        """The death rate of policy month t."""
        return (
            (1 - (1 - self.${k}_start_rate(t)) ** (1 / 12))
            * (t > 0)
            * (t <= self.policy.Policy_Term * 12)
        )

    def ${k}_start_death(self, t):
        """The benefit of a death in policy month t."""
        return $start_death

    def ${k}_start_matured(self, t):
        """The benefit at the end of the term."""
        return $start_maturity

    def ${k}_start_opening(self, t):
        """Lives at the start of policy month t, of one life insured."""
        return prev(self.${k}_start_closing, 1.0)

    def ${k}_start_closing(self, t):
        """Lives at the end of policy month t."""
        return self.${k}_start_opening(t) * (1 - self.${k}_start_q(t))

    def ${k}_start_pv_benefits(self, t):
        """Value at the start of policy month t of this and all later benefits."""
        return (
            nxt(self.${k}_start_pv_benefits, 0.0)
            + (
                self.${k}_start_opening(t) * self.${k}_start_q(t) * self.${k}_start_death(t)
                + self.${k}_start_closing(t)
                * (t == self.policy.Policy_Term * 12)
                * self.${k}_start_matured(t)
            )
            * (t > 0)
        ) / (1 + self.${k}_interest(t))

    def ${k}_start_pv_instalments(self, t):
        """Value at the start of policy month t of an annual premium of 1."""
        return self.${k}_start_opening(t) * (
            self.modal_factor(t)
            * if_(
                self.policy.Premium_Frequency == 12,
                1,
                t % (12 / self.policy.Premium_Frequency) == 1,
            )
            * (t > 0)
            * (t <= self.policy.Premium_Payment_Term * 12)
        ) + nxt(self.${k}_start_pv_instalments, 0.0) / (1 + self.${k}_interest(t))

    def ${k}_net_premium_pp(self, t):
        """The level annual net premium: benefits over instalments, both valued at the start of
        the policy."""
        return if_(
            t == 0,
            self.${k}_start_pv_benefits(t) / self.${k}_start_pv_instalments(t),
            prev(self.${k}_net_premium_pp, 0.0),
        )

    def ${k}_net_premium(self, t):
        """The annual net premiums of the policies in force on best estimate."""
        return self.${k}_net_premium_pp(t) * at_basis("be", self.eligible_reserve_lives)(t)

    def ${k}_allowance(self, t):
        """The Zillmer allowance spread over the premiums, for one year."""
        return if_(
            t == 0,
            self.${k}_zillmer_rate
            * $amount
            / self.${k}_start_pv_instalments(t),
            prev(self.${k}_allowance, 0.0),
        )

    def ${k}_unfloored(self, t):
        """Benefits less net premiums and the allowance, per life insured at the month's end."""
        return (
            nxt(self.${k}_pv_benefits, 0.0)
            - (self.${k}_net_premium_pp(t) + self.${k}_allowance(t))
            * nxt(self.${k}_pv_instalments, 0.0)
        ) / max(self.${k}_closing(t), 1e-300)
'''

GROSS = '''
    def ${k}_expenses(self, t):
        """Expenses and commission paid at the start of the month."""
        return (
            self.${k}_opening(t)
            * (
                $expenses
            )
            * (t > 0)
        )

    def ${k}_pv_expenses(self, t):
        """Value at the start of the month of this and all later expenses."""
        return self.${k}_expenses(t) + nxt(self.${k}_pv_expenses, 0.0) / (
            1 + self.${k}_interest(t)
        )

    def ${k}_unfloored(self, t):
        """Benefits and expenses less the contract's premiums, per life insured at the month's
        end."""
        return (
            nxt(self.${k}_pv_benefits, 0.0)
            + nxt(self.${k}_pv_expenses, 0.0)
            - self.policy.Premium_Amount * nxt(self.${k}_pv_instalments, 0.0)
        ) / max(self.${k}_closing(t), 1e-300)
'''

CEDED = '''
    def ${k}_ceded(self, t):
        """The sum assured ceded in the month, by the product's own rule: the ceded share of what
        is above the retention and the reserve of this basis before reinsurance at the end of last
        month."""
        return (
            max(
                self.sum_assured(t)
                - self.[Reinsurance Retention Limit abs]
                - max(prev(self.${k}_$before, 0.0), 0.0),
                0.0,
            )
            * self.[Reinsurance Retention Limit proportion]
            * (t > 0)
        )
'''

REINSURED = '''
    def ${k}_gross_reserve_pp(self, t):
        """The reserve per policy before reinsurance$floor_told."""
        return $floored

    def ${k}_gross_reserve(self, t):
        """The reserve before reinsurance of the policies in force on best estimate."""
        return self.${k}_gross_reserve_pp(t) * at_basis("be", self.eligible_reserve_lives)(t)

    def ${k}_reinsurer_q(self, t):
        """The reinsurer's death rate for the month, which is the premium for a cover of 1."""
        return (1 - (1 - min($reinsurer, 1.0)) ** (1 / 12)) * (t > 0) * (self.policy_month(t) > 0)

    def ${k}_ceded_cost(self, t):
        """Reinsurance premiums less recoveries, both at the end of the month as in the
        product."""
        return (
            self.${k}_opening(t)
            * self.${k}_ceded(t)
            * (self.${k}_reinsurer_q(t) - self.${k}_q(t))
        )

    def ${k}_pv_ceded_cost(self, t):
        """Value at the start of the month of this and all later reinsurance costs."""
        return (nxt(self.${k}_pv_ceded_cost, 0.0) + self.${k}_ceded_cost(t)) / (
            1 + self.${k}_interest(t)
        )

    def ${k}_after_reinsurance(self, t):
        """The reserve before any floor and after reinsurance, per life insured at the month's
        end."""
        return self.${k}_unfloored(t) + nxt(self.${k}_pv_ceded_cost, 0.0) / max(
            self.${k}_closing(t), 1e-300
        )
'''

RESERVE = '''
    def ${k}_reserve_pp(self, t):
        """The reserve per policy in force at the end of the month$net_told."""
        return $net_floored

    def ${k}_reserve(self, t):
        """The reserve of the policies in force on best estimate."""
        return self.${k}_reserve_pp(t) * at_basis("be", self.eligible_reserve_lives)(t)
'''

CAPITAL = '''
    # The product's own required capital, with this basis in the place of the reserve held.

    def ${k}_sum_at_risk(self, t):
        """The benefit payable on the lives in force less this reserve, never negative."""
        return max(
            self.sum_assured(t) * at_basis("be", self.lives_end)(t)
            - max(self.${k}_reserve(t), 0.0),
            0.0,
        )

    def ${k}_retained_sum_at_risk(self, t):
        """The sum at risk after reinsurance, never negative."""
        return max(
            (self.sum_assured(t) - $ceded) * at_basis("be", self.lives_end)(t)
            - max(self.${k}_reserve(t), 0.0),
            0.0,
        )

    def ${k}_reserve_credit(self, t):
        """This reserve after reinsurance over the one before it, between the declared credit
        floor and 1."""
        return min(
            max(
                min(
                    1.0,
                    if_(
                        self.${k}_$before(t) != 0,
                        self.${k}_reserve_pp(t) / (self.${k}_$before(t) + 1e-6),
                        1.0,
                    ),
                ),
                self.[reserve_reinsurance_credit_floor],
            ),
            1.0,
        )

    def ${k}_risk_credit(self, t):
        """The retained share of the sum at risk, between the declared credit floor and 1."""
        return max(
            min(
                1.0,
                if_(
                    self.${k}_sum_at_risk(t) != 0,
                    self.${k}_retained_sum_at_risk(t) / (self.${k}_sum_at_risk(t) + 1e-6),
                    1,
                ),
            ),
            self.[sum_at_risk_reinsurance_credit_floor],
        )

    def ${k}_required_capital(self, t):
        """The capital required if this basis were the reserve held; none at the valuation
        instant."""
        return if_(
            t > 0,
            max(
                (
                    max(self.${k}_reserve(t), 0.0)
                    * self.[reserve_capital_factor]
                    * self.${k}_reserve_credit(t)
                    + self.${k}_sum_at_risk(t)
                    * self.[sum_at_risk_capital_factor]
                    * self.${k}_risk_credit(t)
                    * (self.policy_month(t) < self.term_months(t))
                )
                * self.[target_capital_ratio],
                0.0,
            ),
            0.0,
        )
'''

HELD = '''
    # The added basis is the reserve held: profit, capital, the cession and the reserve results
    # read it.{credit}

    @override
    def gross_reserve_pp(self, t):
        """The added basis before reinsurance, shown as zero at the valuation instant like the
        reserve it replaces."""
        return self.{k}_{before}(t) * (t > 0)

    @override
    def ceding_reserve_pp(self, t):
        """The reserve that next month's cession nets off."""
        return max(self.{k}_{before}(t), 0.0)

    @override
    def net_reserve_pp(self, t):
        """The added basis; a run that masks the valuation instant shows zero there."""
        return self.{k}_reserve_pp(t) * (1 - self.mask_step0_reserve * (t == 0))

    @override
    def opening_reserve_pp(self, t):
        """The added basis that a book in force brings to the first month."""
        return self.{k}_reserve_pp(t)

    @override
    def gross_reserve_amount(self, t):
        """The reserve per policy times the lives it is held for."""
        return self.gross_reserve_pp(t) * self.eligible_reserve_lives(t)

    @override
    def net_reserve_amount(self, t):
        """The reserve per policy times the lives it is held for."""
        return self.net_reserve_pp(t) * self.eligible_reserve_lives(t)
'''


def held_formulas(basis: Basis) -> str:
    """The replacements that make the added basis the reserve held."""
    credit = "" if basis.reinsurance else " It takes no credit for reinsurance."
    return HELD.format(k=basis.key, before=_before(basis), credit=credit)


def _before(basis: Basis) -> str:
    """The column of the reserve per policy before reinsurance."""
    return "gross_reserve_pp" if basis.reinsurance else "reserve_pp"


def start_tables(basis: Basis, base: str) -> dict[str, str]:
    """The second bindings that the net premium needs: binding name -> table."""
    if not basis.net:
        return {}
    used = PRODUCTS[base].start_tables.values()
    return {f"{table}/{basis.key}_{column}": table for table, column, _ in used}


def class_name(basis: Basis) -> str:
    return f"{basis.key.capitalize()}Basis"


def _bound_names(source: str, definition: type) -> str:
    """The source with each `[table or parameter]` replaced by the product's name for it."""
    names = {
        binding.name: name
        for cls in reversed(definition.__mro__)
        for name, binding in vars(cls).items()
        if isinstance(binding, Binding)
    }

    def name(found: re.Match[str]) -> str:
        if found[1] not in names:
            raise ConfigError(f"{definition.__name__} reads no table or parameter {found[1]}")
        return f"self.{names[found[1]]}"

    return re.sub(r"self\.\[([\w ]+)\]", name, source)


def _floored(basis: Basis, product: Product, reserve: str) -> tuple[str, str]:
    """A reserve with the floor of the basis, and how to tell it."""
    return {
        "zero": (f"max({reserve}, 0.0)", ", never negative"),
        "surrender value": (
            f"max({reserve}, {product.surrender} * (self.{basis.key}_closing(t) > 0))",
            ", never below the surrender value",
        ),
        "none": (reserve, ""),
    }[basis.floor]


def interest_formula(basis: Basis) -> str:
    """The month's interest rate."""
    k = basis.key
    if basis.curve is None:
        return f"(1 + self.{k}_interest_rate) ** (1 / 12) - 1"
    annual = (
        f"max((1 + self.{k}_curve[t]) ** 12 - 1 + self.{k}_interest_margin, "
        f"self.{k}_interest_minimum) + 1"
    )
    return f"({annual}) ** (1 / 12) - 1"


def finished(source: str, k: str, definition: type) -> str:
    """The template with the product's own names, and what it reads and imports."""
    source = _bound_names(source, definition)
    read = re.findall(r"(?:self\.)([a-z]\w*)(?=\(t\)|\)\(t\)|, 0\.0\)|, 1\.0\))", source)
    ports = sorted({name for name in read if not name.startswith(f"{k}_")})
    names = ("at_basis", "if_", "int_axis", "keymap", "nxt", "param", "prev", "scen", "table")
    used = ["Component"] + [name for name in names if re.search(rf"\b{name}\(", source)]
    return Template(source).substitute(
        requires="".join(f'\n        "{name}",' for name in ports) + "\n    ",
        imports=", ".join(used),
    )


def fitted(basis: Basis, base: str) -> Basis:
    """The basis as `base` can carry it. An annuity has no lapses and no commission."""
    if base not in DESCRIBED:
        raise ConfigError(
            f"A basis can be described for {', '.join(DESCRIBED)}, not for {base} yet"
        )
    if base != ANNUITY:
        return basis
    from avk.extend.annuity_basis import check_fits

    check_fits(basis)
    kept = {k: v for k, v in basis.parameters.items() if k != f"{basis.key}_lapse_margin"}
    return replace(basis, lapses=False, commission=False, parameters=kept)


def formulas(basis: Basis, base: str) -> str:
    """The source of the basis's formula file for a product built on `base`."""
    basis = fitted(basis, base)
    definition = ProductRegistry.default(extensions=False).for_code(base).definition()
    if base == ANNUITY:
        from avk.extend.annuity_basis import annuity_formulas

        return annuity_formulas(basis, definition)
    product, k = PRODUCTS[base], basis.key
    if basis.floor == "surrender value" and product.surrender == "0.0":
        raise ConfigError(f"Basis: {base} has no surrender value to use as a floor")
    if basis.reinsurance and not product.reinsurer:
        raise ConfigError(f"Basis: {base} has no reinsurance. Leave reinsurance out")
    bindings = [f'    {name} = param("{name}")' for name in basis.parameters]
    if basis.curve is not None:
        bindings.append(f'    {k}_curve = scen("{basis.curve}")')
    for name, (table, column, keys) in product.start_tables.items() if basis.net else ():
        below = "error" if column == "age" else "clamp"
        bindings.append(
            f"    {k}_start_{name} = table(\n"
            f'        "{table}/{k}_{column}",\n'
            f"        axes=(\n"
            f'            int_axis("{k}_start_{column}", below="{below}", above="clamp"),\n'
            f'            keymap("{keys}", unknown="error", above="error"),\n'
            f"        ),\n"
            f"    )"
        )
    now, start = "self.policy_month(t)", "t"
    death = basis.benefits.get("death", product.death)
    first_death = basis.benefits.get("death", product.death_from_start or product.death)
    maturity = basis.benefits.get("maturity", product.maturity)
    costs = []
    if basis.expenses:
        renewal = (
            f"{product.renewal} * (1 + self.{k}_expense_margin) * "
            f"(1 + self.{k}_expense_inflation) ** ((t - 1) / 12)"
        )
        costs += [product.initial, renewal]
        if basis.commission:
            costs.append(
                f"self.policy.Premium_Amount * self.{k}_instalment(t) * {product.commission}"
            )
    claim = f" * (1 + {product.claim})" if basis.expenses and product.claim != "0.0" else ""
    floored, floor_told = _floored(basis, product, f"self.{k}_unfloored(t)")
    net_floored, net_told = floored, floor_told
    text = COMMON + (NET if basis.net else GROSS)
    if product.reinsurer and (basis.reinsurance or basis.capital):
        text += CEDED
    if basis.reinsurance:
        text += REINSURED
        net_floored, net_told = _floored(basis, product, f"self.{k}_after_reinsurance(t)")
        net_told = f", after reinsurance{net_told}"
    text += RESERVE + (CAPITAL if basis.capital else "")
    surrenders = ""
    if basis.lapses and product.surrender != "0.0":
        surrenders = (
            f"            + self.{k}_opening(t) * (1 - self.{k}_q(t)) * self.{k}_w(t) * "
            f"{product.surrender}\n"
        )
    source = Template(text).safe_substitute(
        name=basis.name,
        method=basis.method,
        cls=class_name(basis),
        k=k,
        bindings="\n".join(bindings),
        interest=interest_formula(basis),
        mortality=product.mortality,
        start_mortality=product.start_mortality.replace("{key}", k),
        lapse=f"({product.lapse.replace('{key}', k)}) * (t > 0) * ({now} > 0)"
        if basis.lapses
        else "0.0",
        death=death.replace("{month}", now),
        start_death=first_death.replace("{key}", k).replace("{month}", start),
        maturity=maturity.replace("{month}", now),
        start_maturity=maturity.replace("{month}", start),
        surrenders=surrenders,
        lapse_told="The month's lapse rate for the survivors of death."
        if basis.lapses
        else "This basis has no lapses.",
        claims_told=", with the expense of settling them" if claim else "",
        claim_death=claim,
        claim_maturity=claim if product.claim_on_maturity else "",
        amount=product.amount,
        expenses="\n                + ".join(costs) or "0.0",
        floored=floored,
        floor_told=floor_told,
        net_floored=net_floored,
        net_told=net_told,
        before=_before(basis),
        ceded=f"self.{k}_ceded(t)" if product.reinsurer else "0.0",
        reinsurer=product.reinsurer,
    )
    return finished(source, k, definition)
