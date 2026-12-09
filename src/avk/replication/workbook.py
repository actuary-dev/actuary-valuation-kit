"""Write a replica workbook: a policy testbed, one live projection and AVK's own results.

Layout (sheet by sheet, in tab order):
- ReadMe: what the workbook is, how to audit it, provenance and limits.
- Control: the policy selector. Every projection formula reads the selected policy.
- Checks: the selected policy's projection against AVK, column by column, month by month.
- Policy: the selected policy's kernel inputs, one named cell each (`fld_...`, `key_...`).
- Testbed: every testbed policy's inputs, one row each, as AVK prepared and read them.
- AVK results: AVK's seriatim results for every testbed policy.
- Parameters, Monthly and one sheet per table: the assumptions the kernel reads.
- Proj <basis>: the projection, one column per AVK column, every cell a formula translated
  from AVK's compiled formulas (`avk.model.emit.excel`).
- AVK <basis>: AVK's values for the selected policy, cell for cell beside the projection.
- Ref <basis>: AVK's values for every testbed policy, read by the AVK sheets.
- Definitions and Constants.

Formulas and values never mix: inputs and AVK values are typed values; every calculated
number is a formula. AVK's values are read only by the AVK sheets and the checks.
"""

import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.model.compiler.explain import render
from avk.model.emit.excel import ExcelEmitter, Part, Row, TableRef, table_grid
from avk.model.ir import Col, Quantity, walk
from avk.outputs.schema import CALENDAR, POLICY, STEP
from avk.replication.capture import Capture, Key, policy_number_column
from avk.runtime.errors import OutputError

GROUP_SHARED = "shared"
HEAD = 8  # header rows above the first month on projection, AVK and Ref sheets
TESTBED_HEAD = 5
RESULTS_HEAD = 4
SCALES = "AVK scales"
SCALES_HEAD = 5  # first policy row (0-based) of AVK scales
MONTHLY_HEAD = 5
# Reference values (AVK's grids for every testbed policy) the workbook stores by default.
REFERENCE_BUDGET = 6_000_000
BIG_ERROR = "1E+300"
# Default comparison rule: |Excel - AVK| <= RelTol * |AVK| + ScaleTol * column scale.
REL_TOL = 1e-9
SCALE_TOL = 1e-12
FONT = "Aptos"
Reference = Literal["auto", "all", "outputs", "none"]


class WorkbookError(OutputError):
    """A replica that cannot be written (a name clash, a size limit)."""


def quote(sheet: str) -> str:
    return "'" + sheet.replace("'", "''") + "'"


def col_name(index: int) -> str:
    """0-based column index as letters (0 -> A)."""
    letters = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def cell(sheet: str | None, row: int, col: int, *, absolute: bool = True) -> str:
    """A1 reference to 0-based (row, col)."""
    dollar = "$" if absolute else ""
    text = f"{dollar}{col_name(col)}{dollar}{row + 1}"
    return text if sheet is None else f"{quote(sheet)}!{text}"


def area(sheet: str | None, row: int, col: int, last_row: int, last_col: int) -> str:
    first = cell(None, row, col)
    last = cell(None, last_row, last_col)
    return f"{first}:{last}" if sheet is None else f"{quote(sheet)}!{first}:{last}"


class Names:
    """Excel defined names: sanitized, prefixed and unique regardless of case."""

    def __init__(self) -> None:
        self.taken: dict[str, str] = {}

    def make(self, prefix: str, *parts: object) -> str:
        text = "_".join(str(part) for part in parts)
        text = re.sub(r"[^A-Za-z0-9_]", "_", text)
        name = f"{prefix}_{text}"[:250]
        folded = name.lower()
        if folded in self.taken:
            raise WorkbookError(f"Excel names {self.taken[folded]!r} and {name!r} would clash")
        self.taken[folded] = name
        return name


@dataclass(frozen=True)
class TablePlan:
    name: str
    sheet: str
    defined: str
    starts: tuple[str | None, ...]
    keys: tuple[str | None, ...]  # defined names of keymap axes' key lists
    sizes: tuple[int, ...]
    schedule: bool  # a policy schedule (keymap axis over testbed policies)


@dataclass
class Plan:
    """Every sheet name, defined name and cell position, fixed before anything is written."""

    capture: Capture
    names: Names = field(default_factory=Names)
    groups: tuple[str | None, ...] = ()
    proj: dict[str | None, str] = field(default_factory=dict)
    mirror: dict[str | None, str] = field(default_factory=dict)
    ref: dict[str | None, str] = field(default_factory=dict)
    location: dict[Key, tuple[str | None, int]] = field(default_factory=dict)
    fields: dict[str, str] = field(default_factory=dict)
    params: dict[tuple[str, str], str] = field(default_factory=dict)
    run_params: dict[str, str] = field(default_factory=dict)
    monthly: dict[str, str] = field(default_factory=dict)
    curves: dict[str, str] = field(default_factory=dict)
    scenarios: dict[str, str] = field(default_factory=dict)
    tables: dict[str, TablePlan] = field(default_factory=dict)
    keys: dict[tuple[str, int], str] = field(default_factory=dict)
    constants: dict[float, str] = field(default_factory=dict)
    referenced: tuple[Key, ...] = ()
    reference_mode: str = "all"


class _Addresses:
    """`avk.model.emit.excel.Addresses` for the projection sheet of one basis group."""

    def __init__(self, plan: Plan, group: str | None) -> None:
        self.plan = plan
        self.group = group

    def time(self) -> tuple[Part, ...]:
        return ("$A", Row(0))

    def column(self, key: Key, offset: int) -> tuple[Part, ...]:
        group, col = self.plan.location[key]
        prefix = "" if group == self.group else quote(self.plan.proj[group]) + "!"
        return (f"{prefix}{col_name(col)}", Row(offset))

    def field(self, name: str) -> str:
        return self.plan.fields[name]

    def param(self, basis: str, name: str) -> str:
        return self.plan.params[(basis, name)]

    def run_param(self, name: str) -> str:
        return self.plan.run_params[name]

    def monthly(self, name: str) -> str:
        return self.plan.monthly[name]

    def curve(self, name: str) -> str:
        return self.plan.curves[name]

    def scenario(self, name: str) -> str:
        return self.plan.scenarios[name]

    def table(self, name: str) -> TableRef:
        table = self.plan.tables[name]
        return TableRef(table.defined, table.starts, table.sizes)

    def key(self, table: str, axis: int) -> str:
        return self.plan.keys[(table, axis)]

    def constant(self, value: float) -> str:
        if value not in self.plan.constants:
            self.plan.constants[value] = self.plan.names.make("const", len(self.plan.constants) + 1)
        return self.plan.constants[value]


def _sheet_name(base: str, used: set[str]) -> str:
    base = re.sub(r"[\[\]:*?/\\]", "_", base).strip("'")[:31]
    name, n = base, 1
    while name.lower() in used:
        n += 1
        suffix = f"~{n}"
        name = base[: 31 - len(suffix)] + suffix
    used.add(name.lower())
    return name


def group_label(group: str | None) -> str:
    return GROUP_SHARED if group is None else group


def output_sources(capture: Capture) -> dict[Key, list[str]]:
    """The output columns each kernel column feeds (an entry, key or seriatim slice)."""
    layout = capture.kernel.layout
    found: dict[Key, list[str]] = {}

    def add(column: str, basis: str | None, output: str) -> None:
        for key in ((column, basis), (column, None)):
            if key in layout.keys:
                found.setdefault(key, []).append(output)
                return

    schema = capture.schema
    for output, column, basis in (*schema.entries, *schema.keys):
        if column not in (POLICY, STEP, CALENDAR):
            add(column, basis, output)
    for output, column, basis, step in schema.seriatim:
        add(column, basis, f"{output} (step {step})")
    return found


def seriatim_entries(capture: Capture) -> list[tuple[str, Key, int]]:
    """Seriatim outputs whose column the replica computes: (output, key, step)."""
    layout = capture.kernel.layout
    shown = set(capture.columns)
    entries = []
    for output, column, basis, step in capture.schema.seriatim:
        for key in ((column, basis), (column, None)):
            if key in layout.keys:
                if key in shown and step < capture.months:
                    entries.append((output, key, step))
                break
    return entries


