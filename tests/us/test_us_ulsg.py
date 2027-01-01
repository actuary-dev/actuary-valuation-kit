"""United States universal life against the second calculation: every step of the net premium
reserve, every projected month on both bases and every reserve of the group."""

import json
from collections.abc import Callable
from dataclasses import fields, replace
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import pytest

from avk.api import run
from avk.demo.generate import generate
from tests.us import second_ulsg as second
from tests.us.engine import CLASS, Tables
from tests.us.second_us_tax import second_tax
from tests.us.test_us_reserves import lower_yields, scenarios

CODE = "US_UNIVERSAL_LIFE"
VALUATION = date(2026, 12, 31)
STEPS = {"rel": 1e-9, "abs": 1e-6}
MONTHS = {"rel": 1e-9, "abs": 1e-8}
# Every policy has its own guarantee terms on the second set: a load, interest and lapses that
# stop with the premiums.
OWN = {
    "guarantee_premium_load": 0.04,
    "guarantee_interest_rate": 0.035,
    "lapses_after_payment_term": 0.0,
    "crediting_spread": 0.02,
}


def start_for(completed: int) -> str:
    month = VALUATION.year * 12 + VALUATION.month - completed
    return f"{month // 12}-{month % 12 + 1:02}-01"


def row(completed: int, age: int = 45, **changes: Any) -> dict[str, Any]:
    return {
        "Policy Start Date": start_for(completed),
        "Policy Term (Years)": 121 - age,
        "Premium Payment Term": 121 - age,
        "Age at Policy Start": age,
        "Gender": "M",
        "Distribution Channel": 0,
        "Face Amount": 100000.0,
        "Death Benefit Option": "Level",
        "Planned Premium": 1200.0,
        "Premium Frequency": 12,
        "Premium Pattern": 0,
        "Account Value": 900.0,
        "Minimum Credited Rate": 0.02,
        "Grace Months Elapsed": 0,
        "Currency": "USD",
        "Smoking Status": "NS",
        "Guarantee Term (Years)": 20,
        "Guarantee Monthly Charge": 60.0,
        "Guarantee Account": 1500.0,
        "Mortality Rating": 1.0,
    } | changes


UP = {"Death Benefit Option": "Increasing"}
SMOKER = {"Smoking Status": "S", "Guarantee Monthly Charge": 5.0}
LAST_YEARS = {"Policy Term (Years)": 7, "Premium Payment Term": 3, "Guarantee Term (Years)": 7}
CASES: dict[str, dict[str, Any]] = {
    "first month": row(1, **{"Account Value": 40.0, "Guarantee Account": 40.0}),
    "first anniversary": row(12),
    "second anniversary, own rates, increasing": row(24, **SMOKER, **UP),
    "between anniversaries, own rates": row(31, 60, **SMOKER, **{"Gender": "F"}),
    "after the fifth anniversary": row(61, **SMOKER, **{"Premium Payment Term": 10}),
    "sixth anniversary, for life": row(72, **{"Guarantee Term (Years)": 76}),
    "stops paying before the guarantee ends": row(40, **{"Premium Payment Term": 9}),
    "one payment, more than paid up": row(
        30, **{"Premium Payment Term": 1, "Planned Premium": 9000.0, "Guarantee Account": 2e4}
    ),
    "paid up": row(30, **{"Premium Payment Term": 1, "Guarantee Account": 12600.0}),
    "paid up, less than half a cent short": row(
        30, **{"Premium Payment Term": 1, "Guarantee Account": 12599.996}
    ),
    "paid up, half a cent short": row(
        30, **{"Premium Payment Term": 1, "Guarantee Account": 12599.99}
    ),
    "empty account, guarantee holds": row(
        50, **{"Account Value": 0.0, "Premium Pattern": 3, "Guarantee Account": 9000.0}
    ),
    "empty account, guarantee lost": row(
        50, **{"Account Value": 0.0, "Premium Pattern": 3, "Guarantee Account": -500.0}
    ),
    "guarantee short, then paid again": row(
        35, **{"Premium Frequency": 1, "Guarantee Account": 90.0, "Account Value": 0.0}
    ),
    "last month of the guarantee": row(71, **{"Guarantee Term (Years)": 6}),
    "guarantee just ended": row(72, **{"Guarantee Term (Years)": 6}),
    "guarantee ended a month ago": row(73, **SMOKER, **{"Guarantee Term (Years)": 6}),
    "account above the face amount": row(48, **{"Account Value": 140000.0}),
    "rich account, increasing": row(48, **UP, **{"Account Value": 140000.0}),
    "account near the face amount": row(48, **{"Account Value": 60000.0}),
    "guarantee account near the face amount": row(40, **SMOKER, **{"Guarantee Account": 90000.0}),
    "large premiums, increasing": row(20, **UP, **{"Planned Premium": 30000.0}),
    "last policy year": row(77, 114, **LAST_YEARS, **{"Account Value": 30000.0}),
    "last policy month": row(83, 114, **LAST_YEARS, **SMOKER),
    "rated until the rate is one": row(15, 70, **SMOKER, **{"Mortality Rating": 3.0}),
    "quarterly, better than standard": row(
        22, 33, **{"Premium Frequency": 4, "Mortality Rating": 0.8, "Distribution Channel": 1}
    ),
}
NAMED = [{"Policy Number": name} | values for name, values in CASES.items()]


