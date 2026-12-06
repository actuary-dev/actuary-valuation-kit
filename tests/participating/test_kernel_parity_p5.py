"""Public-book parity for the independent P5 schedules and downstream valuations."""

import json
from shutil import copytree

import numpy as np
import polars as pl
import pytest

from avk.runs.cases import Case, Shock

from .conftest import VALUATION, clock_rows, par_policy, valid_rows
from .oracle import project
from .oracle_inputs import oracle_basis, oracle_options, oracle_policy, oracle_switches
from .p2a_parity import compare_book, parity_check
from .p3_diagnostics import discounted_oracle_cost, supportability_comparisons
from .p5_fingerprint import single_path
from .parity_map import ifrs17_label, supportability_label, unmapped_reason, valuation_label
from .test_reserve import changed_parameter


def action_rates(original, *, lapses, mode_one=False):
    changes = {"dynamic_bonus": 1.0, "dynamic_lapses": float(lapses)}
    rates = original.with_columns(
        pl.col("field").replace_strict(changes, default=pl.col("value")).alias("value")
    )
    if mode_one:
        rates = rates.with_columns(
            pl.when((pl.col("field") == "bonus_mode") & (pl.col("key") == "PAR_ENDOWMENT_PLUS"))
            .then(1.0)
            .otherwise(pl.col("value"))
            .alias("value")
        )
        rates = rates.vstack(
            rates.filter(pl.col("field") == "rate_be").with_columns(
                pl.lit("rate_be_derived").alias("field"), pl.lit(0.036).alias("value")
            )
        )
    return rates


def action_parity_rows():
    clock = clock_rows()
    return [
        clock[0],
        par_policy("MID", start="2015-12-31"),
        par_policy("NEAR", start="2006-01-31", birth="1974-11-01"),
        clock[2],
        clock[4],
        clock[3],
        par_policy("GUARANTEE", start="2015-12-31", **{"Opening Asset Share": 150_000.0}),
        valid_rows()[6],
    ]


def oracle_action_book(rows, folder, valuation, scenarios, *, stress=0, fixed_capital=None):
    results = []
    for index, row in enumerate(rows):
        policy = oracle_policy(row, valuation, reference=index + 1)
        basis = oracle_basis(folder, row, valuation)
        switches = oracle_switches(folder, row)
        if fixed_capital is not None:
            switches["fixed_stress_liabilities"] = (0.0, fixed_capital, *([0.0] * 8))
        results.append(
            project(
                policy,
                basis,
                oracle_options(
                    scenarios,
                    0,
                    stress,
                    observation_months=policy.term_years * 12 - policy.duration + 1,
                    **switches,
                ),
            )
        )
    return results


def compare_actions(
    folder, grids, rows, basis, valuation, scenarios, *, stress=0, fixed_capital=None
):
    results = oracle_action_book(
        rows, basis, valuation, scenarios, stress=stress, fixed_capital=fixed_capital
    )
    maxima = {}
    for label, kwargs in (
        ("engine", {"dynamic": True}),
        ("valuation", {"valuation": True}),
        ("ifrs17", {"ifrs17": "absolute" if fixed_capital is not None else "ratio"}),
    ):
        target = folder / label
        target.mkdir(parents=True, exist_ok=True)
        overrides = (
            {"nh_capital_flat": fixed_capital, "nh_capital_ratio": 0.0}
            if fixed_capital is not None
            else None
        )
        maxima[label] = compare_book(
            target,
            grids,
            rows,
            basis,
            valuation,
            scenarios,
            0,
            stress=stress,
            valuation_parameters=overrides,
            reference_results=results,
            **kwargs,
        )
    expected, actual, classes = {}, {}, {}
    for index, (row, result) in enumerate(zip(rows, results, strict=True)):
        policy = oracle_policy(row, valuation, reference=index + 1)
        maturity = policy.term_years * 12 - policy.duration
        columns = supportability_comparisons(result)
        columns["discounted_guarantee_cost", None] = (
            discounted_oracle_cost(result, maturity, result.bonus["guarantee_cost"]),
            "value",
        )
        for (column, layer), (value, kind) in columns.items():
            label = f"{column}@{layer}" if layer else column
            classes[label] = kind
            expected.setdefault(label, []).append(value)
            actual.setdefault(label, []).append(grids(column, layer, policy=index)[0])
    parity_check(folder, actual, expected, classes).assert_ok()
    maxima["supportability"] = {
        key: {"absolute": float(np.max(np.abs(np.asarray(actual[key]) - values))), "relative": 0.0}
        for key, values in expected.items()
    }
    (folder / "maxima.json").write_text(json.dumps(maxima, indent=2))
    return maxima


@pytest.mark.parametrize("lapses", [False, True])
def test_kernel_dynamic_actions_agree_with_oracle(
    par_run, par_case, par_projection, action_paths, tmp_path, lapses
):
    rows = action_parity_rows()
    folder = tmp_path / "basis"
    copytree(par_run.parent / "basis", folder)
    rates = folder / "par_bonus_rates.csv"
    action_rates(pl.read_csv(rates), lapses=lapses, mode_one=True).write_csv(rates)
    library = action_paths(rows)
    report = par_case(rows, input_paths={"par_bonus_rates": rates})
    fixed_capital = 12000.0
    for layer in report.contexts:
        for name in ("nh", "nf"):
            report = changed_parameter(report, layer, f"{name}_capital_flat", fixed_capital)
            report = changed_parameter(report, layer, f"{name}_capital_ratio", 0.0)
    for scenario, stress in (("1", 0), ("4", 0), ("5", 0), ("2", 0), ("1", 7)):
        reference = single_path(library.scenarios, scenario)
        case = Case("equity", {"equity": Shock(0.39, 1)}) if stress else None
        grids = par_projection(report=report, scenarios=reference, case=case)
        target = tmp_path / f"path-{scenario}-stress-{stress}"
        maxima = compare_actions(
            target,
            grids,
            rows,
            folder,
            VALUATION,
            reference,
            stress=stress,
            fixed_capital=fixed_capital,
        )
        covered = {name for group in maxima.values() for name in group}
        assert not {
            name
            for name in grids.columns
            if name not in covered
            and not unmapped_reason(name.partition("@")[0], name.partition("@")[2] or None)
            and not (ifrs17_label(name) or supportability_label(name) or valuation_label(name))
        }
