"""An independent plain-Python calculator for the deferred annuity.

It reads the run file's CSV inputs with the standard library only and projects one policy
month by month on one basis, sharing no code with the engine: the documented product rules
(docs/products/savings.md) written out as one loop over three states (lives in deferral,
annuitants alive, contracts paying only their guarantee). Tests compare its results with
the engine's per-policy-month and aggregate outputs through `avk.testing.parity`.
"""

import csv
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

CODE = "DEFERRED_ANNUITY"
RATES = {"reserving": "vroi", "be": "reference_forward_rates"}
SEX = {"M": "male", "F": "female", "Male": "male", "Female": "female"}
STATUS = {"Deferred": (1, 0, 0), "In Payment": (0, 1, 0), "Guarantee Only": (0, 0, 1)}


def _rows(path: str | Path) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


@dataclass(frozen=True)
class Basis:
    mortality: dict[tuple[int, str], float]
    surrender: dict[tuple[int, int], float]
    charge: dict[tuple[int, int], float]
    commission: dict[tuple[int, int], float]
    factor: dict[tuple[int, int], float]
    modal: dict[int, float]
    parameters: dict[str, float]
    rates: dict[str, list[float]]  # field -> annual rate by projection year


@dataclass(frozen=True)
class Policy:
    number: str
    duration: int  # policy months at the valuation date, the valuation month included
    entry_age: int
    sex: str
    channel: int
    vesting: int  # the deferral period in months
    premium: float
    frequency: int
    payment_term: int
    crediting: float
    account: float
    paid: float
    guarantee: int
    advance: bool
    status: str
    income: float


def load(run_file: Path) -> tuple[date, list[Policy], Basis]:
    config = json.loads(Path(run_file).read_text())
    valuation = date.fromisoformat(config["Valuation_Date"])
    tables = {name: location["Path"] for name, location in config["Inputs"]["Replace"].items()}

    def keyed(name: str) -> dict[tuple[int, int], float]:
        return {
            (int(row["year"]), int(row["channel"])): float(row["value"])
            for row in _rows(tables[name])
        }

    basis = Basis(
        mortality={
            (int(row["age"]), row["field"]): float(row["value"])
            for row in _rows(tables["annuitant_mortality"])
        },
        surrender=keyed("surrender_rates_deferred_annuity"),
        charge=keyed("surrender_charges_deferred_annuity"),
        commission=keyed("commissions_deferred_annuity"),
        factor={
            (int(row["year"]), int(row["key"])): float(row["value"])
            for row in _rows(tables["annuity_factors_deferred_annuity"])
        },
        modal={
            int(row["frequency"]): float(row["value"])
            for row in _rows(tables["premium_frequency_factors"])
            if row["field"] == CODE.lower()
        },
        parameters={
            row["parameter"]: float(row["value"])
            for row in _rows(tables["product_parameters"])
            if row["product"] == CODE
        },
        rates={},
    )
    for row in sorted(_rows(tables["interest_rates"]), key=lambda r: int(r["year"])):
        basis.rates.setdefault(row["field"], []).append(float(row["value"]))
    policies = []
    for row in _rows(tables["policies_deferred_annuity"]):
        start = date.fromisoformat(row["Policy Start Date"])
        policies.append(
            Policy(
                number=row["Policy Number"],
                duration=(valuation.year - start.year) * 12 + valuation.month - start.month + 1,
                entry_age=int(float(row["Age at Policy Start"])),
                sex=SEX[row["Gender"]],
                channel=int(float(row["Distribution Channel"])),
                vesting=int(float(row["Deferral Period (Years)"])) * 12,
                premium=float(row["Premium Amount"]),
                frequency=int(float(row["Premium Frequency"])),
                payment_term=int(float(row["Premium Payment Term"])),
                crediting=float(row["Guaranteed Crediting Rate"]),
                account=float(row["Account Value"]),
                paid=float(row["Premiums Paid to Date"]),
                guarantee=int(float(row["Guarantee Period (Months)"])),
                advance=row["Payment Timing"] == "Advance",
                status=row["Policy Status"],
                income=float(row["Monthly Income"]),
            )
        )
    return valuation, policies, basis


