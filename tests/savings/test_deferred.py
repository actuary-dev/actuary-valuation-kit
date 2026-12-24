"""DEFERRED_ANNUITY acceptance: the accumulation ledger, deferral and vesting events, policies
already in payment, invalid states, run-type gates, the conversion to the first income and an
independent calculator on policy and book, on both bases."""

import json
import shutil
from datetime import date
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from avk.api import ConfigError, InputError, check, preflight, run
from avk.demo.generate import generate, stress
from avk.testing.demo import column_class
from avk.testing.parity import compare

from .deferred_oracle import load, project

CODE = "DEFERRED_ANNUITY"
VALUATION = date(2025, 12, 31)
MONTHS = 61 * 12
SUFFIXES = (("reserving", "reserving"), ("BE", "be"))
STATES = (
    "lives_so_begin",
    "deferral_deaths",
    "surrenders",
    "vestings",
    "lives_so_end",
    "annuitants_begin",
    "annuitant_deaths",
    "terminal_exits",
    "annuitants_end",
    "guarantee_begin",
    "guarantee_end",
    "paid_lives",
    "in_payment_end",
    "in_force_end",
)
CASHFLOWS = (
    "premiums",
    "commissions",
    "initial_expense",
    "deferral_expenses",
    "death_benefits",
    "surrender_benefits",
    "vesting_proceeds",
    "payments",
    "payment_expenses",
    "deferral_interest",
    "deferral_net_cashflows",
    "payout_interest",
    "payout_net_cashflows",
    "net_cashflows",
    "deferral_reserve",
    "payout_reserve",
    "reserve",
    "reserve_pp",
)
LEDGER_PP = ("begin", "deposit", "credit", "charge", "withdrawal", "end")
LEDGER_IN_FORCE = ("begin", "deposit", "credit", "charge", "withdrawal", "exits", "end")


def start_for(duration: int) -> str:
    """The issue date that gives `duration` policy months at the valuation date."""
    month = VALUATION.year * 12 + VALUATION.month - duration
    return f"{month // 12:04d}-{month % 12 + 1:02d}-01"


def policy_row(number: str, duration: int, **values: float | int | str) -> dict[str, object]:
    """A policy in deferral: 1,200 a year for 5 years, vesting at 65 with no guarantee."""
    row: dict[str, object] = {
        "Policy Number": number,
        "Policy Start Date": start_for(duration),
        "Age at Policy Start": 60,
        "Gender": "M",
        "Distribution Channel": 0,
        "Deferral Period (Years)": 5,
        "Premium Amount": 1200.0,
        "Premium Frequency": 1,
        "Premium Payment Term": 5,
        "Guaranteed Crediting Rate": 0.02,
        "Account Value": 0.0,
        "Premiums Paid to Date": 0.0,
        "Guarantee Period (Months)": 0,
        "Payment Timing": "Arrears",
        "Policy Status": "Deferred",
        "Monthly Income": 0.0,
    }
    row.update(values)
    return row


def book_run(
    folder: Path, rows: list[dict[str, object]], *, detail: bool = True, **settings: object
) -> Path:
    """Write the rows as the book of a demo-basis run file; return the run file."""
    cfg = json.loads((folder / "valuation.json").read_text())
    pl.DataFrame(rows).write_csv(folder / "policies.csv")
    cfg["Output_seriatim_cf_flag"] = 1 if detail else 0
    cfg.update(settings)
    path = folder / f"run-{len(list(folder.glob('run-*.json')))}.json"
    path.write_text(json.dumps(cfg))
    return path


def output(path: Path, kind: str = "output") -> pl.DataFrame:
    cfg = json.loads(path.read_text())
    frame = pl.read_csv(Path(cfg["Output_path"]) / f"{CODE}_Base_{kind}.csv")
    if "Policy_Number" in frame.columns:
        frame = frame.with_columns(pl.col("Policy_Number").cast(pl.String))
    return frame


