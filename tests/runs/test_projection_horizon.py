"""A projection too short for the book is refused, and the refusal says how long it must be."""

import json
import re
from pathlib import Path

import polars as pl
import pytest

from avk.api import InputError, check, run
from avk.demo.generate import generate
from avk.runs.check import complete_runoff


def _shortened(path: Path, years: int) -> Path:
    config = json.loads(path.read_text())
    config["Projection_Term"] = years
    target = path.with_name(f"{years}-{path.name}")
    target.write_text(json.dumps(config))
    return target


def _refusal(path: Path) -> str:
    with pytest.raises(InputError) as caught:
        check(path)
    (found,) = [item for item in caught.value.findings if item.severity == "error"]
    assert found.code == "horizon.short"
    assert found.message in str(caught.value)
    return found.message


@pytest.mark.parametrize("product", ["UNIVERSAL_LIFE", "IMMEDIATE_ANNUITY", "DEFERRED_ANNUITY"])
def test_a_short_projection_names_the_years_the_whole_book_needs(policy_book, tmp_path, product):
    book = policy_book(tmp_path, product, 8)
    whole = _refusal(_shortened(book.write("csv"), 1))
    for batch in (1, 3):
        assert _refusal(_shortened(book.write("parquet", batch), 1)) == whole

    needed = re.search(r"set it to at least (\d+) years$", whole)
    assert needed is not None, whole
    years = int(needed[1])
    check(_shortened(book.write("parquet", 1), years))
    assert f"at least {years} years" in _refusal(_shortened(book.write("parquet", 1), years - 1))


# Last steps from the issue dates and terms of the three-row seed-209 books.
PRODUCTS = {
    "TERM": 337,
    "ACCIDENTAL_DEATH_RIDER": 321,
    "DISABILITY_RIDER": 265,
    "CRITICAL_ILLNESS_RIDER": 272,
    "CREDIT_LIFE": 153,
    "NONPAR_SAVINGS": 286,
    "IMMEDIATE_ANNUITY": 461,
    "DEFERRED_ANNUITY": 566,
    "UNIVERSAL_LIFE": 294,
    "UNIT_LINKED": 167,
    "PARTICIPATING": 240,
}


def years(path, n):
    path.write_text(json.dumps(json.loads(path.read_text()) | {"Projection_Term": n}))
    return path


@pytest.mark.parametrize("product", PRODUCTS)
def test_boundary(tmp_path, product):
    path = generate(tmp_path, product, 3, 209)
    report = check(path)
    horizon = report.horizon
    last = PRODUCTS[product]
    required = last // 12 + 1
    assert horizon["required_years"] == required
    assert horizon["last_month"] == f"{2025 + (11 + last) // 12}-{(11 + last) % 12 + 1:02}"
    expected = 2 if product == "CRITICAL_ILLNESS_RIDER" else 1
    with complete_runoff():
        assert check(years(path, required)).horizon["complete"]
    years(path, required - 1)
    with complete_runoff(), pytest.raises(InputError):
        check(path)
    if product in {"IMMEDIATE_ANNUITY", "DEFERRED_ANNUITY", "UNIVERSAL_LIFE"}:
        with pytest.raises(InputError, match=f"{required} years") as caught:
            check(path)
        assert caught.value.findings[0].count == expected
    else:
        short = check(path)
        [finding] = [f for f in short.findings if f.code == "horizon.truncated"]
        assert finding.count == short.horizon["truncated"] == expected
        assert finding.accepted == f"Projection_Term of at least {required} years"