class Book:
    """A demo folder with chosen policies and parameters, and the same inputs in memory."""

    def __init__(self, folder: Path, own: bool, tax: dict[str, Any]) -> None:
        self.folder, self.tax = folder, tax
        generate(folder, CODE, 12, 209)
        for name in ("valuation.json", "cases.json", "reserves.json") if tax else ():
            file = folder / name
            file.write_text(json.dumps(json.loads(file.read_text()) | {"US_7702": tax}))
        demo = pl.read_csv(folder / "policies.csv").with_columns(
            pl.lit(1.0).alias("Mortality Rating")
        )
        self.rows = [*NAMED, *demo.to_dicts()]
        pl.DataFrame(self.rows, infer_schema_length=None).select(demo.columns).write_csv(
            folder / "policies.csv"
        )
        if own:
            path = folder / "basis/product_parameters.csv"
            frame = pl.read_csv(path)
            for name, amount in OWN.items():
                mine = (pl.col("parameter") == name) & (pl.col("product") == CODE)
                frame = frame.with_columns(
                    pl.when(mine).then(amount).otherwise(pl.col("value")).alias("value")
                )
            frame.write_csv(path)
            # In the first three years the surrender charge takes the whole account.
            path = folder / "basis/surrender_charges_us_universal_life.csv"
            pl.read_csv(path).with_columns(
                pl.when(pl.col("year") <= 3).then(1.0).otherwise(pl.col("value")).alias("value")
            ).write_csv(path)
        self.tables = Tables(folder)
        self.items = [self.item(row) for row in self.rows]

    def item(self, row: dict[str, Any]) -> second.BookPolicy:
        def by_year(name: str, key: Any) -> Callable[[int], float]:
            table = self.tables.read(f"{name}_us_universal_life")
            last = max(k[0] for k in table)
            tail = ("premium_fraction",) if name == "premium_patterns" else ()
            return lambda year: table[(min(year, last), key, *tail)]

        def by_age(name: str) -> Callable[[int], float]:
            return self.tables.by_age(name, CLASS[row["Gender"], row["Smoking Status"]])

        def parameter(name: str) -> float:
            return self.tables.parameter(CODE, name)

        started = date.fromisoformat(row["Policy Start Date"])
        completed = (VALUATION.year - started.year) * 12 + VALUATION.month - started.month + 1
        s = self.tables.statutory(started.year, row["Policy Term (Years)"])
        channel = row["Distribution Channel"]
        expenses = self.tables.read("expenses_us_universal_life")
        factors = self.tables.read("premium_frequency_factors")
        names = {f.name for f in fields(second.Parameters)} - {"inflation"}
        first, mortality = row["Age at Policy Start"], by_age("invented_us_valuation_mortality")
        minimum = second_tax(
            {
                "method": self.tax.get("Method", "none"),
                "i": self.tax.get("Interest_Rate"),
                "q": [mortality(age) for age in range(first, 121)],
                "q_start_age": first,
                "issue_age": first,
                "net_cash_flow": np.zeros(12 * (121 - first)),
                **dict.fromkeys(("A", "F", "c", "j"), 0),
            }
        )["f"]
        return second.BookPolicy(
            second.Policy(
                policy_number=row["Policy Number"],
                face_amount=row["Face Amount"],
                issue_age=row["Age at Policy Start"],
                policy_term=row["Policy Term (Years)"],
                guarantee_term=row["Guarantee Term (Years)"],
                premium_payment_term=row["Premium Payment Term"],
                completed_months=completed,
                death_benefit_option=row["Death Benefit Option"],
                planned_premium=row["Planned Premium"],
                premium_frequency=row["Premium Frequency"],
                account_value=row["Account Value"],
                minimum_credited_rate=row["Minimum Credited Rate"],
                grace_months_elapsed=row["Grace Months Elapsed"],
                guarantee_account=row["Guarantee Account"],
                guarantee_monthly_charge=row["Guarantee Monthly Charge"],
                mortality_rating=row["Mortality Rating"],
                **({"tax_factor": lambda age: minimum[12 * (age - first)]} if self.tax else {}),
            ),
            second.Assumptions(
                us_valuation_mortality=mortality,
                statutory_rate=s,
                # The nearest quarter of 1%, a tie going up.
                guarantee_valuation_rate=min(s + 0.015, int(1.25 * s * 400 + 0.5 + 1e-9) / 400),
                us_mortality=by_age("us_mortality"),
                coi_rates=by_age("coi_rates_us_universal_life"),
                maximum_coi_rates=by_age("maximum_coi_rates_us_universal_life"),
                guarantee_coi_rates=by_age("guarantee_coi_rates_us_universal_life"),
                surrender_rates=by_year("surrender_rates", channel),
                guarantee_lapses=by_year("guarantee_lapses", channel),
                surrender_charges=by_year("surrender_charges", channel),
                premium_patterns=by_year("premium_patterns", row["Premium Pattern"]),
                commissions=by_year("commissions", channel),
                premium_frequency_factors=lambda f: factors[f, "us_universal_life"],
                renewal_fixed=expenses["renewal", 0.0, "fixed_expenses"],
                renewal_premium_share=expenses["renewal", 0.0, "of_prem"],
                claim_expense_share=expenses["renewal", 0.0, "claim_expenses"],
            ),
            second.Parameters(
                inflation=parameter("Inflation"), **{name: parameter(name) for name in names}
            ),
        )

    def run(self, name: str, output: Path, **settings: Any) -> dict[str, pl.DataFrame]:
        file = self.folder / name
        kept = json.loads(file.read_text())
        chosen = {"US_Reserves": kept["US_Reserves"] | settings} if settings else {}
        copy = self.folder / f"changed_{name}"
        copy.write_text(json.dumps(kept | {"Output_seriatim_cf_flag": int(not settings)} | chosen))
        run(copy, output=output)
        return {
            path.stem.removeprefix(f"{CODE}_Base_"): pl.read_csv(path, infer_schema_length=None)
            for path in output.glob("*.csv")
        }


