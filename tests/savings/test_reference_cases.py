"""Independent cases for the options, states and shocks of the endowment and the deferred
annuity. `tests/reference_cases/coverage.json` says which case proves which option."""

import json
from pathlib import Path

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

from avk.api import run
from avk.demo.generate import generate

from . import test_deferred as deferred
from . import test_endowment as endowment
from .oracle import Policy as EndowmentPolicy

Shocks = dict[str, dict[str, dict[str, float]]]
SHOCKS: Shocks = {**UP_AND_DOWN, **OTHERS}
FIXED = pl.col("field").is_in(["fixed", "fixed_expenses"])
SHARES = pl.col("field").is_in(["of_prem", "of_sa", "claim_expenses"])
TABLES = {
    "NONPAR_SAVINGS": {
        "mortality": (("mortality", EVERY),),
        "lapse": (("surrender_rates_nonpar_savings", EVERY),),
        "expense": (("expenses_nonpar_savings", FIXED | SHARES),),
        "expense added": (("expenses_nonpar_savings", FIXED),),
        "inflation": (parameter("NONPAR_SAVINGS", "Inflation"),),
        "interest": (("interest_rates", EVERY),),
    },
    "DEFERRED_ANNUITY": {
        "mortality": (("annuitant_mortality", EVERY),),
        "lapse": (("surrender_rates_deferred_annuity", EVERY),),
        "expense": (
            parameter(
                "DEFERRED_ANNUITY", "expense_per_payment", "initial_expense", "deferral_expense"
            ),
        ),
        "inflation": (parameter("DEFERRED_ANNUITY", "Inflation"),),
        "interest": (("interest_rates", EVERY),),
    },
}


MODAL = {1: 1.0, 2: 0.51, 3: 0.345, 4: 0.2575, 6: 0.174, 12: 0.0875}


