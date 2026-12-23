"""NONPAR_SAVINGS acceptance: the ledger, same-month events, in-force states, run-type gates
and an independent calculator on policy and book, on both bases."""

import json
from datetime import date
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from avk.api import ConfigError, InputError, check, run
from avk.demo.generate import generate
from avk.testing.demo import column_class
from avk.testing.parity import compare

from .oracle import Basis, Policy, project

CODE = "NONPAR_SAVINGS"
VALUATION = date(2025, 12, 31)
MONTHS = 31 * 12
BASES = (("reserving", True, "reserving"), ("BE", False, "be"))
EXIT_COLUMNS = (
    ("lives_so_begin", "lives_begin"),
    ("deaths", "deaths"),
    ("surrenders", "lapses"),
    ("maturities", "maturities"),
    ("lives_so_end", "lives_end"),
)
ITEMS = (
    "premiums",
    "commissions",
    "initial_expense",
    "renewal_expenses",
    "claim_expenses",
    "death_benefits",
    "surrender_benefits",
    "maturity_benefits",
    "interest_on_cashflows",
)


def policy_row(number: str, start: str, **values: float | int | str) -> dict[str, object]:
    row: dict[str, object] = {
        "Policy Number": number,
        "Policy Start Date": start,
        "Policy Term (Years)": 20,
        "Premium Payment Term": 15,
        "Age at Policy Start": 30,
        "Gender": "M",
        "Distribution Channel": 0,
        "Premium Amount": 1000.0,
        "Premium Frequency": 1,
        "Maturity Sum Assured": 30000.0,
        "Death Sum Assured": 10000.0,
        "Premiums Paid to Date": 0.0,
    }
    row.update(values)
    return row


def start_for(duration: int) -> str:
    """The issue date that gives `duration` policy months at the valuation date."""
    month = VALUATION.year * 12 + VALUATION.month - duration
    return f"{month // 12:04d}-{month % 12 + 1:02d}-01"


def book_run(
    folder: Path, rows: list[dict[str, object]], *, detail: bool = True, **settings: object
) -> Path:
    """Write the rows as the book of a demo-basis run file; return the run file."""
    config = folder / "valuation.json"
    cfg = json.loads(config.read_text())
    pl.DataFrame(rows).write_csv(folder / "policies.csv")
    cfg["Output_seriatim_cf_flag"] = 1 if detail else 0
    cfg.update(settings)
    path = folder / f"run-{len(list(folder.glob('run-*.json')))}.json"
    path.write_text(json.dumps(cfg))
    return path


def output(path: Path, kind: str = "output") -> pl.DataFrame:
    cfg = json.loads(path.read_text())
    return pl.read_csv(Path(cfg["Output_path"]) / f"{CODE}_Base_{kind}.csv")


@pytest.fixture(scope="module")
def basis_folder(tmp_path_factory):
    folder = tmp_path_factory.mktemp("savings")
    generate(folder, CODE, 40, 209)
    return folder


@pytest.fixture
def folder(basis_folder, tmp_path):
    """A fresh run folder sharing the demo basis (copied so a test may change it)."""
    import shutil

    shutil.copytree(basis_folder / "basis", tmp_path / "basis")
    cfg = json.loads((basis_folder / "valuation.json").read_text())
    replace = cfg["Inputs"]["Replace"]
    for location in replace.values():
        if "Path" in location:
            location["Path"] = str(tmp_path / "basis" / Path(location["Path"]).name)
    replace["policies_nonpar_savings"] = {"Path": str(tmp_path / "policies.csv")}
    cfg["Output_path"] = str(tmp_path / "output")
    (tmp_path / "valuation.json").write_text(json.dumps(cfg))
    return tmp_path


def zero_decrements(folder: Path) -> None:
    for name in ("mortality", "surrender_rates_nonpar_savings"):
        path = folder / "basis" / f"{name}.csv"
        pl.read_csv(path).with_columns(pl.lit(0.0).alias("value")).write_csv(path)


