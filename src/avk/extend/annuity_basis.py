"""A described reserving basis for the immediate annuity: what is left to pay, on its own death
rates, interest and expenses. There are no premiums, no lapses and one method."""

from string import Template
from typing import Any

from avk.extend.bases import Basis, class_name, finished, interest_formula
from avk.runtime.errors import ConfigError

TEXT = '''"""$name: a reserve for the payments still to come, beside the product's own bases.

A contract is in one of two states: the annuitant is alive, or only the guarantee is still paid.
Each state has its own value, and the reserve weights them with the contracts expected on best
estimate. Shocks and stresses do not move the values of the states.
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
            self.[annuitant_mortality][self.age(t), self.policy.Gender_Code]
            * (1 + self.${k}_mortality_margin),
            1.0,
        )

    def ${k}_q(self, t):
        """The month's death rate."""
        return (1 - (1 - self.${k}_mortality(t)) ** (1 / 12)) * (t > 0)

    def ${k}_payment(self, t):
        """The month's payment$cost_told."""
        return $payment * self.payment_due(t)

    def ${k}_certain_start(self, t):
        """Value at the start of the month when only the guarantee is paid."""
        return self.${k}_payment(t) * self.guaranteed(t) * self.in_advance(t) + (
            self.${k}_payment(t) * self.guaranteed(t) * (1 - self.in_advance(t))
            + self.${k}_certain(t)
        ) / (1 + self.${k}_interest(t))

    def ${k}_certain(self, t):
        """Value at the end of the month when only the guarantee is paid."""
        return nxt(self.${k}_certain_start, 0.0)

    def ${k}_alive_start(self, t):
        """Value at the start of the month for a living annuitant. At the terminal age only the
        guarantee is left."""
        return self.${k}_payment(t) * self.in_advance(t) + (
            (1 - self.${k}_q(t))
            * (
                self.${k}_payment(t) * (1 - self.in_advance(t))
                + (1 - self.terminal(t)) * self.${k}_alive(t)
                + self.terminal(t) * self.${k}_certain(t)
            )
            + self.${k}_q(t)
            * (
                self.${k}_payment(t) * self.guaranteed(t) * (1 - self.in_advance(t))
                + self.${k}_certain(t)
            )
        ) / (1 + self.${k}_interest(t))

    def ${k}_alive(self, t):
        """Value at the end of the month for a living annuitant."""
        return nxt(self.${k}_alive_start, 0.0)

    def ${k}_reserve(self, t):
        """The reserve of the contracts in force on best estimate."""
        return self.${k}_alive(t) * at_basis("be", self.alive_end)(t) + self.${k}_certain(
            t
        ) * at_basis("be", self.certain_end)(t)

    def ${k}_reserve_pp(self, t):
        """The reserve per contract in force at the end of the month."""
        return self.${k}_reserve(t) / max(at_basis("be", self.in_force_end)(t), 1e-300)
'''


def check_fits(basis: Basis) -> None:
    """Refuse a setting that an annuity has no use for."""
    refused = (
        (basis.net, 'method must be "gross premium": the one premium is already paid'),
        (basis.floor != "zero", 'floor must be "zero": what is left to pay is never negative'),
        (basis.held, "held must be false: no other result of an annuity reads its reserve"),
        (basis.reinsurance, "IMMEDIATE_ANNUITY has no reinsurance. Leave reinsurance out"),
        (basis.capital, "IMMEDIATE_ANNUITY has no required capital. Leave capital out"),
        (basis.curve == "roi", '[interest] curve must be "vroi", which the annuity reads'),
        (bool(basis.benefits), "[benefits] cannot be given for IMMEDIATE_ANNUITY"),
        (bool(basis.parameters.get(f"{basis.key}_lapse_margin")), "an annuity has no lapses"),
    )
    for refuse, told in refused:
        if refuse:
            raise ConfigError(f"Basis: {told}")


def annuity_formulas(basis: Basis, definition: type) -> str:
    k = basis.key
    cost = (
        f"(self.payment_amount(t) + self.[expense_per_payment] * (1 + self.{k}_expense_margin) "
        f"* (1 + self.{k}_expense_inflation) ** ((t - 1) / 12))"
    )
    bindings = [f'    {name} = param("{name}")' for name in basis.parameters]
    if basis.curve is not None:
        bindings.append(f'    {k}_curve = scen("{basis.curve}")')
    source = Template(TEXT).safe_substitute(
        name=basis.name,
        cls=class_name(basis),
        k=k,
        bindings="\n".join(bindings),
        interest=interest_formula(basis),
        payment=cost if basis.expenses else "self.payment_amount(t)",
        cost_told=" and the expense of making it" if basis.expenses else "",
    )
    return finished(source, k, definition)