def plan_workbook(
    capture: Capture, reference: Reference = "auto", budget: int = REFERENCE_BUDGET
) -> Plan:
    plan = Plan(capture)
    names = plan.names
    used: set[str] = set()
    for fixed in (
        "ReadMe",
        "Control",
        "Checks",
        "Policy",
        "Testbed",
        "AVK results",
        "Parameters",
        "Monthly",
        "Definitions",
        "Constants",
    ):
        _sheet_name(fixed, used)
    layout = capture.kernel.layout
    groups = tuple(dict.fromkeys(key[1] for key in capture.columns))
    plan.groups = groups
    for group in groups:
        label = group_label(group)
        plan.proj[group] = _sheet_name(f"Proj {label}", used)
        plan.mirror[group] = _sheet_name(f"AVK {label}", used)
        plan.ref[group] = _sheet_name(f"Ref {label}", used)
    counters = dict.fromkeys(groups, 1)
    for key in capture.columns:
        group = key[1]
        plan.location[key] = (group, counters[group])
        counters[group] += 1
    for name in layout.fields:
        plan.fields[name] = names.make("fld", name)
    for basis, name in layout.params:
        plan.params[(basis, name)] = names.make("prm", basis, name)
    for name in layout.run_params:
        plan.run_params[name] = names.make("run", name)
    for name, _ in layout.curves:
        if name in layout.monthly_params:
            plan.monthly[name] = names.make("mth", name)
        else:
            plan.curves[name] = names.make("crv", name)
    for name in layout.scen_vars:
        plan.scenarios[name] = names.make("scn", name)
    schedules = set().union(*(m.policy_schedules for m in capture.ir.manifest.values()))
    for name, rules in layout.tables:
        table = capture.inputs.tables[name]
        defined = names.make("tbl", name)
        plan.tables[name] = TablePlan(
            name=name,
            sheet=_sheet_name(f"T {name}", used),
            defined=defined,
            starts=tuple(
                names.make("tbl", name, f"start{axis}") if rule.kind == "int" else None
                for axis, rule in enumerate(rules)
            ),
            keys=tuple(
                names.make("tbl", name, f"keys{axis}")
                if rule.kind == "keymap" and name not in schedules
                else None
                for axis, rule in enumerate(rules)
            ),
            sizes=tuple(axis.size for axis in table.axes),
            schedule=name in schedules,
        )
    for table_name, axis in layout.keymaps:
        plan.keys[(table_name, axis)] = names.make("key", table_name, axis)
    plan.referenced = _referenced(capture, reference, budget)
    plan.reference_mode = (
        "all"
        if len(plan.referenced) == len(capture.columns)
        else "outputs"
        if plan.referenced
        else "none"
    )
    return plan


def _referenced(capture: Capture, reference: Reference, budget: int) -> tuple[Key, ...]:
    per_column = len(capture.policies) * capture.months
    every = capture.columns
    outputs = tuple(key for key in every if key in output_sources(capture))
    if reference == "none":
        return ()
    if reference == "all" or (reference == "auto" and per_column * len(every) <= budget):
        return every
    if reference == "outputs" or per_column * len(outputs) <= budget:
        return outputs
    raise WorkbookError(
        f"AVK's values for the testbed's output columns need {per_column * len(outputs):,} "
        f"cells, more than the budget of {budget:,}: use fewer policies or raise the budget"
    )


# ---------------------------------------------------------------------------- writing


class _Ordered:
    """A worksheet that refuses a write above its current row.

    In constant-memory mode XlsxWriter flushes a row once a later row is written and then
    silently ignores anything written to it; this turns that loss into an error.
    """

    ROW_METHODS = frozenset(
        {
            "write",
            "write_string",
            "write_number",
            "write_formula",
            "write_blank",
            "write_boolean",
            "write_url",
            "write_row",
            "write_array_formula",
            "set_row",
        }
    )

    def __init__(self, sheet: Any) -> None:
        self._sheet = sheet
        self._row = 0
        self.name = sheet.name

    def __getattr__(self, name: str) -> Any:
        method = getattr(self._sheet, name)
        if name not in self.ROW_METHODS:
            return method

        def ordered(row: int, *args: Any, **kwargs: Any) -> Any:
            if row < self._row:
                raise WorkbookError(f"{self.name}: row {row + 1} written after row {self._row + 1}")
            self._row = row
            return method(row, *args, **kwargs)

        return ordered


class _Styles:
    def __init__(self, book: Any) -> None:
        def make(**options: Any) -> Any:
            return book.add_format({"font_name": FONT, "font_size": 10, **options})

        self.title = make(bold=True, font_size=16, font_color="#16181D")
        self.note = make(italic=True, font_color="#555B66")
        self.heading = make(
            bold=True, font_size=12, font_color="#1D55C0", bottom=2, bottom_color="#1D55C0"
        )
        self.label = make(
            bold=True,
            bg_color="#F0F2F5",
            border=1,
            border_color="#E2E5EA",
            text_wrap=True,
            valign="top",
        )
        self.banner = make(bold=True, bg_color="#E5ECFA", font_color="#16181D")
        self.code = make(font_name="Consolas", font_size=8, font_color="#626A76")
        self.doc = make(font_size=8, font_color="#555B66", text_wrap=True, valign="top")
        self.text = make()
        self.wrap = make(text_wrap=True, valign="top")
        self.input = make(font_color="#1D55C0", bg_color="#FBF3E2")
        self.input_sci = make(font_color="#1D55C0", bg_color="#FBF3E2", num_format="0.0E+00")
        self.input_text = make(font_color="#1D55C0", bg_color="#FBF3E2", num_format="@")
        self.selector = make(
            bold=True,
            font_size=12,
            font_color="#1D55C0",
            bg_color="#FBF3E2",
            border=2,
            border_color="#1D55C0",
            num_format="@",
        )
        self.calc = make()
        self.link = make(font_color="#1A7F37")
        self.avk = make(font_color="#626A76", bg_color="#F0F2F5")
        self.month = make(bold=True, bg_color="#F0F2F5")
        self.error = make(num_format="0.00E+00")
        self.scale = make(num_format="0.00E+00", font_color="#626A76")
        self.status = make(bold=True, align="center")
        self.key = make(bold=True, font_size=12, align="center", border=2)
        self.hyperlink = make(font_color="#2463D9", underline=1)
        self.pass_ = make(bg_color="#E7F4EA", font_color="#1A7F37", bold=True)
        self.fail = make(bg_color="#FDECEC", font_color="#C62828", bold=True)


def _status_formats(sheet: Any, styles: _Styles, first: str) -> None:
    sheet.conditional_format(
        first, {"type": "cell", "criteria": "==", "value": '"PASS"', "format": styles.pass_}
    )
    sheet.conditional_format(
        first, {"type": "cell", "criteria": "==", "value": '"FAIL"', "format": styles.fail}
    )


def _write_value(sheet: Any, row: int, col: int, value: object, style: Any) -> None:
    if value is None:
        sheet.write_blank(row, col, None, style)
    elif isinstance(value, bool):
        sheet.write_boolean(row, col, value, style)
    elif isinstance(value, (int, float, np.integer, np.floating)):
        number = float(value)
        if math.isfinite(number):
            sheet.write_number(row, col, number, style)
        else:
            sheet.write_string(row, col, _special(number), style)
    elif isinstance(value, (date, datetime)):
        sheet.write_string(row, col, value.isoformat(), style)
    else:
        sheet.write_string(row, col, str(value), style)


def _special(value: float) -> str:
    return "NaN" if value != value else "Inf" if value > 0 else "-Inf"


def _doc(quantity: Quantity) -> str:
    return " ".join(quantity.doc.split()) if quantity.doc else ""


@dataclass(frozen=True)
class WorkbookResult:
    path: Path
    policies: int
    columns: int
    months: int
    formulas: int
    reference_mode: str
    reference_columns: int
    plan: Plan