CORRIDOR = {"Method": "corridor"}
CASH = {"Method": "cash_value_test", "Interest_Rate": 0.04}
BOOKS = {
    "demo terms": (False, {}),
    "own terms": (True, {}),
    "own terms, corridor": (True, CORRIDOR),
    "demo terms, cash value test": (False, CASH),
}


@pytest.fixture(scope="module", params=BOOKS.values(), ids=BOOKS)
def book(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> Book:
    return Book(tmp_path_factory.mktemp("ulsg"), *request.param)


@pytest.fixture(scope="module")
def valued(book: Book, tmp_path_factory: pytest.TempPathFactory) -> dict[str, pl.DataFrame]:
    return book.run("valuation.json", tmp_path_factory.mktemp("valued"))


def test_every_step_of_the_net_premium_reserve(book: Book, valued: dict[str, pl.DataFrame]):
    found = {line["Policy_Number"]: line for line in valued["seriatim_output"].to_dicts()}
    assert len(found) == len(book.items)
    wrong = []
    for item in book.items:
        expected = second.net_premium_reserve(item.policy, item.assumptions, item.parameters)
        for field in fields(expected):
            mine = found[item.policy.policy_number][field.name.upper()]
            theirs = getattr(expected, field.name)
            if mine != pytest.approx(theirs, **STEPS):
                wrong.append((item.policy.policy_number, field.name, mine, theirs))
    assert not wrong


CONTRACT = {
    "LEDGER_ACCOUNT_BEGIN_PP": "opening_account",
    "LEDGER_ACCOUNT_DEPOSIT_PP": "premium",
    "LEDGER_ACCOUNT_CHARGE_PP": "charges_paid",
    "LEDGER_ACCOUNT_CREDIT_PP": "interest",
    "LEDGER_ACCOUNT_END_PP": "closing_account",
    "CONTRACT_NET_AMOUNT_AT_RISK": "net_amount_at_risk",
    "CONTRACT_COI_CHARGE": "coi_charge",
    "CONTRACT_CHARGE_SHORTFALL": "charge_shortfall",
    "CONTRACT_GRACE_MONTHS": "grace_months",
    "CONTRACT_CREDITED_RATE": "credited_rate",
    "CONTRACT_GUARANTEE_HOLDS": "guarantee_holds",
    "CONTRACT_DEATH_BENEFIT_PP": "death_benefit",
    "CONTRACT_SURRENDER_VALUE_PP": "surrender_value",
}
BASIS = {
    "DECREMENTS_DEATHS": "deaths",
    "DECREMENTS_SURRENDERS": "surrenders",
    "DECREMENTS_DEPLETION_LAPSES": "depletion_lapses",
    "DECREMENTS_MATURITIES": "maturities",
    "DECREMENTS_LIVES_SO_END": "lives_end",
    "PREMIUMS": "premiums",
    "COMMISSIONS": "commissions",
    "RENEWAL_EXPENSES": "renewal_expenses",
    "DEATH_BENEFITS": "death_benefits",
    "SURRENDER_BENEFITS": "surrender_benefits",
    "MATURITY_BENEFITS": "maturity_benefits",
    "CLAIM_EXPENSES": "claim_expenses",
}


def test_every_projected_month(book: Book, valued: dict[str, pl.DataFrame]):
    interest = book.tables.read("interest_rates")
    returns = [(1 + interest[t // 12 + 1, "roi"]) ** (1 / 12) - 1 for t in range(96 * 12)]
    wrong = []
    for item in book.items:
        name = item.policy.policy_number
        months = second.project(item.policy, item.assumptions, item.parameters, returns)
        lines = valued["output"].filter(
            (pl.col("Policy_Number") == name) & (pl.col("Projection_Step") > 0)
        )
        columns = {column: ("contract", field) for column, field in CONTRACT.items()}
        for column, field in BASIS.items():
            prefix = "" if column.startswith("DECREMENTS") else "CASHFLOWS_"
            be = "" if column.startswith("DECREMENTS") else "CASHFLOWS_BE_"
            columns[f"{prefix}{column}_RESERVING"] = ("reserving", field)
            columns[f"{be}{column}_BE"] = ("be", field)
        for column, (part, field) in columns.items():
            theirs = [float(getattr(getattr(month, part), field)) for month in months]
            mine = lines[column].to_list()[: len(theirs)]
            if mine != pytest.approx(theirs, **MONTHS):
                wrong.append((name, column))
        guarantee = [
            month.contract.closing_guarantee_account
            for month in months
            if month.contract.policy_month <= 12 * item.policy.guarantee_term
        ]
        mine = lines["CONTRACT_GUARANTEE_ACCOUNT"].to_list()[: len(guarantee)]
        if mine != pytest.approx(guarantee, **MONTHS):
            wrong.append((name, "guarantee account"))
    assert not wrong


CASE_CHANGES: dict[str, tuple[dict[str, Any], Any]] = {
    "deaths": (
        {"mortality": {"Additive": 0.0004, "Multiplicative": 1.2}},
        lambda a: {"us_mortality": lambda age: (a.us_mortality(age) + 0.0004) * 1.2},
    ),
    "lapses": (  # the ordinary rates and the rates of policies that only the guarantee keeps
        {"lapse": {"Multiplicative": 0.7}},
        lambda a: {
            "surrender_rates": lambda year: 0.7 * a.surrender_rates(year),
            "guarantee_lapses": lambda year: 0.7 * a.guarantee_lapses(year),
        },
    ),
    "expenses": (
        {"expense": {"Multiplicative": 1.1}, "inflation": {"Additive": 0.01}},
        lambda a: {
            "renewal_fixed": 1.1 * a.renewal_fixed,
            "renewal_premium_share": 1.1 * a.renewal_premium_share,
            "claim_expense_share": 1.1 * a.claim_expense_share,
        },
    ),
    "interest": ({"interest": {"Additive": -0.005}}, lambda a: {}),
}


def test_a_named_case_matches_the_second_projection(book: Book, tmp_path: Path):
    """Every cashflow of the book on both bases in each case. The net premium reserve stays."""
    config = json.loads((book.folder / "cases.json").read_text())
    config["Cases"] = [{"Name": n, "Shocks": shocks} for n, (shocks, _) in CASE_CHANGES.items()]
    file = book.folder / "changed_cases.json"
    file.write_text(json.dumps(config))
    run(file, output=tmp_path / "cases")
    interest = book.tables.read("interest_rates")
    reserve = sum(
        second.net_premium_reserve(i.policy, i.assumptions, i.parameters).npr for i in book.items
    )
    for name, (_, changed) in CASE_CHANGES.items():
        [path] = (tmp_path / "cases").rglob(f"*_{name}_aggregate_output.csv")
        frame = pl.read_csv(path, infer_schema_length=None).sort("Projection_Step")
        assert frame["CASHFLOWS_NET_PREMIUM_RESERVE_RESERVING"][0] == pytest.approx(
            reserve, **STEPS
        )
        less = 0.005 if name == "interest" else 0.0
        count = frame.height - 1
        returns = [(1 + interest[t // 12 + 1, "roi"] - less) ** (1 / 12) - 1 for t in range(count)]
        totals = {
            (basis, field): np.zeros(count)
            for basis in ("reserving", "be")
            for field in BASIS.values()
        }
        for item in book.items:
            own = item.parameters
            if name == "expenses":
                own = replace(own, inflation=own.inflation + 0.01)
            a = replace(item.assumptions, **changed(item.assumptions))
            for t, month in enumerate(second.project(item.policy, a, own, returns)):
                for (basis, field), total in totals.items():
                    total[t] += float(getattr(getattr(month, basis), field))
        for column, field in BASIS.items():
            cash = not column.startswith("DECREMENTS")
            for basis in ("reserving", "be"):
                prefix = ("CASHFLOWS_BE_" if basis == "be" else "CASHFLOWS_") if cash else ""
                np.testing.assert_allclose(
                    frame[f"{prefix}{column}_{basis.upper()}"].to_numpy()[1:],
                    totals[basis, field],
                    rtol=1e-9,
                    atol=1e-6 if cash else 1e-10,
                    err_msg=f"{name} {basis} {column}",
                )


OPTIONS: dict[str, dict[str, Any]] = {
    "demo": {},
    "alternative spread": {
        "Alternative_Spread": 0.002,
        "Interest_Maintenance_Reserve": {CODE: 5000.0},
    },
    "own assets": {
        "Alternative_Spread": None,
        "Starting_Assets": {CODE: 900000.0},
        "Additional_Amount": {CODE: 1500.0},
    },
}


@pytest.mark.parametrize("name", OPTIONS)
def test_every_reserve_of_the_group(book: Book, tmp_path: Path, name: str):
    lower_yields(book.folder / "us_scenarios.csv", 7, 0.01)  # 30% of 7 is not a whole number
    kept = json.loads((book.folder / "reserves.json").read_text())["US_Reserves"]
    chosen = kept | OPTIONS[name]
    results = book.run("reserves.json", tmp_path / "results", **chosen)
    found = dict(results["us_reserves"].select("Item", "Amount").iter_rows())

    def paths(key: str) -> dict[int, second.Scenario]:
        return {
            number: second.Scenario(short, long)
            for number, (short, long) in scenarios(book.folder / chosen[key]).items()
        }

    def of(key: str, default: float | None) -> Any:
        return chosen.get(key, {}).get(CODE, default)

    expected = second.book_reserve(
        book.items,
        paths("Exclusion_Scenario_File"),
        second.ReserveParameters(
            starting_yield=chosen["Starting_Yield"],
            asset_term_years=chosen["Asset_Term_Years"],
            reinvestment_spread=chosen["Reinvestment_Spread"],
            alternative_spread=chosen["Alternative_Spread"],
            starting_assets=of("Starting_Assets", None),
            interest_maintenance_reserve=of("Interest_Maintenance_Reserve", 0.0),
            additional_amount=of("Additional_Amount", 0.0),
        ),
        paths("Scenario_File"),
    )
    first, other = expected.stochastic_primary, expected.stochastic_alternative
    assert first is not None
    decides = other if other is not None and other.reserve > first.reserve else first
    wanted = {
        "NET_PREMIUM_RESERVE": expected.npr,
        "DEFERRED_PREMIUM": 0.0,
        "DETERMINISTIC_RESERVE": expected.deterministic,
        "EXCLUSION_BASELINE": expected.exclusion_values[9],
        "EXCLUSION_LARGEST": max(v for k, v in expected.exclusion_values.items() if k != 9),
        "EXCLUSION_BENEFITS": expected.baseline_benefits,
        "EXCLUSION_RATIO": expected.exclusion_ratio,
        "STARTING_ASSETS": decides.starting_assets,
        "STOCHASTIC_RESERVE": expected.stochastic,
        "MINIMUM_RESERVE": expected.minimum_reserve,
    }
    assert {item: found[item] for item in wanted} == pytest.approx(wanted, rel=1e-9, abs=1e-5)
    listed = results["us_scenario_reserves"]["Scenario_Reserve"].to_list()
    assert listed == pytest.approx(list(decides.scenario_reserves.values()), rel=1e-9, abs=1e-5)
    shares = results[f"{CODE}_reserve_by_policy"]
    assert expected.policy_shares is not None
    assert dict(shares.select("Policy_Number", "Minimum_Reserve").iter_rows()) == pytest.approx(
        expected.policy_shares, rel=1e-9, abs=1e-6
    )


def test_the_cases_reach_what_they_name(book: Book):
    steps = {
        item.policy.policy_number: second.net_premium_reserve(
            item.policy, item.assumptions, item.parameters
        )
        for item in book.items
    }
    assert any(s.npr == s.npr_with_guarantee for s in steps.values())
    assert any(s.npr == s.npr_without_guarantee for s in steps.values())
    assert any(s.npr == s.npr_cash_value for s in steps.values())
    assert any(s.npr == s.npr_insurance_floor for s in steps.values())
    if book.items[0].parameters.guarantee_interest_rate == 0:
        paid = "paid up"
        assert steps[paid].npr_guarantee_full == pytest.approx(12600)
        assert steps[f"{paid}, less than half a cent short"].npr_funding_gap == 0
        assert steps[f"{paid}, half a cent short"].npr_funding_gap == 1
    if book.tax:
        plain = {
            i.policy.policy_number: second.net_premium_reserve(
                replace(i.policy, tax_factor=lambda age: 1.0), i.assumptions, i.parameters
            )
            for i in book.items
        }
        moved = {
            field.name
            for name, mine in steps.items()
            for field in fields(mine)
            if getattr(mine, field.name) != pytest.approx(getattr(plain[name], field.name))
        }
        assert {
            "npr_with_guarantee",
            "npr_without_guarantee",
            "npr_guarantee_benefits",
            "npr_insurance_floor",
        } < moved
    rated = next(i for i in book.items if i.policy.policy_number == "rated until the rate is one")
    lighter = replace(rated.policy, mortality_rating=1.0)
    ages = range(lighter.issue_age, 121)
    assert any(3 * rated.assumptions.us_valuation_mortality(age) > 1 for age in ages)