@pytest.fixture(scope="module")
def basis_folder(tmp_path_factory):
    folder = tmp_path_factory.mktemp("deferred")
    generate(folder, CODE, 40, 209)
    return folder


@pytest.fixture
def folder(basis_folder, tmp_path):
    """A fresh run folder sharing the demo basis (copied so a test may change it)."""
    shutil.copytree(basis_folder / "basis", tmp_path / "basis")
    cfg = json.loads((basis_folder / "valuation.json").read_text())
    replace = cfg["Inputs"]["Replace"]
    for location in replace.values():
        if "Path" in location:
            location["Path"] = str(tmp_path / "basis" / Path(location["Path"]).name)
    replace["policies_deferred_annuity"] = {"Path": str(tmp_path / "policies.csv")}
    cfg["Output_path"] = str(tmp_path / "output")
    (tmp_path / "valuation.json").write_text(json.dumps(cfg))
    return tmp_path


def set_parameters(folder: Path, **values: float) -> None:
    path = folder / "basis" / "product_parameters.csv"
    frame = pl.read_csv(path)
    for name, value in values.items():
        frame = frame.with_columns(
            pl.when((pl.col("product") == CODE) & (pl.col("parameter") == name))
            .then(value)
            .otherwise(pl.col("value"))
            .alias("value")
        )
    frame.write_csv(path)


def zero_decrements(folder: Path) -> None:
    for name in ("annuitant_mortality", "surrender_rates_deferred_annuity"):
        path = folder / "basis" / f"{name}.csv"
        pl.read_csv(path).with_columns(pl.lit(0.0).alias("value")).write_csv(path)


def at(frame: pl.DataFrame, number: str, step: int) -> dict[str, float]:
    selected = frame.filter(
        (pl.col("Policy_Number") == number) & (pl.col("Projection_Step") == step)
    )
    assert selected.height == 1
    return selected.row(0, named=True)


def test_ledger_opening_1000_plus_deposit_100_closes_at_1100(folder):
    zero_decrements(folder)
    set_parameters(folder, annual_management_charge=0.0, monthly_policy_fee=0.0)
    # Ten annual premiums of 100 paid; the eleventh falls due in projection month 1.
    row = policy_row(
        "LEDGER",
        120,
        **{
            "Deferral Period (Years)": 15,
            "Premium Payment Term": 15,
            "Premium Amount": 100.0,
            "Guaranteed Crediting Rate": 0.0,
            "Account Value": 1000.0,
            "Premiums Paid to Date": 1000.0,
        },
    )
    path = book_run(folder, [row])
    run(path)
    frame = output(path)
    assert at(frame, "LEDGER", 0)["LEDGER_ACCOUNT_END_PP"] == 1000.0
    first = at(frame, "LEDGER", 1)
    assert first["LEDGER_ACCOUNT_BEGIN_PP"] == 1000.0
    assert first["LEDGER_ACCOUNT_DEPOSIT_PP"] == 100.0
    assert first["LEDGER_ACCOUNT_CREDIT_PP"] == 0.0
    assert first["LEDGER_ACCOUNT_CHARGE_PP"] == 0.0
    assert first["LEDGER_ACCOUNT_WITHDRAWAL_PP"] == 0.0
    assert first["LEDGER_ACCOUNT_END_PP"] == 1100.0
    for suffix, _ in SUFFIXES:
        assert first[f"LEDGER_ACCOUNT_EXITS_IN_FORCE_{suffix}".upper()] == 0.0
        assert first[f"LEDGER_ACCOUNT_END_IN_FORCE_{suffix}".upper()] == 1100.0
        assert first[f"CASHFLOWS_PREMIUMS_{suffix}".upper()] == 100.0
    assert output(path, "seriatim_output")["LEDGER_OPENING_ACCOUNT"].to_list() == [1000.0]


