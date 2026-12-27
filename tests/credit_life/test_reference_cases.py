"""Independent cases for the options, states and shocks of credit life.
`tests/reference_cases/coverage.json` says which case proves which option."""

import json
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from reference_cases.stressed import (
    EVERY,
    OTHERS,
    UP_AND_DOWN,
    WINDOW,
    WINDOW_CASES,
    add_mass_lapse,
    agree,
    case_output,
    cases,
    in_window,
    parameter,
    set_parameters,
    stressed_basis,
)
from validation.shareholder import published_profit

from avk.api import ConfigError, check, run
from avk.demo.generate import generate

from .oracle import ITEMS, Basis, Policy, project

CODE = "CREDIT_LIFE"
VALUATION = date(2025, 12, 31)
MONTHS = 31 * 12
SHOCKS = {**UP_AND_DOWN, **OTHERS}
FIXED = pl.col("field").is_in(["fixed", "fixed_expenses"])
SHARES = pl.col("field").is_in(["of_prem", "of_sa", "claim_expenses"])
# A death shock moves the direct and the ceded rate tables. The flat rate is prescribed: it
# is a product parameter, and no shock may move it.
TABLES = {
    "mortality": (("mortality", EVERY), ("reinsurance_mortality_credit_life", EVERY)),
    "lapse": (("lapse_rates_credit_life", EVERY),),
    "expense": (("expenses_credit_life", FIXED | SHARES),),
    "expense added": (("expenses_credit_life", FIXED),),
    "inflation": (parameter(CODE, "Inflation"),),
    "interest": (("interest_rates", EVERY),),
}


def loan(name: str, duration: int = 25, **values: Any) -> dict[str, Any]:
    """A reducing loan of 200,000 over ten years at 6%, insured from the loaded table."""
    month = VALUATION.year * 12 + VALUATION.month - duration
    return {
        "Policy ID": name,
        "Policy start date": f"{month // 12:04d}-{month % 12 + 1:02d}-01",
        "Age at Policy Start": 40,
        "Policy Term (Years)": 10.0,
        "Loan Amount": 200000.0,
        "EMI amount": 2220.0,
        "Premium": 5000.0,
        "Interest Rate": 0.06,
        "Mode": 1,
        "Moratorium Period (months)": 0,
        "Interest Accrue": 1,
        "Reducing SA": 1,
        "Mortality Table Loading Flag": 1,
        "Distribution Channel": 0,
        "Gender": "M",
        "Smoker": "NS",
        "IFRS_Profitability": "other",
        **values,
    }


HOLIDAY, TERM = "Moratorium Period (months)", "Policy Term (Years)"
STATES = [
    loan("BASE"),
    loan("LEVEL", **{"Reducing SA": 0}),
    loan("FLAT", **{"Mortality Table Loading Flag": 0}),
    loan("FEMALE", **{"Gender": "F"}),
    loan("SMOKER", **{"Smoker": "S"}),
    loan("FEMALESMOKER", **{"Gender": "F", "Smoker": "S"}),
    loan("CHANNEL1", **{"Distribution Channel": 1}),
    loan("NOINTEREST", **{"Interest Accrue": 0}),
    loan("RATEZERO", **{"Interest Rate": 0.0}),
    loan("HOLIDAYOVER", **{HOLIDAY: 12}),
    loan("HOLIDAYLASTMONTH", **{HOLIDAY: 26}),
    loan("HOLIDAYRUNNING", **{HOLIDAY: 48}),
    loan("HOLIDAYNOINTEREST", **{HOLIDAY: 48, "Interest Accrue": 0}),
    loan("HOLIDAYWHOLETERM", **{HOLIDAY: 120}),
    loan("REPAIDEARLY", **{"EMI amount": 6000.0}),
    loan("BELOWRETENTION", **{"Loan Amount": 50000.0, "EMI amount": 555.0}),
    loan("LARGE", **{"Loan Amount": 3.0e6, "EMI amount": 33300.0, "Premium": 90000.0}),
    loan("PARTYEAR", **{TERM: 5.5}),
    loan("ISSUED", 1),
    loan("NEXTMONTH", 0),
    loan("FUTURE", -4),
    loan("LASTMONTH", 119),
    loan("SHORT", 3, **{TERM: 1.0, "EMI amount": 17000.0}),
    loan("SHORTNEXTMONTH", 0, **{TERM: 1.0, "EMI amount": 17000.0}),
    loan("SHORTLEVEL", 3, **{TERM: 1.0, "Reducing SA": 0}),
    loan("NEWBORN", **{"Age at Policy Start": 0}),
    loan("OLDEST", **{"Age at Policy Start": 100}),
]


