"""Independent cases for the options, states and shocks of the accidental death, critical
illness and disability riders. `tests/reference_cases/coverage.json` says which case proves
which option."""

import json
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from reference_cases.stressed import (
    EVERY,
    HALVES,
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

from avk.api import run
from avk.demo.generate import generate
from avk.runtime.errors import ConfigError

from .oracle import Basis, Policy, project

VALUATION = date(2025, 12, 31)
MONTHS = 31 * 12
MODAL = {1: 1.0, 2: 0.51, 3: 0.345, 4: 0.2575, 6: 0.174, 12: 0.0875}
EVENT = {
    "ACCIDENTAL_DEATH_RIDER": (1, "adb", "adb_benefit"),
    "CRITICAL_ILLNESS_RIDER": (2, "critical_illness", "ci_benefit"),
    "DISABILITY_RIDER": (3, "disability", "tpd_benefit"),
}
SHOCKS = {
    **UP_AND_DOWN,
    **OTHERS,
    "morbidity up": {"morbidity": {"Multiplicative": 1.2}},
    "morbidity down": {"morbidity": {"Multiplicative": 0.8}},
    "morbidity added": {"morbidity": {"Additive": 0.3}},
}
FIXED = pl.col("field").is_in(["fixed", "fixed_expenses"])
SHARES = pl.col("field").is_in(["of_prem", "of_sa", "claim_expenses"])


def tables(code: str) -> dict[str, tuple[tuple[str, pl.Expr], ...]]:
    """The rows each shock moves. The reinsurer charges for the rider's event, so its rate
    moves with illness and not with death."""
    return {
        "mortality": (("mortality", EVERY),),
        "morbidity": (("morbidity", EVERY), ("reinsurance_morbidity", EVERY)),
        "lapse": (("lapse_rates_term", EVERY),),
        "expense": (("expenses_rider", FIXED | SHARES),),
        "expense added": (("expenses_rider", FIXED),),
        "inflation": (parameter(code, "Inflation"),),
        "interest": (("interest_rates", EVERY),),
    }


def rider(name: str, duration: int = 25, **values: Any) -> dict[str, Any]:
    """Cover of 150,000 for 20 years, paid for 15, on a base policy of 2,000 a year."""
    month = VALUATION.year * 12 + VALUATION.month - duration
    return {
        "Policy Number": name,
        "Policy Start Date": f"{month // 12:04d}-{month % 12 + 1:02d}-01",
        "Policy Term (Years)": 20,
        "Premium Payment Term": 15,
        "Age at Policy Start": 40,
        "Sum Assured": 150000.0,
        "Premium Amount": 900.0,
        "Premium Frequency": 1,
        "Distribution Channel": 0,
        "Gender": "M",
        "Smoking Status": "NS",
        "Policy Status": 1,
        "IFRS_Profitability": "other",
        "Rider Premium": 900.0,
        "Base Premium": 2000.0,
        **values,
    }


PAID, TERM, AGE = "Premium Payment Term", "Policy Term (Years)", "Age at Policy Start"
STATES = [
    *(rider(f"FREQUENCY{f}", 29, **{"Premium Frequency": f}) for f in MODAL),
    rider("FEMALE", **{"Gender": "F"}),
    rider("SMOKER", **{"Smoking Status": "S"}),
    rider("CHANNEL1", **{"Distribution Channel": 1}),
    rider("PAIDWHOLETERM", **{PAID: 20}),
    rider("SINGLE", 5, **{PAID: 1}),
    rider("PAIDUP", 100, **{PAID: 5}),
    rider("LASTPREMIUM", 168),
    rider("NOBASEPREMIUM", **{"Base Premium": 0.0}),
    rider("LARGEBASEPREMIUM", **{"Base Premium": 60000.0}),
    rider("BELOWRETENTION", **{"Sum Assured": 40000.0}),
    rider("LARGE", **{"Sum Assured": 5.0e6}),
    rider("ISSUED", 1),
    rider("NEXTMONTH", 0),
    rider("FUTURE", -4),
    rider("LASTMONTH", 239),
    rider("NEWBORN", **{AGE: 0}),
    rider("OLDEST", **{AGE: 90}),
]


def calculator(code: str, folder: Path, basis: Path) -> pl.DataFrame:
    """The published columns, computed by the independent calculator."""
    _, event, benefit = EVENT[code]
    rates = Basis.read(basis, code)
    frames = []
    for policy in Policy.read_all(folder / "policies.csv", VALUATION):
        both = project(policy, rates, MONTHS)
        data: dict[str, Any] = {
            "Policy_Number": [policy.number] * MONTHS,
            "Projection_Step": list(range(MONTHS)),
        }
        flows = {
            name: name
            for name in (
                "premiums",
                "commissions",
                "initial_expense",
                "renewal_expenses",
                "claim_expenses",
                "interest_on_cashflows",
            )
        }
        flows[benefit] = "lump_sum"
        states = {
            "lives_so_begin": "lives_begin",
            "deaths": "deaths",
            event: "event",
            "lapses": "lapses",
            "maturities": "maturities",
            "lives_so_end": "lives_end",
        }
        if code != "ACCIDENTAL_DEATH_RIDER":
            flows["wop_benefit"] = "waiver"
            states[f"cumulative_{event}"] = "cumulative_claims"
            states[f"deaths_out_of_{event}"] = "stock_deaths"
            states[f"net_cumulative_{event}"] = "stock"
        ceded = ("reins_sum_assured", "reins_premiums", "reins_recoveries")
        for suffix, values in both.items():
            for label, name in states.items():
                data[f"DECREMENTS_{label}_{suffix}".upper()] = values[name]
            for name in ceded:
                data[f"CASHFLOWS_{name}_{suffix}".upper()] = values[name]
            prefix = "CASHFLOWS_" if suffix == "reserving" else "CASHFLOWS_BE_"
            for label, name in flows.items():
                data[f"{prefix}{label}_{suffix}".upper()] = values[name]
        for name in (
            "surrender_benefits",
            "net_cashflows",
            "discounted_cf_reserving",
            "discounted_cf_with_reins",
            "net_cf_with_reinsurance",
            "gross_reserve_pp",
            "net_reserve_pp",
            "upr",
        ):
            data[f"CASHFLOWS_{name}_RESERVING".upper()] = both["reserving"][name]
        best = both["BE"]
        net = zip(
            best["net_cashflows"], best["reins_premiums"], best["reins_recoveries"], strict=True
        )
        after_cession = [recovered - outgo - ceded for outgo, ceded, recovered in net]
        data["CASHFLOWS_BE_NET_CF_BE"] = [0.0, *after_cession[1:]]
        data["CASHFLOWS_BE_RESERVES_BE"] = best["be_reserves"]
        curves = rates.monthly_curves(MONTHS)
        data |= published_profit(best, curves, rates.parameters, [True] * MONTHS)
        frames.append(pl.DataFrame(data))
    return pl.concat(frames)


def completed(
    folder: Path,
    code: str,
    rows: list[dict[str, Any]],
    shocks: Any,
    parameters: Mapping[str, float],
) -> Path:
    """Run a book and return its output folder. The invented basis has no factor for
    payments three or six times a year, so the test gives its own for every frequency."""
    path = generate(folder, code, 2, 209)
    book = [{**row, "Rider Option": EVENT[code][0]} for row in rows]
    pl.DataFrame(book).write_csv(folder / "policies.csv")
    factors = folder / "basis" / "premium_frequency_factors.csv"
    known = pl.read_csv(factors)
    own = [{"frequency": f, "field": code.lower(), "value": v} for f, v in MODAL.items()]
    others = known.filter(pl.col("field") != code.lower())
    pl.concat([others, pl.DataFrame(own, schema=known.schema)]).write_csv(factors)
    set_parameters(folder / "basis", code, parameters)
    cfg = json.loads(path.read_text())
    cfg.update({"Output_path": str(folder / "output"), "Output_seriatim_cf_flag": 1})
    path.write_text(json.dumps({**cfg, "Cases": shocks}))
    run(path)
    return folder / "output"


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    """For each rider, one run of every boundary state with every shock."""
    made: dict[str, tuple[Path, Path]] = {}

    def get(code: str) -> tuple[Path, Path]:
        if code not in made:
            folder = tmp_path_factory.mktemp(code.lower())
            made[code] = folder, completed(folder, code, STATES, cases(SHOCKS), {})
        return made[code]

    return get


@pytest.mark.parametrize("code", EVENT)
@pytest.mark.parametrize("case", ["Base", *SHOCKS])
def test_every_state_and_shock_on_both_bases(results, code, case):
    folder, output = results(code)
    own = folder / f"calculator-{case}"
    basis = stressed_basis(folder / "basis", own / "basis", tables(code), SHOCKS.get(case, {}))
    agree(own, case_output(output, code, case), calculator(code, folder, basis))


@pytest.mark.parametrize("code", ["CRITICAL_ILLNESS_RIDER", "DISABILITY_RIDER"])
def test_the_waiver_starts_a_month_after_the_event_and_stops_with_the_premiums(results, code):
    """By hand, monthly premiums: the month's waiver is the base instalment, 2,000 x 0.0875,
    for each claimant alive at the end of the month before."""
    _, output = results(code)
    _, event, _ = EVENT[code]
    frame = case_output(output, code, "Base").filter(pl.col("Policy_Number") == "FREQUENCY12")
    frame = frame.sort("Projection_Step")
    waiver = frame["CASHFLOWS_BE_WOP_BENEFIT_BE"]
    claimants = frame[f"DECREMENTS_NET_CUMULATIVE_{event}_BE".upper()]
    assert waiver[1] == 0.0 and claimants[1] > 0
    assert waiver[2] == pytest.approx(175.0 * claimants[1], rel=1e-12)
    # The valuation month is policy month 29 and premiums stop after month 180.
    last = 180 - 29
    assert waiver[last] == pytest.approx(175.0 * claimants[last - 1], rel=1e-12)
    assert waiver[last + 1 :].sum() == 0.0 and claimants[last + 1] > 0
    # Nobody returns to the active group: the lives only fall.
    lives = frame["DECREMENTS_LIVES_SO_END_BE"]
    assert (lives.diff().drop_nulls() <= 0).all()


@pytest.mark.parametrize("code", EVENT)
def test_other_parameter_values(tmp_path, code):
    values = {
        "Inflation": 0.04,
        "prudent_margin_mortality": 0.3,
        "prudent_margin_morbidity": -0.2,
        "prudent_margin_lapse": 0.2,
        "prudent_margin_expense": 0.0,
        "Reinsurance Retention Limit abs": 20000.0,
        "Reinsurance Retention Limit proportion": 0.4,
        "Qx Mortality Proportion": 0.7,
        "Int rate to calculate PV of WOP": 0.02,
        "lapses_after_payment_term": 1.0,
        "renewal_premium_expense_after_payment_term": 1.0,
        "Tax Rate": 0.3,
        "profit_transfer_rate": 0.05,
    }
    output = completed(tmp_path, code, STATES, [], values)
    golden = calculator(code, tmp_path, tmp_path / "basis")
    agree(tmp_path, case_output(output, code, "Base"), golden)


@pytest.mark.parametrize("code", EVENT)
def test_shocks_limited_to_some_months_and_mass_lapse(tmp_path, code):
    """Months 13 to 24 are one policy year and one attained age for this policy."""
    row = rider("WINDOW", 24, **{AGE: 50, "Premium Frequency": 12})
    whole = {"Multiplicative": 1.5, "Start_Month": 13, "End_Month": 24}
    extra = [
        {"Name": "illness in months 13 to 24", "Shocks": {"morbidity": whole}},
        {"Name": "illness in two windows", "Shocks": {"morbidity": HALVES}},
        {"Name": "mass", "Shocks": {}, "Mass_Lapse": 0.4},
    ]
    output = completed(tmp_path, code, [row], [*WINDOW_CASES, *extra], {})
    every = tables(code)
    moved = {
        **every,
        "mortality": (("mortality", pl.col("age") == 53),),
        "morbidity": tuple((name, pl.col("age") == 53) for name, _ in every["morbidity"]),
        "lapse": (("lapse_rates_term", pl.col("year") == 4),),
        "interest": (("interest_rates", pl.col("year") == 2),),
    }

    def stressed(name: str, *risks: str) -> pl.DataFrame:
        shocks = {risk: {"Multiplicative": 1.5} for risk in risks}
        basis = stressed_basis(tmp_path / "basis", tmp_path / name / "basis", moved, shocks)
        if name == "mass":
            add_mass_lapse(basis, code, 0.4)
        return calculator(code, tmp_path, basis)

    expected = {
        "decrements in months 13 to 24": (golden := stressed("exits", "mortality", "lapse")),
        "decrements in two windows": golden,
        "illness in months 13 to 24": (ill := stressed("illness", "morbidity")),
        "illness in two windows": ill,
        "interest in months 13 to 24": stressed("interest", "interest"),
        "mass": stressed("mass"),
        "expenses in months 13 to 24": in_window(
            base := stressed("base"), stressed("expenses", "expense")
        ),
    }
    months = (pl.col("Projection_Step") - WINDOW[0] + 1).clip(0, 12)
    renewal = [c for c in base.columns if "RENEWAL_EXPENSES" in c]
    assert renewal
    expected["inflation in months 13 to 24"] = base.select(
        "Policy_Number",
        "Projection_Step",
        *(pl.col(c) * (1.05 / 1.025) ** (months / 12) for c in renewal),
    )
    for case, figures in expected.items():
        agree(tmp_path, case_output(output, code, case), figures)


@pytest.mark.parametrize("code", EVENT)
def test_an_event_rate_above_one_after_the_margin_is_refused(tmp_path, code):
    """The shock takes the yearly rate to 1, and the reserving margin takes it to 1.15."""
    shock = {"morbidity": {"Additive": 1.0}}
    with pytest.raises(ConfigError, match=r"morbidity probability exceeds 1 .*largest 1\.15 "):
        completed(tmp_path, code, [rider("CERTAIN")], cases({"certain": shock}), {})


def test_initial_expense_between_two_bands_of_the_table(tmp_path):
    """The table's fixed amount rises by 0.0003 for each unit of cover."""
    code = "ACCIDENTAL_DEATH_RIDER"
    path = generate(tmp_path, code, 2, 209)
    table = tmp_path / "basis" / "expenses_rider.csv"
    fixed = (pl.col("section") == "initial") & (pl.col("field") == "fixed")
    amount = pl.when(fixed).then(50 + 0.0003 * pl.col("index")).otherwise(pl.col("value"))
    pl.read_csv(table).with_columns(amount.alias("value")).write_csv(table)
    pl.DataFrame([{**rider("BAND", 0), "Rider Option": 1}]).write_csv(tmp_path / "policies.csv")
    cfg = {**json.loads(path.read_text()), "Output_seriatim_cf_flag": 1}
    path.write_text(json.dumps(cfg))
    run(path)
    engine = case_output(Path(cfg["Output_path"]), code, "Base")
    # 50 + 45 for the cover of 150,000, before the shares of premium and cover.
    assert engine["CASHFLOWS_BE_INITIAL_EXPENSE_BE"].max() > 95
    agree(tmp_path, engine, calculator(code, tmp_path, tmp_path / "basis"))