def assert_ledger_identity(frame: pl.DataFrame) -> None:
    """Opening + deposits + crediting - charges - withdrawals = closing, every month and
    policy; the next month opens at the closing account; the in-force ledger also closes."""
    pp = {n: frame[f"LEDGER_ACCOUNT_{n}_PP".upper()].to_numpy() for n in LEDGER_PP}
    closing = pp["begin"] + pp["deposit"] + pp["credit"] - pp["charge"] - pp["withdrawal"]
    np.testing.assert_allclose(pp["end"], closing, rtol=1e-12, atol=1e-8)
    following = (
        frame.sort("Policy_Number", "Projection_Step")
        .with_columns(
            pl.col("LEDGER_ACCOUNT_END_PP").shift(1).over("Policy_Number").alias("previous")
        )
        .filter(pl.col("Projection_Step") > 0)
    )
    np.testing.assert_array_equal(
        following["LEDGER_ACCOUNT_BEGIN_PP"].to_numpy(), following["previous"].to_numpy()
    )
    for suffix, _ in SUFFIXES:
        f = {
            n: frame[f"LEDGER_ACCOUNT_{n}_IN_FORCE_{suffix}".upper()].to_numpy()
            for n in LEDGER_IN_FORCE
        }
        closing = f["begin"] + f["deposit"] + f["credit"] - f["charge"] - f["withdrawal"]
        np.testing.assert_allclose(f["end"], closing - f["exits"], rtol=1e-9, atol=1e-6)


def test_ledger_identity_every_month_every_policy(basis_folder, folder):
    rows = pl.read_csv(basis_folder / "policies.csv").to_dicts()
    path = book_run(folder, rows)
    run(path)
    frame = output(path)
    assert frame.height == 40 * MONTHS
    assert_ledger_identity(frame)


def test_surrender_before_vesting_and_death_in_the_vesting_month(folder):
    # Policy month 59 at step 1 (the last month before vesting), vesting at step 2. The
    # account is below the premiums paid, so deaths are paid the premiums.
    row = policy_row("EDGE", 58, **{"Account Value": 5500.0, "Premiums Paid to Date": 6000.0})
    path = book_run(folder, [row])
    run(path)
    frame = output(path)
    factor = output(path, "seriatim_output")["ANNUITY_FACTOR"].to_list()[0]
    before, vesting, first = (at(frame, "EDGE", step) for step in (1, 2, 3))
    assert (before["Policy_Month"], vesting["Policy_Month"]) == (59, 60)
    for suffix, _ in SUFFIXES:
        # Surrenders in policy year 5 are paid the account less the 1% surrender charge;
        # nobody vests yet.
        surrenders = before[f"DECREMENTS_SURRENDERS_{suffix}".upper()]
        assert surrenders > 0 and before[f"DECREMENTS_VESTINGS_{suffix}".upper()] == 0.0
        assert before[f"CASHFLOWS_SURRENDER_BENEFITS_{suffix}".upper()] == pytest.approx(
            0.99 * before["LEDGER_ACCOUNT_END_PP"] * surrenders, rel=1e-12
        )
        # In the vesting month nobody surrenders; deaths are paid the premiums paid and every
        # other life vests: the account converts and nothing is paid in cash.
        lives = vesting[f"DECREMENTS_LIVES_SO_BEGIN_{suffix}".upper()]
        deaths = vesting[f"DECREMENTS_DEFERRAL_DEATHS_{suffix}".upper()]
        assert deaths > 0 and vesting[f"DECREMENTS_SURRENDERS_{suffix}".upper()] == 0.0
        assert vesting["LEDGER_ACCOUNT_END_PP"] < 6000.0
        assert vesting[f"CASHFLOWS_DEATH_BENEFITS_{suffix}".upper()] == pytest.approx(
            6000.0 * deaths, rel=1e-12
        )
        vested = vesting[f"DECREMENTS_VESTINGS_{suffix}".upper()]
        assert vested == pytest.approx(lives - deaths, rel=1e-12)
        assert vesting[f"DECREMENTS_LIVES_SO_END_{suffix}".upper()] == 0.0
        assert vesting[f"DECREMENTS_ANNUITANTS_END_{suffix}".upper()] == pytest.approx(
            vested, rel=1e-12
        )
        assert vesting[f"CASHFLOWS_VESTING_PROCEEDS_{suffix}".upper()] == pytest.approx(
            vesting["LEDGER_ACCOUNT_END_PP"] * vested, rel=1e-12
        )
        assert vesting[f"CASHFLOWS_PAYMENTS_{suffix}".upper()] == 0.0
        # The proceeds per vested life buy the first income through the annuity factor: the
        # income paid in the next month times the factor is the account at vesting.
        paid = first[f"DECREMENTS_PAID_LIVES_{suffix}".upper()]
        income = first[f"CASHFLOWS_PAYMENTS_{suffix}".upper()] / paid
        proceeds = vesting[f"CASHFLOWS_VESTING_PROCEEDS_{suffix}".upper()] / vested
        assert income * factor == pytest.approx(proceeds, rel=1e-12)
        # Arrears: the annuitants surviving the first payment month are paid.
        assert paid == pytest.approx(
            first[f"DECREMENTS_ANNUITANTS_BEGIN_{suffix}".upper()]
            - first[f"DECREMENTS_ANNUITANT_DEATHS_{suffix}".upper()],
            rel=1e-12,
        )
        assert first[f"CASHFLOWS_PREMIUMS_{suffix}".upper()] == 0.0


