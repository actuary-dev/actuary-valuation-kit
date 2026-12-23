"""Prove that a replica workbook reproduces AVK, policy by policy.

`verify_offline` recalculates the workbook with AVK's own reader and evaluator of the Excel
formulas it writes (`avk.replication.evaluate`): no Excel is needed, so the proof runs in
continuous integration. Every projected column of every testbed policy is compared with the
kernel's values under the workbook's own rule, and the workbook's Checks verdict is read
back. `verify_excel` asks Microsoft Excel itself (Windows): it selects each testbed policy,
recalculates and reads the Checks sheet.
"""

import math
import os
import subprocess
import tempfile
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import numpy.typing as npt

from avk.model.ir import Col, walk
from avk.outputs.labels import readable
from avk.replication.capture import Capture, Key
from avk.replication.workbook import (
    BASIS_COL,
    CHECK_HEAD,
    ERROR_COL,
    FIRST_MONTH_COL,
    HEAD,
    NAME_COL,
    REL_TOL,
    SCALE_TOL,
    STATUS_COL,
    cell,
    col_name,
    group_label,
    plan_workbook,
)
from avk.runtime.errors import OutputError

SELECTOR = ("Control", "B4")
OVERALL = ("Checks", cell(None, 4, STATUS_COL, absolute=False))


@dataclass(frozen=True)
class Failure:
    check: str
    basis: str
    error: float  # error ÷ tolerance; inf where only one side is a number
    first: str  # the first failing month (or step), as text


@dataclass(frozen=True)
class PolicyResult:
    policy: str
    status: str  # "PASS" or "FAIL"
    checks: int
    largest: float  # the largest passing or failing error ÷ tolerance
    largest_check: str
    failures: tuple[Failure, ...] = ()
    workbook_status: str | None = None  # the workbook's own Checks verdict, when read


def _named(check: str) -> str:
    """A checked column for the printed report: its plain name, then the variable."""
    return check if check == "-" else f"{readable(check)} ({check.upper()})"


@dataclass(frozen=True)
class VerifyReport:
    engine: str
    path: Path
    results: tuple[PolicyResult, ...]
    seconds: float
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def ok(self) -> bool:
        return all(
            result.status == "PASS" and result.workbook_status in (None, "PASS")
            for result in self.results
        )

    def to_markdown(self) -> str:
        lines = [
            f"Replica verification ({self.engine}): {'PASS' if self.ok else 'FAIL'}",
            f"{self.path}",
            f"{len(self.results)} policies in {self.seconds:.1f} s",
            "",
            "| Policy | Status | Checks | Workbook says | Largest error / tolerance | In |",
            "|---|---|---:|---|---:|---|",
        ]
        lines += [
            f"| {r.policy} | {r.status} | {r.checks} | {r.workbook_status or '-'} | "
            f"{r.largest:.3g} | {_named(r.largest_check)} |"
            for r in self.results
        ]
        failures = [(r.policy, f) for r in self.results for f in r.failures]
        if failures:
            lines += [
                "",
                "| Policy | Check | Basis | Error / tolerance | First failing |",
                "|---|---|---|---:|---|",
            ]
            lines += [
                f"| {policy} | {_named(f.check)} | {f.basis} | {f.error:.3g} | {f.first} |"
                for policy, f in failures[:200]
            ]
            if len(failures) > 200:
                lines.append(f"... and {len(failures) - 200} more")
        lines += [f"- {note}" for note in self.notes]
        return "\n".join(lines)


def operand_columns(capture: Capture) -> dict[Key, tuple[Key, ...]]:
    """The other replicated columns each column's formula reads (the scale rule's operands)."""
    quantities = {q.key: q for q in capture.ir.quantities}
    return {
        key: tuple(
            dict.fromkeys(
                (node.name, node.basis)
                for node in walk(quantities[key].expr)
                if isinstance(node, Col) and (node.name, node.basis) != key
            )
        )
        for key in capture.columns
    }


