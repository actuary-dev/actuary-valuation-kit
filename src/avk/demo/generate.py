"""Seeded vectorized demo books and reproducible, explicitly invented basis tables."""

import argparse
from collections.abc import Callable
from datetime import date
from functools import partial
from importlib.resources import files
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import yaml  # type: ignore[import-untyped]

from avk.demo import (
    deferred_annuity,
    immediate_annuity,
    participating,
    participating_book,
    savings,
    unit_linked,
    unit_linked_book,
    universal_life,
    us_annuity,
    us_life,
    us_universal_life,
)
from avk.demo.common import (
    CURRENCY,
    MORTALITY_BY_SEX,
    Locations,
    Put,
    Rows,
    channel_rows,
    curve_rows,
    expense_rows,
    parameter_rows,
    save,
    step,
    streams,
    valuation_config,
)
from avk.demo.mortality import base_mortality
from avk.products.immediate_annuity.bindings import CODE as ANNUITY_CODE
from avk.products.participating.bindings import CODE as PAR_CODE
from avk.products.savings.bindings import DEFERRED as DEFERRED_CODE
from avk.products.savings.bindings import ENDOWMENT as SAVINGS_CODE
from avk.products.unit_linked.bindings import CODE as UL_CODE
from avk.products.universal_life.bindings import CODE as UNIVERSAL_LIFE_CODE
from avk.products.us_annuity.bindings import FIXED, INCOME
from avk.products.us_life.bindings import LEVEL_TERM, WHOLE_LIFE
from avk.runtime.errors import ConfigError

PRODUCTS = (
    "TERM",
    "ACCIDENTAL_DEATH_RIDER",
    "CRITICAL_ILLNESS_RIDER",
    "DISABILITY_RIDER",
    "CREDIT_LIFE",
)
POLICY_TABLES = (
    "policies_term",
    "policies_accidental_death",
    "policies_critical_illness",
    "policies_disability",
    "policies_credit_life",
)
HORIZON = 31
PARAMETERS = {
    "Inflation": 0.025,
    "Tax Rate": 0.20,
    "profit_transfer_rate": 0.015,
    "prudent_margin_mortality": 0.12,
    "prudent_margin_morbidity": 0.15,
    "prudent_margin_lapse": -0.10,
    "prudent_margin_expense": 0.10,
    "reserve_capital_factor": 0.035,
    "sum_at_risk_capital_factor": 0.002,
    "reserve_reinsurance_credit_floor": 0.5,
    "sum_at_risk_reinsurance_credit_floor": 0.5,
    "target_capital_ratio": 1.5,
    "Reinsurance Retention Limit abs": 60000.0,
    "Reinsurance Retention Limit proportion": 0.75,
    "Reserving Method": 1.0,
    "Use Male Mortality for Female": 0.0,
    "Setback in years": 0.0,
    "Operational Risk Charge - Earned Premium": 0.03,
    "Operational risk charge - Technical provisions": 0.004,
    "Cost of Capital Charge": 0.055,
    "Minimum SA Multiplier": 1.0,
    "Capital Expense Multiplier": 1.1,
    "Capital Expense Inflation Addition": 0.01,
    "Mass Lapse Stress Factor": 0.4,
    "Catastrophe Risk Factor": 0.0015,
    "Diversification Floor Factor": 0.0,
    "IFRS17 Multiplier Renewal Expenses": 1.0,
    "IFRS17 Addition Renewal Expenses": 0.0,
    "IFRS 17 RA Ratio": 0.08,
    "IFRS 17 RI RA Ratio": -0.05,
    "IFRS 17 stress expense": 1.1,
    "IFRS 17 stress inflation": 0.0,
    "IFRS17 Multiplier Initial Commission": 1.0,
    "ifrs_initial_expense_multiplier": 1.0,
    "Qx Mortality Proportion": 1.0,
    "Int rate to calculate PV of WOP": 0.04,
    "Max term for which UPR to be held (months)": 12.0,
    "flat_mortality_be": 0.0018,
    "flat_mortality_reserving": 0.0021,
}