def test_vesting_in_the_valuation_month_pays_from_the_next(folder):
    row = policy_row("VEST", 60, **{"Account Value": 7000.0, "Premiums Paid to Date": 6000.0})
    path = book_run(folder, [row])
    run(path)
    frame = output(path)
    factor = output(path, "seriatim_output")["ANNUITY_FACTOR"].to_list()[0]
    opening, first = at(frame, "VEST", 0), at(frame, "VEST", 1)
    for suffix, _ in SUFFIXES:
        assert opening[f"DECREMENTS_VESTINGS_{suffix}".upper()] == 1.0
        assert opening[f"DECREMENTS_ANNUITANTS_END_{suffix}".upper()] == 1.0
        assert opening[f"CASHFLOWS_VESTING_PROCEEDS_{suffix}".upper()] == 7000.0
        assert opening[f"CASHFLOWS_DEFERRAL_RESERVE_{suffix}".upper()] == 0.0
        assert first[f"CASHFLOWS_PAYMENTS_{suffix}".upper()] == pytest.approx(
            7000.0 / factor * first[f"DECREMENTS_PAID_LIVES_{suffix}".upper()], rel=1e-12
        )
        later = frame.filter(pl.col("Projection_Step") > 0)
        assert (later[f"DECREMENTS_LIVES_SO_BEGIN_{suffix}".upper()] == 0).all()
        assert (later[f"CASHFLOWS_PREMIUMS_{suffix}".upper()] == 0).all()


def test_already_vested_life_is_paid_its_income(folder):
    # Vested 24 months ago; payment in advance, 60 months guaranteed from vesting.
    row = policy_row(
        "PAYING",
        84,
        **{
            "Premiums Paid to Date": 6000.0,
            "Guarantee Period (Months)": 60,
            "Payment Timing": "Advance",
            "Policy Status": "In Payment",
            "Monthly Income": 500.0,
        },
    )
    path = book_run(folder, [row])
    run(path)
    frame = output(path)
    first = at(frame, "PAYING", 1)
    for suffix, _ in SUFFIXES:
        assert first[f"DECREMENTS_ANNUITANTS_BEGIN_{suffix}".upper()] == 1.0
        assert first[f"DECREMENTS_PAID_LIVES_{suffix}".upper()] == 1.0
        assert first[f"CASHFLOWS_PAYMENTS_{suffix}".upper()] == 500.0
        # A death inside the guarantee keeps the contract paying.
        deaths = first[f"DECREMENTS_ANNUITANT_DEATHS_{suffix}".upper()]
        assert deaths > 0
        assert first[f"DECREMENTS_GUARANTEE_END_{suffix}".upper()] == pytest.approx(
            deaths, rel=1e-12
        )
        assert (frame[f"DECREMENTS_LIVES_SO_BEGIN_{suffix}".upper()] == 0).all()
        assert (frame[f"CASHFLOWS_PREMIUMS_{suffix}".upper()] == 0).all()
    assert (frame["LEDGER_ACCOUNT_END_PP"] == 0).all()