def errors(
    excel: npt.NDArray[np.float64],
    excel_error: npt.NDArray[np.bool_],
    avk: npt.NDArray[np.float64],
    scale: float,
    rel: float = REL_TOL,
    scale_tol: float = SCALE_TOL,
) -> npt.NDArray[np.float64]:
    """The workbook's rule, element by element: error ÷ tolerance, 0 where both sides agree
    that there is no number, inf where only one side has one."""
    finite = np.isfinite(avk)
    allowed = rel * np.abs(np.where(finite, avk, 0.0)) + scale_tol * scale
    with np.errstate(invalid="ignore", divide="ignore"):
        delta = np.abs(excel - avk)
        ratio = np.where(excel == avk, 0.0, np.where(allowed == 0, np.inf, delta / allowed))
    numbered = ~excel_error & np.isfinite(excel)
    return np.where(finite, np.where(numbered, ratio, np.inf), np.where(numbered, np.inf, 0.0))


def _first(ratios: npt.NDArray[np.float64]) -> str:
    failing = np.flatnonzero(ratios > 1)
    return str(int(failing[0])) if failing.size else "-"


def verify_offline(
    capture: Capture,
    path: str | Path,
    *,
    policies: Sequence[str] | None = None,
    rel: float = REL_TOL,
    scale_tol: float = SCALE_TOL,
) -> VerifyReport:
    """Recalculate `path` outside Excel for each testbed policy and compare every
    projected column, every month, with AVK's values."""
    from avk.replication.evaluate import ExcelError, Workbook

    begun = time.perf_counter()
    path = Path(path)
    plan = plan_workbook(capture)
    operands = operand_columns(capture)
    book = Workbook.load(path)
    chosen = list(capture.policies if policies is None else policies)
    results = []
    for number in chosen:
        if number not in capture.policies:
            raise OutputError(f"{number} is not a testbed policy of {path.name}")
        p = capture.policies.index(number)
        book.set(*SELECTOR, number)
        avk = capture.policy_grid(capture.columns, p)
        excel = np.empty_like(avk)
        excel_error = np.zeros(avk.shape, dtype=bool)
        for group in plan.groups:
            keys = [key for key in capture.columns if key[1] == group]
            first = plan.location[keys[0]][1]
            last = plan.location[keys[-1]][1]
            area = f"{col_name(first)}{HEAD + 1}:{col_name(last)}{HEAD + capture.months}"
            values = book.get_area(plan.proj[group], area)
            for key in keys:
                i = capture.columns.index(key)
                c = plan.location[key][1] - first
                for t, row in enumerate(values):
                    value = row[c]
                    if isinstance(value, bool):
                        excel[i, t] = float(value)
                    elif isinstance(value, (int, float)):
                        excel[i, t] = float(value)
                    else:
                        excel[i, t] = math.nan
                        excel_error[i, t] = isinstance(value, ExcelError) or value is None
        own = np.max(np.where(np.isfinite(avk), np.abs(avk), 0.0), axis=1, initial=0.0)
        failures = []
        largest, largest_check = 0.0, "-"
        for i, key in enumerate(capture.columns):
            scale = max([own[i], *(own[capture.columns.index(dep)] for dep in operands[key])])
            ratios = errors(excel[i], excel_error[i], avk[i], scale, rel, scale_tol)
            worst = float(np.max(ratios, initial=0.0))
            if worst > largest or largest_check == "-":
                largest, largest_check = worst, key[0]
            if worst > 1:
                failures.append(Failure(key[0], group_label(key[1]), worst, _first(ratios)))
        verdict = book.get(*OVERALL)
        results.append(
            PolicyResult(
                policy=number,
                status="FAIL" if failures else "PASS",
                checks=len(capture.columns),
                largest=largest,
                largest_check=largest_check,
                failures=tuple(failures),
                workbook_status=verdict if isinstance(verdict, str) else repr(verdict),
            )
        )
    return VerifyReport(
        "AVK evaluator (no Excel)", path, tuple(results), time.perf_counter() - begun
    )


