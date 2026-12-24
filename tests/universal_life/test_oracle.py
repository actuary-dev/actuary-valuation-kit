"""The independent plain-Python calculator agrees with the engine per policy, per month and
for the book, on both bases, with the floor on and off, on the deterministic path and on
seeded Hull-White paths."""

import json
from pathlib import Path

import polars as pl
import pytest

from avk.api import run
from avk.testing.demo import column_class
from avk.testing.parity import compare

from .conftest import CODE, MONTHS, VALUATION, policy_row
from .oracle import Basis, Policy, project

BASES = (("reserving", True), ("BE", False))
EXITS = (
    ("lives_so_begin", "lives_begin"),
    ("deaths", "deaths"),
    ("surrenders", "surrenders"),
    ("depletion_lapses", "depletion_lapses"),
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
LEDGER = ("begin", "deposit", "credit", "charge", "end")
CONTRACT = (
    "coi_charge",
    "net_amount_at_risk",
    "charges_due",
    "charge_shortfall",
    "grace_months",
    "declared_rate",
    "credited_rate",
    "floor_binds",
    "floor_credit",
    "death_benefit_pp",
    "surrender_value_pp",
)
# Extra policies: every option, pattern and frequency, a policy in grace, new business and
# one that matures in the projection's first year.
EXTRA = [
    policy_row("INCREASING", **{"Death Benefit Option": "Increasing"}),
    policy_row("HOLIDAY", 70, **{"Premium Pattern": 1, "Premium Frequency": 1}),
    policy_row("HALF", 7, **{"Premium Pattern": 2, "Premium Frequency": 2}),
    policy_row("QUARTER", 25, **{"Premium Frequency": 4, "Distribution Channel": 1}),
    policy_row(
        "GRACE",
        **{"Premium Pattern": 3, "Account Value": 0.0, "Grace Months Elapsed": 1},
    ),
    policy_row("THIN", 30, **{"Premium Pattern": 3, "Account Value": 300.0}),
    policy_row("NEW", -1, **{"Account Value": 0.0}),
    policy_row("MATURING", 233, **{"Minimum Credited Rate": 0.03}),
]


def frame_for(
    policies: list[Policy],
    basis: Basis,
    rates: dict[str, list[float]] | None = None,
    floor_applies: float | None = None,
) -> pl.DataFrame:
    frames = []
    for policy in policies:
        data: dict[str, object] = {
            "Policy_Number": [policy.number] * MONTHS,
            "Projection_Step": list(range(MONTHS)),
        }
        for suffix, reserving in BASES:
            values = project(policy, basis, VALUATION, MONTHS, reserving, rates, floor_applies)
            for label, column in EXITS:
                data[f"DECREMENTS_{label}_{suffix}".upper()] = values[column]
            prefix = "CASHFLOWS_" if reserving else "CASHFLOWS_BE_"
            for name in ITEMS:
                data[f"{prefix}{name}_{suffix}".upper()] = values[name]
            if reserving:
                data["CASHFLOWS_NET_CASHFLOWS_RESERVING"] = values["net_cashflows"]
            else:
                data["CASHFLOWS_BE_NET_CF_BE"] = [-x for x in values["net_cashflows"]]
                data["MCEV_NET_CF_BE"] = values["mcev_net_cf"]
                data["MCEV_BEL_BE"] = values["bel"]
            data[f"CASHFLOWS_DISCOUNTED_NET_CF_{suffix}".upper()] = values["discounted_net_cf"]
            data[f"CASHFLOWS_GROSS_RESERVE_PP_{suffix}".upper()] = values["gross_reserve_pp"]
            data[f"_eligible_{suffix}"] = [
                a + b for a, b in zip(values["lives_end"], values["maturities"], strict=True)
            ]
            for name in ("begin", "deposit", "credit", "charge", "end"):
                data[f"LEDGER_ACCOUNT_{name}_IN_FORCE_{suffix}".upper()] = values[
                    f"account_{name}_in_force"
                ]
            data[f"LEDGER_FLOOR_CREDIT_IN_FORCE_{suffix}".upper()] = values["floor_credit_in_force"]
            for name in LEDGER:
                data[f"LEDGER_ACCOUNT_{name}_PP".upper()] = values[f"account_{name}"]
            for name in CONTRACT:
                data[f"CONTRACT_{name}".upper()] = values[name]
        frames.append(pl.DataFrame(data))
    return pl.concat(frames)


def write_pair(tmp: Path, candidate: pl.DataFrame, golden: pl.DataFrame, stem: str):
    candidate.write_csv(tmp / f"{stem}_engine.csv")
    golden.write_csv(tmp / f"{stem}_oracle.csv")
    classes = {name: column_class(name, dtype) for name, dtype in golden.schema.items()}
    return compare(tmp / f"{stem}_engine.csv", tmp / f"{stem}_oracle.csv", classes=classes)


def assert_agrees(folder: Path, engine: pl.DataFrame, expected: pl.DataFrame, stem: str) -> None:
    columns = [c for c in expected.columns if not c.startswith("_")]
    keys = [c for c in ("Scenario", "Policy_Number", "Projection_Step") if c in columns]
    golden = expected.select(columns).sort(keys)
    candidate = engine.select(columns).sort(keys)
    write_pair(folder, candidate, golden, stem).assert_ok()


@pytest.mark.parametrize("floor", [1.0, 0.0])
def test_independent_calculator_agrees_on_policy_and_book(demo_folder, book, floor):
    rows = pl.read_csv(demo_folder / "policies.csv").to_dicts() + EXTRA
    book.policies(rows).parameters(crediting_floor_applies=floor)
    engine = book.run()
    policies = Policy.read_all(book.folder / "policies.csv")
    basis = Basis.read(book.basis)
    expected = frame_for(policies, basis)
    assert_agrees(book.folder, engine, expected, "policy")
    # The book: every summed column is the sum over policies.
    columns = [c for c in expected.columns if not c.startswith("_")]
    summed = [
        c
        for c in columns
        if c not in ("Policy_Number", "Projection_Step")
        and "_PP" not in c
        and not c.startswith("CONTRACT_")
    ]
    totals = expected.group_by("Projection_Step").agg(pl.col(c).sum() for c in summed)
    aggregate = pl.read_csv(Path(book.cfg["Output_path"]) / f"{CODE}_Base_aggregate_output.csv")
    write_pair(
        book.folder,
        aggregate.select("Projection_Step", *summed).sort("Projection_Step"),
        totals.select("Projection_Step", *summed).sort("Projection_Step"),
        "book",
    ).assert_ok()
    # The opening account and best estimate liability per policy (the seriatim file).
    seriatim = pl.read_csv(
        Path(book.cfg["Output_path"]) / f"{CODE}_Base_seriatim_output.csv"
    ).with_columns(pl.col("Policy_Number").cast(pl.String))
    opening = (
        expected.filter(pl.col("Projection_Step") == 0)
        .select(
            "Policy_Number",
            pl.col("LEDGER_ACCOUNT_BEGIN_PP").alias("LEDGER_OPENING_ACCOUNT"),
            "MCEV_BEL_BE",
        )
        .sort("Policy_Number")
    )
    write_pair(
        book.folder, seriatim.select(opening.columns).sort("Policy_Number"), opening, "opening"
    ).assert_ok()


def test_independent_calculator_agrees_on_hull_white_paths(book):
    """Per path and policy month, with rates read from the generator's own export."""
    from avk.cli import main as cli

    book.policies(EXTRA)
    scenarios = {
        "Source": "generator",
        "Generator": "HullWhiteRatesESG",
        "Settings": {
            "Scenarios": 3,
            "Seed": 11,
            "Measure": "risk_neutral",
            "Mean_Reversion": 0.05,
            "Volatility": 0.02,
        },
    }
    inputs = {**book.cfg["Inputs"], "Scenarios": scenarios}
    path = book.run_file(Inputs=inputs)
    run(path)
    paths = book.folder / "paths.parquet"
    assert cli(["scenarios", "generate", str(path), str(paths)]) in (0, None)
    output = Path(json.loads(path.read_text())["Output_path"])
    engine = pl.read_csv(output / f"{CODE}_Base_output.csv").with_columns(
        pl.col("Policy_Number").cast(pl.String), pl.col("Scenario").cast(pl.String)
    )
    exported = pl.read_parquet(paths).with_columns(pl.col("Scenario").cast(pl.String))
    policies = Policy.read_all(book.folder / "policies.csv")
    basis = Basis.read(book.basis)
    frames = []
    for scenario, path_rates in exported.sort("Scenario", "Month").group_by(
        "Scenario", maintain_order=True
    ):
        rates = {name: path_rates[name].to_list() for name in ("roi", "vroi", "reference_forward")}
        assert all(len(values) == MONTHS for values in rates.values())
        frames.append(
            frame_for(policies, basis, rates).with_columns(pl.lit(scenario[0]).alias("Scenario"))
        )
    expected = pl.concat(frames)
    assert_agrees(book.folder, engine, expected.select("Scenario", *expected.columns[:-1]), "hw")
    # The rates move: the paths are not the deterministic curve.
    assert exported["roi"].n_unique() > MONTHS