def test_guarantee_only_contract_is_a_certain_annuity(folder):
    # The annuitant has died; 20 guaranteed payments of 300 remain (policy months 161-180).
    row = policy_row(
        "CERTAIN",
        160,
        **{
            "Premiums Paid to Date": 6000.0,
            "Guarantee Period (Months)": 120,
            "Policy Status": "Guarantee Only",
            "Monthly Income": 300.0,
        },
    )
    path = book_run(folder, [row])
    run(path)
    frame = output(path)
    seriatim = output(path, "seriatim_output")
    parameters = pl.read_csv(folder / "basis" / "product_parameters.csv").filter(
        pl.col("product") == CODE
    )
    p = dict(zip(parameters["parameter"], parameters["value"], strict=True))
    curve = pl.read_csv(folder / "basis" / "interest_rates.csv").filter(pl.col("year") == 1)
    rates = dict(zip(curve["field"], curve["value"], strict=True))
    for suffix, field, margin in (
        ("reserving", "vroi", p["prudent_margin_expense"]),
        ("BE", "reference_forward_rates", 0.0),
    ):
        payments = frame[f"CASHFLOWS_PAYMENTS_{suffix}".upper()].to_numpy()
        assert np.count_nonzero(payments) == 20 and set(payments[1:21]) == {300.0}
        assert at(frame, "CERTAIN", 20)[f"DECREMENTS_GUARANTEE_END_{suffix}".upper()] == 0.0
        assert (frame[f"DECREMENTS_ANNUITANTS_BEGIN_{suffix}".upper()] == 0).all()
        v = (1 + rates[field]) ** (-1 / 12)
        expected = sum(
            (
                300.0
                + p["expense_per_payment"] * (1 + p["Inflation"]) ** ((k - 1) / 12) * (1 + margin)
            )
            * v**k
            for k in range(1, 21)
        )
        assert seriatim[f"CASHFLOWS_RESERVE_{suffix}".upper()].to_list()[0] == pytest.approx(
            expected, rel=1e-12
        )


@pytest.mark.parametrize(
    ("duration", "values", "message"),
    [
        (61, {}, "Policy Status Deferred after the vesting month"),
        (60, {"Policy Status": "In Payment", "Monthly Income": 100.0}, "passed its vesting month"),
        (
            180,
            {
                "Policy Status": "Guarantee Only",
                "Guarantee Period (Months)": 120,
                "Monthly Income": 1.0,
            },
            "Guarantee Only needs a guaranteed payment",
        ),
        (70, {"Policy Status": "In Payment"}, "needs a positive Monthly Income"),
        (
            12 * 51,
            {"Policy Status": "In Payment", "Monthly Income": 100.0},
            "have reached the terminal age",
        ),
        (13, {"Premiums Paid to Date": 2400.01}, "exceeds the instalments scheduled"),
        (0, {"Account Value": 0.01}, "starts after the valuation date has no account"),
    ],
)
def test_invalid_states_are_rejected(folder, duration, values, message):
    with pytest.raises(InputError, match=message):
        check(book_run(folder, [policy_row("BAD", duration, **values)]))