# Excel, through COM from Windows PowerShell: no Python package is needed. For each policy
# on the Testbed sheet, select it on Control, recalculate and read the Checks sheet.
_SCRIPT = r"""
param([string]$Path, [string]$Out)
$ErrorActionPreference = 'Stop'
$xl = New-Object -ComObject Excel.Application
$xl.Visible = $false
$xl.DisplayAlerts = $false
try {
  $wb = $xl.Workbooks.Open($Path, 0, $true)
  $xl.CalculateFull()
  $control = $wb.Worksheets.Item('Control')
  $checks = $wb.Worksheets.Item('Checks')
  $testbed = $wb.Worksheets.Item('Testbed')
  $policies = @()
  $r = __TESTBED_ROW__
  while ($true) {
    $v = $testbed.Cells.Item($r, 1).Text
    if (-not $v) { break }
    $policies += $v
    $r++
  }
  $last = $checks.UsedRange.Rows.Count
  $lines = New-Object System.Collections.Generic.List[string]
  foreach ($p in $policies) {
    $control.Range('__SELECTOR__').Value2 = $p
    $xl.Calculate()
    $lines.Add("P`t$p`t$($checks.Range('__OVERALL__').Text)")
    $vals = $checks.Range("A__FIRST__:__LAST__$last").Value2
    for ($i = 1; $i -le $vals.GetLength(0); $i++) {
      if (-not $vals[$i,__STATUS__]) { continue }
      $e = $vals[$i,__ERROR__]
      $name = $vals[$i,__NAME__]
      if (-not $name) { $name = $vals[$i,1] }
      $invariant = [Globalization.CultureInfo]::InvariantCulture
      if ($e -is [double]) { $e = $e.ToString('R', $invariant) }
      $lines.Add("C`t$p`t$name`t$($vals[$i,__BASIS__])`t$e`t$($vals[$i,__STATUS__])`t$($vals[$i,__MONTH__])")
    }
  }
  [IO.File]::WriteAllLines($Out, $lines)
  $wb.Close($false)
} finally { $xl.Quit(); [void][Runtime.InteropServices.Marshal]::ReleaseComObject($xl) }
"""


@dataclass
class _Tally:
    verdict: str
    checks: int = 0
    largest: float = 0.0
    largest_check: str = "-"
    failures: list[Failure] = field(default_factory=list)


def excel_script() -> str:
    from avk.replication.workbook import TESTBED_HEAD

    return (
        _SCRIPT.replace("__TESTBED_ROW__", str(TESTBED_HEAD + 1))
        .replace("__SELECTOR__", SELECTOR[1])
        .replace("__OVERALL__", OVERALL[1])
        .replace("__FIRST__", str(CHECK_HEAD + 1))
        .replace("__LAST__", col_name(FIRST_MONTH_COL))
        .replace("__NAME__", str(NAME_COL + 1))
        .replace("__BASIS__", str(BASIS_COL + 1))
        .replace("__ERROR__", str(ERROR_COL + 1))
        .replace("__STATUS__", str(STATUS_COL + 1))
        .replace("__MONTH__", str(FIRST_MONTH_COL + 1))
    )


def verify_excel(path: str | Path, *, timeout: float = 3600) -> VerifyReport:
    """Recalculate `path` in Microsoft Excel (Windows) for every testbed policy and read the
    workbook's own Checks."""
    if os.name != "nt":
        raise OutputError("Verifying in Excel needs Windows with Microsoft Excel installed")
    begun = time.perf_counter()
    path = Path(path).resolve()
    with tempfile.TemporaryDirectory(prefix="avk-replica-") as folder:
        script = Path(folder) / "verify.ps1"
        out = Path(folder) / "checks.tsv"
        script.write_text(excel_script(), encoding="utf-8-sig")
        command = [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script),
            "-Path",
            str(path),
            "-Out",
            str(out),
        ]
        done = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
        if done.returncode != 0 or not out.is_file():
            detail = (done.stderr or done.stdout).strip().splitlines()[-1:] or ["no output"]
            raise OutputError(f"Excel could not verify {path.name}: {detail[0]}")
        rows = [line.split("\t") for line in out.read_text(encoding="utf-8").splitlines()]
    tallies: dict[str, _Tally] = {}
    for row in rows:
        if row[0] == "P":
            tallies[row[1]] = _Tally(row[2])
            continue
        _, policy, check, basis, error, status, first = (row + [""] * 7)[:7]
        tally = tallies[policy]
        tally.checks += 1
        try:
            ratio = float(error)
        except ValueError:
            ratio = math.inf if status == "FAIL" else 0.0
        if tally.largest <= ratio < 1e299:
            tally.largest, tally.largest_check = ratio, check
        if status == "FAIL":
            tally.failures.append(Failure(check, basis, ratio, first))
    report = tuple(
        PolicyResult(
            policy=policy,
            status="FAIL" if tally.failures or tally.verdict != "PASS" else "PASS",
            checks=tally.checks,
            largest=tally.largest,
            largest_check=tally.largest_check,
            failures=tuple(tally.failures),
            workbook_status=tally.verdict,
        )
        for policy, tally in tallies.items()
    )
    return VerifyReport("Microsoft Excel", path, report, time.perf_counter() - begun)
