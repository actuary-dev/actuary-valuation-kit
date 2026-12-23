"""The ReadMe sheet's text: purpose, use, conventions, limits and provenance."""

import hashlib
from importlib.metadata import PackageNotFoundError, version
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

    proj = ", ".join(plan.proj[g] for g in plan.groups)
    bases = ", ".join(basis_label(basis) for basis in capture.ir.bases)
    reference = {
        "all": "every column of every testbed policy",
        "outputs": "only the columns AVK's output files report (the rest are checked "
        "through them); `avk replicate --verify` checks every column outside Excel",
        "none": "none: Checks compares the seriatim results only",
    }[plan.reference_mode]
    lines: list[Line] = [
        ("title", f"{capture.label} ({capture.code}): AVK projection replica"),
        (
            "text",
            "Actuary Valuation Kit (AVK) valuation projection, recalculated in Excel "
            "formulas for one policy at a time.",
        ),
        ("heading", "1  What this workbook is"),
        (
            "text",
            "A working paper for auditing AVK. It holds a testbed of in-force policies "
            "and recalculates AVK's monthly projection for the policy chosen on Control, "
            "every column of it, as Excel formulas. The formulas are generated from the "
            "same compiled formulas AVK's projection kernel is built from, so the "
            "workbook follows AVK's code: regenerate it after any change to AVK and it "
            "shows the new calculation.",
        ),
        (
            "text",
            "Checks compares every column and month with the values AVK itself "
            "computed for the same policy, inputs and scenario. A PASS means Excel, "
            "given AVK's inputs, reproduces AVK's numbers from the formulas shown.",
        ),
        ("heading", "2  How to use it"),
        (
            "item",
            "1",
            "On Control, choose a policy in cell B4 (the list holds the testbed). "
            "Every projection sheet recalculates for it; nothing else changes.",
        ),
        (
            "item",
            "2",
            "Read Checks. The top line passes only if every column, every month, "
            f"agrees with AVK. Row {HEAD} of each projection sheet repeats its column's "
            "status; a failing column names its first failing month.",
        ),
        (
            "item",
            "3",
            "To follow a number, select it and use Formulas > Trace Precedents. "
            "Inputs are named cells (fld_ policy fields, prm_ parameters, tbl_ "
            "tables, crv_ curves, scn_ scenario, run_/mth_ run parameters).",
        ),
        (
            "item",
            "4",
            f"Rows 3 to {HEAD - 1} of a projection sheet give each column's component, "
            "readable name, AVK name, definition, AVK formula and source line; the outline "
            "button on the left folds the last three away. Definitions lists them all "
            "with the Excel formula written for a middle month.",
        ),
        (
            "item",
            "5",
            "Blue on cream cells are inputs. Changing one shows its effect, and "
            "Checks will then fail: it compares with AVK's values for the inputs "
            "as supplied.",
        ),
        (
            "item",
            "6",
            f"Projection sheets: {proj}. AVK <basis> sheets hold AVK's values for "
            "the selected policy in the same cells, for side-by-side comparison.",
        ),
        ("heading", "3  Sheets"),
        (
            "pair",
            "Control",
            "The policy selector, the verdict, headline results, charts and links.",
        ),
        ("pair", "Annual", "The selected policy's flows, survivors and liabilities by year."),
        (
            "pair",
            "Checks",
            "Excel against AVK: seriatim results, key indices, then every "
            "column (scale, error ÷ tolerance, status, first failing month).",
        ),
        ("pair", "Policy", "The selected policy's kernel inputs, as named cells."),
        (
            "pair",
            "Testbed",
            "Every testbed policy: kernel fields, key indices (recomputed "
            "from the tables' keys and compared with AVK's), the prepared "
            "values the kernel does not read and the policy record as read.",
        ),
        ("pair", "AVK results", "AVK's seriatim results for every testbed policy."),
        ("pair", "Parameters", "Product parameters per basis and the run type's parameters."),
        ("pair", "Monthly", "The scenario path, assumption curves and monthly run parameters."),
        (
            "pair",
            "T <table>",
            "Each assumption table the kernel reads, with its axes, rules and source.",
        ),
        (
            "pair",
            "Proj <basis>",
            f"The projection; {basis_label(None)} holds the columns every "
            "basis shares. Month t = 0 is the valuation date.",
        ),
        ("pair", "AVK <basis>", "AVK's values for the selected policy (formulas reading Ref)."),
        ("pair", "Ref <basis>", f"AVK's values for the testbed: {reference}."),
        (
            "pair",
            "AVK scales",
            "Each column's largest |AVK value| per testbed policy: the scales Checks uses.",
        ),
        (
            "pair",
            "Definitions",
            "Every column: definition, formulas, source and the outputs it feeds.",
        ),
        ("pair", "Constants", f"Formula numbers needing more than {FORMULA_DIGITS} digits."),
        ("heading", "4  Colour key"),
        ("swatch", "input", "Blue on cream", "An input value, as AVK read or prepared it."),
        ("swatch", "calc", "Black", "A formula on its own sheet."),
        ("swatch", "link", "Teal", "A formula reading another sheet."),
        ("swatch", "avk", "Grey", "AVK's own value: a reference, never read by a calculation."),
        ("swatch", "pass", "PASS", "A check result for the selected policy; FAIL is red."),
        (
            "text",
            "Tabs follow the same idea: ink for guidance, saffron for answers, blue for "
            "inputs, teal for calculation and grey for AVK's values. A dash is an exact zero, "
            "brackets are negative, and every cell keeps its full precision.",
        ),
        ("heading", "5  How the formulas are written"),
        (
            "text",
            "Each AVK column is a formula of the projection month t and of other columns "
            "at t, t-1 (prev) or t+1 (nxt). prev at t = 0 and nxt at the last month use "
            "the default the formula states. Backward recursions (reserves) read the "
            "next row; forward ones the previous row; Excel resolves the order itself.",
        ),
        (
            "text",
            "Every operation keeps AVK's order of evaluation: each binary operation is "
            "bracketed, a ** b is POWER(a, b), a // b is INT(a/b), a % b is MOD(a, b), "
            "comparisons and and/or/not give 1 or 0, if_ is IF, clip is MIN(MAX()). A "
            "table read is INDEX on the table's value block; an integer index is "
            "INT(index) - start clamped to the table (AVK's rule), and a 'zero' rule "
            "returns 0 outside the table. Keyed axes read the policy's key index.",
        ),
        ("heading", "6  What the workbook takes as given"),
        (
            "text",
            "The workbook recalculates AVK's projection kernel. These steps happen "
            "before or after it and appear as values, with their sources:",
        ),
        (
            "item",
            "-",
            "Data preparation: the policy record becomes the prepared model point "
            "(Testbed shows both).",
        ),
        (
            "item",
            "-",
            "Assumption loading: tables as loaded and validated; curves as the "
            "monthly schedules built from their annual tables.",
        ),
        ("item", "-", "Scenario generation: the chosen path's values (Monthly)."),
        (
            "item",
            "-",
            "Output writing and book totals: AVK's files sum or slice these columns; "
            "Definitions shows which column feeds which output.",
        ),
        (
            "item",
            "-",
            "IFRS 17 measurement and stress capital run types, other scenarios and "
            "the policies outside the testbed.",
        ),
        ("heading", "7  Arithmetic"),
        (
            "text",
            "Excel and AVK both use IEEE double precision. Excel may differ in the last "
            "bits of EXP, LN and POWER and sets a sum of nearly cancelling terms to zero; "
            f"the check tolerates this: |Excel - AVK| <= RelTol x |AVK| + ScaleTol x "
            f"scale, RelTol = {REL_TOL:g} and ScaleTol = {SCALE_TOL:g} by default "
            "(editable on Checks). Where AVK's value is an infinity or NaN, Excel shows "
            "an error such as #DIV/0!; the check accepts that pairing only. A column's scale "
            "is the largest |AVK value| of the column and of the columns its formula reads, "
            "for the selected policy (AVK scales keeps it for every column): rounding in a "
            "difference is relative to what was subtracted. fma(a, b, c) "
            "is rounded once by AVK and twice by Excel (a*b+c).",
        ),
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