# Invented annual rates of channel 0 by the policy year they start in; channel 1 adds 0.5%.
LAPSES = {1: 0.065, 2: 0.045, 4: 0.025}
COMMISSION = {1: 0.10, 2: 0.025}
CURVES = {
    "interest_rates": {"roi": 0.04, "vroi": 0.032, "reference_forward_rates": 0.038},
    "ifrs17_interest_rates": {
        "if17_current_roi": 0.037,
        "if17_locked_in_rate": 0.035,
        "if17_reference_forward_rates": 0.038,
    },
}


def _expenses(put: Put, family: str, scale: float) -> None:
    initial = {"of_prem": 0.04, "fixed": 85.0 * scale, "of_sa": 0.00015}
    renewal = {"fixed_expenses": 24.0 * scale, "claim_expenses": 0.0075, "of_prem": 0.015}
    put(f"expenses_{family}", expense_rows(500000.0, initial, renewal), "expenses")
    if family != "credit_life":
        put(f"ifrs17_initial_expenses_{family}", expense_rows(500000.0, initial, {}), "expenses")
    schedule = [
        {"section": "schedule", "index": float(y), "field": field, "value": value}
        for y in range(1, 33)
        for field, value in renewal.items()
    ]
    put(f"ifrs17_renewal_expenses_{family}", schedule, "expenses")


def basis(folder: Path, *, interest_years: int = HORIZON + 1) -> Locations:
    """Write small tables from formulas specified in demo/README.md."""
    folder.mkdir(parents=True, exist_ok=True)
    locations: Locations = {}

    def put(name: str, rows: Rows, fmt: str) -> None:
        path = folder / f"{name}.csv"
        pl.DataFrame(rows).write_csv(path)
        locations[name] = {"Path": str(path), "Format": f"avk_{fmt}_v1"}

    mortality = [
        {"age": age, "field": field, "value": base_mortality(age) * sex}
        for age in range(121)
        for field, sex in MORTALITY_BY_SEX
    ]
    for name in ("mortality", "reinsurance_mortality", "reinsurance_mortality_credit_life"):
        put(name, mortality, "mortality")
    morbidity = [
        {
            "age": age,
            "field": f"{risk}_{sex}",
            "value": min(0.4, base * np.exp(slope * (age - 35))) * factor,
        }
        for age in range(121)
        for risk, base, slope in (
            ("accidental_death", 0.00028, 0.008),
            ("critical_illness", 0.0011, 0.045),
            ("disability_rider", 0.00065, 0.035),
        )
        for sex, factor in (("male", 1.0), ("female", 0.9))
    ]
    for name in ("morbidity", "reinsurance_morbidity"):
        put(name, morbidity, "morbidity")
    put(
        "mortality_loadings_credit_life",
        [
            {"age": age, "field": f"{b}_{s}", "value": v}
            for age in range(121)
            for b in ("re", "be")
            for s, v in (("m_ns", 1.0), ("m_s", 1.3), ("f_ns", 0.82), ("f_s", 1.066))
        ],
        "mortality",
    )
    bands = [
        {"lower": 0.0, "upper": 1.0e12, "smoker": smoker, "value": value}
        for smoker, value in ((0, 1.0), (1, 1.3))
    ]
    for name in ("mortality_loadings_term", "reinsurance_mortality_loadings_term"):
        put(name, bands, "bands")
    lapses = channel_rows(32, lambda y, c: step(LAPSES, y) + 0.005 * c)
    commissions = channel_rows(32, lambda y, c: step(COMMISSION, y) + 0.005 * c)
    for family in ("term", "credit_life"):
        put(f"lapse_rates_{family}", lapses, "lapse")
        put(f"commissions_{family}", commissions, "commission")
    for family in ("term", "rider", "credit_life"):
        _expenses(put, family, 0.4 if family == "rider" else 1.0)
    for name, curves in CURVES.items():
        put(name, curve_rows(interest_years, curves), "curves")
    frequencies = [
        {"frequency": freq, "field": product.lower(), "value": 1.0 / freq}
        for freq in (1, 2, 4, 12)
        for product in PRODUCTS
    ]
    put("premium_frequency_factors", frequencies, "frequencies")
    parameters = []
    for product in PRODUCTS:
        after = float(product == "CREDIT_LIFE")
        own = {
            "lapses_after_payment_term": after,
            "renewal_premium_expense_after_payment_term": after,
        }
        parameters += parameter_rows(product, PARAMETERS | own)
    parameters += parameter_rows(UL_CODE, unit_linked.PARAMETERS)
    parameters += parameter_rows(PAR_CODE, participating.PARAMETERS)
    put("product_parameters", parameters, "parameters")
    unit_linked.ul_basis(put, mortality)
    participating.par_basis(put, years=max(participating.YEARS, interest_years))
    pl.DataFrame(
        [
            {"cohort": str(cohort), "month": f"{y}-{m:02}", "value": (1.035 ** (1.0 / 12)) - 1}
            for cohort in (2023, 2024, 2025, 2026)
            for y in range(2023, 2058)
            for m in range(1, 13)
        ]
    ).write_csv(folder / "locked.csv")
    locations["locked"] = {"Path": str(folder / "locked.csv"), "Format": "avk_curves_v1"}
    return locations


