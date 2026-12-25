"""The second calculation of an added reserving basis for an annuity: plain Python, written from
the description and from the contract. It shares no code with the product.

Each value is a sum over the payments that are left, with the probability of each and one discount
factor. The product's own formulas step backwards from month to month instead."""

from typing import Any

BASIS: dict[str, Any] = {}

Rows = list[dict[str, Any]]


def months_run(start: str, valuation: str) -> int:
    """Policy months up to the valuation month, that month included."""
    (y1, m1), (y2, m2) = ([int(part) for part in d.split("-")[:2]] for d in (start, valuation))
    return (y2 - y1) * 12 + m2 - m1 + 1


class Annuity:
    """One contract, and the rates that apply to it in a month after the valuation date."""

    def __init__(self, row: dict[str, Any], tables: dict[str, Rows], run: dict[str, Any]) -> None:
        self.row = row
        self.settings = {r["parameter"]: r["value"] for r in tables["product_parameters"]}
        self.duration = months_run(row["Policy Start Date"], run["Valuation_Date"])
        sex = {"M": "male", "F": "female"}[row["Gender"]]
        self.deaths = {r["age"]: r["value"] for r in tables["annuitant_mortality"]
                       if r["field"] == sex}  # fmt: skip
        self.curve = {r["year"]: r["value"] for r in tables["interest_rates"]
                      if r["field"] == BASIS["curve"]}  # fmt: skip
        self.alive = row["Annuitant Status"] == "Alive"
        self.advance = row["Payment Timing"] == "Advance"
        entry = row["Age at Policy Start"]
        # Months after the valuation date until the terminal age and until the guarantee ends.
        self.last = int((self.settings["annuity_terminal_age"] - entry) * 12) - self.duration
        self.sure = int(row["Guarantee Period (Months)"]) - self.duration

    def survivors(self, steps: int, margin: float) -> list[float]:
        """The chance that the annuitant is alive at the end of each month, at any age."""
        left = [1.0]
        for step in range(1, steps):
            age = self.row["Age at Policy Start"] + (self.duration + step - 1) // 12
            rate = self.deaths[min(age, max(self.deaths))] * (1 + margin)
            left.append(left[-1] * (1 - min(rate, 1.0)) ** (1 / 12))
        return left

    def factors(self, steps: int) -> list[float]:
        """What 1 at the end of each month is worth at the valuation date."""
        worth = [1.0]
        for step in range(1, steps):
            if BASIS["curve"]:
                year = min((step - 1) // 12 + 1, max(self.curve))
                rate = max(self.curve[year] + BASIS["interest_margin"], BASIS["interest_minimum"])
            else:
                rate = BASIS["interest_rate"]
            worth.append(worth[-1] / (1 + rate) ** (1 / 12))
        return worth

    def payment(self, step: int) -> float:
        amount = float(self.row["Monthly Income"])
        if BASIS["expenses"]:
            growth = (1 + BASIS["expense_inflation"]) ** ((step - 1) / 12)
            amount += self.settings["expense_per_payment"] * (1 + BASIS["expense_margin"]) * growth
        return amount


def values(policy: Annuity, steps: int) -> tuple[list[float], list[float]]:
    """At the end of each month: the payments that are guaranteed, and those that a living
    annuitant gets after the guarantee."""
    left, worth = policy.survivors(steps, BASIS["mortality_margin"]), policy.factors(steps)
    sure, living = [0.0] * steps, [0.0] * steps
    for step in range(steps - 1, 0, -1):
        paid = step - 1 if policy.advance else step
        now = policy.payment(step) * worth[paid]
        sure[step - 1] = sure[step] + now * (step <= policy.sure)
        if policy.sure < step <= policy.last:
            now *= left[paid]
        else:
            now = 0.0
        living[step - 1] = living[step] + now
    return (
        [total / worth[step] for step, total in enumerate(sure)],
        [
            total / worth[step] / left[step] if left[step] else 0.0
            for step, total in enumerate(living)
        ],
    )


def calculate(policies: Rows, tables: dict[str, Rows], run: dict[str, Any]) -> Rows:
    """Both results of the added basis, for each policy and step."""
    key, steps = BASIS["key"].upper(), int(run["Projection_Term"]) * 12
    found = []
    for row in policies:
        policy = Annuity(row, tables, run)
        sure, living = values(policy, steps)
        usual = policy.survivors(steps, 0.0)
        for step in range(steps):
            alive = usual[step] if policy.alive and step < policy.last else 0.0
            contracts = 1.0 if step < policy.sure else alive
            reserve = contracts * sure[step] + alive * living[step]
            for name, figure in (
                ("RESERVE", reserve),
                ("RESERVE_PP", reserve / contracts if contracts else 0.0),
            ):
                line = {"Policy": row["Policy Number"], "Column": f"CASHFLOWS_{name}_{key}"}
                found.append(line | {"Step": step, "Value": figure})
    return found
