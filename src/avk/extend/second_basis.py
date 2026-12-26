"""The second calculation of an added reserving basis: plain Python, written from the description
and from the contract. It shares no code with the product.

Each value is for one policy in force, worked out backwards from the end of the term. The
product's own formulas go forwards from the valuation date instead, with the lives left over."""

from typing import Any

BASIS: dict[str, Any] = {}

Rows = list[dict[str, Any]]
NAMES = {
    "TERM": {
        "modal": "term",
        "lapses": "lapse_rates_term",
        "commissions": "commissions_term",
        "expenses": "expenses_term",
        "amount": "Sum Assured",
    },
    "NONPAR_SAVINGS": {
        "modal": "nonpar_savings",
        "lapses": "surrender_rates_nonpar_savings",
        "commissions": "commissions_nonpar_savings",
        "expenses": "expenses_nonpar_savings",
        "amount": "Maturity Sum Assured",
    },
}


def lookup(rows: Rows, *keys: str) -> dict[Any, float]:
    """A table as a dictionary from its key columns to its value."""
    return {tuple(row[key] for key in keys): row["value"] for row in rows}


def monthly(annual: float) -> float:
    """The monthly probability that compounds to an annual one."""
    return float(1 - (1 - annual) ** (1 / 12))


def months_run(start: str, valuation: str) -> int:
    """Policy months up to the valuation month, that month included."""
    (y1, m1), (y2, m2) = ([int(part) for part in d.split("-")[:2]] for d in (start, valuation))
    return (y2 - y1) * 12 + m2 - m1 + 1