def at(frame: pl.DataFrame, number: str, step: int) -> dict[str, float]:
    selected = frame.filter(
        (pl.col("Policy_Number").cast(pl.String) == number) & (pl.col("Projection_Step") == step)
    )
    assert selected.height == 1
    return selected.row(0, named=True)


def test_ledger_opening_1000_plus_deposit_100_closes_at_1100(folder):
    zero_decrements(folder)
    # Ten annual premiums of 100 paid; the eleventh falls due in projection month 1.
    row = policy_row(
        "LEDGER", start_for(120), **{"Premium Amount": 100.0, "Premiums Paid to Date": 1000.0}
    )
    path = book_run(folder, [row])
    run(path)
    frame = output(path)
    first = at(frame, "LEDGER", 1)
    assert at(frame, "LEDGER", 0)["LEDGER_ACCOUNT_END_PP"] == 1000.0
    assert first["LEDGER_ACCOUNT_BEGIN_PP"] == 1000.0
    assert first["LEDGER_ACCOUNT_DEPOSIT_PP"] == 100.0
    assert first["LEDGER_ACCOUNT_CREDIT_PP"] == 0.0
    assert first["LEDGER_ACCOUNT_CHARGE_PP"] == 0.0
    assert first["LEDGER_ACCOUNT_WITHDRAWAL_PP"] == 0.0
    assert first["LEDGER_ACCOUNT_END_PP"] == 1100.0
    for suffix in ("reserving", "BE"):
        assert first[f"LEDGER_ACCOUNT_EXITS_IN_FORCE_{suffix}".upper()] == 0.0
        assert first[f"LEDGER_ACCOUNT_END_IN_FORCE_{suffix}".upper()] == 1100.0
    seriatim = output(path, "seriatim_output")
    assert seriatim["LEDGER_OPENING_ACCOUNT"].to_list() == [1000.0]


def test_annualised_premium_for_opening_lives(folder):
    annual_premium = 1200.0
    # The demo basis loads the half-yearly, quarterly and monthly modal factors.
    rows = [
        policy_row(
            f"DUE-{frequency}",
            start_for(12),
            **{"Premium Amount": annual_premium, "Premium Frequency": frequency},
        )
        for frequency in (1, 2, 4, 12)
    ]
    rows.append(policy_row("NOT-DUE", start_for(13), **{"Premium Amount": annual_premium}))
    path = book_run(folder, rows, Projection_Term=1)
    run(path)

    step_one = output(path).filter(pl.col("Projection_Step") == 1)
    expected = step_one.select(
        "Policy_Number",
        (
            pl.when(pl.col("Policy_Number") != "NOT-DUE").then(annual_premium).otherwise(0.0)
            * pl.col("DECREMENTS_LIVES_SO_BEGIN_BE")
        ).alias("ANNUALISED_PREMIUM"),
    ).sort("Policy_Number")
    candidate = output(path, "seriatim_output").select(expected.columns).sort("Policy_Number")
    write_pair(folder, candidate, expected, "annualised_premium").assert_ok()


def assert_ledger_identity(frame: pl.DataFrame) -> None:
    """Opening + deposits + crediting - charges - withdrawals = closing, every month and
    policy; the next month opens at the closing account; the in-force ledger also closes."""
    pp = {
        n: frame[f"LEDGER_ACCOUNT_{n}_PP".upper()].to_numpy()
        for n in ("begin", "deposit", "credit")
    }
    pp |= {
        n: frame[f"LEDGER_ACCOUNT_{n}_PP".upper()].to_numpy()
        for n in ("charge", "withdrawal", "end")
    }
    closing = pp["begin"] + pp["deposit"] + pp["credit"] - pp["charge"] - pp["withdrawal"]
    np.testing.assert_allclose(pp["end"], closing, rtol=1e-12, atol=1e-8)
    ordered = frame.sort("Policy_Number", "Projection_Step")
    following = ordered.with_columns(
        pl.col("LEDGER_ACCOUNT_END_PP").shift(1).over("Policy_Number").alias("previous")
    ).filter(pl.col("Projection_Step") > 0)
    np.testing.assert_array_equal(
        following["LEDGER_ACCOUNT_BEGIN_PP"].to_numpy(), following["previous"].to_numpy()
    )
    for suffix in ("reserving", "BE"):
        f = {
            n: frame[f"LEDGER_ACCOUNT_{n}_IN_FORCE_{suffix}".upper()].to_numpy()
            for n in ("begin", "deposit", "credit", "charge", "withdrawal", "exits", "end")
        }
        closing = f["begin"] + f["deposit"] + f["credit"] - f["charge"] - f["withdrawal"]
        np.testing.assert_allclose(f["end"], closing - f["exits"], rtol=1e-9, atol=1e-6)