def calculator(folder: Path, basis: Path) -> pl.DataFrame:
    """The published columns, computed by the independent calculator."""
    tables = Basis.read(basis)
    frames = []
    for policy in Policy.read_all(folder / "policies.csv", VALUATION):
        both = project(policy, tables, MONTHS)
        data: dict[str, Any] = {
            "Policy_Number": [policy.number] * MONTHS,
            "Projection_Step": list(range(MONTHS)),
        }
        for suffix, values in both.items():
            for label, name in (
                ("deaths", "deaths"),
                ("lapses", "lapses"),
                ("lives_so_begin", "lives_begin"),
                ("lives_so_end", "lives_end"),
                ("maturities", "maturities"),
            ):
                data[f"DECREMENTS_{label}_{suffix}".upper()] = values[name]
        reserving, best = both["reserving"], both["BE"]
        for name in (
            *ITEMS,
            "discounted_cf_reserving",
            "discounted_cf_with_reins",
            "net_cf_with_reinsurance",
            "gross_reserve_pp",
            "net_reserve_pp",
        ):
            data[f"CASHFLOWS_{name}_RESERVING".upper()] = reserving[name]
        for name in ITEMS[:8]:
            data[f"CASHFLOWS_BE_{name}_BE".upper()] = best[name]
        # Income less outgo after reinsurance, from the first projection month.
        net = zip(
            best["net_cashflows"], best["reins_premiums"], best["reins_recoveries"], strict=True
        )
        after_cession = [recovered - outgo - ceded for outgo, ceded, recovered in net]
        data["CASHFLOWS_BE_NET_CF_BE"] = [0.0, *after_cession[1:]]
        data["CASHFLOWS_BE_RESERVES_BE"] = best["be_reserves"]
        insured = [0 < policy.duration + t <= policy.months for t in range(MONTHS)]
        data |= published_profit(best, tables.monthly_curves(MONTHS), tables.parameters, insured)
        for name in ("reins_sum_assured", "reins_premiums", "reins_recoveries"):
            data[f"CASHFLOWS_{name}_BE".upper()] = best[name]
        frames.append(pl.DataFrame(data))
    return pl.concat(frames)


def completed(
    folder: Path, rows: list[dict[str, Any]], shocks: Any, parameters: Mapping[str, float]
) -> Path:
    """Run a book and return its output folder."""
    path = generate(folder, CODE, 2, 209)
    pl.DataFrame(rows).write_csv(folder / "policies.csv")
    set_parameters(folder / "basis", CODE, parameters)
    cfg = json.loads(path.read_text())
    cfg.update({"Output_path": str(folder / "output"), "Output_seriatim_cf_flag": 1})
    path.write_text(json.dumps({**cfg, "Cases": shocks}))
    run(path)
    return folder / "output"


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    """One run of every boundary state with every shock."""
    folder = tmp_path_factory.mktemp("credit-life-states")
    return folder, completed(folder, STATES, cases(SHOCKS), {})


@pytest.mark.parametrize("case", ["Base", *SHOCKS])
def test_every_state_and_shock_on_both_bases(results, case):
    folder, output = results
    own = folder / f"calculator-{case}"
    basis = stressed_basis(folder / "basis", own / "basis", TABLES, SHOCKS.get(case, {}))
    agree(own, case_output(output, CODE, case), calculator(folder, basis))


def test_a_mortality_shock_leaves_the_prescribed_flat_rate(results):
    """Deaths under the flat rate stay the same; the reinsurer's rate still moves."""
    _, output = results
    base, shocked = (
        case_output(output, CODE, case).filter(pl.col("Policy_Number") == "FLAT")
        for case in ("Base", "mortality up")
    )
    for column in ("DECREMENTS_DEATHS_RESERVING", "DECREMENTS_DEATHS_BE"):
        assert base[column].sum() > 0 and base[column].equals(shocked[column])
    # 0.0021 a year is 1 - (1 - 0.0021) ** (1 / 12) a month, on one life.
    first = base.filter(pl.col("Projection_Step") == 1)["DECREMENTS_DEATHS_RESERVING"][0]
    assert first == pytest.approx(1 - (1 - 0.0021) ** (1 / 12), rel=1e-12)
    ceded = "CASHFLOWS_REINS_PREMIUMS_BE"
    assert shocked[ceded].sum() > base[ceded].sum() > 0