def book(product: str, count: int, seed: int) -> pl.DataFrame:
    """Prefix-stable independent random streams, with no loop over policies."""
    if product not in PRODUCTS or count <= 0:
        raise ValueError("require a supported product and positive policy count")
    rng = streams(count, seed, PRODUCTS.index(product), 8)
    ages = rng[0].integers(24, 57, count)
    terms = (
        rng[1].integers(5, 21, count)
        if product == "CREDIT_LIFE"
        else rng[1].integers(10, 31, count)
    )
    pay_choice = np.arange(count) % 4
    pay_terms = np.where(
        pay_choice == 0, terms, np.minimum(terms, np.take([0, 5, 10, 20], pay_choice))
    )
    sa = rng[2].choice([80000.0, 140000.0, 240000.0], count)
    gender = rng[3].choice(["M", "F"], count)
    smoker = rng[4].choice(["NS", "S"], count, p=[0.8, 0.2])
    channel = rng[5].integers(0, 2, count)
    starts = rng[6].choice(
        ["2023-03-01", "2024-09-01", "2025-02-01", "2025-10-01", "2026-02-01"], count
    )
    # Two intentional premium levels provide profitable and onerous examples.
    cheap = rng[7].random(count) < 0.2
    rates = {
        "TERM": 0.006,
        "ACCIDENTAL_DEATH_RIDER": 0.0015,
        "CRITICAL_ILLNESS_RIDER": 0.004,
        "DISABILITY_RIDER": 0.003,
    }
    ids = np.char.add("DEMO", np.arange(count).astype(str))
    if product == "CREDIT_LIFE":
        loan_rate = 0.06
        monthly = loan_rate / 12
        emi = sa * monthly / (1 - (1 + monthly) ** (-terms * 12))
        return pl.DataFrame(
            {
                "Policy ID": ids,
                "Policy start date": starts,
                "Age at Policy Start": ages,
                "Policy Term (Years)": terms,
                "Loan Amount": sa,
                "EMI amount": emi,
                "Premium": sa * terms * np.where(cheap, 0.0002, 0.003),
                "Interest Rate": loan_rate,
                "Mode": 1,
                "Moratorium Period (months)": 0,
                "Interest Accrue": 0,
                "Reducing SA": 1,
                "Mortality Table Loading Flag": 0,
                "Distribution Channel": channel,
                "Gender": gender,
                "Smoker": smoker,
                "IFRS_Profitability": np.where(cheap, "onerous", "other"),
            }
        )
    premium = sa * rates[product] * terms / pay_terms * np.where(cheap, 0.12, 1.0)
    data = {
        "Policy Number": ids,
        "Policy Start Date": starts,
        "Policy Term (Years)": terms,
        "Premium Payment Term": pay_terms,
        "Age at Policy Start": ages,
        "Sum Assured": sa,
        "Premium Amount": premium,
        "Premium Frequency": 1,
        "Distribution Channel": channel,
        "Gender": gender,
        "Smoking Status": smoker,
        "Policy Status": 1,
        "IFRS_Profitability": np.where(cheap, "onerous", "other"),
    }
    if product.endswith("_RIDER"):
        data.update(
            {
                "Rider Premium": premium,
                "Base Premium": sa * 0.008,
                "Rider Option": PRODUCTS.index(product),
            }
        )
    return pl.DataFrame(data)