def test_ledger_identity_every_month_every_policy(basis_folder, folder):
    import shutil

    shutil.copy(basis_folder / "policies.csv", folder / "policies.csv")
    path = book_run(folder, pl.read_csv(folder / "policies.csv").to_dicts())
    run(path)
    frame = output(path)
    assert frame.height == 40 * MONTHS
    assert_ledger_identity(frame)


def test_surrender_before_maturity_and_death_in_the_maturity_month(folder):
    # Policy month 119 at step 1 (the last month before maturity), maturity at step 2.
    row = policy_row(
        "EDGE",
        start_for(118),
        **{
            "Policy Term (Years)": 10,
            "Premium Payment Term": 10,
            "Age at Policy Start": 60,
            "Premiums Paid to Date": 10000.0,
            "Maturity Sum Assured": 13000.0,
            "Death Sum Assured": 10000.0,
        },
    )
    path = book_run(folder, [row])
    run(path)
    frame = output(path)
    before, transition = at(frame, "EDGE", 1), at(frame, "EDGE", 2)
    assert before["Policy_Month"] == 119 and transition["Policy_Month"] == 120
    for suffix in ("reserving", "BE"):
        prefix = "CASHFLOWS_" if suffix == "reserving" else "CASHFLOWS_BE_"
        # Surrenders in the month before maturity are paid the year-10 surrender value: 62% of
        # premiums paid (the invented scale); nobody matures yet.
        surrenders = before[f"DECREMENTS_SURRENDERS_{suffix}".upper()]
        assert surrenders > 0
        assert before[f"DECREMENTS_MATURITIES_{suffix}".upper()] == 0.0
        assert before[f"{prefix}SURRENDER_BENEFITS_{suffix}".upper()] == pytest.approx(
            0.62 * 10000.0 * surrenders, rel=1e-12
        )
        # In the maturity month nobody surrenders; deaths are paid the death benefit
        # (max(10000, 1.05 x 10000, 6200) = 10500) and every other life matures.
        deaths = transition[f"DECREMENTS_DEATHS_{suffix}".upper()]
        lives = transition[f"DECREMENTS_LIVES_SO_BEGIN_{suffix}".upper()]
        assert deaths > 0
        assert transition[f"DECREMENTS_SURRENDERS_{suffix}".upper()] == 0.0
        assert transition[f"DECREMENTS_MATURITIES_{suffix}".upper()] == pytest.approx(
            lives - deaths, rel=1e-12
        )
        assert transition[f"DECREMENTS_LIVES_SO_END_{suffix}".upper()] == 0.0
        assert transition[f"{prefix}DEATH_BENEFITS_{suffix}".upper()] == pytest.approx(
            10500.0 * deaths, rel=1e-12
        )
        assert transition[f"{prefix}MATURITY_BENEFITS_{suffix}".upper()] == pytest.approx(
            13000.0 * (lives - deaths), rel=1e-12
        )
        after = at(frame, "EDGE", 3)
        assert after[f"DECREMENTS_LIVES_SO_BEGIN_{suffix}".upper()] == 0.0