def project(policy: Policy, basis: Basis, months: int, name: str) -> dict[str, list[float]]:
    """Monthly values of one policy on one basis ("reserving" or "be"), keyed by the
    output label without its section and basis suffix."""
    p = basis.parameters
    reserving = name == "reserving"
    mad_q = p["prudent_margin_mortality"] if reserving else 0.0
    mad_w = p["prudent_margin_lapse"] if reserving else 0.0
    mad_e = p["prudent_margin_expense"] if reserving else 0.0
    rates = basis.rates[RATES[name]]
    last_age = max(age for age, _ in basis.mortality)
    years = max(year for year, _ in basis.surrender)
    terminal_month = int((p["annuity_terminal_age"] - policy.entry_age) * 12)
    guarantee_end = policy.vesting + policy.guarantee
    deferred, alive, certain = STATUS[policy.status]
    deferring, alive, certain = float(deferred), float(alive), float(certain)
    account = policy.account if deferred else 0.0
    paid = policy.paid
    income = 0.0 if deferred else policy.income
    factor = basis.factor[(policy.entry_age + policy.vesting // 12, policy.guarantee)]
    instalment = policy.premium * basis.modal[policy.frequency]
    out: dict[str, list[float]] = {}

    for t in range(months):
        month = policy.duration + t
        live = t > 0
        year = min(max((month - 1) // 12 + 1, 1), years)
        accumulating = live and 1 <= month <= policy.vesting
        i = (1 + rates[(t - 1) // 12]) ** (1 / 12) - 1 if live else 0.0
        age = min(policy.entry_age + (month - 1) // 12, last_age)
        q_annual = min(
            max(min(max(basis.mortality[(age, policy.sex)], 0.0), 1.0) * (1 + mad_q), 0.0), 1.0
        )
        q = 1 - (1 - q_annual) ** (1 / 12) if live else 0.0

        # Deferral: deaths, then surrenders of the survivors, then vesting.
        lives_begin = deferring
        deferral_deaths = lives_begin * q if month >= 1 else 0.0
        allowed = 1 <= month < policy.vesting
        s_annual = basis.surrender[(year, policy.channel)] * (1 + mad_w) if allowed else 0.0
        w = 1 - (1 - min(s_annual, 1.0)) ** (1 / 12) if live else 0.0
        surrenders = (lives_begin - deferral_deaths) * w
        vestings = (lives_begin - deferral_deaths - surrenders) * (month == policy.vesting)
        deferring = max(lives_begin - deferral_deaths - surrenders - vestings, 0.0)

        # The account: deposit, then charges, then a month's guaranteed crediting.
        begin = account
        due = (
            live
            and 1 <= month <= policy.payment_term * 12
            and (policy.frequency == 12 or month % (12 // policy.frequency) == 1)
        )
        deposit = instalment if due else 0.0
        charge = (
            min(
                begin + deposit,
                (begin + deposit) * p["annual_management_charge"] / 12 + p["monthly_policy_fee"],
            )
            if accumulating
            else 0.0
        )
        crediting = (1 + policy.crediting) ** (1 / 12) - 1 if accumulating else 0.0
        credit = (begin + deposit - charge) * crediting
        account = begin + deposit + credit - charge
        paid += deposit

        # Benefits in deferral and the conversion at vesting.
        death_benefits = max(account, paid) * deferral_deaths if live else 0.0
        surrender_value = account * (1 - basis.charge[(year, policy.channel)])
        surrender_benefits = surrender_value * surrenders if live else 0.0
        if month <= policy.vesting:
            income = account / factor

        # Payout: annuitant deaths, terminal exits, and the vested lives joining.
        alive_begin, certain_begin = alive, certain
        deaths = alive_begin * q
        terminal = (alive_begin - deaths) * (month == terminal_month and live)
        alive = max(alive_begin - deaths - terminal, 0.0) + vestings
        certain = (certain_begin + deaths + terminal) * (month < guarantee_end)
        guaranteed = month <= guarantee_end
        if policy.advance:
            paid_lives = alive_begin + certain_begin * guaranteed
        else:
            paid_lives = alive_begin - deaths + (certain_begin + deaths) * guaranteed
        paying = live and month > policy.vesting
        payments = income * paid_lives if paying else 0.0
        inflation = (1 + p["Inflation"]) ** ((t - 1) / 12)
        expenses = (
            p["expense_per_payment"] * inflation * (1 + mad_e) * paid_lives if paying else 0.0
        )
        at_start = (payments + expenses) if policy.advance else 0.0
        at_end = 0.0 if policy.advance else payments + expenses
        payout_interest = -at_start * i
        payout_net = at_start + at_end - payout_interest if live else 0.0

        # Deferral cashflows.
        premiums = deposit * lives_begin
        commissions = premiums * basis.commission[(year, policy.channel)]
        initial = p["initial_expense"] * lives_begin if live and month == 1 else 0.0
        deferral_expenses = (
            p["deferral_expense"] / 12 * inflation * (1 + mad_e) * lives_begin
            if accumulating
            else 0.0
        )
        start_flow = premiums - commissions - initial - deferral_expenses
        deferral_interest = start_flow * i
        deferral_net = (
            -(start_flow - death_benefits - surrender_benefits + deferral_interest) if live else 0.0
        )

        for label, value in (
            ("lives_so_begin", lives_begin),
            ("deferral_deaths", deferral_deaths),
            ("surrenders", surrenders),
            ("vestings", vestings),
            ("lives_so_end", deferring),
            ("annuitants_begin", alive_begin),
            ("annuitant_deaths", deaths),
            ("terminal_exits", terminal),
            ("annuitants_end", alive),
            ("guarantee_begin", certain_begin),
            ("guarantee_end", certain),
            ("paid_lives", paid_lives),
            ("in_payment_end", alive + certain),
            ("in_force_end", deferring + alive + certain),
            ("premiums", premiums),
            ("commissions", commissions),
            ("initial_expense", initial),
            ("deferral_expenses", deferral_expenses),
            ("death_benefits", death_benefits),
            ("surrender_benefits", surrender_benefits),
            ("vesting_proceeds", account * vestings),
            ("payments", payments),
            ("payment_expenses", expenses),
            ("deferral_interest", deferral_interest),
            ("deferral_net_cashflows", deferral_net),
            ("payout_interest", payout_interest),
            ("payout_net_cashflows", payout_net),
            ("net_cashflows", deferral_net + payout_net),
            ("account_begin", begin),
            ("account_deposit", deposit),
            ("account_credit", credit),
            ("account_charge", charge),
            ("account_end", account),
            ("account_begin_in_force", begin * lives_begin),
            ("account_deposit_in_force", deposit * lives_begin),
            ("account_credit_in_force", credit * lives_begin),
            ("account_charge_in_force", charge * lives_begin),
            ("account_withdrawal_in_force", 0.0),
            ("account_exits_in_force", account * (lives_begin - deferring)),
            ("account_end_in_force", account * deferring),
            ("_rate", i),
            ("_income", income),
        ):
            out.setdefault(label, []).append(value)

    # Reserves at the end of each month: the present value of the cashflows still to come,
    # each stream at the basis's discount rate.
    for stream, reserve in (
        ("deferral_net_cashflows", "deferral_reserve"),
        ("payout_net_cashflows", "payout_reserve"),
    ):
        pv = [0.0] * (months + 1)
        for t in range(months - 1, -1, -1):
            pv[t] = (pv[t + 1] + out[stream][t]) / (1 + out["_rate"][t])
        out[reserve] = pv[1:]
    out["reserve"] = [
        a + b for a, b in zip(out["deferral_reserve"], out["payout_reserve"], strict=True)
    ]
    out["reserve_pp"] = [
        r / max(n, 1e-6) for r, n in zip(out["reserve"], out["in_force_end"], strict=True)
    ]
    return out