@pytest.mark.parametrize("run_type", ["StressCapital", "IFRS17"])
def test_unsupported_run_types_fail_preflight(folder, run_type):
    # Complete run files of each type, so the product's own rejection is what fails.
    settings: dict[str, object] = {"Run_Type": run_type}
    if run_type == "StressCapital":
        settings["Stress_Set"] = stress(folder, "TERM")
    else:
        settings["IFRS17"] = {
            "Reporting_Months": 6,
            "Locked_In_Curves": "locked",
            "Current_Curve": "ifrs_current",
            "RA_Method": "ratio",
            "RA_Ratio": 0.08,
            "RI_RA_Ratio": -0.05,
        }
    path = book_run(
        folder, [policy_row("ONE", 13, **{"Premiums Paid to Date": 2400.0})], **settings
    )
    with pytest.raises(ConfigError, match=f"does not support {run_type}"):
        check(path)
    checks = preflight(path)
    assert not checks[0].ok and "does not support" in checks[0].message


def oracle_frame(path: Path) -> pl.DataFrame:
    """Per-policy-month engine columns, computed by the independent calculator."""
    _, policies, basis = load(path)
    frames = []
    for policy in policies:
        data: dict[str, object] = {
            "Policy_Number": [policy.number] * MONTHS,
            "Projection_Step": list(range(MONTHS)),
        }
        for suffix, name in SUFFIXES:
            values = project(policy, basis, MONTHS, name)
            for label in STATES:
                data[f"DECREMENTS_{label}_{suffix}".upper()] = values[label]
            for label in CASHFLOWS:
                data[f"CASHFLOWS_{label}_{suffix}".upper()] = values[label]
            for label in LEDGER_IN_FORCE:
                data[f"LEDGER_ACCOUNT_{label}_IN_FORCE_{suffix}".upper()] = values[
                    f"account_{label}_in_force"
                ]
            for label in ("begin", "deposit", "credit", "charge", "end"):
                data[f"LEDGER_ACCOUNT_{label}_PP".upper()] = values[f"account_{label}"]
        frames.append(pl.DataFrame(data))
    return pl.concat(frames)


def write_pair(tmp: Path, candidate: pl.DataFrame, golden: pl.DataFrame, stem: str):
    candidate.write_csv(tmp / f"{stem}_engine.csv")
    golden.write_csv(tmp / f"{stem}_oracle.csv")
    classes = {name: column_class(name, dtype) for name, dtype in golden.schema.items()}
    return compare(tmp / f"{stem}_engine.csv", tmp / f"{stem}_oracle.csv", classes=classes)


EXTRA = [
    policy_row(
        "SINGLE",
        30,
        **{
            "Premium Payment Term": 1,
            "Premium Amount": 50000.0,
            "Premiums Paid to Date": 50000.0,
            "Account Value": 52000.0,
        },
    ),
    policy_row(
        "MONTHLY",
        37,
        **{
            "Premium Frequency": 12,
            "Premiums Paid to Date": 37 * 105.0,
            "Account Value": 3900.0,
            "Guarantee Period (Months)": 120,
            "Payment Timing": "Advance",
        },
    ),
    policy_row(
        "VEST",
        60,
        **{
            "Account Value": 7000.0,
            "Premiums Paid to Date": 6000.0,
            "Guarantee Period (Months)": 60,
            "Distribution Channel": 1,
        },
    ),
    policy_row(
        "NEW",
        -1,
        **{"Age at Policy Start": 50, "Deferral Period (Years)": 15, "Premium Payment Term": 15},
    ),
    policy_row(
        "CERTAIN",
        160,
        **{
            "Premiums Paid to Date": 6000.0,
            "Guarantee Period (Months)": 120,
            "Policy Status": "Guarantee Only",
            "Monthly Income": 300.0,
        },
    ),
]