def paid(duration: int, years: int, frequency: int, premium: float) -> float:
    """The instalments due by the valuation date, the first one in the month of issue."""
    due = -(-min(duration, years * 12) * frequency // 12)
    return due * premium * MODAL[frequency]


def endowments() -> list[dict[str, object]]:
    """One policy per accepted value and boundary state."""

    def row(name: str, duration: int = 29, **values: float | int | str) -> dict[str, object]:
        made = endowment.policy_row(name, endowment.start_for(duration), **values)
        years, frequency = int(made["Premium Payment Term"]), int(made["Premium Frequency"])
        made["Premiums Paid to Date"] = paid(max(duration, 0), years, frequency, 1000.0)
        return made

    return [
        *(row(f"FREQUENCY{f}", **{"Premium Frequency": f}) for f in MODAL),
        row("FEMALE", **{"Gender": "F"}),
        row("CHANNEL1", **{"Distribution Channel": 1}),
        row("NEWBORN", **{"Age at Policy Start": 0}),
        row("OLDEST", **{"Age at Policy Start": 95, "Policy Term (Years)": 15}),
        row("PAIDUP", 200, **{"Premium Payment Term": 5}),
        row("SINGLE", 5, **{"Premium Payment Term": 1}),
        row("LASTPREMIUM", 180),
        row("ISSUED", 1),
        row("FUTURE", -1),
        row("LASTMONTH", 239),
        row("MATURED", 240),
        row("LARGE", **{"Maturity Sum Assured": 5.0e6, "Death Sum Assured": 5.0e6}),
        row("MULTIPLE", 100, **{"Death Sum Assured": 1.0}),
    ]


def annuities() -> list[dict[str, object]]:
    """One contract per accepted value and boundary state around vesting and the guarantee."""

    def row(name: str, duration: int = 29, **values: float | int | str) -> dict[str, object]:
        made = deferred.policy_row(name, duration, **values)
        years, frequency = int(made["Premium Payment Term"]), int(made["Premium Frequency"])
        made["Premiums Paid to Date"] = paid(max(duration, 0), years, frequency, 1200.0)
        if made["Policy Status"] == "Deferred" and duration > 0:
            made["Account Value"] = 1.03 * float(made["Premiums Paid to Date"])
        return made

    def paying(name: str, duration: int, **values: float | int | str) -> dict[str, object]:
        return row(
            name, duration, **{"Policy Status": "In Payment", "Monthly Income": 75.0, **values}
        )

    return [
        *(row(f"FREQUENCY{f}", **{"Premium Frequency": f}) for f in MODAL),
        row("FEMALE", **{"Gender": "F"}),
        row("CHANNEL1", **{"Distribution Channel": 1}),
        row("ADVANCE", **{"Payment Timing": "Advance"}),
        row("FLOORZERO", **{"Guaranteed Crediting Rate": 0.0}),
        row("FLOORHIGH", **{"Guaranteed Crediting Rate": 0.06}),
        row("GUARANTEE60", **{"Guarantee Period (Months)": 60}),
        row("GUARANTEE120", **{"Guarantee Period (Months)": 120, "Payment Timing": "Advance"}),
        row("ISSUED", 1),
        row("FUTURE", -1),
        row("BEFOREVESTING", 59),
        row("VESTING", 60),
        paying("AFTERVESTING", 61),
        paying("PAYADVANCE", 61, **{"Payment Timing": "Advance"}),
        paying("INGUARANTEE", 90, **{"Guarantee Period (Months)": 120}),
        paying("LASTGUARANTEED", 119, **{"Guarantee Period (Months)": 60}),
        paying("GUARANTEEENDED", 120, **{"Guarantee Period (Months)": 60}),
        paying("NEARTERMINAL", 12 * 50 - 1),
        row(
            "CERTAINLAST",
            119,
            **{
                "Policy Status": "Guarantee Only",
                "Guarantee Period (Months)": 60,
                "Monthly Income": 75.0,
            },
        ),
        row(
            "CERTAIN",
            61,
            **{
                "Policy Status": "Guarantee Only",
                "Guarantee Period (Months)": 120,
                "Payment Timing": "Advance",
                "Monthly Income": 75.0,
            },
        ),
    ]


BOOKS = {"NONPAR_SAVINGS": (endowment, endowments), "DEFERRED_ANNUITY": (deferred, annuities)}


def expected(code: str, run_file: Path, basis: Path) -> pl.DataFrame:
    """What the independent calculator says when it reads the tables in `basis`."""
    if code == "NONPAR_SAVINGS":
        folder = basis.parent
        policies = EndowmentPolicy.read_all(run_file.parent / "policies.csv")
        frame = endowment.oracle_frame(folder, policies)["months"]
        return frame.select(c for c in frame.columns if not c.startswith("_"))
    cfg = json.loads(run_file.read_text())
    for location in cfg["Inputs"]["Replace"].values():
        if "Path" in location and Path(location["Path"]).parent.name == "basis":
            location["Path"] = str(basis / Path(location["Path"]).name)
    path = basis.parent / "calculator.json"
    path.write_text(json.dumps(cfg))
    return deferred.oracle_frame(path)


class Results:
    """One run of the boundary book with every shock, and the calculator for each."""

    def __init__(
        self, code: str, folder: Path, shocks: Shocks = SHOCKS, **parameters: float
    ) -> None:
        self.code, self.folder = code, folder
        helpers, rows = BOOKS[code]
        generate(folder, code, 2, 209)
        factors = folder / "basis" / "premium_frequency_factors.csv"
        known = pl.read_csv(factors)
        extra = [
            {"frequency": f, "field": code.lower(), "value": MODAL[f]}
            for f in MODAL
            if not known.filter(
                (pl.col("frequency") == f) & (pl.col("field") == code.lower())
            ).height
        ]
        pl.concat([known, pl.DataFrame(extra, schema=known.schema)]).write_csv(factors)
        set_parameters(folder / "basis", code, parameters)
        self.path = helpers.book_run(folder, rows(), Cases=cases(shocks))
        run(self.path)
        self.output = Path(json.loads(self.path.read_text())["Output_path"])

    def compare(self, case: str) -> None:
        folder = self.folder / f"calculator-{case}"
        basis = stressed_basis(
            self.folder / "basis", folder / "basis", TABLES[self.code], SHOCKS.get(case, {})
        )
        agree(
            folder, case_output(self.output, self.code, case), expected(self.code, self.path, basis)
        )


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    made: dict[str, Results] = {}

    def get(code: str) -> Results:
        if code not in made:
            made[code] = Results(code, tmp_path_factory.mktemp(code.lower()))
        return made[code]

    return get


@pytest.mark.parametrize("code", BOOKS)
def test_every_value_and_boundary_state(results, code):
    results(code).compare("Base")


@pytest.mark.parametrize("code", BOOKS)
@pytest.mark.parametrize("case", SHOCKS)
def test_every_shock_on_both_bases(results, code, case):
    results(code).compare(case)


@pytest.mark.parametrize("code", BOOKS)
def test_a_shock_limited_to_some_months(tmp_path, code):
    """Months 13 to 24 are one policy year and one attained age for this policy, so the same
    change can be made to one row of the rate tables."""
    helpers, _ = BOOKS[code]
    generate(tmp_path, code, 2, 209)
    premium = 1000.0 if code == "NONPAR_SAVINGS" else 1200.0
    when = endowment.start_for(24) if code == "NONPAR_SAVINGS" else 24
    row = helpers.policy_row(
        "WINDOW", when, **{"Age at Policy Start": 50, "Premiums Paid to Date": 2 * premium}
    )
    path = helpers.book_run(tmp_path, [row], Cases=WINDOW_CASES)
    run(path)
    output = Path(json.loads(path.read_text())["Output_path"])
    tables = dict(TABLES[code])
    ages, years = tables["mortality"][0][0], tables["lapse"][0][0]
    tables["mortality"] = ((ages, pl.col("age") == 53),)
    tables["lapse"] = ((years, pl.col("year") == 4),)

    def calculator(name: str, shocks: dict[str, dict[str, float]]) -> pl.DataFrame:
        folder = tmp_path / name
        return expected(
            code, path, stressed_basis(tmp_path / "basis", folder / "basis", tables, shocks)
        )

    decrements = {"mortality": {"Multiplicative": 1.5}, "lapse": {"Multiplicative": 1.5}}
    golden = calculator("decrements", decrements)
    for case in ("decrements in months 13 to 24", "decrements in two windows"):
        agree(tmp_path / "decrements", case_output(output, code, case), golden)
    tables["interest"] = (("interest_rates", pl.col("year") == 2),)
    agree(
        tmp_path,
        case_output(output, code, "interest in months 13 to 24"),
        calculator("interest", {"interest": {"Multiplicative": 1.5}}),
    )
    base = calculator("base", {})
    expenses = in_window(base, calculator("expenses", {"expense": {"Multiplicative": 1.5}}))
    agree(tmp_path / "expenses", case_output(output, code, "expenses in months 13 to 24"), expenses)
    # The inflation rate is 2.5% a year, and doubles in the window. Prices reached stay.
    renewal = [c for c in expenses.columns if "EXPENSE" in c and "INITIAL" not in c]
    renewal = [c for c in renewal if "CLAIM" not in c]
    months = (pl.col("Projection_Step") - WINDOW[0] + 1).clip(0, 12)
    prices = base.select(
        "Policy_Number",
        "Projection_Step",
        *(pl.col(c) * (1.05 / 1.025) ** (months / 12) for c in renewal),
    )
    assert renewal and prices[renewal[0]].sum() > base[renewal[0]].sum()
    agree(tmp_path / "base", case_output(output, code, "inflation in months 13 to 24"), prices)


@pytest.mark.parametrize(
    ("code", "values"),
    [
        (
            "NONPAR_SAVINGS",
            {
                "Inflation": 0.04,
                "death_benefit_premium_multiple": 1.25,
                "lapses_after_payment_term": 0.0,
                "renewal_premium_expense_after_payment_term": 1.0,
                "prudent_margin_mortality": 0.2,
                "prudent_margin_lapse": 0.15,
                "prudent_margin_expense": 0.0,
            },
        ),
        (
            "DEFERRED_ANNUITY",
            {
                "Inflation": 0.04,
                "annual_management_charge": 0.0,
                "annuity_terminal_age": 112.0,
                "deferral_expense": 90.0,
                "expense_per_payment": 4.0,
                "initial_expense": 100.0,
                "monthly_policy_fee": 0.0,
                "prudent_margin_mortality": 0.1,
                "prudent_margin_lapse": 0.2,
                "prudent_margin_expense": 0.25,
            },
        ),
    ],
)
def test_other_parameter_values(tmp_path, code, values):
    """Every product parameter the calculator reads, and both switches, set away from the demo."""
    Results(code, tmp_path, {}, **values).compare("Base")


def test_initial_expense_between_two_bands_of_the_table(tmp_path):
    """The table's fixed amount rises with the sum assured. At 250,000 it is
    150 + 0.0003 x 250,000 = 225, which the calculator reads as a flat amount."""
    code = "NONPAR_SAVINGS"
    generate(tmp_path, code, 2, 209)
    flat = stressed_basis(tmp_path / "basis", tmp_path / "flat" / "basis", {}, {})
    fixed = (pl.col("section") == "initial") & (pl.col("field") == "fixed")
    for folder, amount in ((tmp_path / "basis", 150 + 0.0003 * pl.col("index")), (flat, 225.0)):
        table = folder / "expenses_nonpar_savings.csv"
        frame = pl.read_csv(table)
        value = pl.when(fixed).then(amount).otherwise(pl.col("value")).alias("value")
        frame.with_columns(value).write_csv(table)
    row = endowment.policy_row(
        "BAND", endowment.start_for(-1), **{"Maturity Sum Assured": 250000.0}
    )
    path = endowment.book_run(tmp_path, [row])
    run(path)
    engine = case_output(Path(json.loads(path.read_text())["Output_path"]), code, "Base")
    assert engine["CASHFLOWS_BE_INITIAL_EXPENSE_BE"].max() > 225
    agree(tmp_path, engine, expected(code, path, flat))


def test_mass_lapse_of_the_endowment(tmp_path):
    """Two fifths of the policies that survive the first month leave in it."""
    code = "NONPAR_SAVINGS"
    generate(tmp_path, code, 2, 209)
    rows = [
        endowment.policy_row(f"P{d}", endowment.start_for(d), **{"Premium Payment Term": 5})
        for d in (-1, 1, 29, 100, 238)
    ]
    case = {"Name": "mass", "Shocks": {}, "Mass_Lapse": 0.4}
    path = endowment.book_run(tmp_path, rows, Cases=[case])
    run(path)
    basis = stressed_basis(tmp_path / "basis", tmp_path / "mass" / "basis", {}, {})
    add_mass_lapse(basis, code, 0.4)
    engine = case_output(Path(json.loads(path.read_text())["Output_path"]), code, "mass")
    agree(tmp_path, engine, expected(code, path, basis))
