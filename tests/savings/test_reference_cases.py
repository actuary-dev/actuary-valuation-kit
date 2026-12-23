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
    agree,
    case_output,
    cases,
    in_window,
    parameter,
    stressed_basis,
)

from avk.api import run
from avk.demo.generate import generate

from . import test_deferred as deferred
from . import test_endowment as endowment
from .oracle import Policy as EndowmentPolicy

SHOCKS = {**UP_AND_DOWN, **OTHERS}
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

    def __init__(self, code: str, folder: Path) -> None:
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
        self.path = helpers.book_run(folder, rows(), Cases=cases(SHOCKS))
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
    agree(
        tmp_path / "decrements",
        case_output(output, code, "decrements in months 13 to 24"),
        calculator("decrements", decrements),
    )
    base = calculator("base", {})
    expenses = in_window(base, calculator("expenses", {"expense": {"Multiplicative": 1.5}}))
    agree(tmp_path / "expenses", case_output(output, code, "expenses in months 13 to 24"), expenses)
    # The inflation rate is 2.5% a year, and doubles in the window. Prices reached stay.
    renewal = [c for c in expenses.columns if "expense" in c and "initial" not in c]
    renewal = [c for c in renewal if "claim" not in c]
    months = (pl.col("Projection_Step") - WINDOW[0] + 1).clip(0, 12)
    prices = base.select(
        "Policy_Number",
        "Projection_Step",
        *(pl.col(c) * (1.05 / 1.025) ** (months / 12) for c in renewal),
    )
    assert renewal and prices[renewal[0]].sum() > base[renewal[0]].sum()
    agree(tmp_path / "base", case_output(output, code, "inflation in months 13 to 24"), prices)