def write_workbook(
    capture: Capture,
    path: str | Path,
    *,
    reference: Reference = "auto",
    budget: int = REFERENCE_BUDGET,
    command: str | None = None,
) -> WorkbookResult:
    """Write the replica workbook for `capture` to `path` (.xlsx)."""
    try:
        import xlsxwriter
    except ImportError as exc:  # pragma: no cover - the extra is part of the dev group
        raise WorkbookError(
            "Writing a replica needs XlsxWriter: install actuary-valuation-kit[excel]"
        ) from exc
    path = Path(path)
    if path.suffix.lower() != ".xlsx":
        raise WorkbookError("A replica workbook is an .xlsx file")
    plan = plan_workbook(capture, reference, budget)
    emitter = ExcelEmitter(capture.ir, capture.months)
    templates = {key: emitter.templates(key, _Addresses(plan, key[1])) for key in capture.columns}
    path.parent.mkdir(parents=True, exist_ok=True)
    book = xlsxwriter.Workbook(str(path), {"constant_memory": True, "strings_to_numbers": False})
    book.set_properties(
        {
            "title": f"{capture.code} replica",
            "subject": "Actuary Valuation Kit projection replica",
            "created": capture.generated.replace(tzinfo=None),
            "comments": f"Kernel {capture.kernel.identity}",
        }
    )
    book.set_calc_mode("auto")
    styles = _Styles(book)
    order = [
        "ReadMe",
        "Control",
        "Checks",
        "Policy",
        "Testbed",
        "AVK results",
        "Parameters",
        "Monthly",
        *(table.sheet for table in plan.tables.values()),
        *(plan.proj[g] for g in plan.groups),
        *(plan.mirror[g] for g in plan.groups),
        *(plan.ref[g] for g in plan.groups),
        SCALES,
        "Definitions",
        "Constants",
    ]
    exact = _exact_worksheet()
    sheets = {name: _Ordered(book.add_worksheet(name, exact)) for name in order}
    writer = _Writer(capture, plan, book, sheets, styles, templates, command)
    writer.write()
    book.close()
    return WorkbookResult(
        path=path,
        policies=len(capture.policies),
        columns=len(capture.columns),
        months=capture.months,
        formulas=writer.formulas,
        reference_mode=plan.reference_mode,
        reference_columns=len(plan.referenced),
        plan=plan,
    )


def _exact_worksheet() -> type:
    """A worksheet whose number cells read back as exactly the doubles written.
    XlsxWriter writes 16 significant digits, which can move a double by a unit in the
    last place (311.03999999999996 becomes 311.04); 17 digits are written where 16 do
    not read back exactly, as Excel itself does."""
    from xlsxwriter.worksheet import Worksheet

    class ExactWorksheet(Worksheet):  # type: ignore[misc]
        def _xml_number_element(
            self, number: float, attributes: Sequence[tuple[str, Any]] = ()
        ) -> None:
            text = f"{number:.16G}"
            if float(text) != number:
                text = f"{number:.17G}"
            attr = "".join(
                f' {key}="{self._escape_attributes(value)}"' for key, value in attributes
            )
            self.fh.write(f"<c{attr}><v>{text}</v></c>")

    return ExactWorksheet