def test_policy_maturing_in_the_valuation_month_has_no_future(folder):
    row = policy_row("DONE", start_for(240), **{"Premiums Paid to Date": 15000.0})
    path = book_run(folder, [row])
    run(path)
    frame = output(path)
    assert at(frame, "DONE", 0)["DECREMENTS_MATURITIES_BE"] == 1.0
    later = frame.filter(pl.col("Projection_Step") > 0)
    for name in ("CASHFLOWS_NET_CASHFLOWS_RESERVING", "CASHFLOWS_BE_NET_CF_BE"):
        assert (later[name] == 0).all()
    seriatim = output(path, "seriatim_output")
    assert seriatim["CASHFLOWS_OPENING_RESERVE_PP_RESERVING"].to_list() == [0.0]


def test_expired_contract_is_rejected(folder):
    row = policy_row("EXPIRED", start_for(241), **{"Premiums Paid to Date": 15000.0})
    with pytest.raises(InputError, match="matured before the valuation date"):
        check(book_run(folder, [row]))


def test_future_issue_pays_its_first_premium_on_issue(folder):
    row = policy_row("NEW", start_for(-1))
    path = book_run(folder, [row])
    run(path)
    frame = output(path)
    assert at(frame, "NEW", 1)["CASHFLOWS_PREMIUMS_RESERVING"] == 0.0
    issue = at(frame, "NEW", 2)
    assert issue["Policy_Month"] == 1
    assert issue["CASHFLOWS_PREMIUMS_RESERVING"] == 1000.0
    assert issue["CASHFLOWS_INITIAL_EXPENSE_RESERVING"] > 0
    assert issue["LEDGER_ACCOUNT_END_PP"] == 1000.0


def test_premiums_paid_above_the_schedule_are_rejected(folder):
    row = policy_row("OVER", start_for(13), **{"Premiums Paid to Date": 2000.01})
    with pytest.raises(InputError, match="exceeds the instalments scheduled"):
        check(book_run(folder, [row]))
    check(book_run(folder, [{**row, "Premiums Paid to Date": 2000.0}]))


@pytest.mark.parametrize("run_type", ["StressCapital", "IFRS17"])
def test_unsupported_run_types_fail_preflight(folder, run_type):
    from avk.api import preflight
    from avk.demo.generate import stress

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
    path = book_run(folder, [policy_row("ONE", start_for(13))], **settings)
    with pytest.raises(ConfigError, match=f"does not support {run_type}"):
        check(path)
    checks = preflight(path)
    assert not checks[0].ok and "does not support" in checks[0].message


def oracle_frame(folder: Path, policies: list[Policy]) -> dict[str, pl.DataFrame]:
    """Per-policy-month engine columns, computed by the independent calculator."""
    basis = Basis.read(folder / "basis")
    frames = []
    for policy in policies:
        data: dict[str, object] = {
            "Policy_Number": [policy.number] * MONTHS,
            "Projection_Step": list(range(MONTHS)),
        }
        for suffix, reserving, _ in BASES:
            values = project(policy, basis, VALUATION, MONTHS, reserving)
            for label, column in EXIT_COLUMNS:
                data[f"DECREMENTS_{label}_{suffix}".upper()] = values[column]
            prefix = "CASHFLOWS_" if reserving else "CASHFLOWS_BE_"
            for name in ITEMS:
                data[f"{prefix}{name}_{suffix}".upper()] = values[name]
            if reserving:
                data["CASHFLOWS_NET_CASHFLOWS_RESERVING"] = values["net_cashflows"]
            else:
                data["CASHFLOWS_BE_NET_CF_BE"] = [-x for x in values["net_cashflows"]]
            data[f"CASHFLOWS_DISCOUNTED_NET_CF_{suffix}".upper()] = values["discounted_net_cf"]
            data[f"CASHFLOWS_GROSS_RESERVE_PP_{suffix}".upper()] = values["gross_reserve_pp"]
            data[f"_eligible_{suffix}"] = [
                a + b for a, b in zip(values["lives_end"], values["maturities"], strict=True)
            ]
            data[f"_opening_{suffix}"] = [
                max(values["opening_reserve"][0] / values["reserve_lives"][0], 0.0)
            ] * MONTHS
            for name in ("begin", "deposit", "exits", "end"):
                data[f"LEDGER_ACCOUNT_{name}_IN_FORCE_{suffix}".upper()] = values[
                    f"account_{name}_in_force"
                ]
            for name in ("begin", "deposit", "end"):
                data[f"LEDGER_ACCOUNT_{name}_PP".upper()] = values[f"account_{name}"]
        frames.append(pl.DataFrame(data))
    return {"months": pl.concat(frames)}