# The two proofs.

ROW = {
    "Gender": "M",
    "Single Premium": "100000",
    "Monthly Income": "1000",
    "Guarantee Period (Months)": "0",
    "Payment Timing": "Arrears",
    "Annuitant Status": "Alive",
}


# A contract whose annuitant has died: only the guarantee is left, paid in advance.
GUARANTEE = {
    "Policy Number": "GUARANTEE",
    "Guarantee Period (Months)": "60",
    "Payment Timing": "Advance",
    "Annuitant Status": "Deceased",
}


def hand_policy(tables: dict[str, list[dict[str, str]]]) -> dict[str, str]:
    """An annuitant who reaches the terminal age two months after the valuation date."""
    [terminal] = [
        row["value"]
        for row in tables["product_parameters"]
        if row["parameter"] == "annuity_terminal_age"
    ]
    return {**ROW, "Age at Policy Start": f"{float(terminal) - 1:.0f}"}


def by_hand(
    known: dict[str, Any], hand: dict[str, str], tables: dict[str, list[dict[str, str]]]
) -> tuple[dict[str, float], str]:
    """The reserve one month after the valuation date, when one payment is left."""
    ages = {
        int(row["age"]): float(row["value"])
        for row in tables["annuitant_mortality"]
        if row["field"] == "male"
    }
    age = int(hand["Age at Policy Start"])
    rate = ages[min(age, max(ages))]
    loaded = min(rate * (1 + known["mortality_margin"]), 1.0)
    q = 1 - (1 - loaded) ** (1 / 12)
    income = float(hand["Monthly Income"])
    steps = [
        f"Death rate at age {age}: {rate:.9f} a year. With the margin of "
        f"{known['mortality_margin']:.4g}: {loaded:.9f}. For one month: 1 - (1 - {loaded:.9f})"
        f"^(1/12) = {q:.10f}."
    ]
    if known["expenses"]:
        [each] = [
            float(row["value"])
            for row in tables["product_parameters"]
            if row["parameter"] == "expense_per_payment"
        ]
        growth = (1 + known["expense_inflation"]) ** (1 / 12)
        cost = each * (1 + known["expense_margin"]) * growth
        steps.append(
            f"The payment is {income:,.2f}. Making it costs {each:g} x "
            f"(1 + {known['expense_margin']:.4g}) x (1 + {known['expense_inflation']:.4g})^(1/12) "
            f"= {cost:.6f}, with one month of inflation."
        )
        income += cost
    if known["curve"]:
        [curve] = [
            float(row["value"])
            for row in tables["interest_rates"]
            if row["field"] == known["curve"] and int(float(row["year"])) == 1
        ]
        annual = max(curve + known["interest_margin"], known["interest_minimum"])
        told = (
            f"Interest: {curve:g} from the curve, plus {known['interest_margin']:g}, at least "
            f"{known['interest_minimum']:g}: {annual:.6g} a year."
        )
    else:
        annual = known["interest_rate"]
        told = f"Interest: {annual:.6g} a year."
    reserve = (1 - q) * income / (1 + annual) ** (1 / 12)
    steps += [
        f"The last payment is at the end of the month, to a survivor: {1 - q:.10f} x "
        f"{income:.6f} = {(1 - q) * income:.6f}.",
        f"{told} One month back: {(1 - q) * income:.6f} / (1 + {annual:.6g})^(1/12) = "
        f"**{reserve:.4f}**.",
    ]
    lines = [
        f"# {known['name']}: the figure by hand",
        "",
        f"Policy `HAND` of the example: a man who reaches the terminal age of {age + 1} two "
        "months after the valuation date, paid at the end of each month, without a guarantee. "
        "The figure is for the end of the first month, when one payment is left.",
        "",
        *(f"{number}. {step}" for number, step in enumerate(steps, 1)),
        "",
        "`checks/independent.py` works out every other policy and month a second time.",
    ]
    return {"RESERVE_PP": reserve}, "\n".join(lines) + "\n"