def stress(folder: Path, product: str) -> dict[str, Any]:
    # Convert the packaged stress preset, retaining its values and article citations.
    name = "solvency_ii_riders.yaml" if product.endswith("_RIDER") else "solvency_ii_life.yaml"
    preset = files("avk.presets").joinpath(name)
    values = yaml.safe_load(preset.read_text(encoding="utf-8"))
    rows = []
    for case in values["Cases"]:
        if "Factor" in case:
            shocks = {"none": {"Factor": case["Factor"]}}
        else:
            shocks = case["Shocks"]
        for target, windows in shocks.items():
            for shock in windows if isinstance(windows, list) else [windows]:
                end = shock.get("End_Month", 0)
                rows.append(
                    {
                        "risk": case["Risk"],
                        "target": target,
                        "method": "mass_lapse" if "Factor" in case else "revaluation",
                        "additive": shock.get("Additive", 0.0),
                        "multiplier": shock.get("Multiplicative", 1.0),
                        "start_month": shock.get("Start_Month", 0),
                        "end_month": HORIZON * 12 - 1 if end == "last" else end,
                        "maximum_decrease": shock.get("Maximum_Decrease", 1.0),
                        "factor": shock.get("Factor", 0.0),
                    }
                )
    pl.DataFrame(rows).write_csv(folder / "stresses.csv")
    pl.DataFrame(
        [
            {"risk": a, "other": b, "value": float(value)}
            for a, row in values["Correlation"].items()
            for b, value in row.items()
        ]
    ).write_csv(folder / "correlations.csv")
    (folder / "stress-source.yaml").write_text(preset.read_text(encoding="utf-8"))
    return {
        "Cases": {"CSV": str(folder / "stresses.csv"), "Format": "avk_stresses_v1"},
        "Correlation": {
            "CSV": str(folder / "correlations.csv"),
            "Format": "avk_correlations_v1",
        },
        "Settings": values["Settings"],
    }


def _term_and_riders(
    folder: Path, count: int, seed: int, locations: Locations, horizon: int, *, product: str
) -> Path:
    policies = book(product, count, seed).with_columns(CURRENCY)
    policies.write_csv(folder / "policies.csv")
    start = "Policy start date" if product == "CREDIT_LIFE" else "Policy Start Date"
    policies.filter(pl.col(start) <= "2025-12-31").write_csv(folder / "opening_policies.csv")
    term = pl.col("Policy Term (Years)")
    issue = pl.col(start).str.to_date()
    maturity = issue.dt.offset_by((term * 12).cast(pl.String) + "mo")
    policies.filter(maturity >= date(2026, 6, 30)).write_csv(folder / "closing_policies.csv")
    policy_table = POLICY_TABLES[PRODUCTS.index(product)]
    pl.DataFrame(
        [
            {
                "product": product,
                "portfolio": product,
                "cohort": str(cohort),
                "profitability": bucket,
                "csm": 0.0 if bucket == "onerous" else 60000.0,
                "loss_component": 15000.0 if bucket == "onerous" else 0.0,
                "ri_csm": 0.0,
                "loss_recovery_component": 0.0,
            }
            for cohort in (2023, 2024, 2025)
            for bucket in ("onerous", "other")
            if policies.filter(
                (pl.col(start).str.starts_with(str(cohort)))
                & (pl.col("IFRS_Profitability") == bucket)
            ).height
        ]
    ).write_csv(folder / "balances.csv")
    balances = {"Path": str(folder / "balances.csv"), "Format": "avk_opening_v1"}
    # The policies are listed before the opening balances in every run file.
    locations = {
        **locations,
        policy_table: {"Path": str(folder / "policies.csv")},
        "opening_balances": balances,
    }
    config = valuation_config(folder, product, horizon, locations)
    cases = [{"Name": "mortality increase", "Shocks": {"mortality": {"Multiplicative": 1.15}}}]
    save(folder, "cases", config, Cases=cases)
    save(folder, "capital", config, Run_Type="StressCapital", Stress_Set=stress(folder, product))
    ifrs = {
        "Reporting_Months": 6,
        "Locked_In_Curves": "locked",
        "Current_Curve": "ifrs_current",
        "Profitability_Field": "IFRS_Profitability",
        "RA_Method": "ratio",
        "RA_Ratio": 0.08,
        "RI_RA_Ratio": -0.05,
    }
    save(folder, "measurement", config, Run_Type="IFRS17", IFRS17=ifrs)
    opening = {
        "Valuation_Date": "2025-12-31",
        "Policy_Data": {policy_table: str(folder / "opening_policies.csv")},
    }
    closing = {policy_table: {"Path": str(folder / "closing_policies.csv")}}
    roll_forward = {"Opening": opening, "Opening_Balances": "opening_balances"}
    save(
        folder,
        "rollforward",
        config,
        Valuation_Date="2026-06-30",
        Run_Type="IFRS17",
        Inputs={"Replace": locations | closing},
        IFRS17={**ifrs, "Roll_Forward": roll_forward},
    )
    return save(folder, "valuation", config)