def test_other_parameter_values(tmp_path):
    values = {
        "Inflation": 0.04,
        "prudent_margin_lapse": 0.2,
        "prudent_margin_expense": 0.0,
        "prudent_margin_mortality": 0.3,  # the loading table carries the margin instead
        "Reinsurance Retention Limit abs": 20000.0,
        "Reinsurance Retention Limit proportion": 0.4,
        "Max term for which UPR to be held (months)": 66.0,
        "flat_mortality_be": 0.003,
        "flat_mortality_reserving": 0.004,
        "lapses_after_payment_term": 0.0,
        "renewal_premium_expense_after_payment_term": 0.0,
        "Tax Rate": 0.3,
        "profit_transfer_rate": 0.05,
    }
    output = completed(tmp_path, STATES, [], values)
    agree(tmp_path, case_output(output, CODE, "Base"), calculator(tmp_path, tmp_path / "basis"))


def test_initial_expense_between_two_bands_of_the_table(tmp_path):
    """The fixed amount rises with the loan: at 200,000 it is 85 + 0.0003 x 200,000 = 145."""
    path = generate(tmp_path, CODE, 2, 209)
    table = tmp_path / "basis" / "expenses_credit_life.csv"
    fixed = (pl.col("section") == "initial") & (pl.col("field") == "fixed")
    amount = pl.when(fixed).then(85 + 0.0003 * pl.col("index")).otherwise(pl.col("value"))
    pl.read_csv(table).with_columns(amount.alias("value")).write_csv(table)
    pl.DataFrame([loan("BAND", 0, **{"Reducing SA": 0})]).write_csv(tmp_path / "policies.csv")
    cfg = {**json.loads(path.read_text()), "Output_seriatim_cf_flag": 1}
    path.write_text(json.dumps(cfg))
    run(path)
    engine = case_output(Path(cfg["Output_path"]), CODE, "Base")
    # 4% of the premium of 5,000 and 0.015% of the loan come on top.
    paid = engine["CASHFLOWS_BE_INITIAL_EXPENSE_BE"].max()
    assert paid == pytest.approx(145 + 200 + 30, rel=1e-9)
    agree(tmp_path, engine, calculator(tmp_path, tmp_path / "basis"))


def test_shocks_limited_to_some_months_and_mass_lapse(tmp_path):
    """Months 13 to 24 are one policy year and one attained age for this loan."""
    row = loan("WINDOW", 24, **{"Age at Policy Start": 50, "Reducing SA": 0})
    mass = {"Name": "mass", "Shocks": {}, "Mass_Lapse": 0.4}
    output = completed(tmp_path, [row], [*WINDOW_CASES, mass], {})
    tables = {
        **TABLES,
        "mortality": tuple((name, pl.col("age") == 53) for name, _ in TABLES["mortality"]),
        "lapse": (("lapse_rates_credit_life", pl.col("year") == 4),),
        "interest": (("interest_rates", pl.col("year") == 2),),
    }

    def stressed(name: str, shocks: Any) -> pl.DataFrame:
        basis = stressed_basis(tmp_path / "basis", tmp_path / name / "basis", tables, shocks)
        if name == "mass":
            add_mass_lapse(basis, CODE, 0.4)
        return calculator(tmp_path, basis)

    golden = stressed(
        "decrements", {"mortality": {"Multiplicative": 1.5}, "lapse": {"Multiplicative": 1.5}}
    )
    for case in ("decrements in months 13 to 24", "decrements in two windows"):
        agree(tmp_path, case_output(output, CODE, case), golden)
    golden = stressed("interest", {"interest": {"Multiplicative": 1.5}})
    agree(tmp_path, case_output(output, CODE, "interest in months 13 to 24"), golden)
    agree(tmp_path, case_output(output, CODE, "mass"), stressed("mass", {}))
    base = stressed("base", {})
    changed = stressed("expenses", {"expense": {"Multiplicative": 1.5}})
    engine = case_output(output, CODE, "expenses in months 13 to 24")
    agree(tmp_path, engine, in_window(base, changed))
    months = (pl.col("Projection_Step") - WINDOW[0] + 1).clip(0, 12)
    renewal = [c for c in base.columns if "RENEWAL_EXPENSES" in c]
    assert renewal
    prices = base.select(
        "Policy_Number",
        "Projection_Step",
        *(pl.col(c) * (1.05 / 1.025) ** (months / 12) for c in renewal),
    )
    agree(tmp_path, case_output(output, CODE, "inflation in months 13 to 24"), prices)


def test_a_morbidity_shock_is_refused(tmp_path):
    path = generate(tmp_path, CODE, 2, 209)
    case = {"Name": "sick", "Shocks": {"morbidity": {"Multiplicative": 1.1}}}
    path.write_text(json.dumps({**json.loads(path.read_text()), "Cases": [case]}))
    with pytest.raises(ConfigError, match="morbidity is not used by this run"):
        check(path)
