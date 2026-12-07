"""Excel replicas of AVK's projection for a policy testbed (`avk replicate`).

`capture` takes the testbed and scenario through AVK's own input gate and kernel;
`write_workbook` writes a workbook whose projection formulas are translated from the
product's compiled formulas (`avk.model.emit.excel`); `verify_offline` recalculates a
written workbook outside Excel and `verify_excel` in Microsoft Excel, comparing every column
of every testbed policy with AVK.
"""

import shlex
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from avk.replication.capture import MAX_POLICIES, Capture, capture
from avk.replication.verify import VerifyReport, verify_excel, verify_offline
from avk.replication.workbook import (
    REFERENCE_BUDGET,
    Reference,
    WorkbookResult,
    write_workbook,
)
from avk.runs.config import RunConfig

Verify = Literal["none", "offline", "excel"]

__all__ = [
    "MAX_POLICIES",
    "REFERENCE_BUDGET",
    "Capture",
    "Replica",
    "VerifyReport",
    "WorkbookResult",
    "capture",
    "replicate",
    "verify_excel",
    "verify_offline",
    "write_workbook",
]


@dataclass(frozen=True)
class Replica:
    """A written replica workbook and, when asked for, its verification."""

    workbook: WorkbookResult
    capture: Capture
    verification: VerifyReport | None

    @property
    def path(self) -> Path:
        return self.workbook.path


def _command(
    config: str | Path | RunConfig,
    policies: Sequence[str] | None,
    first: int | None,
    options: dict[str, object],
) -> str:
    words = ["avk", "replicate", str(config) if not isinstance(config, RunConfig) else "<config>"]
    if policies is not None:
        words += ["--policies", *policies]
    if first is not None:
        words += ["--first", str(first)]
    for name, value in options.items():
        if value is not None:
            words += [f"--{name}", str(value)]
    return shlex.join(words)


def replicate(
    config: str | Path | RunConfig,
    *,
    policies: Sequence[str] | None = None,
    first: int | None = None,
    scenario: str | None = None,
    product: str | None = None,
    basis: str | None = None,
    case: str | None = None,
    root: str | Path | None = None,
    output: str | Path | None = None,
    reference: Reference = "auto",
    budget: int = REFERENCE_BUDGET,
    verify: Verify = "none",
    run_output: str | Path | None = None,
) -> Replica:
    """Capture the testbed (named `policies`, or the book's `first` N, at most
    `MAX_POLICIES`) on one scenario, write its replica workbook and optionally verify it.
    `run_output` (a completed run's output folder or seriatim file) adds a reconciliation of
    AVK's results with that run's file to the workbook."""
    captured = capture(
        config,
        policies,
        first=first,
        scenario=scenario,
        product=product,
        basis=basis,
        case=case,
        root=root,
        run_output=run_output,
    )
    path = Path(output) if output is not None else Path.cwd() / f"{captured.code}_replica.xlsx"
    command = _command(
        config,
        policies,
        first,
        {
            "scenario": scenario,
            "product": product,
            "basis": basis,
            "case": case,
            "reference": None if reference == "auto" else reference,
            "run-output": run_output,
            "output": path,
        },
    )
    written = write_workbook(captured, path, reference=reference, budget=budget, command=command)
    report = None
    if verify == "offline":
        report = verify_offline(captured, written.path)
    elif verify == "excel":
        report = verify_excel(written.path)
    return Replica(written, captured, report)
