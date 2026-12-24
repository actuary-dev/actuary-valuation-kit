"""The ReadMe sheet: the guide text of `readme.csv`, then the provenance of the workbook."""

import csv
import hashlib
from importlib.metadata import PackageNotFoundError, version
from importlib.resources import files
from typing import TYPE_CHECKING

from avk.model.emit.excel import FORMULA_DIGITS
from avk.model.kernel import EMITTER
from avk.outputs.labels import run_type_label
from avk.replication.labels import basis_label

if TYPE_CHECKING:
    from avk.replication.capture import Capture
    from avk.replication.workbook import Plan

type Line = tuple[str, ...]


def _version() -> str:
    try:
        return version("actuary-valuation-kit")
    except PackageNotFoundError:  # pragma: no cover - a source checkout without metadata
        return "unknown"


def _sha256(capture: "Capture") -> str:
    if capture.config_path is None or not capture.config_path.is_file():
        return "not read from a file"
    return hashlib.sha256(capture.config_path.read_bytes()).hexdigest()


def readme_lines(capture: "Capture", plan: "Plan", command: str | None) -> list[Line]:
    from avk.replication.workbook import HEAD, REL_TOL, SCALE_TOL

    bases = ", ".join(basis_label(basis) for basis in capture.ir.bases)
    reference = {
        "all": "every column of every testbed policy",
        "outputs": "only the columns AVK's output files report (the rest are checked "
        "through them); `avk replicate --verify` checks every column outside Excel",
        "none": "none: Checks compares the seriatim results only",
    }[plan.reference_mode]
    values = {
        "label": capture.label,
        "code": capture.code,
        "head": HEAD,
        "above_head": HEAD - 1,
        "projections": ", ".join(plan.proj[g] for g in plan.groups),
        "shared": basis_label(None),
        "reference": reference,
        "digits": FORMULA_DIGITS,
        "rel_tol": f"{REL_TOL:g}",
        "scale_tol": f"{SCALE_TOL:g}",
    }
    text = files("avk.replication").joinpath("readme.csv").read_text(encoding="utf-8")
    lines: list[Line] = [
        tuple(cell.format_map(values) for cell in row)
        for row in list(csv.reader(text.splitlines()))[1:]
    ]
    lines += [
        ("heading", "8  Provenance"),
        ("pair", "AVK version", _version()),
        ("pair", "Kernel identity", capture.kernel.identity),
        ("pair", "Kernel emitter", EMITTER),
        ("pair", "Generated (UTC)", capture.generated.strftime("%Y-%m-%d %H:%M:%S")),
        ("pair", "Run configuration", str(capture.config_path or "supplied in memory")),
        ("pair", "Configuration sha256", _sha256(capture)),
        ("pair", "Run type", run_type_label(capture.config.run_type)),
        ("pair", "Valuation date", capture.config.valuation_date.isoformat()),
        ("pair", "Projection", f"{capture.months} months"),
        ("pair", "Product", f"{capture.label} ({capture.code})"),
        (
            "pair",
            "Bases",
            bases
            + (
                f"; workbook limited to {basis_label(capture.basis)} and what it reads"
                if capture.basis
                else ""
            ),
        ),
        (
            "pair",
            "Scenario",
            f"{capture.scenario_title}, path "
            f"{capture.scenario_index + 1} of {capture.scenario_count}"
            + (f", seed {capture.scenario_seed}" if capture.scenario_seed is not None else ""),
        ),
        ("pair", "Case", capture.case or "Base (no case shocks)"),
        ("pair", "Testbed", f"{len(capture.policies)} policies: " + ", ".join(capture.policies)),
        (
            "pair",
            "Columns",
            f"{len(capture.columns)} projected, "
            + ", ".join(
                f"{basis_label(g)} {sum(k[1] == g for k in capture.columns)}" for g in plan.groups
            ),
        ),
        ("pair", "Reference values", reference),
    ]
    if capture.run_file is not None:
        digest = hashlib.sha256(capture.run_file.read_bytes()).hexdigest()
        lines.append(("pair", "Run reconciled", f"{capture.run_file} (sha256 {digest})"))
    for name, digest in sorted(capture.fingerprints.items()):
        lines.append(("pair", f"Input {name}", f"sha256 {digest}"))
    for note in capture.notes:
        lines.append(("pair", "AVK note", note))
    lines += [
        ("heading", "9  Regenerate"),
        ("text", command or "avk replicate <run config> --policies ... --output <file>.xlsx"),
    ]
    return lines