# Each product's generator and projection years; the interest curves run one year longer.
GENERATORS: dict[str, tuple[Callable[..., Path], int]] = {
    **{product: (partial(_term_and_riders, product=product), HORIZON) for product in PRODUCTS},
    UL_CODE: (unit_linked_book.generate_ul, HORIZON),
    PAR_CODE: (participating_book.generate_par, HORIZON),
    ANNUITY_CODE: (immediate_annuity.generate_annuity, immediate_annuity.HORIZON),
    SAVINGS_CODE: (savings.generate_endowment, HORIZON),
    DEFERRED_CODE: (deferred_annuity.generate_deferred, deferred_annuity.HORIZON),
    UNIVERSAL_LIFE_CODE: (universal_life.generate_universal_life, HORIZON),
    LEVEL_TERM: (us_life.generate_level_term, us_life.TERM_HORIZON),
    us_universal_life.CODE: (us_universal_life.generate, us_universal_life.HORIZON),
    WHOLE_LIFE: (us_life.generate_whole_life, us_life.WHOLE_LIFE_HORIZON),
    FIXED: (us_annuity.generate_fixed_annuity, us_annuity.FIXED_HORIZON),
    INCOME: (us_annuity.generate_income_annuity, us_annuity.INCOME_HORIZON),
}


def generate(folder: Path, product: str, count: int, seed: int, *, features: bool = False) -> Path:
    """Generate inputs/configs; output paths always belong to the caller's folder."""
    folder = folder.resolve()
    if features and product != UL_CODE:
        raise ConfigError("--features requires --product UNIT_LINKED")
    if product not in GENERATORS:
        raise ValueError("require a supported product and positive policy count")
    write, horizon = GENERATORS[product]
    if features:
        write, horizon = partial(write, features=True), horizon + 4
    # The unit-linked and participating tables are listed only in their own run files.
    others = {
        name
        for code, tables in ((UL_CODE, unit_linked.TABLES), (PAR_CODE, participating.TABLES))
        if code != product
        for name in tables
    }
    located = basis(folder / "basis", interest_years=horizon + 1)
    locations = {name: place for name, place in located.items() if name not in others}
    return write(folder, count, seed, locations, horizon)


def _positive_count(raw: str) -> int:
    count = int(raw)
    if count <= 0:
        raise argparse.ArgumentTypeError("policy count must be positive")
    return count


def add_generate_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("folder", type=Path)
    parser.add_argument(
        "--product",
        required=True,
        choices=tuple(GENERATORS),
    )
    parser.add_argument("--count", type=_positive_count, default=10000)
    parser.add_argument("--seed", type=int, default=209)
    parser.add_argument(
        "--features",
        action="store_true",
        help="Use UNIT_LINKED funding, settlement and pension variants",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    add_generate_arguments(parser)
    args = parser.parse_args()
    print(generate(args.folder, args.product, args.count, args.seed, features=args.features))


if __name__ == "__main__":
    main()
