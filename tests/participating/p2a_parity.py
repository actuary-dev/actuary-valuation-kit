"""Comparison harness shared by the synthetic tests and local reconciliation."""

import json

import numpy as np
import polars as pl

from avk.testing.parity import compare

from .oracle import project
from .oracle_diagnostics import reconstructed
from .oracle_inputs import oracle_basis, oracle_options, oracle_policy, oracle_switches
from .parity_map import MAP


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


def compare_book(folder, grids, rows, basis_folder, valuation_date, scenarios, path, *, stress=0):
    classes = {"Policy_Number": "identifier", "Projection_Step": "identifier"}
    actual = {"Policy_Number": [], "Projection_Step": []}
    expected = {"Policy_Number": [], "Projection_Step": []}
    maxima = {}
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
            fixed_stress_liabilities=(0.0,) * 10,
            **switches,
        )
        result = project(policy, basis, options).monthly
        steps = last + 2
        for table in (actual, expected):
            table["Policy_Number"].extend([row["Policy Number"]] * steps)
            table["Projection_Step"].extend(range(steps))
        comparisons = {
            key: (
                np.asarray(_diagnostic_codes(column, result[sheet][column]), dtype=float),
                tolerance,
            )
            for key, (sheet, column, tolerance) in MAP.items()
        }
        comparisons.update(reconstructed(result, policy, basis, options))
        for (name, basis_name), (golden, tolerance) in comparisons.items():
            label = f"{name}@{basis_name}" if basis_name else name
            candidate = grids(name, basis_name, path=path, policy=index)[:steps].copy()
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
    (folder / f"parity-{path}.json").write_text(
        json.dumps({"maxima": maxima, "mismatches": mismatches}, indent=2)
    )
    if not report.ok:
        breakdown = "\n".join(
            f"{name}: {count} mismatch(es), maxima {maxima.get(name)}"
            for name, count in mismatches.items()
        )
        raise AssertionError("\n".join([*report.errors, breakdown]))
    return maxima