def write_pair(tmp: Path, candidate: pl.DataFrame, golden: pl.DataFrame, stem: str):
    candidate.write_csv(tmp / f"{stem}_engine.csv")
    golden.write_csv(tmp / f"{stem}_oracle.csv")
    classes = {name: column_class(name, dtype) for name, dtype in golden.schema.items()}
    return compare(tmp / f"{stem}_engine.csv", tmp / f"{stem}_oracle.csv", classes=classes)


def test_independent_calculator_agrees_on_policy_and_book(basis_folder, folder):
    import shutil

    shutil.copy(basis_folder / "policies.csv", folder / "policies.csv")
    rows = pl.read_csv(folder / "policies.csv").to_dicts()
    extra = [
        policy_row(
            "MONTHLY",
            start_for(37),
            **{"Premium Frequency": 12, "Premiums Paid to Date": 37 * 87.5},
        ),
        policy_row(
            "HALF", start_for(7), **{"Premium Frequency": 2, "Premiums Paid to Date": 2 * 510.0}
        ),
        policy_row(
            "PAIDUP", start_for(200), **{"Premium Payment Term": 5, "Premiums Paid to Date": 5000.0}
        ),
    ]
    path = book_run(folder, rows + extra)
    run(path)
    policies = Policy.read_all(folder / "policies.csv")
    expected = oracle_frame(folder, policies)["months"]
    engine = output(path).with_columns(pl.col("Policy_Number").cast(pl.String))
    columns = [c for c in expected.columns if not c.startswith("_")]
    golden = expected.select(columns).sort("Policy_Number", "Projection_Step")
    candidate = engine.select(columns).sort("Policy_Number", "Projection_Step")
    write_pair(folder, candidate, golden, "policy").assert_ok()
    # The book: every summed column is the sum over policies, and the reserve per policy is
    # the held amount over the lives it is held for.
    summed = [c for c in columns if c not in ("Policy_Number", "Projection_Step")]
    summed = [c for c in summed if "_PP" not in c]
    book = expected.group_by("Projection_Step").agg(
        *(pl.col(c).sum() for c in summed),
        *(
            (
                pl.col(f"CASHFLOWS_DISCOUNTED_NET_CF_{s}".upper()).clip(lower_bound=0).sum()
                / pl.col(f"_eligible_{s}").sum()
            ).alias(f"CASHFLOWS_GROSS_RESERVE_PP_{s}".upper())
            for s, _, _ in BASES
        ),
    )
    aggregate = pl.read_csv(
        Path(json.loads(path.read_text())["Output_path"]) / f"{CODE}_Base_aggregate_output.csv"
    )
    book_columns = [
        "Projection_Step",
        *summed,
        *(f"CASHFLOWS_GROSS_RESERVE_PP_{s}".upper() for s, _, _ in BASES),
    ]
    write_pair(
        folder,
        aggregate.select(book_columns).sort("Projection_Step"),
        book.select(book_columns).sort("Projection_Step"),
        "book",
    ).assert_ok()
    # The opening reserve per policy on both bases (the seriatim file).
    seriatim = output(path, "seriatim_output").with_columns(pl.col("Policy_Number").cast(pl.String))
    opening = (
        expected.filter(pl.col("Projection_Step") == 0)
        .select(
            "Policy_Number",
            pl.col("_opening_reserving").alias("CASHFLOWS_OPENING_RESERVE_PP_RESERVING"),
            pl.col("_opening_BE").alias("CASHFLOWS_OPENING_RESERVE_PP_BE"),
        )
        .sort("Policy_Number")
    )
    write_pair(
        folder,
        seriatim.select(opening.columns).sort("Policy_Number"),
        opening,
        "opening",
    ).assert_ok()