class _Writer:
    def __init__(
        self,
        capture: Capture,
        plan: Plan,
        book: Any,
        sheets: Mapping[str, Any],
        styles: _Styles,
        templates: Mapping[Key, tuple[Any, Any, Any]],
        command: str | None,
    ) -> None:
        self.capture = capture
        self.plan = plan
        self.book = book
        self.sheets = sheets
        self.styles = styles
        self.templates = templates
        self.command = command
        self.formulas = 0
        self.quantities = {q.key: q for q in capture.ir.quantities}
        self.n = len(capture.policies)
        self.m = capture.months
        self.tb_first = TESTBED_HEAD
        self.tb_last = TESTBED_HEAD + self.n - 1
        self.check_rows: list[int] = []
        self.status_cells: list[str] = []
        self.key_columns: dict[tuple[str, int], tuple[int, int]] = {}
        # Largest |AVK value| of every column, per testbed policy (filled by reference).
        self.scales = np.zeros((len(capture.columns), self.n))

    # The sheets are written in an order that lets each formula name its cells; each
    # sheet's rows are written top to bottom (XlsxWriter's constant-memory mode).
    def write(self) -> None:
        self.parameters()
        self.monthly_inputs()
        for table in self.plan.tables.values():
            self.table(table)
        self.testbed()
        self.policy()
        self.control()
        self.results()
        for group in self.plan.groups:
            self.projection(group)
            self.reference(group)
            self.mirror(group)
        self.scale_sheet()
        self.checks()
        self.definitions()
        self.constants()
        self.readme()

    def define(self, name: str, target: str) -> None:
        self.book.define_name(name, "=" + target)

    def header(self, sheet: Any, title: str, note: str) -> None:
        sheet.set_row(0, 26)
        sheet.write_string(0, 0, title, self.styles.title)
        sheet.write_string(1, 0, note, self.styles.note)

    # -- inputs ---------------------------------------------------------------------

    def parameters(self) -> None:
        sheet = self.sheets["Parameters"]
        layout = self.capture.kernel.layout
        self.header(
            sheet,
            "Parameters",
            "Product parameters per basis and the run type's scalar parameters, as the "
            "kernel reads them. Each value cell carries the defined name the formulas use.",
        )
        bases = layout.bases
        sheet.write_row(3, 0, ["Parameter", *bases, "Defined names"], self.styles.label)
        values = {
            (basis, name): float(self.capture.inputs.params[basis][i])
            for basis in bases
            for i, name in enumerate(n for b, n in layout.params if b == basis)
        }
        names = sorted({name for _, name in layout.params})
        row = 4
        for name in names:
            sheet.write_string(row, 0, name, self.styles.text)
            defined = []
            for j, basis in enumerate(bases, 1):
                if (basis, name) in values:
                    _write_value(sheet, row, j, values[(basis, name)], self.styles.input)
                    self.define(self.plan.params[(basis, name)], cell("Parameters", row, j))
                    defined.append(self.plan.params[(basis, name)])
            sheet.write_string(row, len(bases) + 1, ", ".join(defined), self.styles.code)
            row += 1
        row += 1
        sheet.write_string(row, 0, "Run parameters", self.styles.heading)
        row += 1
        sheet.write_row(row, 0, ["Parameter", "Value", "Defined name"], self.styles.label)
        row += 1
        for name in layout.run_params:
            sheet.write_string(row, 0, name, self.styles.text)
            _write_value(sheet, row, 1, self.capture.inputs.run_params[name], self.styles.input)
            sheet.write_string(row, 2, self.plan.run_params[name], self.styles.code)
            self.define(self.plan.run_params[name], cell("Parameters", row, 1))
            row += 1
        sheet.set_column(0, 0, 40)
        sheet.set_column(1, len(bases), 16)
        sheet.set_column(len(bases) + 1, len(bases) + 1, 60)
        sheet.freeze_panes(4, 1)

    def monthly_inputs(self) -> None:
        sheet = self.sheets["Monthly"]
        layout = self.capture.kernel.layout
        self.header(
            sheet,
            "Monthly inputs",
            f"Scenario {self.capture.scenario} ({self.capture.scenario_measure}), the "
            "assumption curves and the run type's monthly parameters, one row per month.",
        )
        columns: list[tuple[str, str, str, npt.NDArray[np.float64]]] = []
        for name in layout.scen_vars:
            values = self.capture.inputs.scenarios[name][0]
            columns.append(("Scenario", name, self.plan.scenarios[name], values))
        for name, _ in layout.curves:
            values = self.capture.inputs.curves[name]
            if name in layout.monthly_params:
                columns.append(("Run parameter", name, self.plan.monthly[name], values))
            else:
                columns.append(("Curve", name, self.plan.curves[name], values))
        heads = (
            ("", self.styles.banner, 0),
            ("Month t", self.styles.label, 1),
            ("Defined name", self.styles.code, 2),
        )
        for offset, (title, style, field_index) in enumerate(heads):
            row = MONTHLY_HEAD - 3 + offset
            sheet.write_string(row, 0, title, style)
            for j, column in enumerate(columns, 1):
                sheet.write_string(row, j, str(column[field_index]), style)
        for j, (_, _, defined, values) in enumerate(columns, 1):
            self.define(
                defined,
                area("Monthly", MONTHLY_HEAD, j, MONTHLY_HEAD + len(values) - 1, j),
            )
        length = max([self.m, *(len(values) for *_, values in columns)])
        for t in range(length):
            row = MONTHLY_HEAD + t
            sheet.write_number(row, 0, t, self.styles.month)
            for j, (*_, values) in enumerate(columns, 1):
                if t < len(values):
                    _write_value(sheet, row, j, values[t], self.styles.input)
        sheet.set_column(0, 0, 9)
        sheet.set_column(1, max(1, len(columns)), 18)
        sheet.freeze_panes(MONTHLY_HEAD, 1)

    def table(self, table: TablePlan) -> None:
        sheet = self.sheets[table.sheet]
        data = self.capture.inputs.tables[table.name]
        rules = self.capture.kernel.layout.tables[
            [name for name, _ in self.capture.kernel.layout.tables].index(table.name)
        ][1]
        source = self.capture.table_sources.get(table.name, {})
        described = ", ".join(f"{k}: {v}" for k, v in source.items()) or (
            "the prepared policy schedules of the testbed" if table.schedule else "-"
        )
        self.header(sheet, f"Table {table.name}", f"Source: {described}")
        sheet.write_row(
            2,
            0,
            ["Axis", "Kind", "Start", "Size", "Below", "Above", "Unknown", "Read by", "Keys"],
            self.styles.label,
        )
        k = len(data.axes)
        for j, (axis, rule) in enumerate(zip(data.axes, rules, strict=True)):
            row = 3 + j
            sheet.write_string(row, 0, axis.name, self.styles.text)
            sheet.write_string(row, 1, axis.kind, self.styles.text)
            if axis.kind == "int":
                sheet.write_number(row, 2, int(axis.start or 0), self.styles.input)
                start = table.starts[j]
                assert start is not None
                self.define(start, cell(table.sheet, row, 2))
            sheet.write_number(row, 3, axis.size, self.styles.text)
            sheet.write_string(row, 4, str(axis.below or rule.below or "-"), self.styles.text)
            sheet.write_string(row, 5, str(axis.above or rule.above), self.styles.text)
            sheet.write_string(row, 6, str(axis.unknown or rule.unknown or "-"), self.styles.text)
            sheet.write_string(row, 7, rule.field, self.styles.code)
            keys = table.keys[j]
            if keys is not None:
                for i, value in enumerate(axis.keys):
                    _write_value(sheet, row, 8 + i, value, self.styles.input)
                self.define(keys, area(table.sheet, row, 8, row, 8 + max(len(axis.keys), 1) - 1))
            elif table.schedule and axis.kind == "keymap":
                for i, number in enumerate(self.capture.policies):
                    sheet.write_string(row, 8 + i, number, self.styles.input_text)
        top = 3 + k + 1  # header row of the value block
        rows, cols = table_grid(table.sizes)
        lead = max(k - 1, 1)
        axes = data.axes
        if k == 1:
            sheet.write_string(top, 0, axes[0].name, self.styles.label)
            sheet.write_string(top, 1, "value", self.styles.label)
        else:
            for j in range(k - 1):
                sheet.write_string(top, j, axes[j].name, self.styles.label)
            last = axes[-1]
            for i in range(last.size):
                label: object = (
                    (last.start or 0) + i
                    if last.kind == "int"
                    else self.capture.policies[i]
                    if table.schedule
                    else last.keys[i]
                )
                _write_value(sheet, top, lead + i, label, self.styles.label)
        values = np.asarray(data.values, dtype=np.float64).reshape(rows, cols)
        sizes = table.sizes
        for r in range(rows):
            row = top + 1 + r
            # The leading axes' keys of this row (row-major, the first axis outermost).
            rest, labels = r, []
            for j in range(len(sizes) - 2, -1, -1) if k > 1 else [0]:
                size = sizes[j]
                position = rest % size
                rest //= size
                axis = axes[j]
                labels.append(
                    (axis.start or 0) + position
                    if axis.kind == "int"
                    else self.capture.policies[position]
                    if table.schedule
                    else axis.keys[position]
                )
            for j, value in enumerate(reversed(labels)):
                _write_value(sheet, row, j, value, self.styles.month)
            for c in range(cols):
                _write_value(sheet, row, lead + c, values[r, c], self.styles.input)
        self.define(table.defined, area(table.sheet, top + 1, lead, top + rows, lead + cols - 1))
        sheet.set_column(0, 0, 18)
        sheet.set_column(1, lead + cols, 12)
        sheet.freeze_panes(top + 1, lead)

    def testbed(self) -> None:
        sheet = self.sheets["Testbed"]
        capture = self.capture
        layout = capture.kernel.layout
        self.header(
            sheet,
            "Testbed",
            f"{self.n} policies, one row each. Kernel fields are the prepared values AVK's "
            "kernel reads; key indices are recomputed from the tables' keys and checked "
            "against AVK's. Choose the policy to project on Control.",
        )
        prepared = capture.prepared
        groups: list[tuple[str, str, str]] = []  # (banner, header, description)
        col = 1
        field_cols: dict[str, int] = {}
        for name in layout.fields:
            field_cols[name] = col
            groups.append(("Kernel fields", name, self.plan.fields[name]))
            col += 1
        rules = dict(layout.tables)
        extra_fields: dict[str, int] = {}
        for table, axis in layout.keymaps:
            rule = rules[table][axis]
            if table in {t.name for t in self.plan.tables.values() if t.schedule}:
                continue
            if rule.field not in field_cols and rule.field not in extra_fields:
                extra_fields[rule.field] = col
                groups.append(("Key fields", rule.field, "prepared field"))
                col += 1
        for table, axis in layout.keymaps:
            self.key_columns[(table, axis)] = (col, col + 1)
            groups.append(("Key indices", f"{table} axis {axis}", "Excel: MATCH on the keys"))
            groups.append(("Key indices", f"{table} axis {axis} (AVK)", "AVK's index"))
            col += 2
        shown = set(layout.fields) | set(extra_fields) | {"Policy_Number"}
        extras = [
            name
            for name in prepared.columns
            if name not in shown and not isinstance(prepared.schema[name], pl.Array)
        ]
        extra_start = col
        for name in extras:
            groups.append(("Prepared (not read by the kernel)", name, "prepared value"))
            col += 1
        raw_start = col
        for name in capture.raw.columns:
            groups.append(("Policy record as read", name, "input value"))
            col += 1
        banner = None
        for j, (group, _, _) in enumerate(groups, 1):
            if group != banner:
                sheet.write_string(TESTBED_HEAD - 3, j, group, self.styles.banner)
                banner = group
        sheet.write_string(TESTBED_HEAD - 2, 0, "Policy_Number", self.styles.label)
        for j, (_, name, _) in enumerate(groups, 1):
            sheet.write_string(TESTBED_HEAD - 2, j, name, self.styles.label)
        sheet.write_string(TESTBED_HEAD - 1, 0, "selector key", self.styles.code)
        for j, (_, _, description) in enumerate(groups, 1):
            sheet.write_string(TESTBED_HEAD - 1, j, description, self.styles.code)
        keys_by_table = {t.name: t for t in self.plan.tables.values()}
        number_column = policy_number_column(capture.raw)
        raw_numbers = capture.raw[number_column].cast(pl.String).to_list() if number_column else []
        raw_rows = {str(number): i for i, number in enumerate(raw_numbers)}
        for p, number in enumerate(capture.policies):
            row = TESTBED_HEAD + p
            sheet.write_string(row, 0, number, self.styles.input_text)
            for name, c in field_cols.items():
                _write_value(sheet, row, c, capture.inputs.fields[name][p], self.styles.input)
            for name, c in extra_fields.items():
                _write_value(sheet, row, c, prepared[name][p], self.styles.input)
            for (table, axis), (c, avk) in self.key_columns.items():
                plan = keys_by_table[table]
                rule = rules[table][axis]
                if plan.schedule:
                    # A policy schedule's columns are the testbed's policies, in order.
                    sheet.write_number(row, c, p, self.styles.input)
                else:
                    source = field_cols.get(rule.field, extra_fields.get(rule.field))
                    assert source is not None
                    value = cell(None, row, source, absolute=False)
                    keys = plan.keys[axis]
                    assert keys is not None
                    above = {
                        "clamp": f"MATCH(MAX({keys}),{keys},0)-1",
                        "zero": "-1",
                        "error": "NA()",
                    }[rule.above]
                    unknown = "0" if rule.unknown == "first" else "NA()"
                    fallback = (
                        unknown
                        if rule.above == "error"
                        else f"IF({value}>MAX({keys}),{above},{unknown})"
                    )
                    formula = f"=IFERROR(MATCH({value},{keys},0)-1,{fallback})"
                    sheet.write_formula(row, c, formula, self.styles.calc)
                    self.formulas += 1
                _write_value(
                    sheet, row, avk, int(capture.inputs.keys[(table, axis)][p]), self.styles.avk
                )
            for j, name in enumerate(extras):
                _write_value(sheet, row, extra_start + j, prepared[name][p], self.styles.input)
            if number in raw_rows:
                values = capture.raw.row(raw_rows[number])
                for j, value in enumerate(values):
                    _write_value(sheet, row, raw_start + j, value, self.styles.input)
        sheet.set_column(0, 0, 16)
        sheet.set_column(1, col, 14)
        sheet.freeze_panes(TESTBED_HEAD, 1)

    def testbed_range(self, col: int) -> str:
        return area("Testbed", self.tb_first, col, self.tb_last, col)

    def policy(self) -> None:
        sheet = self.sheets["Policy"]
        layout = self.capture.kernel.layout
        self.header(
            sheet,
            "Selected policy",
            "The kernel's inputs for the policy chosen on Control, read from Testbed. The "
            "projection formulas use these named cells.",
        )
        sheet.write_row(3, 0, ["Input", "Value", "Defined name", "Read from"], self.styles.label)
        row = 4
        sheet.write_string(row, 0, "Policy_Number", self.styles.text)
        sheet.write_formula(row, 1, "=Selected_Policy", self.styles.link)
        self.formulas += 1
        row += 1
        for j, name in enumerate(layout.fields, 1):
            sheet.write_string(row, 0, name, self.styles.text)
            sheet.write_formula(
                row, 1, f"=INDEX({self.testbed_range(j)},Sel_Row)", self.styles.link
            )
            self.formulas += 1
            sheet.write_string(row, 2, self.plan.fields[name], self.styles.code)
            sheet.write_string(row, 3, f"Testbed column {col_name(j)}", self.styles.code)
            self.define(self.plan.fields[name], cell("Policy", row, 1))
            row += 1
        for (table, axis), (c, _) in self.key_columns.items():
            sheet.write_string(row, 0, f"key index: {table} axis {axis}", self.styles.text)
            sheet.write_formula(
                row, 1, f"=INDEX({self.testbed_range(c)},Sel_Row)", self.styles.link
            )
            self.formulas += 1
            sheet.write_string(row, 2, self.plan.keys[(table, axis)], self.styles.code)
            sheet.write_string(row, 3, f"Testbed column {col_name(c)}", self.styles.code)
            self.define(self.plan.keys[(table, axis)], cell("Policy", row, 1))
            row += 1
        sheet.set_column(0, 0, 44)
        sheet.set_column(1, 1, 18)
        sheet.set_column(2, 3, 36)
        sheet.freeze_panes(4, 0)

    def control(self) -> None:
        sheet = self.sheets["Control"]
        capture = self.capture
        self.header(
            sheet,
            f"{capture.label} ({capture.code}) replica",
            "Choose a testbed policy: every projection sheet recalculates for it, and Checks "
            "compares it with AVK's own values.",
        )
        sheet.write_string(3, 0, "Selected policy ▸", self.styles.heading)
        sheet.write_string(3, 1, capture.policies[0], self.styles.selector)
        sheet.data_validation(
            3,
            1,
            3,
            1,
            {
                "validate": "list",
                "source": "=" + area("Testbed", self.tb_first, 0, self.tb_last, 0),
                "error_title": "Not a testbed policy",
                "error_message": "Choose a policy number listed on the Testbed sheet.",
            },
        )
        self.define("Selected_Policy", cell("Control", 3, 1))
        sheet.write_string(4, 0, "Testbed row", self.styles.text)
        sheet.write_formula(
            4, 1, f"=MATCH(Selected_Policy,{self.testbed_range(0)},0)", self.styles.calc, 1
        )
        self.define("Sel_Row", cell("Control", 4, 1))
        sheet.write_string(5, 0, "Projection months", self.styles.text)
        sheet.write_number(5, 1, self.m, self.styles.input)
        self.define("Months", cell("Control", 5, 1))
        sheet.write_string(6, 0, "Rows before the policy on Ref sheets", self.styles.text)
        sheet.write_formula(6, 1, "=(Sel_Row-1)*Months", self.styles.calc, 0)
        self.define("Sel_Offset", cell("Control", 6, 1))
        self.formulas += 2
        sheet.write_string(8, 0, "All checks for this policy", self.styles.heading)
        sheet.write_formula(8, 1, "=Checks_Overall", self.styles.key, "OPEN IN EXCEL")
        sheet.write_formula(9, 1, "=Checks_Count", self.styles.text, "")
        self.formulas += 2
        _status_formats(sheet, self.styles, "B9")
        facts = [
            ("Product", f"{capture.label} ({capture.code})"),
            ("Valuation date", capture.config.valuation_date.isoformat()),
            (
                "Bases",
                ", ".join(capture.ir.bases)
                + (f" (limited to {capture.basis})" if capture.basis else ""),
            ),
            (
                "Scenario",
                f"{capture.scenario} ({capture.scenario_measure}), "
                f"{capture.scenario_index + 1} of {capture.scenario_count}",
            ),
            ("Case", capture.case or "Base"),
            ("Testbed", f"{self.n} policies"),
            ("Kernel identity", capture.kernel.identity),
        ]
        sheet.write_string(11, 0, "This workbook", self.styles.heading)
        for i, (label, value) in enumerate(facts, 12):
            sheet.write_string(i, 0, label, self.styles.text)
            sheet.write_string(i, 1, value, self.styles.text)
        row = 12 + len(facts) + 1
        sheet.write_string(row, 0, "Sheets", self.styles.heading)
        for group in self.plan.groups:
            row += 1
            target = self.plan.proj[group]
            sheet.write_url(
                row,
                0,
                f"internal:{quote(target)}!A1",
                self.styles.hyperlink,
                f"{target}: projection, {group_label(group)} basis",
            )
        sheet.set_column(0, 0, 36)
        sheet.set_column(1, 1, 70)

    def results(self) -> None:
        sheet = self.sheets["AVK results"]
        run = self.capture.run_seriatim
        self.header(
            sheet,
            "AVK results",
            "AVK's seriatim results for every testbed policy: the kernel's columns at the "
            "steps the seriatim output reports. Checks compares the selected policy's row"
            + (
                ", and every row with the completed run's seriatim file on the right."
                if run is not None
                else "."
            ),
        )
        entries = seriatim_entries(self.capture)
        outputs = [output for output, _, _ in entries]
        shown = [output for output in outputs if run is not None and output in run.columns]
        first_run = len(entries) + 2
        # AVK column and run-file column of each reconciled output.
        self.run_columns = {
            output: (outputs.index(output) + 1, first_run + i) for i, output in enumerate(shown)
        }
        if shown:
            sheet.write_string(
                RESULTS_HEAD - 3, first_run, "The run's seriatim file", self.styles.banner
            )
        sheet.write_string(RESULTS_HEAD - 2, 0, "Policy_Number", self.styles.label)
        for j, output in enumerate(outputs, 1):
            sheet.write_string(RESULTS_HEAD - 2, j, output, self.styles.label)
        for i, output in enumerate(shown):
            sheet.write_string(RESULTS_HEAD - 2, first_run + i, output, self.styles.label)
        for j, (_, key, step) in enumerate(entries, 1):
            label = key[0] if key[1] is None else f"{key[0]}@{key[1]}"
            sheet.write_string(RESULTS_HEAD - 1, j, f"{label}, step {step}", self.styles.code)
        if shown:
            assert self.capture.run_file is not None
            for i in range(len(shown)):
                sheet.write_string(
                    RESULTS_HEAD - 1, first_run + i, self.capture.run_file.name, self.styles.code
                )
        values = np.zeros((len(entries), self.n))
        if entries:
            keys = tuple(dict.fromkeys(key for _, key, _ in entries))

            def keep(start: int, stop: int, grid: npt.NDArray[np.float64]) -> None:
                for i, (_, key, step) in enumerate(entries):
                    values[i, start:stop] = grid[keys.index(key), :, step]

            self.capture.each_batch(keys, keep)
        for p, number in enumerate(self.capture.policies):
            row = RESULTS_HEAD + p
            sheet.write_string(row, 0, number, self.styles.input_text)
            for i in range(len(entries)):
                _write_value(sheet, row, i + 1, values[i, p], self.styles.avk)
            for output, (_, c) in self.run_columns.items():
                assert run is not None
                _write_value(sheet, row, c, run[output][p], self.styles.avk)
        sheet.set_column(0, 0, 16)
        sheet.set_column(1, max(1, first_run + len(shown)), 18)
        sheet.freeze_panes(RESULTS_HEAD, 1)

    # -- projection -----------------------------------------------------------------

    def column_header(self, sheet: Any, keys: Sequence[Key], group: str | None) -> None:
        """Rows 3 to 7: component, column, definition, AVK formula and source, written row
        by row (XlsxWriter's constant-memory mode drops a cell above the current row)."""
        quantities = [(self.plan.location[key][1], self.quantities[key]) for key in keys]
        sheet.write_string(2, 0, f"{group_label(group)} basis", self.styles.banner)
        owner = None
        for c, quantity in quantities:
            if quantity.owner != owner:
                sheet.write_string(2, c, quantity.owner, self.styles.banner)
                owner = quantity.owner
        rows: tuple[tuple[str, Any, Callable[[Quantity], str], Any], ...] = (
            ("Column", self.styles.label, lambda q: q.name, self.styles.label),
            ("Definition", self.styles.doc, _doc, self.styles.doc),
            ("AVK formula", self.styles.code, lambda q: "= " + render(q.expr), self.styles.code),
            ("Source", self.styles.code, lambda q: str(q.source), self.styles.code),
        )
        heights = {4: 72, 5: 30}
        for row, (title, style, text, cell_style) in enumerate(rows, 3):
            if row in heights:
                sheet.set_row(row, heights[row])
            sheet.write_string(row, 0, title, style)
            for c, quantity in quantities:
                sheet.write_string(row, c, text(quantity), cell_style)

    def group_keys(self, group: str | None) -> list[Key]:
        return [key for key in self.capture.columns if key[1] == group]

    def projection(self, group: str | None) -> None:
        name = self.plan.proj[group]
        sheet = self.sheets[name]
        sheet.set_tab_color("#0B8F80")
        sheet.set_row(0, 26)
        keys = self.group_keys(group)
        sheet.write_formula(
            0,
            0,
            f'="Projection, {group_label(group)} basis: policy "&Selected_Policy',
            self.styles.title,
            f"Projection, {group_label(group)} basis",
        )
        sheet.write_string(
            1,
            0,
            "Every cell below row 8 is a formula translated from AVK's compiled formula for "
            "its column. Row 8 shows whether the column matches AVK for this policy.",
            self.styles.note,
        )
        self.column_header(sheet, keys, group)
        sheet.write_string(HEAD - 1, 0, "Month t", self.styles.month)
        for key in keys:
            _, c = self.plan.location[key]
            sheet.write_formula(
                HEAD - 1, c, f"={self.check_status_cell(key)}", self.styles.status, ""
            )
            self.formulas += 1
        _status_formats(sheet, self.styles, area(None, HEAD - 1, 1, HEAD - 1, max(1, len(keys))))
        rendered = [(self.plan.location[key][1], self.templates[key]) for key in keys]
        for t in range(self.m):
            row = HEAD + t
            excel_row = row + 1
            sheet.write_number(row, 0, t, self.styles.month)
            which = 0 if t == 0 else 2 if t == self.m - 1 else 1
            for c, templates in rendered:
                sheet.write_formula(row, c, "=" + templates[which].render(excel_row), None, 0)
            self.formulas += len(rendered)
        sheet.set_column(0, 0, 8)
        sheet.set_column(1, max(1, len(keys)), 15)
        sheet.freeze_panes(HEAD, 1)

    def check_row_of(self, key: Key) -> int:
        return self.check_first + self.capture.columns.index(key)

    def check_status_cell(self, key: Key) -> str:
        return cell("Checks", self.check_row_of(key), STATUS_COL)

    @property
    def check_first(self) -> int:
        # Checks rows: tolerances and totals; results; a blank row; key indices (and the
        # run reconciliation); a blank row; then every column.
        summary = 1 + (self.capture.run_seriatim is not None)
        return CHECK_HEAD + len(seriatim_entries(self.capture)) + 1 + summary + 1

    def reference(self, group: str | None) -> None:
        name = self.plan.ref[group]
        sheet = self.sheets[name]
        sheet.set_tab_color("#868D9A")
        keys = self.group_keys(group)
        referenced = [key for key in keys if key in set(self.plan.referenced)]
        self.header(
            sheet,
            f"AVK reference values, {group_label(group)} basis",
            f"AVK's kernel values for every testbed policy, {self.m} rows per policy in "
            "testbed order (months 0 onwards). Read only by the AVK sheet and Checks.",
        )
        self.column_header(sheet, keys, group)
        sheet.write_string(HEAD - 1, 0, "Policy_Number", self.styles.month)
        columns = [self.plan.location[key][1] for key in referenced]
        stored = [keys.index(key) for key in referenced]
        rows = [self.capture.columns.index(key) for key in keys]

        def consume(start: int, stop: int, values: npt.NDArray[np.float64]) -> None:
            # Every column of the group is projected, for its scale; only the referenced
            # ones are stored. Batches arrive in testbed order, so rows go top to bottom.
            finite = np.where(np.isfinite(values), np.abs(values), 0.0)
            self.scales[rows, start:stop] = finite.max(axis=2, initial=0.0)
            kept = values[stored]
            for p in range(start, stop):
                number = self.capture.policies[p]
                for t in range(self.m):
                    row = HEAD + p * self.m + t
                    sheet.write_string(row, 0, number, self.styles.month)
                    for c, value in zip(columns, kept[:, p - start, t], strict=True):
                        if math.isfinite(value):
                            sheet.write_number(row, c, value)
                        else:
                            sheet.write_string(row, c, _special(float(value)))

        self.capture.each_batch(keys, consume)
        sheet.set_column(0, 0, 14)
        sheet.set_column(1, max(1, len(keys)), 15)
        sheet.freeze_panes(HEAD, 1)

    def scale_sheet(self) -> None:
        """Every column's largest |AVK value| over the projection, per testbed policy:
        the scale a check measures rounding against, kept whether or not the column's
        values are stored on a reference sheet."""
        sheet = self.sheets[SCALES]
        sheet.set_tab_color("#868D9A")
        self.header(
            sheet,
            "AVK column scales",
            "The largest |AVK value| of each column over every month, per testbed policy "
            "(values that are not finite numbers are left out). Read only by Checks.",
        )
        sheet.write_string(SCALES_HEAD - 2, 0, "Basis", self.styles.label)
        for j, (_, basis) in enumerate(self.capture.columns, 1):
            sheet.write_string(SCALES_HEAD - 2, j, group_label(basis), self.styles.label)
        sheet.write_string(SCALES_HEAD - 1, 0, "Policy_Number", self.styles.label)
        for j, (name, _) in enumerate(self.capture.columns, 1):
            sheet.write_string(SCALES_HEAD - 1, j, name, self.styles.label)
        for p, number in enumerate(self.capture.policies):
            row = SCALES_HEAD + p
            sheet.write_string(row, 0, number, self.styles.month)
            for j in range(len(self.capture.columns)):
                sheet.write_number(row, j + 1, float(self.scales[j, p]), self.styles.avk)
        sheet.set_column(0, 0, 14)
        sheet.set_column(1, max(1, len(self.capture.columns)), 15)
        sheet.freeze_panes(SCALES_HEAD, 1)

    def scale_of(self, key: Key) -> str:
        """The selected policy's stored scale for `key`."""
        j = self.capture.columns.index(key) + 1
        values = area(SCALES, SCALES_HEAD, j, SCALES_HEAD + self.n - 1, j)
        return f"INDEX({values},Sel_Row)"

    def mirror(self, group: str | None) -> None:
        name = self.plan.mirror[group]
        sheet = self.sheets[name]
        sheet.set_tab_color("#868D9A")
        sheet.set_row(0, 26)
        keys = self.group_keys(group)
        referenced = set(self.plan.referenced)
        ref = self.plan.ref[group]
        sheet.write_formula(
            0,
            0,
            f'="AVK values, {group_label(group)} basis: policy "&Selected_Policy',
            self.styles.title,
            f"AVK values, {group_label(group)} basis",
        )
        sheet.write_string(
            1,
            0,
            "AVK's own values for the selected policy, in the same cells as "
            f"{self.plan.proj[group]} (read from the reference sheet). Blank columns have no "
            "stored reference.",
            self.styles.note,
        )
        self.column_header(sheet, keys, group)
        sheet.write_string(HEAD - 1, 0, "Month t", self.styles.month)
        last = HEAD + self.n * self.m - 1
        columns = [(self.plan.location[key][1], key in referenced) for key in keys]
        for t in range(self.m):
            row = HEAD + t
            sheet.write_number(row, 0, t, self.styles.month)
            for c, stored in columns:
                if stored:
                    letter = col_name(c)
                    source = f"{quote(ref)}!{letter}${HEAD + 1}:{letter}${last + 1}"
                    sheet.write_formula(
                        row, c, f"=INDEX({source},Sel_Offset+$A{row + 1}+1)", self.styles.avk, 0
                    )
                    self.formulas += 1
        sheet.set_column(0, 0, 8)
        sheet.set_column(1, max(1, len(keys)), 15)
        sheet.freeze_panes(HEAD, 1)

    # -- checks ---------------------------------------------------------------------

    def checks(self) -> None:
        sheet = self.sheets["Checks"]
        capture = self.capture
        sheet.set_row(0, 26)
        sheet.write_formula(0, 0, '="Checks: policy "&Selected_Policy', self.styles.title, "Checks")
        sheet.write_string(
            1,
            0,
            "Each check is error ÷ tolerance (at most 1 passes): |Excel - AVK| <= RelTol x "
            "|AVK| + ScaleTol x scale. A column's scale is the largest |AVK value| of the "
            "column and of the columns its formula reads, for this policy (AVK scales "
            "keeps it for every column): rounding in a difference is relative to what was "
            "subtracted. A cell Excel cannot evaluate "
            "(#DIV/0!, #NUM!) matches only an AVK value that is not a finite number.",
            self.styles.note,
        )
        sheet.write_string(2, 0, "RelTol", self.styles.text)
        sheet.write_number(2, 1, REL_TOL, self.styles.input_sci)
        self.define("RelTol", cell("Checks", 2, 1))
        sheet.write_string(3, 0, "ScaleTol", self.styles.text)
        sheet.write_number(3, 1, SCALE_TOL, self.styles.input_sci)
        self.define("ScaleTol", cell("Checks", 3, 1))
        entries = seriatim_entries(capture)
        first_result = CHECK_HEAD
        last_column = self.check_first + len(capture.columns) - 1
        status = area(None, first_result, STATUS_COL, last_column, STATUS_COL)
        sheet.write_string(4, 0, "All checks", self.styles.heading)
        sheet.write_formula(
            4,
            STATUS_COL,
            f'=IF(COUNTIF({status},"FAIL")=0,"PASS","FAIL")',
            self.styles.key,
            "OPEN IN EXCEL",
        )
        sheet.write_formula(
            4,
            1,
            f'=COUNTIF({status},"PASS")&" pass, "&COUNTIF({status},"FAIL")&" fail, "'
            f'&COUNTIF({status},"NO REF")&" without a stored reference"',
            self.styles.text,
            "",
        )
        self.define("Checks_Overall", cell("Checks", 4, STATUS_COL))
        self.define("Checks_Count", cell("Checks", 4, 1))
        self.formulas += 2
        sheet.write_row(CHECK_HEAD - 1, 0, CHECK_HEADINGS, self.styles.label)
        row = first_result
        result_cols = {entry: j for j, entry in enumerate(entries, 1)}
        for output, key, step in entries:
            group, c = self.plan.location[key]
            proj = self.plan.proj[group]
            excel = cell(proj, HEAD + step, c)
            j = result_cols[(output, key, step)]
            results = area("AVK results", RESULTS_HEAD, j, RESULTS_HEAD + self.n - 1, j)
            r = row + 1
            sheet.write_string(row, 0, f"Result {output}", self.styles.text)
            sheet.write_url(
                row,
                1,
                f"internal:{excel}",
                self.styles.hyperlink,
                f"{proj} {col_name(c)}{HEAD + step + 1}",
            )
            sheet.write_string(row, 2, group_label(group), self.styles.text)
            sheet.write_formula(row, 3, f"=IF(ISNUMBER(J{r}),ABS(J{r}),0)", self.styles.scale, 0)
            column_scale = cell(None, self.check_row_of(key), 4)
            sheet.write_formula(row, 4, f"=MAX(D{r},{column_scale})", self.styles.scale, 0)
            sheet.write_formula(
                row, 5, "=" + self.error(f"I{r}", f"J{r}", f"E{r}"), self.styles.error, 0
            )
            sheet.write_formula(row, STATUS_COL, self.status(row), self.styles.status, "")
            sheet.write_string(row, 7, f"step {step}", self.styles.text)
            sheet.write_formula(row, 8, "=" + excel, self.styles.link, 0)
            sheet.write_formula(row, 9, f"=INDEX({results},Sel_Row)", self.styles.avk, 0)
            self.formulas += 7
            row += 1
        row += 1
        # Key indices: Excel's MATCH against AVK's dense index, over the whole testbed.
        mismatches = (
            "+".join(
                f"SUMPRODUCT(--({self.testbed_range(c)}<>{self.testbed_range(a)}))"
                for c, a in self.key_columns.values()
            )
            or "0"
        )
        self.count_check(
            sheet,
            row,
            "Key indices, every testbed policy",
            "Testbed · key indices",
            mismatches,
            "mismatched keys",
        )
        row += 1
        if self.capture.run_seriatim is not None:
            last = RESULTS_HEAD + self.n - 1
            terms = []
            for avk_col, run_col in self.run_columns.values():
                avk = area("AVK results", RESULTS_HEAD, avk_col, last, avk_col)
                run = area("AVK results", RESULTS_HEAD, run_col, last, run_col)
                terms.append(f"SUMPRODUCT(ISNUMBER({run})*(ABS({avk}-{run})>RelTol*ABS({run})))")
            self.count_check(
                sheet,
                row,
                "AVK results equal the run's seriatim file, every policy",
                "AVK results · run file",
                "+".join(terms) or "0",
                "mismatched values",
            )
            row += 1
        row += 1
        assert row == self.check_first, (row, self.check_first)
        referenced = set(self.plan.referenced)
        for key in capture.columns:
            group, c = self.plan.location[key]
            proj, mirror = self.plan.proj[group], self.plan.mirror[group]
            quantity = self.quantities[key]
            r = row + 1
            sheet.write_string(row, 0, quantity.name, self.styles.text)
            sheet.write_url(
                row,
                1,
                f"internal:{quote(proj)}!{col_name(c)}{HEAD}",
                self.styles.hyperlink,
                f"{proj} · {col_name(c)}",
            )
            sheet.write_string(row, 2, group_label(group), self.styles.text)
            sheet.write_formula(row, 3, "=" + self.scale_of(key), self.styles.scale, 0)
            operands = [cell(None, self.check_row_of(dep), 3) for dep in self.operands[key]]
            sheet.write_formula(
                row, 4, f"=MAX({','.join([f'D{r}', *operands])})", self.styles.scale, 0
            )
            self.formulas += 2
            if key in referenced:
                excel = area(proj, HEAD, c, HEAD + self.m - 1, c)
                avk = area(mirror, HEAD, c, HEAD + self.m - 1, c)
                elementwise = self.error(excel, avk, f"E{r}")
                sheet.write_array_formula(
                    row, 5, row, 5, f"{{=MAX({elementwise})}}", self.styles.error, 0
                )
                sheet.write_formula(row, STATUS_COL, self.status(row), self.styles.status, "")
                sheet.write_array_formula(
                    row,
                    7,
                    row,
                    7,
                    f'{{=IFERROR(MATCH(TRUE,{elementwise}>1,0)-1,"-")}}',
                    self.styles.text,
                    "",
                )
                self.formulas += 3
            else:
                sheet.write_string(row, STATUS_COL, "NO REF", self.styles.status)
            row += 1
        _status_formats(sheet, self.styles, area(None, 4, STATUS_COL, last_column, STATUS_COL))
        for j, width in enumerate((40, 26, 11, 13, 13, 14, 9, 12, 18, 18)):
            sheet.set_column(j, j, width)
        sheet.freeze_panes(CHECK_HEAD, 1)

    @property
    def operands(self) -> dict[Key, tuple[Key, ...]]:
        """The other columns each column's formula reads, at any month."""
        if not hasattr(self, "_operands"):
            self._operands = {
                key: tuple(
                    dict.fromkeys(
                        (node.name, node.basis)
                        for node in walk(self.quantities[key].expr)
                        if isinstance(node, Col) and (node.name, node.basis) != key
                    )
                )
                for key in self.capture.columns
            }
        return self._operands

    def count_check(
        self, sheet: Any, row: int, title: str, where: str, count: str, unit: str
    ) -> None:
        """A check that passes only when `count` (a formula) is zero; column H shows it."""
        sheet.write_string(row, 0, title, self.styles.text)
        sheet.write_string(row, 1, where, self.styles.text)
        sheet.write_formula(
            row, 5, f"=IF(IFERROR({count},1)=0,0,{BIG_ERROR})", self.styles.error, 0
        )
        sheet.write_formula(row, STATUS_COL, self.status(row), self.styles.status, "")
        sheet.write_formula(row, 7, f'=IFERROR({count},"error")&" {unit}"', self.styles.text, "")
        self.formulas += 3

    @staticmethod
    def status(row: int) -> str:
        e = f"F{row + 1}"
        return f'=IF(ISNUMBER({e}),IF({e}<=1,"PASS","FAIL"),"FAIL")'

    @staticmethod
    def error(excel: str, avk: str, scale: str) -> str:
        """Error ÷ tolerance of `excel` against `avk` (cells, or equal-sized ranges inside
        an array formula), without the leading '='."""
        allowed = f"(RelTol*ABS({avk})+ScaleTol*{scale})"
        return (
            f"IF(ISNUMBER({avk}),IF(ISNUMBER({excel}),IF({excel}={avk},0,IF({allowed}=0,"
            f"{BIG_ERROR},ABS({excel}-{avk})/{allowed})),{BIG_ERROR}),"
            f"IF(ISNUMBER({excel}),{BIG_ERROR},0))"
        )

    # -- documentation --------------------------------------------------------------

    def definitions(self) -> None:
        sheet = self.sheets["Definitions"]
        self.header(
            sheet,
            "Definitions",
            "Every projected column: its definition, AVK's formula, the Excel formula "
            "written for a middle month ({r} is the cell's own row) and the outputs it feeds.",
        )
        heads = [
            "Basis",
            "Column",
            "Component",
            "Definition",
            "AVK formula",
            "Excel formula (middle month)",
            "Source",
            "Where",
            "Feeds outputs",
        ]
        sheet.write_row(3, 0, heads, self.styles.label)
        feeds = output_sources(self.capture)
        for i, key in enumerate(self.capture.columns, 4):
            quantity = self.quantities[key]
            group, c = self.plan.location[key]
            proj = self.plan.proj[group]
            sheet.write_string(i, 0, group_label(group), self.styles.text)
            sheet.write_string(i, 1, quantity.name, self.styles.text)
            sheet.write_string(i, 2, quantity.owner, self.styles.text)
            sheet.write_string(i, 3, _doc(quantity), self.styles.wrap)
            sheet.write_string(i, 4, render(quantity.expr), self.styles.code)
            sheet.write_string(i, 5, "=" + self.templates[key][1].text, self.styles.code)
            sheet.write_string(i, 6, str(quantity.source), self.styles.code)
            sheet.write_url(
                i,
                7,
                f"internal:{quote(proj)}!{col_name(c)}{HEAD}",
                self.styles.hyperlink,
                f"{proj} · {col_name(c)}",
            )
            sheet.write_string(i, 8, ", ".join(feeds.get(key, ())), self.styles.code)
        sheet.set_column(0, 0, 10)
        sheet.set_column(1, 2, 28)
        sheet.set_column(3, 3, 60)
        sheet.set_column(4, 5, 70)
        sheet.set_column(6, 6, 44)
        sheet.set_column(7, 7, 20)
        sheet.set_column(8, 8, 50)
        sheet.freeze_panes(4, 2)

    def constants(self) -> None:
        sheet = self.sheets["Constants"]
        self.header(
            sheet,
            "Constants",
            "Numbers in AVK's formulas that need more than the 15 significant digits Excel "
            "reads in a formula: stored here at full precision and named.",
        )
        sheet.write_row(3, 0, ["Defined name", "Value"], self.styles.label)
        for i, (value, name) in enumerate(
            sorted(self.plan.constants.items(), key=lambda item: item[1]), 4
        ):
            sheet.write_string(i, 0, name, self.styles.code)
            sheet.write_number(i, 1, value, self.styles.input)
            self.define(name, cell("Constants", i, 1))
        sheet.set_column(0, 1, 24)

    def readme(self) -> None:
        from avk.replication.readme import readme_lines

        sheet = self.sheets["ReadMe"]
        sheet.set_tab_color("#16181D")
        lines = readme_lines(self.capture, self.plan, self.command)
        sheet.set_column(0, 0, 4)
        sheet.set_column(1, 1, 34)
        sheet.set_column(2, 2, 110)
        row = 0
        for kind, *content in lines:
            if kind == "title":
                sheet.set_row(row, 30)
                sheet.write_string(row, 0, content[0], self.styles.title)
            elif kind == "heading":
                row += 1
                sheet.write_string(row, 0, content[0], self.styles.heading)
            elif kind == "text":
                sheet.write_string(row, 1, content[0], self.styles.wrap)
            elif kind == "pair":
                sheet.write_string(row, 1, content[0], self.styles.text)
                sheet.write_string(row, 2, content[1], self.styles.wrap)
            elif kind == "item":
                sheet.write_string(row, 0, content[0], self.styles.text)
                sheet.write_string(row, 1, content[1], self.styles.wrap)
            row += 1
        self.sheets["Control"].activate()


CHECK_HEAD = 7  # first data row (0-based) of Checks; row 7 (1-based) holds the headings
CHECK_HEADINGS = (
    "Check",
    "Where",
    "Basis",
    "Own scale",
    "Scale",
    "Error ÷ tolerance",
    "Status",
    "First failing month",
    "Excel",
    "AVK",
)
STATUS_COL = CHECK_HEADINGS.index("Status")
