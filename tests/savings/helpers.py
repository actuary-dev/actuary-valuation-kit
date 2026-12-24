"""Helpers of the savings product tests."""

import json
import shutil
from pathlib import Path

import polars as pl
import pytest

from avk.api import ConfigError, check, preflight
from avk.demo.generate import stress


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


def copy_run_folder(source: Path, target: Path, policies: str) -> Path:
    """A fresh run folder sharing the demo basis (copied so a test may change it)."""
    shutil.copytree(source / "basis", target / "basis")
    cfg = json.loads((source / "valuation.json").read_text())
    replace = cfg["Inputs"]["Replace"]
    for location in replace.values():
        if "Path" in location:
            location["Path"] = str(target / "basis" / Path(location["Path"]).name)
    replace[policies] = {"Path": str(target / "policies.csv")}
    cfg["Output_path"] = str(target / "output")
    (target / "valuation.json").write_text(json.dumps(cfg))
    return target


def assert_run_type_is_refused(folder: Path, run_type: str, row: dict[str, object]) -> None:
    """A complete run file of the type, so the product's own rejection is what fails."""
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
    path = book_run(folder, [row], **settings)
    with pytest.raises(ConfigError, match=f"does not support {run_type}"):
        check(path)
    checks = preflight(path)
    assert not checks[0].ok and "does not support" in checks[0].message