class Policy:
    """One policy: its contract, and the rates that apply to it in a policy month."""

    def __init__(self, row: dict[str, Any], tables: dict[str, Rows], run: dict[str, Any]) -> None:
        names = NAMES[BASIS["base"]]
        self.row, self.savings = row, BASIS["base"] == "NONPAR_SAVINGS"
        self.settings = {r["parameter"]: r["value"] for r in tables["product_parameters"]}
        self.duration = months_run(row["Policy Start Date"], run["Valuation_Date"])
        self.term = int(row["Policy Term (Years)"]) * 12
        self.paying = int(row["Premium Payment Term"]) * 12
        self.frequency = int(row["Premium Frequency"])
        self.premium, self.amount = row["Premium Amount"], row[names["amount"]]
        modal = lookup(tables["premium_frequency_factors"], "frequency", "field")
        self.modal = modal[self.frequency, names["modal"]]
        self.sex = {"M": "male", "F": "female"}.get(row["Gender"], "transgender")
        self.deaths = lookup(tables["mortality"], "age", "field")
        self.oldest = max(age for age, _ in self.deaths)
        self.quits = lookup(tables[names["lapses"]], "year", "channel")
        self.commissions = lookup(tables[names["commissions"]], "year", "channel")
        self.rates = lookup(tables["interest_rates"], "year", "field")
        costs = tables[names["expenses"]]
        self.renewal = {r["field"]: r["value"] for r in costs if r["section"] == "renewal"}
        band = max(r["index"] for r in costs if r["section"] == "initial"
                   and r["index"] <= self.amount)  # fmt: skip
        self.initial = {r["field"]: r["value"] for r in costs
                        if r["section"] == "initial" and r["index"] == band}  # fmt: skip
        self.loading = 1.0
        if self.savings:
            self.scale = lookup(tables["surrender_values_nonpar_savings"], "year", "key")
        else:
            smoker = float(row["Smoking Status"] == "S")
            self.loading, self.reinsurer_loading = (
                next(
                    r["value"]
                    for r in tables[name]
                    if r["smoker"] == smoker and r["lower"] <= self.amount <= r["upper"]
                )
                for name in ("mortality_loadings_term", "reinsurance_mortality_loadings_term")
            )
            self.reinsurer = lookup(tables["reinsurance_mortality"], "age", "field")

    def year(self, month: int) -> int:
        return (month - 1) // 12 + 1

    def by_year(self, table: dict[Any, float], month: int, key: Any) -> float:
        """A rate by policy year; the first and last year of the table hold beyond its ends."""
        years = [year for year, held in table if held == key]
        return table[min(max(self.year(month), min(years)), max(years)), key]

    def due(self, month: int) -> bool:
        return 1 <= month <= self.paying and (month - 1) % (12 // self.frequency) == 0

    def dies(self, month: int, margin: float) -> float:
        """The death rate of a month; nobody dies before the policy starts."""
        if month < 1:
            return 0.0
        age = min(self.row["Age at Policy Start"] + self.year(month) - 1, self.oldest)
        return monthly(min(self.deaths[age, self.sex] * self.loading * (1 + margin), 1.0))

    def reinsurance_rate(self, month: int) -> float:
        """The reinsurer's premium for a month, for a cover of 1: its own death rate."""
        if month < 1:
            return 0.0
        age = min(self.row["Age at Policy Start"] + self.year(month) - 1, self.oldest)
        return monthly(min(self.reinsurer[age, self.sex] * self.reinsurer_loading, 1.0))

    def quits_in(self, month: int, margin: float) -> float:
        """The lapse rate of a month among those who did not die."""
        after = self.settings.get("lapses_after_payment_term", 0.0)
        if month < 1 or (month > self.paying and not after):
            return 0.0
        rate = self.by_year(self.quits, month, self.row["Distribution Channel"]) * (1 + margin)
        if self.savings:
            return monthly(min(rate, 1.0)) if month < self.term else 0.0
        # A term policy lapses at the end of a premium period.
        ends = month % (12 // self.frequency) == 0
        return float(1 - (1 - rate) ** (1 / self.frequency)) if ends else 0.0

    def paid(self, month: int, since: int, before: float) -> float:
        """Premiums paid to the end of a month: those before, and the instalments after `since`."""
        count = sum(self.due(one) for one in range(max(since, 0) + 1, month + 1))
        return float(before + self.premium * self.modal * count)

    def surrender_value(self, month: int, paid: float) -> float:
        if not self.savings:
            return 0.0
        return self.by_year(self.scale, month, self.row["Premium Payment Term"]) * paid

    def on_death(self, month: int, paid: float) -> float:
        if not self.savings:
            return float(self.amount)
        multiple = self.settings.get("death_benefit_premium_multiple", 1.05)
        return float(max(self.row["Death Sum Assured"], multiple * paid,
                         self.surrender_value(month, paid)))  # fmt: skip

    def at_maturity(self) -> float:
        return float(self.amount) if self.savings else 0.0

    def costs(self, month: int, step: int) -> float:
        """Expenses and commission at the start of a month."""
        if not BASIS["expenses"] or month < 1:
            return 0.0
        total = 0.0
        if month == 1:
            total += self.initial["fixed"] + self.initial["of_prem"] * self.premium
            total += self.initial["of_sa"] * self.amount
        if month > 12:
            after = self.settings.get("renewal_premium_expense_after_payment_term", 0.0)
            share = self.renewal["of_prem"] * self.premium * (month <= self.paying or bool(after))
            inflation = (1 + BASIS["expense_inflation"]) ** ((step - 1) / 12)
            total += (
                (self.renewal["fixed_expenses"] + share)
                / 12
                * (1 + BASIS["expense_margin"])
                * inflation
            )
        if BASIS["commission"]:
            rate = self.by_year(self.commissions, month, self.row["Distribution Channel"])
            total += self.premium * self.modal * self.due(month) * rate
        return float(total)

    def growth(self, step: int) -> float:
        """One month's interest."""
        if BASIS["curve"] is None:
            annual = BASIS["interest_rate"]
        else:
            last = max(year for year, _ in self.rates)
            annual = self.rates[min((step - 1) // 12 + 1, last), BASIS["curve"]]
            annual = max(annual + BASIS["interest_margin"], BASIS["interest_minimum"])
        return float((1 + annual) ** (1 / 12))


def net_premium(policy: Policy) -> tuple[float, float]:
    """The level net premium for a year, and the Zillmer allowance for a year, of a new policy."""
    benefits = instalments = 0.0
    for month in range(policy.term, 0, -1):
        paid, q = policy.paid(month, 0, 0.0), policy.dies(month, BASIS["mortality_margin"])
        later = policy.at_maturity() if month == policy.term else benefits
        v = 1 / policy.growth(1)
        benefits = v * (q * policy.on_death(month, paid) + (1 - q) * later)
        instalments = policy.modal * policy.due(month) + v * (1 - q) * instalments
    return benefits / instalments, BASIS["zillmer_rate"] * policy.amount / instalments


def reserves(policy: Policy, steps: int, level: float) -> tuple[list[float], list[float]]:
    """The reserve of a policy in force at the end of each step, for a yearly premium `level`:
    before reinsurance, and after it. They are the same without reinsurance."""
    claim = 0.0
    if BASIS["expenses"]:
        claim = policy.renewal["claim_expenses"] / (1 if policy.savings else 100)
    lapse_margin, before = BASIS["lapse_margin"], policy.row.get("Premiums Paid to Date", 0.0)

    def floored(reserve: float, value: float) -> float:
        return max(
            reserve, {"zero": 0.0, "surrender value": value, "none": reserve}[BASIS["floor"]]
        )

    unfloored, values = [0.0] * steps, [0.0] * steps
    later = 0.0
    for step in range(steps - 1, -1, -1):
        month = policy.duration + step
        paid = policy.paid(month, policy.duration, before)
        value = policy.surrender_value(month, paid)
        if month < policy.term:
            unfloored[step], values[step] = later, value
        if step == 0 or month > policy.term:
            continue
        q = policy.dies(month, BASIS["mortality_margin"])
        w = policy.quits_in(month, lapse_margin) if BASIS["lapses"] else 0.0
        if month == policy.term:
            later = policy.at_maturity() * (1 + claim * policy.savings)
        end = q * policy.on_death(month, paid) * (1 + claim)
        end += (1 - q) * (w * value + (1 - w) * later)
        later = policy.costs(month, step) - level * policy.modal * policy.due(month)
        later += end / policy.growth(step)
    gross = [floored(one, value) for one, value in zip(unfloored, values, strict=True)]
    if not BASIS["reinsurance"]:
        return gross, gross
    # What the reinsurance still costs a policy in force: premiums less recoveries.
    cost, net = 0.0, [0.0] * steps
    for step in range(steps - 1, -1, -1):
        month = policy.duration + step
        if month < policy.term:
            net[step] = floored(unfloored[step] + cost, values[step])
        if step == 0 or month > policy.term:
            continue
        q = policy.dies(month, BASIS["mortality_margin"])
        w = policy.quits_in(month, lapse_margin) if BASIS["lapses"] else 0.0
        month_cost = ceded(policy, gross, step) * (policy.reinsurance_rate(month) - q)
        cost = (month_cost + (1 - q) * (1 - w) * cost) / policy.growth(step)
    return gross, net


def ceded(policy: Policy, gross: list[float], step: int) -> float:
    """The reinsurer's share of the cover above the retention and last month's reserve."""
    if policy.savings:
        return 0.0
    retention = float(policy.settings["Reinsurance Retention Limit abs"])
    above = max(float(policy.amount) - retention - max(gross[step - 1], 0.0), 0.0)
    return above * float(policy.settings["Reinsurance Retention Limit proportion"])


def capital(
    policy: Policy, gross: list[float], net: list[float], in_force: list[float], step: int
) -> float:
    """The capital required if this basis were the reserve held: a share of the reserve and a
    share of the sum at risk, each reduced for reinsurance down to a floor."""
    month = policy.duration + step
    if step == 0:
        return 0.0
    rule = policy.settings
    paid = policy.paid(month, policy.duration, policy.row.get("Premiums Paid to Date", 0.0))
    cover = policy.on_death(month, paid) * in_force[step] * (month < policy.term)
    kept = cover - ceded(policy, gross, step) * in_force[step] * (month < policy.term)
    held = max(net[step] * in_force[step], 0.0)
    risk, retained = max(cover - held, 0.0), max(kept - held, 0.0)
    after = min(net[step] / (gross[step] + 1e-6), 1.0) if gross[step] else 1.0
    left = min(retained / (risk + 1e-6), 1.0) if risk else 1.0
    after = min(max(after, rule["reserve_reinsurance_credit_floor"]), 1.0)
    left = max(left, rule["sum_at_risk_reinsurance_credit_floor"])
    total = held * rule["reserve_capital_factor"] * after
    if month < policy.term:
        total += risk * rule["sum_at_risk_capital_factor"] * left
    return float(max(total * rule["target_capital_ratio"], 0.0))


def lives(policy: Policy, steps: int) -> list[float]:
    """Policies in force at the end of each step on best estimate, those that mature included."""
    found, held = [1.0], 1.0
    for month in range(policy.duration + 1, policy.duration + steps):
        if month > policy.term:
            held = 0.0
        held *= (1 - policy.dies(month, 0.0)) * (1 - policy.quits_in(month, 0.0))
        found.append(held)
    return found


def calculate(policies: Rows, tables: dict[str, Rows], run: dict[str, Any]) -> Rows:
    """Every result of the added basis, for each policy and step."""
    key, steps = BASIS["key"].upper(), int(run["Projection_Term"]) * 12
    found = []
    for row in policies:
        policy = Policy(row, tables, run)
        level = extra = 0.0
        if BASIS["method"] == "net premium":
            level, extra = net_premium(policy)
        else:
            level = policy.premium
        in_force = lives(policy, steps)
        gross, net = reserves(policy, steps, level + extra)
        for step in range(steps):
            figures = {"RESERVE_PP": net[step], "RESERVE": net[step] * in_force[step]}
            if BASIS["reinsurance"]:
                figures["GROSS_RESERVE_PP"] = gross[step]
                figures["GROSS_RESERVE"] = gross[step] * in_force[step]
            if BASIS["method"] == "net premium":
                figures["NET_PREMIUM_PP"] = level
            if BASIS["capital"]:
                figures["REQUIRED_CAPITAL"] = capital(policy, gross, net, in_force, step)
            named = {f"CASHFLOWS_{name}_{key}": figure for name, figure in figures.items()}
            if BASIS["held"]:
                named["CASHFLOWS_NET_RESERVE_PP_RESERVING"] = net[step]
                if BASIS["capital"]:
                    required = figures["REQUIRED_CAPITAL"]
                    named["CASHFLOWS_REQUIRED_SOLVENCY_CAPITAL_BE"] = required
            for column, figure in named.items():
                line = {"Policy": row["Policy Number"], "Column": column}
                found.append(line | {"Step": step, "Value": figure})
    return found