@pytest.mark.parametrize("product", [*PRODUCTS, "settlement", "paid_up", "discontinued"])
def test_tail(tmp_path, product):
    linked = product in ("settlement", "paid_up", "discontinued")
    code = "UNIT_LINKED" if linked else product
    seed = {"paid_up": 10, "discontinued": 57}.get(product, 209)
    count = {"settlement": 2, "PARTICIPATING": 7}.get(product, 1)
    path = generate(tmp_path, code, count, seed, features=product == "settlement")
    book = tmp_path / "policies.csv"
    rows = pl.read_csv(book)
    if product == "PARTICIPATING":
        rows.filter(pl.col("Policy Status") == 1).head(1).write_csv(book)
    if product == "settlement":
        rows.tail(1).write_csv(book)
        funds = tmp_path / "policy_funds.csv"
        pl.read_csv(funds).filter(pl.col("Policy Number") == rows["Policy Number"][-1]).write_csv(
            funds
        )
    if product == "TERM":
        rows.with_columns(pl.lit("2026-04-01").alias("Policy Start Date")).write_csv(book)
    if product.endswith("_RIDER"):
        path.write_text(json.dumps(json.loads(path.read_text()) | {"Valuation_Date": "2025-12-15"}))
        rows.with_columns(pl.lit("2025-02-20").alias("Policy Start Date")).write_csv(book)
    if product == "CREDIT_LIFE":
        rows.with_columns(pl.lit(13.14).alias("Policy Term (Years)")).write_csv(book)
    if product == "IMMEDIATE_ANNUITY":
        rows.with_columns(pl.lit(510).alias("Guarantee Period (Months)")).write_csv(book)
    folder = tmp_path / "dump"
    run(path, diagnostics=folder)
    report = check(path)
    if linked:
        assert (
            report.points.frame["Policy_Status"][0]
            == {"settlement": 0, "paid_up": 2, "discontinued": 1}[product]
        )
    horizon = report.horizon
    year, month = map(int, horizon["last_month"].split("-"))
    last = (year - 2025) * 12 + month - 12
    assert 0 < last < horizon["projection_years"] * 12 - 2
    signals = {
        "lives_begin",
        "lives_end",
        "maturities",
        "claim_stock",
        "alive_begin",
        "alive_end",
        "certain_begin",
        "certain_end",
        "in_force_begin",
        "in_force_end",
        "paid_lives",
        "active_begin",
        "active_end",
        "paid_up_begin",
        "paid_up_end",
        "premiums",
        "payments",
        "death_benefits",
        "maturity_benefits",
        "event_benefit",
        "wop_benefit",
        "expenses",
        "net_cashflows",
        "net_outgo",
        "premium_income",
        "reins_premiums",
        "net_cf_with_reinsurance",
        "outgo_at_end",
        "outgo_at_start",
        "unit_exit_benefits",
        "vesting_benefit",
        "reins_recoveries",
        "surrender_benefits",
        "deferral_expenses",
        "claim_expenses",
        "renewal_expenses",
        "commissions",
        "commission",
        "maintenance_expense",
        "acquisition_expense",
        "initial_expense",
        "dpf_lockin_paid",
        "dpf_death_paid",
        "dpf_inflow",
        "return_of_charges",
        "lives_serviced",
        "contract_exits",
        "terminal_exits",
        "settlement_exits",
        "lockin_exits_D",
        "deaths",
        "lapses",
        "surrenders",
        "maturities_paid_up",
        "surrenders_paid_up",
        "deaths_active",
        "deaths_paid_up",
        "deferral_deaths",
        "deaths_pfb",
        "interest_earning_cashflow",
        "interest_on_cashflows",
        "be_net_cf",
        "mcev_net_cf",
        "account_exits_in_force",
        "account_charge_in_force",
        "account_withdrawal_in_force",
        *(f"deaths_{state}" for state in "ADRS"),
        *(state + suffix for state in "ADFRS" for suffix in ("_begin", "_end")),
    }
    series = []
    for file in folder.glob("projection__*.parquet"):
        name = file.stem.removeprefix("projection__").split("__")[0]
        # Per-contract income and asset share carry forward even after all lives exit.
        if name in {"monthly_income", "as_investment_income"}:
            continue
        if name in signals or name.endswith(("_outgo", "_income", "_net_cashflows")):
            series.append(pl.read_parquet(file).to_series(-1).rename(file.stem))
    data = pl.DataFrame(series)
    assert data.height == horizon["projection_years"] * 12
    assert not [col for col in data.columns if (data[col][last + 1 :] != 0).any()]
    assert data[last - 1 : last + 1].select(pl.any_horizontal(pl.all() != 0).any()).item()


@pytest.mark.parametrize("product", PRODUCTS)
def test_storage(tmp_path, policy_book, product):
    book = policy_book(tmp_path, product, 4)
    book.config["Projection_Term"] = 1

    def finding(source, batch):
        try:
            findings = check(book.write(source, batch)).findings
        except InputError as exc:
            findings = exc.findings
        [issue] = [item for item in findings if item.code.startswith("horizon.")]
        assert issue.policy_id and re.fullmatch(r"\d{4}-\d{2}", issue.observed)
        return issue.message, issue.sample, issue.count, issue.total, issue.accepted

    assert finding("csv", 1) == finding("csv", 3) == finding("parquet", 1) == finding("parquet", 3)


def test_reserve(tmp_path):
    path = generate(tmp_path, "NONPAR_SAVINGS", 1, 209)
    for n in (1, 15):
        run(years(path, n))
        df = pl.read_csv(tmp_path / "output/valuation/NONPAR_SAVINGS_Base_aggregate_output.csv")
        print(n, df["CASHFLOWS_NET_RESERVE_PP_RESERVING"][1])
        assert df["CASHFLOWS_NET_RESERVE_PP_RESERVING"][1] == pytest.approx(
            0 if n == 1 else 8330.343664592641
        )


def test_policy_months_and_ended_policy(tmp_path, policy_book):
    book = policy_book(tmp_path, "TERM", 3).set({"Policy Start Date": {0: "1997-01-01"}})
    book.config["Projection_Term"] = 1
    report = check(book.write("parquet", 1))
    assert report.horizon == {
        "projection_years": 1,
        "required_years": 25,
        "policies": 3,
        "truncated": 2,
        "complete": False,
        "last_month": "2050-02",
    }
    [finding] = [f for f in report.findings if f.code == "horizon.truncated"]
    assert [(s.row, s.policy_id, s.observed) for s in finding.sample] == [
        (2, "DEMO1", "2050-02"),
        (3, "DEMO2", "2040-09"),
    ]


@pytest.mark.parametrize("product", ["TERM", "CRITICAL_ILLNESS_RIDER"])
def test_a_policy_in_force_keeps_the_expenses_of_its_own_years(tmp_path, policy_book, product):
    """The last four of twenty years, projected over 5 and over 31 years: nothing lies between."""
    book = policy_book(tmp_path, product, 1)
    twenty = {"Policy Term (Years)", "Premium Payment Term"} & set(book.frame.columns)
    book.set({"Policy Start Date": {0: "2010-02-01"}, **{name: {0: "20"} for name in twenty}})
    path = book.write("csv")
    found = []
    for n in (5, 31):
        run(years(path, n))
        (file,) = (tmp_path / "output/valuation").glob("*_Base_aggregate_output.csv")
        found.append(pl.read_csv(file)[["MCEV_IFRS_BEL_BE", "MCEV_IFRS_EXPENSE_CAPITAL_BE"]][0])
        file.unlink()
    assert found[0].row(0) == pytest.approx(found[1].row(0), rel=1e-12)
