"""Comparison harness shared by the synthetic tests and local reconciliation."""

import json

import numpy as np
import polars as pl

from avk.testing.parity import compare

from .oracle import project
from .oracle_diagnostics import reconstructed
from .oracle_inputs import (
    oracle_basis,
    oracle_options,
    oracle_parameters,
    oracle_policy,
    oracle_switches,
)
from .p2b_diagnostics import RISK_RATIO, valuation_candidate, valuation_comparisons
from .p4_diagnostics import RA_COLUMNS, ifrs17_comparisons
from .p5_diagnostics import action_comparisons
from .parity_map import MAP, P2A_KEYS, valuation_label


def _diagnostic_codes(column, values):
    if column == "binding":
        codes = {"n/a": 0, "Guaranteed": 1, "Special": 2}
        return [codes[value] for value in values]
    if column == "comparator_check":
        return [int(value == "BREACH") for value in values]
    return values


def parity_check(folder, actual, expected, classes):
    """Apply the product-wide tolerance policy to complete monthly policy grids."""
    candidate = folder / "candidate.parquet"
    golden = folder / "golden.parquet"
    pl.DataFrame(actual).write_parquet(candidate)
    pl.DataFrame(expected).write_parquet(golden)
    return compare(candidate, golden, classes=classes)


def _engine_comparisons(monthly, policy, basis, options):
    comparisons = {
        key: (np.asarray(_diagnostic_codes(column, monthly[sheet][column]), dtype=float), tolerance)
        for key, (sheet, column, tolerance) in MAP.items()
        if key in P2A_KEYS
    }
    comparisons.update(reconstructed(monthly, policy, basis, options))
    return comparisons


def compare_book(
    folder,
    grids,
    rows,
    basis_folder,
    valuation_date,
    scenarios,
    path,
    *,
    stress=0,
    valuation=False,
    valuation_parameters=None,
    ifrs17=None,
    reference_results=None,
    dynamic=False,
):
    classes = {"Policy_Number": "identifier", "Projection_Step": "identifier"}
    actual = {"Policy_Number": [], "Projection_Step": []}
    expected = {"Policy_Number": [], "Projection_Step": []}
    maxima = {}
    skipped_risk_ratio = 0
    parameters = oracle_parameters(basis_folder) if valuation or ifrs17 else {}
    if valuation_parameters is not None:
        parameters.update(valuation_parameters)
    for index, row in enumerate(rows):
        policy = oracle_policy(row, valuation_date, reference=index + 1)
        basis = oracle_basis(basis_folder, row, valuation_date)
        switches = oracle_switches(basis_folder, row)
        last = policy.term_years * 12 - policy.duration
        options = oracle_options(
            scenarios,
            path,
            stress=stress,
            observation_months=last + 1,
            fixed_stress_liabilities=None if valuation else (0.0,) * 10,
            **switches,
        )
        result = (
            project(policy, basis, options)
            if reference_results is None
            else reference_results[index]
        )
        steps = last + 2
        for table in (actual, expected):
            table["Policy_Number"].extend([row["Policy Number"]] * steps)
            table["Projection_Step"].extend(range(steps))
        if ifrs17:
            comparisons = ifrs17_comparisons(
                result, policy, basis, parameters, ratio=ifrs17 == "ratio"
            )
        elif valuation:
            comparisons = valuation_comparisons(
                result,
                policy,
                basis,
                parameters,
                dearer=basis.stress_sizes[4] if stress == 5 else 0.0,
            )
            skipped_risk_ratio += int(result.risk_capital["nonhedgeable"] <= 0)
        else:
            comparisons = _engine_comparisons(result.monthly, policy, basis, options)
            static = comparisons
            if dynamic:
                static_sheets = {
                    name: result.monthly.get(f"{name}_static", values)
                    for name, values in result.monthly.items()
                }
                static = _engine_comparisons(static_sheets, policy, basis, options)
                comparisons.update(
                    {key: value for key, value in static.items() if key[1] in ("reserving", "mc")}
                )
                comparisons.update(action_comparisons(result, policy, basis, options))
            for key in list(comparisons):
                name, layer = key
                if layer is None and name not in grids.columns:
                    static_column = static[key]
                    expected_column = comparisons.pop(key)
                    comparisons.update(
                        {
                            (name, basis_name): expected_column
                            if basis_name == "be"
                            else static_column
                            for basis_name in ("reserving", "be", "mc")
                        }
                    )
        if valuation:
            for name in RISK_RATIO:
                # Keep fundamental keys aligned even when the oracle has no requirement.
                comparisons.setdefault((name, None), (np.full(steps, np.nan), "value"))
        for (name, basis_name), (golden, tolerance) in comparisons.items():
            label = f"{name}@{basis_name}" if basis_name else name
            if valuation:
                candidate = valuation_candidate(
                    grids,
                    name,
                    basis_name,
                    steps,
                    path=path,
                    policy=index,
                    duration=policy.duration,
                ).copy()
                candidate[np.isnan(golden)] = np.nan
            else:
                candidate = grids(name, basis_name, path=path, policy=index)[:steps].copy()
                if dynamic:
                    candidate[np.isnan(golden)] = np.nan
            if ifrs17 == "ratio" and name in RA_COLUMNS:
                cap = grids("nf_capital_t1", path=path, policy=index)[0]
                if cap > 0:
                    candidate /= cap
                candidate[np.isnan(golden)] = np.nan
            if name == "sv_pp" and basis_name == "mc" and options.surrender_basis != 0:
                # The phase plan uses the selected switch at valuation. The workbook
                # cell uses the asset share for MC at this one instant.
                candidate[0] = golden[0] = np.nan
            classes[label] = tolerance
            actual.setdefault(label, []).extend(candidate.tolist())
            expected.setdefault(label, []).extend(golden.tolist())
            delta = np.abs(candidate - golden)
            nonzero = (golden != 0) & np.isfinite(golden)
            absolute = float(np.nanmax(delta, initial=0))
            relative = float(np.max(delta[nonzero] / np.abs(golden[nonzero]), initial=0))
            previous = maxima.setdefault(label, {"absolute": 0.0, "relative": 0.0})
            previous["absolute"] = max(previous["absolute"], absolute)
            previous["relative"] = max(previous["relative"], relative)
    report = parity_check(folder, actual, expected, classes)
    mismatches = {col.name: col.mismatches for col in report.columns if col.mismatches}
    data = {"maxima": maxima, "mismatches": mismatches, "skipped_risk_ratio": skipped_risk_ratio}
    (folder / f"parity-{path}.json").write_text(json.dumps(data, indent=2))
    if valuation:
        omitted = {label for label in grids.columns if valuation_label(label)} - set(maxima)
        assert not omitted, omitted
    if not report.ok:
        breakdown = "\n".join(
            f"{name}: {count} mismatch(es), maxima {maxima.get(name)}"
            for name, count in mismatches.items()
        )
        raise AssertionError("\n".join([*report.errors, breakdown]))
    return maxima
