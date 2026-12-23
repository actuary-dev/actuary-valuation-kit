"""An independent plain-Python calculator for UNIVERSAL_LIFE.

It reads the basis CSV files and the policy CSV with the standard library only and projects
one policy month by month on one basis and one rate path, without any engine code: the
documented product rules (docs/products/universal-life.md) written out as loops. Tests
compare its results with the engine's per-policy-month and aggregate outputs through
`avk.testing.parity`.
"""

import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path

SEX = {"M": "male", "F": "female"}
OPTION = {"Level": 0, "Increasing": 1}


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _clamp(year: int, table: dict[tuple[int, int], float], key: int) -> float:
    years = sorted({y for y, _ in table})
    return table[(min(max(year, years[0]), years[-1]), key)]


@dataclass(frozen=True)
class Basis:
    """The demo basis tables and the product's parameters, read from CSV."""

    mortality: dict[tuple[int, str], float]
    coi: dict[tuple[int, str], float]
    surrender: dict[tuple[int, int], float]
    surrender_charge: dict[tuple[int, int], float]
    commission: dict[tuple[int, int], float]
    pattern: dict[tuple[int, int], float]
    expenses: dict[tuple[str, str], float]
    modal: dict[int, float]
    parameters: dict[str, float]
    curves: dict[str, list[float]]  # annual rates by curve year: roi, vroi, reference

    @classmethod
    def read(cls, folder: Path, product: str = "UNIVERSAL_LIFE") -> "Basis":
        def by_age(name: str) -> dict[tuple[int, str], float]:
            return {
                (int(row["age"]), row["field"]): float(row["value"])
                for row in _rows(folder / f"{name}.csv")
            }

        def by_year(name: str, key: str) -> dict[tuple[int, int], float]:
            return {
                (int(float(row["year"])), int(float(row[key]))): float(row["value"])
                for row in _rows(folder / f"{name}.csv")
            }

        curves: dict[str, list[float]] = {"roi": [], "vroi": [], "reference_forward_rates": []}
        for row in sorted(_rows(folder / "interest_rates.csv"), key=lambda r: int(r["year"])):
            curves[row["field"]].append(float(row["value"]))
        return cls(
            by_age("mortality"),
            by_age("coi_rates_universal_life"),
            by_year("surrender_rates_universal_life", "channel"),
            by_year("surrender_charges_universal_life", "channel"),
            by_year("commissions_universal_life", "channel"),
            by_year("premium_patterns_universal_life", "key"),
            {
                (row["section"], row["field"]): float(row["value"])
                for row in _rows(folder / "expenses_universal_life.csv")
                if row["section"] == "renewal" or float(row["index"]) == 0.0
            },
            {
                int(row["frequency"]): float(row["value"])
                for row in _rows(folder / "premium_frequency_factors.csv")
                if row["field"] == product.lower()
            },
            {
                row["parameter"]: float(row["value"])
                for row in _rows(folder / "product_parameters.csv")
                if row["product"] == product
            },
            curves,
        )

    def deterministic(self, months: int) -> dict[str, list[float]]:
        """Monthly rates on projection months: each curve's monthly-effective rate for curve
        month `t - 1` (one-month lag), none at month 0."""
        names = {"roi": "roi", "vroi": "vroi", "reference_forward": "reference_forward_rates"}
        result = {}
        for variable, field in names.items():
            annual = self.curves[field]
            result[variable] = [0.0] + [
                (1 + annual[(t - 1) // 12]) ** (1 / 12) - 1 for t in range(1, months)
            ]
        return result


@dataclass(frozen=True)
class Policy:
    number: str
    start: date
    term: int
    payment_term: int
    age: int
    sex: str
    channel: int
    face: float
    option: int
    premium: float
    frequency: int
    pattern: int
    account: float
    floor: float
    grace: int

    @classmethod
    def read_all(cls, path: Path) -> list["Policy"]:
        return [
            cls(
                row["Policy Number"],
                date.fromisoformat(row["Policy Start Date"]),
                int(float(row["Policy Term (Years)"])),
                int(float(row["Premium Payment Term"])),
                int(float(row["Age at Policy Start"])),
                SEX[row["Gender"]],
                int(float(row["Distribution Channel"])),
                float(row["Face Amount"]),
                OPTION[row["Death Benefit Option"]],
                float(row["Planned Premium"]),
                int(float(row["Premium Frequency"])),
                int(float(row["Premium Pattern"])),
                float(row["Account Value"]),
                float(row["Minimum Credited Rate"]),
                int(float(row["Grace Months Elapsed"])),
            )
            for row in _rows(path)
        ]

    def duration(self, valuation: date) -> int:
        """Policy months elapsed at the valuation date, counting the valuation month."""
        return (valuation.year - self.start.year) * 12 + valuation.month - self.start.month + 1


def project(
    policy: Policy,
    basis: Basis,
    valuation: date,
    months: int,
    reserving: bool,
    rates: dict[str, list[float]] | None = None,
    floor_applies: float | None = None,
) -> dict[str, list[float]]:
    """Every documented column for one policy, month by month, on one basis and rate path."""
    p = basis.parameters
    rates = rates or basis.deterministic(months)
    roi, ref = rates["roi"], rates["reference_forward"]
    interest = rates["vroi"] if reserving else roi
    floor_on = p["crediting_floor_applies"] if floor_applies is None else floor_applies
    mad_q = p["prudent_margin_mortality"] if reserving else 0.0
    mad_w = p["prudent_margin_lapse"] if reserving else 0.0
    mad_e = p["prudent_margin_expense"] if reserving else 0.0
    duration = policy.duration(valuation)
    term_months = policy.term * 12
    out: dict[str, list[float]] = {}

    def put(name: str, value: float) -> None:
        out.setdefault(name, []).append(value)

    lives, account, grace = 1.0, policy.account, float(policy.grace)
    for t in range(months):
        pm = duration + t
        year = (pm - 1) // 12 + 1
        age = policy.age + (pm - 1) // 12
        active = t > 0
        in_term = float(active and 1 <= pm <= term_months)
        # Decrement rates.
        qx = min(basis.mortality[(min(age, 120), policy.sex)], 1.0) if pm > 0 else 0.0
        q = (1 - (1 - min(qx * (1 + mad_q), 1.0)) ** (1 / 12)) if active else 0.0
        annual_w = (
            _clamp(year, basis.surrender, policy.channel)
            * (1 + mad_w)
            * (p["lapses_after_payment_term"] == 1 or pm <= policy.payment_term * 12)
            if 0 < pm < term_months
            else 0.0
        )
        # The account: deposit, charges, grace, crediting.
        if policy.frequency == 12:
            due = 1.0
        else:
            due = float(pm % (12 / policy.frequency) == 1)
        due *= float(active and 1 <= pm <= policy.payment_term * 12)
        begin = account
        deposit = (
            policy.premium
            * basis.modal[policy.frequency]
            * due
            * _clamp(year, basis.pattern, policy.pattern)
        )
        load = p["premium_load"] * deposit
        fee = p["monthly_policy_fee"] * in_term
        if policy.option == 1:
            nar = policy.face * in_term
        else:
            nar = max(policy.face - max(begin + deposit - load - fee, 0.0), 0.0) * in_term
        coi_rate = basis.coi[(min(age, 120), policy.sex)] * in_term if in_term else 0.0
        coi = nar * coi_rate / 12
        charges_due = load + fee + coi
        charge = min(charges_due, begin + deposit)
        shortfall = charges_due - charge
        if t == 0:
            grace = float(policy.grace)
        else:
            grace = grace + 1 if shortfall > 0 else 0.0
        depleted = float(grace >= p["grace_period_months"] and active and pm < term_months)
        declared = ((1 + roi[t]) ** 12 - 1 - p["crediting_spread"]) * in_term
        floored = max(declared, policy.floor) if floor_on else declared
        credited = max(floored, -0.99) * in_term
        monthly = ((1 + credited) ** (1 / 12) - 1) * in_term
        unfloored = ((1 + max(declared, -0.99)) ** (1 / 12) - 1) * in_term
        base = begin + deposit - charge
        credit = base * monthly
        account = begin + deposit + credit - charge
        # Lives and exits.
        w = (1.0 if depleted else 1 - (1 - min(annual_w, 1.0)) ** (1 / 12)) if active else 0.0
        if t == 1 and pm > 0:  # a share of those who would have stayed leaves at once
            w += (1 - w) * p.get("mass_lapse", 0.0)
        deaths = lives * q
        lapses = (lives - deaths) * w if q + w > 0 else 0.0
        maturities = (lives - deaths - lapses) * float(pm == term_months)
        end_lives = max(lives - deaths - lapses - maturities, 0.0)
        depletion_lapses = lapses * depleted
        surrenders = lapses - depletion_lapses
        # Benefits.
        death_pp = policy.face + account if policy.option == 1 else max(policy.face, account)
        surrender_pp = account * (1 - _clamp(year, basis.surrender_charge, policy.channel))
        death_benefits = death_pp * deaths * active
        surrender_benefits = surrender_pp * surrenders * active
        maturity_benefits = account * maturities * active
        # Premiums and expenses.
        premiums = deposit * lives
        commissions = premiums * _clamp(year, basis.commission, policy.channel)
        initial = (
            (
                basis.expenses[("initial", "fixed")]
                + basis.expenses[("initial", "of_prem")] * policy.premium
                + basis.expenses[("initial", "of_sa")] * policy.face
            )
            * (pm == 1)
            * lives
            * active
        )
        inflation = (1 + p["Inflation"]) ** ((t - 1) / 12)
        renewal = (
            (
                basis.expenses[("renewal", "fixed_expenses")] / 12 * inflation * lives
                + basis.expenses[("renewal", "of_prem")] * premiums
            )
            * (1 + mad_e)
            * (year > 1)
            * active
        )
        claim = basis.expenses[("renewal", "claim_expenses")] * (death_benefits + maturity_benefits)
        earning = premiums - commissions - initial - renewal
        interest_on = earning * interest[t] * active
        outgo = claim + death_benefits + surrender_benefits + maturity_benefits
        net = -(earning - outgo + interest_on) * active
        mcev_cf = (
            earning
            - claim
            - death_benefits
            - surrender_benefits
            - maturity_benefits
            + earning * ref[t] * active
        ) * active
        for name, value in (
            ("lives_begin", lives),
            ("deaths", deaths),
            ("lapses", lapses),
            ("surrenders", surrenders),
            ("depletion_lapses", depletion_lapses),
            ("maturities", maturities),
            ("lives_end", end_lives),
            ("account_begin", begin),
            ("account_deposit", deposit),
            ("account_charge", charge),
            ("account_credit", credit),
            ("account_end", account),
            ("charges_due", charges_due),
            ("charge_shortfall", shortfall),
            ("coi_charge", coi),
            ("net_amount_at_risk", nar),
            ("grace_months", grace),
            ("declared_rate", declared),
            ("credited_rate", credited),
            ("floor_binds", float(bool(floor_on) and policy.floor > declared) * in_term),
            ("floor_credit", base * (monthly - unfloored)),
            ("death_benefit_pp", death_pp),
            ("surrender_value_pp", surrender_pp),
            ("premiums", premiums),
            ("commissions", commissions),
            ("initial_expense", initial),
            ("renewal_expenses", renewal),
            ("claim_expenses", claim),
            ("death_benefits", death_benefits),
            ("surrender_benefits", surrender_benefits),
            ("maturity_benefits", maturity_benefits),
            ("interest_on_cashflows", interest_on),
            ("net_cashflows", net),
            ("mcev_net_cf", mcev_cf),
            ("policy_month", float(pm)),
        ):
            put(name, value)
        lives = end_lives
    # Present values, backwards: cashflows at the end of each month.
    pv, pv_mc = [0.0] * (months + 1), [0.0] * (months + 1)
    for t in range(months - 1, -1, -1):
        pv[t] = (pv[t + 1] + out["net_cashflows"][t]) / (1 + interest[t])
        pv_mc[t] = (pv_mc[t + 1] + out["mcev_net_cf"][t]) / (1 + ref[t])
    out["discounted_net_cf"] = [pv[t + 1] * (t > 0) for t in range(months)]
    out["reserve_lives"] = [
        max(out["lives_end"][t] + out["maturities"][t], 1e-6) for t in range(months)
    ]
    out["opening_reserve"] = [pv[1]] + [0.0] * (months - 1)
    out["gross_reserve_pp"] = [
        max(out["discounted_net_cf"][t] / out["reserve_lives"][t], 0.0) for t in range(months)
    ]
    out["bel"] = [pv_mc[t + 1] * (out["policy_month"][t] >= 0) for t in range(months)]
    for name in ("begin", "deposit", "credit", "charge"):
        out[f"account_{name}_in_force"] = [
            a * b for a, b in zip(out[f"account_{name}"], out["lives_begin"], strict=True)
        ]
    out["account_end_in_force"] = [
        a * b for a, b in zip(out["account_end"], out["lives_end"], strict=True)
    ]
    out["floor_credit_in_force"] = [
        a * b for a, b in zip(out["floor_credit"], out["lives_begin"], strict=True)
    ]
    return out