@pytest.fixture(scope="module")
def calculator_run(basis_folder, tmp_path_factory):
    """The demo book and edge policies with per-policy-month output, run once."""
    folder = tmp_path_factory.mktemp("deferred_calculator")
    shutil.copytree(basis_folder / "basis", folder / "basis")
    cfg = json.loads((basis_folder / "valuation.json").read_text())
    replace = cfg["Inputs"]["Replace"]
    for location in replace.values():
        if "Path" in location:
            location["Path"] = str(folder / "basis" / Path(location["Path"]).name)
    replace["policies_deferred_annuity"] = {"Path": str(folder / "policies.csv")}
    cfg["Output_path"] = str(folder / "output")
    (folder / "valuation.json").write_text(json.dumps(cfg))
    rows = pl.read_csv(basis_folder / "policies.csv").to_dicts()
    path = book_run(folder, rows + EXTRA)
    run(path)
    return folder, path, oracle_frame(path)


def test_independent_calculator_agrees_on_each_policy_on_both_bases(calculator_run):
    folder, path, expected = calculator_run
    columns = expected.columns
    write_pair(
        folder,
        output(path).select(columns).sort("Policy_Number", "Projection_Step"),
        expected.sort("Policy_Number", "Projection_Step"),
        "policy",
    ).assert_ok()
    # The reserves at the valuation date and the conversion terms (the seriatim file).
    opening = expected.filter(pl.col("Projection_Step") == 0).select(
        "Policy_Number", *(f"CASHFLOWS_RESERVE_{s}".upper() for s, _ in SUFFIXES)
    )
    seriatim = output(path, "seriatim_output")
    write_pair(
        folder,
        seriatim.select(opening.columns).sort("Policy_Number"),
        opening.sort("Policy_Number"),
        "opening",
    ).assert_ok()
    _, policies, basis = load(path)
    terms = {
        p.number: (p.vesting, basis.factor[(p.entry_age + p.vesting // 12, p.guarantee)])
        for p in policies
    }
    for row in seriatim.iter_rows(named=True):
        assert (row["VESTING_MONTH"], row["ANNUITY_FACTOR"]) == terms[row["Policy_Number"]]


def test_independent_calculator_agrees_on_the_book(calculator_run):
    folder, path, expected = calculator_run
    summed = [
        c
        for c in expected.columns
        if c not in ("Policy_Number", "Projection_Step")
        and not c.endswith("_PP")
        and "_PP_" not in c
    ]
    book = expected.group_by("Projection_Step").agg(pl.col(c).sum() for c in summed)
    aggregate = output(path, "aggregate_output")
    write_pair(
        folder,
        aggregate.select("Projection_Step", *summed).sort("Projection_Step"),
        book.select("Projection_Step", *summed).sort("Projection_Step"),
        "book",
    ).assert_ok()
    # Ratios: the reserve per contract in force and the account per life in deferral, where
    # any remain.
    ratios = book.select(
        "Projection_Step",
        *(
            (
                pl.col(f"CASHFLOWS_RESERVE_{s}".upper())
                / pl.col(f"DECREMENTS_IN_FORCE_END_{s}".upper())
            ).alias(f"CASHFLOWS_RESERVE_PP_{s}".upper())
            for s, _ in SUFFIXES
        ),
        (pl.col("LEDGER_ACCOUNT_END_IN_FORCE_BE") / pl.col("DECREMENTS_LIVES_SO_END_BE")).alias(
            "LEDGER_ACCOUNT_END_PP"
        ),
        (pl.col("LEDGER_ACCOUNT_BEGIN_IN_FORCE_BE") / pl.col("DECREMENTS_LIVES_SO_BEGIN_BE")).alias(
            "LEDGER_ACCOUNT_BEGIN_PP"
        ),
    ).filter(pl.col("LEDGER_ACCOUNT_END_PP").is_finite())
    write_pair(
        folder,
        aggregate.select(ratios.columns)
        .filter(pl.col("Projection_Step").is_in(ratios["Projection_Step"].implode()))
        .sort("Projection_Step"),
        ratios.sort("Projection_Step"),
        "ratios",
    ).assert_ok()
