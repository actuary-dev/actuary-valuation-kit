"""Capture P4's complete PARTICIPATING projection grids for the P5 off-state test.

Run on the P4 source tree with `python -m tests.participating.p5_fingerprint FOLDER JSON`.
The working folder holds only generated demo inputs and a supplied scenario library.
The hashes are exact bytes, so they hold only on the platform that recorded them (Windows).
"""

import hashlib
import json
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import polars as pl

from avk.api import check
from avk.demo.generate import generate
from avk.products.participating.formulas import Participating
from avk.runs.compile import product_kernel
from avk.runs.scenarios import generate_par_scenarios

from .conftest import clock_rows, frame, project_par

FIXTURE = Path(__file__).with_name("fixtures") / "p5_off_fingerprint.json"


def single_path(scenarios, scenario_id):
    index = scenarios.ids.index(scenario_id)
    return replace(
        scenarios,
        ids=(scenario_id,),
        variables={key: values[index : index + 1] for key, values in scenarios.variables.items()},
        weights=np.ones(1),
        provenance={},
        seeds=(),
    )


def projections(folder, kernel):
    """Yield each economy separately to limit peak memory."""
    config = generate(folder, "PARTICIPATING", 20, 209)
    source = folder / "policies.csv"
    rows = pl.read_csv(source, infer_schema_length=None).to_dicts()
    frame([*rows, *clock_rows()]).write_csv(source)
    library = generate_par_scenarios(config, folder / "paths.parquet")
    settings = {"Source": "parquet", "Path": str(library), "Settings": {"Measure": "deterministic"}}
    supplied = config.with_name("fingerprint-paths.json")
    payload = json.loads(config.read_text())
    payload["Inputs"]["Scenarios"] = settings
    supplied.write_text(json.dumps(payload))
    report = check(supplied)
    scenarios = report.scenarios
    for name, scenario_id in (("central", "1"), ("crash", "4"), ("low_for_long", "5")):
        yield name, project_par(kernel, report, scenarios=single_path(scenarios, scenario_id))

    report = check(config.with_name("capital.json"))
    for case in report.cases:
        child = report.case_reports[case.name]
        if child.products:
            child = child.products["PARTICIPATING"]
        yield case.name, project_par(kernel, child, case=case)


def hashes(grids):
    return {
        name: hashlib.sha256(values.astype("<f8", copy=False).tobytes()).hexdigest()
        for name, values in grids.columns.items()
    }


def main(folder, output):
    kernel = product_kernel(Participating)
    baseline = {name: hashes(grids) for name, grids in projections(folder, kernel)}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(baseline, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(*(Path(arg).resolve() for arg in sys.argv[1:]))
