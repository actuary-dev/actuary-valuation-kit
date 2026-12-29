"""Values the contracts of an annuity run folder with the second calculation, which reads the same
tables but shares no formula with the engine."""

from collections.abc import Callable
from dataclasses import replace
from datetime import date
from typing import Any

from tests.us import second_annuity as second
from tests.us.engine import Basis, Tables

VALUATION = date(2026, 12, 31)
SEX = {"M": "male", "F": "female"}
FIXED, INCOME = "US_FIXED_ANNUITY", "US_INCOME_ANNUITY"
# The engine's monthly columns and the lists of the second projection they must equal.
MONTHLY = {
    FIXED: {
        "DECREMENTS_CONTRACTS_BEGIN": "contracts_start",
        "DECREMENTS_DEATHS": "deaths",
        "DECREMENTS_SURRENDERS": "surrenders",
        "DECREMENTS_CONTRACT_ENDS": "ends",
        "DECREMENTS_CONTRACTS_END": "contracts_end",
        "CASHFLOWS_DEATH_BENEFITS": "death_benefits",
        "CASHFLOWS_SURRENDER_BENEFITS": "surrender_benefits",
        "CASHFLOWS_MATURITY_BENEFITS": "maturity_benefits",
        "CASHFLOWS_EXPENSES": "expenses",
        "CASHFLOWS_OUTGO_AT_START": "start",
        "CASHFLOWS_OUTGO_AT_END": "end",
    },
    INCOME: {
        "DECREMENTS_ANNUITANTS_BEGIN": "living_start",
        "DECREMENTS_DEATHS": "deaths",
        "DECREMENTS_ANNUITANTS_END": "living_end",
        "DECREMENTS_GUARANTEE_BEGIN": "guarantee_only_start",
        "DECREMENTS_GUARANTEE_END": "guarantee_only_end",
        "DECREMENTS_IN_FORCE_END": "contracts_end",
        "CASHFLOWS_PAYMENTS": "income_payments",
        "CASHFLOWS_EXPENSES": "expenses",
        "CASHFLOWS_OUTGO_AT_START": "start",
        "CASHFLOWS_OUTGO_AT_END": "end",
    },
}


def start_for(completed: int) -> str:
    month = VALUATION.year * 12 + VALUATION.month - completed
    return f"{month // 12:04d}-{month % 12 + 1:02d}-01"


def completed_months(row: dict[str, Any], valued: date = VALUATION) -> int:
    issued = date.fromisoformat(row["Policy Start Date"])
    return (valued.year - issued.year) * 12 + valued.month - issued.month + 1


def contract(
    row: dict[str, Any], valued: date = VALUATION
) -> second.FixedAnnuity | second.IncomeAnnuity:
    """One row of a policy file."""
    issued = date.fromisoformat(row["Policy Start Date"])
    common = {
        "issue_year": issued.year,
        "issue_quarter": (issued.month + 2) // 3,
        "issue_age": row["Age at Policy Start"],
        "completed_months": completed_months(row, valued),
    }
    if "Account Value" in row:
        return second.FixedAnnuity(
            **common,
            account_value=row["Account Value"],
            credited_rate=row["Credited Rate"],
            minimum_rate=row["Minimum Rate"],
            guarantee_years=row["Guarantee Period (Years)"],
            contract_years=row["Contract Period (Years)"],
        )
    return second.IncomeAnnuity(
        **common,
        monthly_income=row["Monthly Income"],
        guarantee_months=row["Guarantee Period (Months)"],
        in_advance=row["Payment Timing"] == "Advance",
        alive=row["Annuitant Status"] == "Alive",
    )


def _by_year(table: dict[tuple[Any, ...], float], channel: int) -> Callable[[int], float]:
    last = max(year for year, _ in table)
    return lambda year: table[min(year, last), channel]


def assumptions(
    tables: Tables, code: str, row: dict[str, Any], basis: Basis, months: int
) -> second.Assumptions:
    """The assumptions of one contract: no margins on the best-estimate basis."""
    parameters = {
        name: value
        for (product, name), value in tables.read("product_parameters").items()
        if product == code
    }
    sex, interest = SEX[row["Gender"]], tables.read("interest_rates")

    def margin(name: str) -> float:
        return parameters.get(f"prudent_margin_{name}", 0.0) if basis == "reserving" else 0.0

    common = second.Assumptions(
        roi=[(1 + interest[t // 12 + 1, "roi"]) ** (1 / 12) - 1 for t in range(months)],
        own_mortality=tables.by_age("annuitant_mortality", sex),
        valuation_mortality=tables.by_age("us_annuity_valuation_mortality", sex),
        improvement_scale=tables.by_age("us_annuity_mortality_improvement", sex),
        valuation_mortality_year=int(parameters["valuation_mortality_year"]),
        mortality_margin=margin("mortality"),
        future_mortality_improvement=parameters["future_mortality_improvement"],
        inflation=parameters["Inflation"],
        expense_margin=margin("expense"),
    )
    if code == INCOME:
        rates = tables.read("us_income_annuity_valuation_rates")
        return replace(
            common,
            annuity_terminal_age=int(parameters["annuity_terminal_age"]),
            expense_per_payment=parameters["expense_per_payment"],
            us_income_annuity_valuation_rates=lambda year, quarter, letter: rates[
                year, quarter, f"rate_{letter.lower()}"
            ],
        )
    channel = row["Distribution Channel"]
    ends = tables.read("guarantee_end_surrenders_us_fixed_annuity")
    rates = tables.read("us_fixed_annuity_valuation_rates")
    return replace(
        common,
        surrender_rate=_by_year(tables.read("surrender_rates_us_fixed_annuity"), channel),
        surrender_charge=_by_year(tables.read("surrender_charges_us_fixed_annuity"), channel),
        guarantee_end_surrenders_us_fixed_annuity=lambda years: ends[
            1, years, "extra_surrender_rate"
        ],
        surrender_margin=margin("lapse"),
        us_fixed_annuity_valuation_rates=lambda year, years: rates[year, years, "valuation_rate"],
        **{
            name: parameters[name]
            for name in (
                "crediting_spread",
                "rate_response",
                "rate_threshold",
                "charge_deterrent",
                "surrender_rate_maximum",
                "maintenance_expense",
                "account_expense",
            )
        },
    )


def value_of_outgo(tables: Tables, projection: second.Projection, basis: Basis) -> float:
    """The value at the valuation date of every later payment, on the yearly rates of the basis."""
    interest = tables.read("interest_rates")
    column = "vroi" if basis == "reserving" else "reference_forward_rates"
    value, discount = 0.0, 1.0
    for t, (start, end) in enumerate(zip(projection.start, projection.end, strict=True)):
        value += start * discount
        discount *= (1 + interest[t // 12 + 1, column]) ** (-1 / 12)
        value += end * discount
    return value
