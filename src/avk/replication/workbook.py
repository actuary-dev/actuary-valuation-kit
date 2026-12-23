"""Write a replica workbook: a policy testbed, one live projection and AVK's own results.

Layout (sheet by sheet, in tab order):
- ReadMe: what the workbook is, how to audit it, provenance and limits.
- Control: the policy selector, the verdict, headline results and charts. Every projection
  formula reads the selected policy.
- Annual: the selected policy's cash flows, survivors and liabilities, year by year.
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
from calendar import monthrange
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
from avk.replication.labels import NumberKind, basis_label, component_label, number_kind, readable
from avk.replication.style import (
    CHART_COLOURS,
    FONT,
    RULE,
    TAB_ANSWER,
    TAB_AVK,
    TAB_CALC,
    TAB_GUIDE,
    TAB_INPUT,
    TEXT_2,
    Styles,
)
from avk.runtime.errors import OutputError

GROUP_SHARED = "shared"
HEAD = 9  # header rows above the first month on projection, AVK and Ref sheets
FIRST_COL = 2  # first AVK column of those sheets, after the month and its date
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
        "Annual",
        "Checks",
        "Policy",
        "Testbed",
        "AVK results",
        "Parameters",
        "Monthly",
        SCALES,
        "Definitions",
        "Constants",
    ):
        _sheet_name(fixed, used)
    layout = capture.kernel.layout
    groups = tuple(dict.fromkeys(key[1] for key in capture.columns))
    plan.groups = groups
    for group in groups:
        label = basis_label(group)
        plan.proj[group] = _sheet_name(f"Proj {label}", used)
        plan.mirror[group] = _sheet_name(f"AVK {label}", used)
        plan.ref[group] = _sheet_name(f"Ref {label}", used)
    counters = dict.fromkeys(groups, FIRST_COL)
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


# ---------------------------------------------------------------------- annual summary


@dataclass(frozen=True)
class Measure:
    """One column of the Annual sheet: a projected column, summed over a year's months
    (`flow`) or read at its end (`lives`, `liability`)."""

    key: Key
    group: Literal["flow", "lives", "liability"]
    title: str


HEADLINES = 12  # results shown on Control; Checks lists them all
ANNUAL_HEAD = 5  # first year row (0-based) of Annual
ANNUAL_GROUPS = {
    "flow": "Cash flows in the year",
    "lives": "In force at year end",
    "liability": "Liability at year end",
}
# The names products give the usual measures, best first: the first one a product has is
# shown. Benefits a product splits in two are both shown.
_FLOWS = (
    ("premium_income", "premiums"),
    ("benefit_outgo", "unit_benefit_outgo", "death_benefits"),
    ("non_unit_benefit_outgo",),
    ("expense_outgo", "renewal_expenses"),
)
_LIVES = ("lives_end", "in_force_end", "total_in_force_end")
_LIABILITIES = {
    "be": ("be_reserves", "liability_if", "net_reserve_amount"),
    "reserving": ("res_held_if", "net_reserve_amount", "gross_reserve_amount"),
}


def annual_measures(capture: Capture) -> list[Measure]:
    """The usual cash flows, survivors and liabilities among this product's columns."""
    shown = set(capture.columns)

    def find(names: Sequence[str], basis: str) -> Key | None:
        keys = ((name, layer) for name in names for layer in (basis, None))
        return next((key for key in keys if key in shown), None)

    basis = next((b for b in ("be", "reserving", "mc") if find(_LIVES + _FLOWS[0], b)), None)
    if basis is None:
        return []
    found: list[Measure] = []
    for names in _FLOWS:
        if key := find(names, basis):
            found.append(Measure(key, "flow", readable(key[0])))
    if key := find(_LIVES, basis):
        found.append(Measure(key, "lives", "Policies in force"))
    for layer, names in _LIABILITIES.items():
        if key := find(names, layer):
            title, words = readable(key[0]), basis_label(layer).lower()
            title = title if words in title.lower() else f"{title} ({words})"
            found.append(Measure(key, "liability", title))
    return found


def projection_date(start: date, months: int) -> date:
    """The date `months` after `start`: a month end stays a month end."""
    year, month = divmod(start.month - 1 + months, 12)
    year, month = start.year + year, month + 1
    last = monthrange(year, month)[1]
    at_end = start.day == monthrange(start.year, start.month)[1]
    return date(year, month, last if at_end else min(start.day, last))


def lines_needed(text: str, width: float) -> int:
    """Lines a wrapped cell `width` characters wide needs, erring on the generous side."""
    return max(1, math.ceil(len(text) / (width * 1.08)))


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
            "write_datetime",
            "merge_range",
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


def _status_formats(sheet: Any, styles: Styles, first: str) -> None:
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
    styles = Styles(book)
    order = [
        "ReadMe",
        "Control",
        "Annual",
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
        styles: Styles,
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
        # Largest |AVK value| of every column, per testbed policy, and whether all its
        # values are whole numbers (filled by reference).
        self.scales = np.zeros((len(capture.columns), self.n))
        self.whole = np.ones(len(capture.columns), dtype=bool)
        self.dates = [projection_date(capture.config.valuation_date, t) for t in range(self.m)]

    # The sheets are written in an order that lets each formula name its cells; each
    # sheet's rows are written top to bottom (XlsxWriter's constant-memory mode).
    def write(self) -> None:
        self.parameters()
        self.monthly_inputs()
        for table in self.plan.tables.values():
            self.table(table)
        self.testbed()
        self.policy()
        for group in self.plan.groups:
            self.reference(group)  # first: it measures the columns the others format
            self.projection(group)
            self.mirror(group)
        self.results()
        self.annual()
        self.control()
        self.scale_sheet()
        self.checks()
        self.definitions()
        self.constants()
        self.readme()

    def define(self, name: str, target: str) -> None:
        self.book.define_name(name, "=" + target)

    def header(
        self,
        sheet: Any,
        title: str,
        note: str,
        *,
        tab: str,
        formula: str | None = None,
        wide: bool = False,
    ) -> None:
        """The band every sheet opens with: its title, a way back to Control and what the
        sheet holds. `formula` makes the title live; `wide` prints at a readable size over
        several pages instead of fitting one page's width."""
        sheet.set_tab_color(tab)
        sheet.hide_gridlines(2)
        sheet.set_row(0, 30, self.styles.band)
        if formula is None:
            sheet.write_string(0, 0, title, self.styles.title)
        else:
            sheet.write_formula(0, 0, formula, self.styles.title, title)
        sheet.set_row(1, 20)
        if sheet.name == "Control":
            sheet.write_string(1, 0, note, self.styles.note)
        else:
            sheet.write_url(1, 0, "internal:'Control'!B4", self.styles.back, "◂ Control")
            sheet.write_string(1, 1, note, self.styles.note)
        sheet.set_landscape()
        sheet.set_paper(9)
        sheet.set_margins(left=0.4, right=0.4, top=0.5, bottom=0.6)
        sheet.set_footer(f"&L&8{self.capture.code} replica · &A&R&8Page &P of &N")
        if wide:
            sheet.set_print_scale(60)
        else:
            sheet.fit_to_pages(1, 0)

    def kind(self, key: Key) -> NumberKind:
        """How AVK's values say a column's numbers should be shown."""
        i = self.capture.columns.index(key)
        return number_kind(key[0], float(self.scales[i].max(initial=0.0)), bool(self.whole[i]))

    # -- inputs ---------------------------------------------------------------------

    def parameters(self) -> None:
        sheet = self.sheets["Parameters"]
        layout = self.capture.kernel.layout
        self.header(
            sheet,
            "Parameters",
            "Product parameters per basis and the run type's scalar parameters, as the "
            "kernel reads them. Each value cell carries the defined name the formulas use.",
            tab=TAB_INPUT,
        )
        bases = layout.bases
        sheet.write_row(
            3, 0, ["Parameter", *map(basis_label, bases), "Defined names"], self.styles.label
        )
        values = {
            (basis, name): float(self.capture.inputs.params[basis][i])
            for basis in bases
            for i, name in enumerate(n for b, n in layout.params if b == basis)
        }
        names = sorted({name for _, name in layout.params})
        row = 4
        for name in names:
            sheet.write_string(row, 0, readable(name), self.styles.plain)
            defined = []
            for j, basis in enumerate(bases, 1):
                if (basis, name) in values:
                    value = values[(basis, name)]
                    _write_value(sheet, row, j, value, self.input_style(value))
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
            sheet.write_string(row, 0, readable(name), self.styles.plain)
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
            f"Scenario {self.capture.scenario_title}, the "
            "assumption curves and the run type's monthly parameters, one row per month.",
            tab=TAB_INPUT,
            wide=True,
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
        self.header(sheet, f"Table: {readable(table.name)}", f"Source: {described}", tab=TAB_INPUT)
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
            tab=TAB_INPUT,
            wide=True,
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
            groups.append(("Key indices", f"{table}, axis {axis}", "Excel: MATCH on the keys"))
            groups.append(("Key indices", f"{table}, axis {axis}, AVK", "AVK's index"))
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
        sheet.set_row(TESTBED_HEAD - 2, 34)
        sheet.write_string(TESTBED_HEAD - 2, 0, "Policy number", self.styles.label)
        for j, (_, name, _) in enumerate(groups, 1):
            sheet.write_string(TESTBED_HEAD - 2, j, readable(name), self.styles.label_right)
        sheet.write_string(TESTBED_HEAD - 1, 0, "selector key", self.styles.code)
        for j, (_, _, description) in enumerate(groups, 1):
            sheet.write_string(TESTBED_HEAD - 1, j, description, self.styles.code_right)
        keys_by_table = {t.name: t for t in self.plan.tables.values()}
        number_column = policy_number_column(capture.raw)
        raw_numbers = capture.raw[number_column].cast(pl.String).to_list() if number_column else []
        raw_rows = {str(number): i for i, number in enumerate(raw_numbers)}
        for p, number in enumerate(capture.policies):
            row = TESTBED_HEAD + p
            sheet.write_string(row, 0, number, self.styles.input_text)
            for name, c in field_cols.items():
                value = capture.inputs.fields[name][p]
                _write_value(sheet, row, c, value, self.input_style(value))
            for name, c in extra_fields.items():
                _write_value(sheet, row, c, prepared[name][p], self.input_style(prepared[name][p]))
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
                value = prepared[name][p]
                _write_value(sheet, row, extra_start + j, value, self.input_style(value))
            if number in raw_rows:
                values = capture.raw.row(raw_rows[number])
                for j, value in enumerate(values):
                    _write_value(sheet, row, raw_start + j, value, self.input_style(value))
        sheet.set_column(0, 0, 16)
        sheet.set_column(1, col, 20)
        sheet.freeze_panes(TESTBED_HEAD, 1)

    def input_style(self, value: object) -> Any:
        """Inputs show as supplied; whole amounts from a thousand up get separators."""
        if isinstance(value, (int, float, np.integer, np.floating)) and not isinstance(value, bool):
            number = float(value)
            if abs(number) >= 1000 and number % 1 == 0:
                return self.styles.input_big
        return self.styles.input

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
            tab=TAB_INPUT,
        )
        sheet.write_row(3, 0, ["Input", "Value", "Defined name", "Read from"], self.styles.label)
        row = 4
        sheet.write_string(row, 0, "Policy number", self.styles.plain)
        sheet.write_formula(row, 1, "=Selected_Policy", self.styles.link)
        self.formulas += 1
        row += 1
        for j, name in enumerate(layout.fields, 1):
            sheet.write_string(row, 0, readable(name), self.styles.plain)
            values = self.capture.inputs.fields[name]
            big = bool(np.all(values % 1 == 0)) and float(np.max(np.abs(values))) >= 1000
            style = self.styles.link_big if big else self.styles.link
            sheet.write_formula(row, 1, f"=INDEX({self.testbed_range(j)},Sel_Row)", style)
            self.formulas += 1
            sheet.write_string(row, 2, self.plan.fields[name], self.styles.code)
            sheet.write_string(row, 3, f"Testbed column {col_name(j)}", self.styles.code)
            self.define(self.plan.fields[name], cell("Policy", row, 1))
            row += 1
        for (table, axis), (c, _) in self.key_columns.items():
            sheet.write_string(
                row, 0, f"Key index: {readable(table)}, axis {axis}", self.styles.plain
            )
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
        capture, styles = self.capture, self.styles
        self.header(
            sheet,
            f"{capture.label} ({capture.code})  ·  Excel replica of AVK",
            "Choose a testbed policy. Every sheet recalculates for it, and Checks compares each "
            "figure with AVK's own.",
            tab=TAB_ANSWER,
        )
        sheet.set_row(3, 30)
        sheet.write_string(3, 0, "Policy", styles.selector_label)
        sheet.write_string(3, 1, capture.policies[0], styles.selector)
        sheet.write_string(3, 2, f"  ◂ choose one of {self.n}", styles.note)
        sheet.data_validation(
            3,
            1,
            3,
            1,
            {
                "validate": "list",
                "source": "=" + area("Testbed", self.tb_first, 0, self.tb_last, 0),
                "input_title": "Policy to project",
                "input_message": "Choose a policy from the list.",
                "error_title": "Not a testbed policy",
                "error_message": "Choose a policy number listed on the Testbed sheet.",
            },
        )
        self.define("Selected_Policy", cell("Control", 3, 1))
        sheet.set_row(5, 30)
        sheet.write_string(5, 0, "Agreement with AVK", styles.selector_label)
        sheet.write_formula(5, 1, "=Checks_Overall", styles.verdict, "OPEN IN EXCEL")
        sheet.write_formula(5, 2, '="  "&Checks_Count', styles.note, "")
        sheet.write_formula(
            6,
            2,
            '="  Largest error: "&TEXT(Checks_Largest,"0.0E+00")&" of the tolerance"',
            styles.note,
            "",
        )
        self.formulas += 3
        _status_formats(sheet, styles, "B6")
        row = self.control_results(sheet, 8)
        row = self.control_facts(sheet, row + 1)
        row = self.control_sheets(sheet, row + 1)
        # The cells the projection reads: which testbed row, and where its months start.
        row += 1
        sheet.write_string(row, 0, "Selector workings", styles.heading)
        sheet.write_blank(row, 1, None, styles.heading)
        workings: tuple[tuple[str, str, str | int], ...] = (
            ("Testbed row", "Sel_Row", f"=MATCH(Selected_Policy,{self.testbed_range(0)},0)"),
            ("Projection months", "Months", self.m),
            ("Rows before the policy on Ref sheets", "Sel_Offset", "=(Sel_Row-1)*Months"),
        )
        for label, name, value in workings:
            row += 1
            sheet.write_string(row, 0, label, styles.muted)
            if isinstance(value, int):
                sheet.write_number(row, 1, value, styles.input)
            else:
                sheet.write_formula(row, 1, value, styles.calc, 1 if name == "Sel_Row" else 0)
                self.formulas += 1
            sheet.write_string(row, 2, name, styles.code)
            self.define(name, cell("Control", row, 1))
        for j, width in enumerate((38, 24, 22, 18, 11, 3)):
            sheet.set_column(j, j, width)
        self.control_charts(sheet)
        sheet.freeze_panes(2, 0)

    def control_results(self, sheet: Any, row: int) -> int:
        """The headline results of the selected policy, Excel beside AVK."""
        entries = seriatim_entries(self.capture)
        if not entries:
            return row
        styles = self.styles
        sheet.write_string(row, 0, "Headline results", styles.heading)
        for j in range(1, 5):
            sheet.write_blank(row, j, None, styles.heading)
        row += 1
        sheet.write_string(row, 0, "Result", styles.label)
        for j, head in enumerate(("Excel", "AVK", "Difference", "Check"), 1):
            sheet.write_string(row, j, head, styles.label_right if j < 4 else styles.label_centre)
        # Amounts first: a code or a month index is a result, but no headline.
        order = sorted(range(len(entries)), key=lambda i: self.kind(entries[i][1]) != "money")
        shown = order[:HEADLINES]
        first = row + 1
        for i in shown:
            output, key, _ = entries[i]
            row += 1
            source, kind, r = CHECK_HEAD + i, self.kind(key), row + 1
            sheet.write_string(row, 0, self.result_label(output, key), styles.text)
            excel = cell("Checks", source, EXCEL_COL)
            avk = cell("Checks", source, AVK_COL)
            sheet.write_formula(row, 1, f"={excel}", styles.number(kind, "result"), 0)
            sheet.write_formula(row, 2, f"={avk}", styles.number(kind, "result_avk"), 0)
            sheet.write_formula(
                row, 3, f'=IFERROR(B{r}-C{r},"-")', styles.number(kind, "result_avk"), 0
            )
            sheet.write_formula(row, 4, f"={cell('Checks', source, STATUS_COL)}", styles.status, "")
            self.formulas += 4
        _status_formats(sheet, styles, area(None, first, 4, row, 4))
        if len(entries) > len(shown):
            row += 1
            sheet.write_url(
                row,
                0,
                f"internal:'Checks'!A{CHECK_HEAD + 1}",
                styles.hyperlink,
                f"All {len(entries)} results on Checks",
            )
        return row + 1

    def control_facts(self, sheet: Any, row: int) -> int:
        capture, styles = self.capture, self.styles
        bases = ", ".join(basis_label(basis) for basis in capture.ir.bases)
        if capture.basis:
            bases += f" (limited to {basis_label(capture.basis)})"
        facts = [
            ("Product", f"{capture.label} ({capture.code})"),
            ("Valuation date", f"{capture.config.valuation_date:%d %B %Y}".lstrip("0")),
            ("Bases", bases),
            (
                "Scenario",
                f"{capture.scenario_title}, "
                f"{capture.scenario_index + 1} of {capture.scenario_count}",
            ),
            ("Case", capture.case or "Base"),
            ("Testbed", f"{self.n} policies, {self.m} months"),
            ("Kernel identity", capture.kernel.identity[:16] + "… (in full on ReadMe)"),
        ]
        sheet.write_string(row, 0, "This workbook", styles.heading)
        for j in range(1, 5):
            sheet.write_blank(row, j, None, styles.heading)
        for label, value in facts:
            row += 1
            sheet.write_string(row, 0, label, styles.muted)
            sheet.write_string(row, 1, value, styles.plain)
        return row + 1

    def control_sheets(self, sheet: Any, row: int) -> int:
        """Links to the sheets a reader opens first."""
        styles = self.styles
        targets = [
            ("Annual", "Cash flows, survivors and liabilities by projection year"),
            ("Checks", "Excel against AVK, column by column"),
            *(
                (self.plan.proj[group], f"Monthly projection, {basis_label(group).lower()} columns")
                for group in self.plan.groups
            ),
            ("Policy", "The selected policy's inputs"),
            ("Definitions", "What each column means, with both formulas"),
        ]
        sheet.write_string(row, 0, "Go to", styles.heading)
        for j in range(1, 5):
            sheet.write_blank(row, j, None, styles.heading)
        for target, about in targets:
            row += 1
            sheet.write_url(row, 0, f"internal:{quote(target)}!A1", styles.nav, target)
            sheet.write_string(row, 1, about, styles.plain)
        return row + 1

    def control_charts(self, sheet: Any) -> None:
        """Charts of the Annual sheet beside the results: they follow the selector."""
        last = ANNUAL_HEAD + self.years
        row, step = 3, 12  # the first chart passes two tall rows, so the next starts sooner
        for title, kind, group in (
            ("Cash flows by projection year", "column", "flow"),
            ("Policies in force at year end", "line", "lives"),
            ("Liability at year end", "line", "liability"),
        ):
            columns = [
                (j, measure) for j, measure in enumerate(self.measures, 2) if measure.group == group
            ]
            if not columns:
                continue
            chart = self.book.add_chart({"type": kind})
            for i, (j, _) in enumerate(columns):
                colour = CHART_COLOURS[i % len(CHART_COLOURS)]
                series: dict[str, Any] = {
                    "name": ["Annual", ANNUAL_HEAD - 2, j],
                    "categories": ["Annual", ANNUAL_HEAD, 0, last, 0],
                    "values": ["Annual", ANNUAL_HEAD, j, last, j],
                }
                if kind == "column":
                    series |= {"fill": {"color": colour}, "gap": 60}
                else:
                    series |= {"line": {"color": colour, "width": 2.25}}
                chart.add_series(series)
            small = {"name": FONT, "size": 9, "color": TEXT_2}
            chart.set_title(
                {
                    "name": title,
                    "overlay": False,
                    "layout": {"x": 0.02, "y": 0.03},
                    "name_font": {"name": FONT, "size": 12, "bold": True, "color": TEXT_2},
                }
            )
            chart.set_x_axis(
                {
                    "name": "Projection year",
                    "name_font": {**small, "bold": False},
                    "num_font": small,
                    "line": {"color": RULE},
                    "interval_unit": max(1, round(self.years / 12)),
                    "label_position": "low",
                }
            )
            chart.set_y_axis(
                {
                    "num_font": small,
                    "num_format": "0.00" if group == "lives" else "#,##0",
                    "line": {"none": True},
                    "major_gridlines": {"visible": True, "line": {"color": RULE, "width": 0.75}},
                }
            )
            chart.set_legend(
                {"none": True} if len(columns) == 1 else {"position": "bottom", "font": small}
            )
            chart.set_chartarea({"border": {"color": RULE}})
            chart.set_size({"width": 660, "height": 270})
            sheet.insert_chart(row, 6, chart, {"object_position": 3, "description": title})
            row, step = row + step, 14

    @property
    def years(self) -> int:
        """Projection years after the valuation date, the last one possibly short."""
        return math.ceil((self.m - 1) / 12)

    @property
    def measures(self) -> list["Measure"]:
        """The Annual sheet's columns: whichever usual cash flows, survivors and liabilities
        this product projects, on the best estimate basis where it has one."""
        if not hasattr(self, "_measures"):
            self._measures = annual_measures(self.capture)
        return self._measures

    def annual(self) -> None:
        sheet = self.sheets["Annual"]
        styles, measures = self.styles, self.measures
        self.header(
            sheet,
            "Annual summary",
            "Each projection year of the selected policy, from the monthly sheets: flows are "
            "summed over the year's months, survivors and liabilities are read at its end. Year "
            "0 is the valuation date.",
            tab=TAB_ANSWER,
            formula='="Annual summary: policy "&Selected_Policy',
        )
        sheet.set_row(ANNUAL_HEAD - 3, 18)
        banner = None
        for j, measure in enumerate(measures, 2):
            if measure.group == banner:
                sheet.write_blank(ANNUAL_HEAD - 3, j, None, styles.banner)
                continue
            banner = measure.group
            sheet.write_string(ANNUAL_HEAD - 3, j, ANNUAL_GROUPS[banner], styles.banner)
        sheet.set_row(ANNUAL_HEAD - 2, 44)
        sheet.write_string(ANNUAL_HEAD - 2, 0, "Year", styles.label)
        sheet.write_string(ANNUAL_HEAD - 2, 1, "Ending", styles.label)
        for j, measure in enumerate(measures, 2):
            sheet.write_string(ANNUAL_HEAD - 2, j, measure.title, styles.label_right)
        for j, measure in enumerate(measures, 2):
            group, c = self.plan.location[measure.key]
            sheet.write_url(
                ANNUAL_HEAD - 1,
                j,
                f"internal:{quote(self.plan.proj[group])}!{col_name(c)}{HEAD}",
                styles.code_right,
                measure.key[0].upper(),
            )
        for year in range(self.years + 1):
            row = ANNUAL_HEAD + year
            first = 0 if year == 0 else 12 * (year - 1) + 1
            last = min(12 * year, self.m - 1)
            sheet.write_number(row, 0, year, styles.month)
            sheet.write_datetime(row, 1, self.dates[last], styles.date)
            for j, measure in enumerate(measures, 2):
                group, c = self.plan.location[measure.key]
                proj = self.plan.proj[group]
                formula = (
                    f"=SUM({area(proj, HEAD + first, c, HEAD + last, c)})"
                    if measure.group == "flow"
                    else f"={cell(proj, HEAD + last, c)}"
                )
                kind = self.kind(measure.key)
                kind = "money" if measure.group == "flow" and kind != "factor" else kind
                sheet.write_formula(row, j, formula, styles.number(kind, "link"), 0)
                self.formulas += 1
        sheet.set_column(0, 0, 11)
        sheet.set_column(1, 1, 12)
        sheet.set_column(2, max(2, len(measures) + 1), 18)
        sheet.freeze_panes(ANNUAL_HEAD, 2)

    @staticmethod
    def result_label(output: str, key: Key) -> str:
        """A seriatim result as words, with its basis where its name has one."""
        name = readable(key[0])
        return name if key[1] is None else f"{name} ({basis_label(key[1]).lower()})"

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
            tab=TAB_AVK,
            wide=True,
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
        sheet.set_row(RESULTS_HEAD - 2, 44)
        sheet.write_string(RESULTS_HEAD - 2, 0, "Policy number", self.styles.label)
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
        formats = [self.styles.number(self.kind(key), "avk") for _, key, _ in entries]
        for p, number in enumerate(self.capture.policies):
            row = RESULTS_HEAD + p
            sheet.write_string(row, 0, number, self.styles.input_text)
            for i in range(len(entries)):
                _write_value(sheet, row, i + 1, values[i, p], formats[i])
            for output, (_, c) in self.run_columns.items():
                assert run is not None
                _write_value(sheet, row, c, run[output][p], formats[outputs.index(output)])
        sheet.set_column(0, 0, 16)
        sheet.set_column(1, max(1, first_run + len(shown)), 18)
        sheet.freeze_panes(RESULTS_HEAD, 1)

    # -- projection -----------------------------------------------------------------

    def column_header(self, sheet: Any, keys: Sequence[Key], group: str | None) -> None:
        """Rows 3 to 8: component, readable name, AVK's name, definition, AVK formula and
        source, written row by row (XlsxWriter's constant-memory mode drops a cell above the
        current row). The last three fold away with the outline button beside them."""
        styles = self.styles
        quantities = [(self.plan.location[key][1], self.quantities[key]) for key in keys]
        sheet.set_row(2, 18)
        sheet.write_string(2, 0, basis_label(group), styles.banner)
        sheet.write_blank(2, 1, None, styles.banner)
        owner, band = None, styles.banner_alt
        for c, quantity in quantities:
            if quantity.owner == owner:
                sheet.write_blank(2, c, None, band)  # the name before it runs across
                continue
            owner = quantity.owner
            band = styles.banner if band is styles.banner_alt else styles.banner_alt
            sheet.write_string(2, c, component_label(owner), band)
        rows: tuple[tuple[str, Any, Callable[[Quantity], str], Any], ...] = (
            ("Column", styles.label, lambda q: readable(q.name), styles.label_right),
            ("AVK name", styles.code, lambda q: q.name, styles.code),
            ("Definition", styles.doc, _doc, styles.doc),
            ("Formula", styles.code_wrap, lambda q: "= " + render(q.expr), styles.code_wrap),
            ("Source", styles.code, lambda q: str(q.source), styles.code),
        )
        heights = {3: (34, 0), 5: (72, 1), 6: (36, 1), 7: (12, 1)}
        for row, (title, style, text_of, cell_style) in enumerate(rows, 3):
            if row in heights:
                height, level = heights[row]
                sheet.set_row(row, height, None, {"level": level})
            sheet.write_string(row, 0, title, style)
            if row == 3:
                sheet.write_string(row, 1, "Month end", styles.label)
            for c, quantity in quantities:
                sheet.write_string(row, c, text_of(quantity), cell_style)

    def group_keys(self, group: str | None) -> list[Key]:
        return [key for key in self.capture.columns if key[1] == group]

    def projection(self, group: str | None) -> None:
        name = self.plan.proj[group]
        sheet = self.sheets[name]
        styles = self.styles
        keys = self.group_keys(group)
        label = basis_label(group)
        self.header(
            sheet,
            f"{label} projection",
            f"Every cell below row {HEAD} is a formula translated from AVK's compiled formula "
            f"for its column. Row {HEAD} shows whether the column agrees with AVK for this "
            "policy.",
            tab=TAB_CALC,
            formula=f'="{label} projection: policy "&Selected_Policy',
            wide=True,
        )
        self.column_header(sheet, keys, group)
        sheet.write_string(HEAD - 1, 0, "Month t", styles.month)
        sheet.write_string(HEAD - 1, 1, "Check ▸", styles.month)
        for key in keys:
            _, c = self.plan.location[key]
            sheet.write_formula(HEAD - 1, c, f"={self.check_status_cell(key)}", styles.status, "")
            self.formulas += 1
        last = FIRST_COL + max(1, len(keys)) - 1
        _status_formats(sheet, styles, area(None, HEAD - 1, FIRST_COL, HEAD - 1, last))
        rendered = [
            (
                self.plan.location[key][1],
                self.templates[key],
                styles.number(self.kind(key)),
                styles.number(self.kind(key), rule=True),
            )
            for key in keys
        ]
        for t in range(self.m):
            row = HEAD + t
            excel_row = row + 1
            anniversary = self.month_cells(sheet, row, t)
            which = 0 if t == 0 else 2 if t == self.m - 1 else 1
            for c, templates, plain, ruled in rendered:
                formula = "=" + templates[which].render(excel_row)
                sheet.write_formula(row, c, formula, ruled if anniversary else plain, 0)
            self.formulas += len(rendered)
        self.month_columns(sheet, keys)

    def month_cells(self, sheet: Any, row: int, t: int) -> bool:
        """Month t and the date it ends on; True on the first month of a projection year,
        which a line above sets apart."""
        anniversary = t % 12 == 1
        styles = self.styles
        sheet.write_number(row, 0, t, styles.month_rule if anniversary else styles.month)
        sheet.write_datetime(
            row, 1, self.dates[t], styles.date_rule if anniversary else styles.date
        )
        return anniversary

    def month_columns(self, sheet: Any, keys: Sequence[Key]) -> None:
        sheet.set_column(0, 0, 11)
        sheet.set_column(1, 1, 11)
        sheet.set_column(FIRST_COL, FIRST_COL + max(1, len(keys)) - 1, 17)
        sheet.outline_settings(True, False, True, False)
        sheet.repeat_rows(3, 4)
        sheet.repeat_columns(0, 1)
        sheet.freeze_panes(HEAD, FIRST_COL)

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
        keys = self.group_keys(group)
        referenced = [key for key in keys if key in set(self.plan.referenced)]
        self.header(
            sheet,
            f"AVK reference values: {basis_label(group).lower()}",
            f"AVK's kernel values for every testbed policy, {self.m} rows per policy in "
            "testbed order (months 0 onwards). Read only by the AVK sheet and Checks.",
            tab=TAB_AVK,
            wide=True,
        )
        self.column_header(sheet, keys, group)
        sheet.write_string(HEAD - 1, 0, "Policy", self.styles.month)
        sheet.write_string(HEAD - 1, 1, "Month t", self.styles.month)
        columns = [self.plan.location[key][1] for key in referenced]
        stored = [keys.index(key) for key in referenced]
        rows = [self.capture.columns.index(key) for key in keys]

        def consume(start: int, stop: int, values: npt.NDArray[np.float64]) -> None:
            # Every column of the group is projected, for its scale; only the referenced
            # ones are stored. Batches arrive in testbed order, so rows go top to bottom.
            finite = np.where(np.isfinite(values), np.abs(values), 0.0)
            self.scales[rows, start:stop] = finite.max(axis=2, initial=0.0)
            self.whole[rows] &= np.all(finite == np.rint(finite), axis=(1, 2))
            kept = values[stored]
            for p in range(start, stop):
                number = self.capture.policies[p]
                for t in range(self.m):
                    row = HEAD + p * self.m + t
                    sheet.write_string(row, 0, number, self.styles.month)
                    sheet.write_number(row, 1, t, self.styles.month)
                    for c, value in zip(columns, kept[:, p - start, t], strict=True):
                        if math.isfinite(value):
                            sheet.write_number(row, c, value)
                        else:
                            sheet.write_string(row, c, _special(float(value)))

        self.capture.each_batch(keys, consume)
        sheet.set_column(0, 0, 14)
        sheet.set_column(1, 1, 9)
        sheet.set_column(FIRST_COL, FIRST_COL + max(1, len(keys)) - 1, 17)
        sheet.freeze_panes(HEAD, FIRST_COL)

    def scale_sheet(self) -> None:
        """Every column's largest |AVK value| over the projection, per testbed policy:
        the scale a check measures rounding against, kept whether or not the column's
        values are stored on a reference sheet."""
        sheet = self.sheets[SCALES]
        self.header(
            sheet,
            "AVK column scales",
            "The largest |AVK value| of each column over every month, per testbed policy "
            "(values that are not finite numbers are left out). Read only by Checks.",
            tab=TAB_AVK,
            wide=True,
        )
        sheet.write_string(SCALES_HEAD - 2, 0, "Basis", self.styles.label)
        for j, (_, basis) in enumerate(self.capture.columns, 1):
            sheet.write_string(SCALES_HEAD - 2, j, basis_label(basis), self.styles.label)
        sheet.write_string(SCALES_HEAD - 1, 0, "Policy number", self.styles.label)
        for j, (name, _) in enumerate(self.capture.columns, 1):
            sheet.write_string(SCALES_HEAD - 1, j, name, self.styles.label)
        for p, number in enumerate(self.capture.policies):
            row = SCALES_HEAD + p
            sheet.write_string(row, 0, number, self.styles.month)
            for j in range(len(self.capture.columns)):
                sheet.write_number(row, j + 1, float(self.scales[j, p]), self.styles.avk)
        sheet.set_column(0, 0, 14)
        sheet.set_column(1, max(1, len(self.capture.columns)), 22)
        sheet.freeze_panes(SCALES_HEAD, 1)

    def scale_of(self, key: Key) -> str:
        """The selected policy's stored scale for `key`."""
        j = self.capture.columns.index(key) + 1
        values = area(SCALES, SCALES_HEAD, j, SCALES_HEAD + self.n - 1, j)
        return f"INDEX({values},Sel_Row)"

    def mirror(self, group: str | None) -> None:
        name = self.plan.mirror[group]
        sheet = self.sheets[name]
        styles = self.styles
        keys = self.group_keys(group)
        referenced = set(self.plan.referenced)
        ref = self.plan.ref[group]
        label = f"AVK values, {basis_label(group).lower()}"
        self.header(
            sheet,
            label,
            "AVK's own values for the selected policy, in the same cells as "
            f"{self.plan.proj[group]} (read from the reference sheet). Blank columns have no "
            "stored reference.",
            tab=TAB_AVK,
            formula=f'="{label}: policy "&Selected_Policy',
            wide=True,
        )
        self.column_header(sheet, keys, group)
        sheet.write_string(HEAD - 1, 0, "Month t", styles.month)
        sheet.write_blank(HEAD - 1, 1, None, styles.month)
        last = HEAD + self.n * self.m - 1
        columns = [
            (self.plan.location[key][1], styles.number(self.kind(key), "avk"))
            for key in keys
            if key in referenced
        ]
        for t in range(self.m):
            row = HEAD + t
            self.month_cells(sheet, row, t)
            for c, style in columns:
                letter = col_name(c)
                source = f"{quote(ref)}!{letter}${HEAD + 1}:{letter}${last + 1}"
                sheet.write_formula(row, c, f"=INDEX({source},Sel_Offset+$A{row + 1}+1)", style, 0)
                self.formulas += 1
        self.month_columns(sheet, keys)

    # -- checks ---------------------------------------------------------------------

    def checks(self) -> None:
        sheet = self.sheets["Checks"]
        capture, styles = self.capture, self.styles
        self.header(
            sheet,
            "Checks",
            "Error ÷ tolerance, at most 1 passes:  |Excel - AVK| ≤ RelTol × |AVK| + ScaleTol × "
            "scale. ReadMe section 7 explains the scale and the tolerances.",
            tab=TAB_ANSWER,
            formula='="Checks: policy "&Selected_Policy',
        )
        sheet.write_string(2, 0, "RelTol", styles.muted)
        sheet.write_number(2, 1, REL_TOL, styles.input_sci)
        self.define("RelTol", cell("Checks", 2, 1))
        sheet.write_string(3, 0, "ScaleTol", styles.muted)
        sheet.write_number(3, 1, SCALE_TOL, styles.input_sci)
        self.define("ScaleTol", cell("Checks", 3, 1))
        entries = seriatim_entries(capture)
        first_result = CHECK_HEAD
        last_column = self.check_first + len(capture.columns) - 1
        status = area(None, first_result, STATUS_COL, last_column, STATUS_COL)
        sheet.set_row(4, 26)
        sheet.write_string(4, 0, "All checks", styles.selector_label)
        sheet.write_formula(
            4,
            STATUS_COL,
            f'=IF(COUNTIF({status},"FAIL")=0,"PASS","FAIL")',
            styles.verdict,
            "OPEN IN EXCEL",
        )
        sheet.write_formula(
            4,
            1,
            f'=COUNTIF({status},"PASS")&" pass, "&COUNTIF({status},"FAIL")&" fail, "'
            f'&COUNTIF({status},"NO REF")&" without a stored reference"',
            styles.note,
            "",
        )
        errors = area(None, first_result, ERROR_COL, last_column, ERROR_COL)
        sheet.write_formula(4, ERROR_COL, f"=MAX({errors})", styles.error, 0)
        self.define("Checks_Largest", cell("Checks", 4, ERROR_COL))
        self.define("Checks_Overall", cell("Checks", 4, STATUS_COL))
        self.define("Checks_Count", cell("Checks", 4, 1))
        self.formulas += 3
        sheet.set_row(CHECK_HEAD - 1, 32)
        for j, head in enumerate(CHECK_HEADINGS):
            right = head in ("Own scale", "Scale", "Error ÷ tolerance", "Excel", "AVK")
            middle = head in ("Status", "First failing month")
            style = styles.label_right if right else styles.label_centre if middle else styles.label
            sheet.write_string(CHECK_HEAD - 1, j, head, style)
        row = first_result
        result_cols = {entry: j for j, entry in enumerate(entries, 1)}
        for output, key, step in entries:
            group, c = self.plan.location[key]
            proj = self.plan.proj[group]
            excel = cell(proj, HEAD + step, c)
            j = result_cols[(output, key, step)]
            results = area("AVK results", RESULTS_HEAD, j, RESULTS_HEAD + self.n - 1, j)
            r = row + 1
            kind = self.kind(key)
            sheet.write_string(row, 0, self.result_label(output, key), styles.plain)
            sheet.write_string(row, 1, output, styles.code)
            sheet.write_url(
                row,
                2,
                f"internal:{excel}",
                styles.hyperlink,
                f"{proj} · {col_name(c)}{HEAD + step + 1}",
            )
            sheet.write_string(row, BASIS_COL, basis_label(group), styles.plain)
            sheet.write_formula(row, OWN_COL, f"=IF(ISNUMBER(K{r}),ABS(K{r}),0)", styles.scale, 0)
            column_scale = cell(None, self.check_row_of(key), SCALE_COL)
            sheet.write_formula(row, SCALE_COL, f"=MAX(E{r},{column_scale})", styles.scale, 0)
            sheet.write_formula(
                row, ERROR_COL, "=" + self.error(f"J{r}", f"K{r}", f"F{r}"), styles.error, 0
            )
            sheet.write_formula(row, STATUS_COL, self.status(row), styles.status, "")
            sheet.write_string(row, FIRST_MONTH_COL, f"step {step}", styles.centre)
            sheet.write_formula(row, EXCEL_COL, "=" + excel, styles.number(kind, "link"), 0)
            sheet.write_formula(
                row, AVK_COL, f"=INDEX({results},Sel_Row)", styles.number(kind, "avk"), 0
            )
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
            sheet.write_string(row, 0, readable(quantity.name), styles.plain)
            sheet.write_string(row, 1, quantity.name, styles.code)
            sheet.write_url(
                row,
                2,
                f"internal:{quote(proj)}!{col_name(c)}{HEAD}",
                styles.hyperlink,
                f"{proj} · {col_name(c)}",
            )
            sheet.write_string(row, BASIS_COL, basis_label(group), styles.plain)
            sheet.write_formula(row, OWN_COL, "=" + self.scale_of(key), styles.scale, 0)
            operands = [cell(None, self.check_row_of(dep), OWN_COL) for dep in self.operands[key]]
            sheet.write_formula(
                row, SCALE_COL, f"=MAX({','.join([f'E{r}', *operands])})", styles.scale, 0
            )
            self.formulas += 2
            if key in referenced:
                excel = area(proj, HEAD, c, HEAD + self.m - 1, c)
                avk = area(mirror, HEAD, c, HEAD + self.m - 1, c)
                elementwise = self.error(excel, avk, f"F{r}")
                sheet.write_array_formula(
                    row, ERROR_COL, row, ERROR_COL, f"{{=MAX({elementwise})}}", styles.error, 0
                )
                sheet.write_formula(row, STATUS_COL, self.status(row), self.styles.status, "")
                sheet.write_array_formula(
                    row,
                    FIRST_MONTH_COL,
                    row,
                    FIRST_MONTH_COL,
                    f'{{=IFERROR(MATCH(TRUE,{elementwise}>1,0)-1,"-")}}',
                    styles.centre,
                    "",
                )
                self.formulas += 3
            else:
                sheet.write_string(row, STATUS_COL, "NO REF", self.styles.status)
            row += 1
        _status_formats(sheet, self.styles, area(None, 4, STATUS_COL, last_column, STATUS_COL))
        for j, width in enumerate((42, 34, 30, 17, 12, 12, 13, 14, 14, 18, 18)):
            sheet.set_column(j, j, width)
        sheet.autofilter(CHECK_HEAD - 1, 0, last_column, AVK_COL)
        sheet.repeat_rows(CHECK_HEAD - 1)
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
        """A check that passes only when `count` (a formula) is zero, which it also shows."""
        styles = self.styles
        sheet.write_string(row, 0, title, styles.plain)
        sheet.write_string(row, 2, where, styles.plain)
        sheet.write_formula(
            row, ERROR_COL, f"=IF(IFERROR({count},1)=0,0,{BIG_ERROR})", styles.error, 0
        )
        sheet.write_formula(row, STATUS_COL, self.status(row), styles.status, "")
        sheet.write_formula(
            row, FIRST_MONTH_COL, f'=IFERROR({count},"error")&" {unit}"', styles.plain, ""
        )
        self.formulas += 3

    @staticmethod
    def status(row: int) -> str:
        e = f"{col_name(ERROR_COL)}{row + 1}"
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
        styles = self.styles
        self.header(
            sheet,
            "Definitions",
            "Every projected column: what it means, AVK's formula, the Excel formula written "
            "for a middle month ({r} is the cell's own row) and the outputs it feeds.",
            tab=TAB_GUIDE,
        )
        heads = (
            ("Column", 34),
            ("AVK name", 28),
            ("Basis", 17),
            ("Component", 28),
            ("Definition", 60),
            ("AVK formula", 64),
            ("Excel formula (middle month)", 64),
            ("Where", 28),
            ("Feeds outputs", 44),
            ("Source", 44),
        )
        sheet.set_row(3, 22)
        for j, (head, width) in enumerate(heads):
            sheet.set_column(j, j, width)
            sheet.write_string(3, j, head, styles.label)
        feeds = output_sources(self.capture)
        for i, key in enumerate(self.capture.columns, 4):
            quantity = self.quantities[key]
            group, c = self.plan.location[key]
            proj = self.plan.proj[group]
            sheet.write_string(i, 0, readable(quantity.name), styles.strong_ruled)
            sheet.write_string(i, 1, quantity.name, styles.code_wrap)
            sheet.write_string(i, 2, basis_label(group), styles.wrap)
            sheet.write_string(i, 3, component_label(quantity.owner), styles.wrap)
            sheet.write_string(i, 4, _doc(quantity), styles.wrap)
            sheet.write_string(i, 5, render(quantity.expr), styles.code_wrap)
            sheet.write_string(i, 6, "=" + self.templates[key][1].text, styles.code_wrap)
            sheet.write_url(
                i,
                7,
                f"internal:{quote(proj)}!{col_name(c)}{HEAD}",
                styles.hyperlink_top,
                f"{proj} · {col_name(c)}",
            )
            sheet.write_string(i, 8, ", ".join(feeds.get(key, ())), styles.code_wrap)
            sheet.write_string(i, 9, str(quantity.source), styles.code)
        sheet.autofilter(3, 0, 3 + len(self.capture.columns), len(heads) - 1)
        sheet.repeat_rows(3)
        sheet.freeze_panes(4, 1)

    def constants(self) -> None:
        sheet = self.sheets["Constants"]
        self.header(
            sheet,
            "Constants",
            "Numbers in AVK's formulas that need more than the 15 significant digits Excel "
            "reads in a formula: stored here at full precision and named.",
            tab=TAB_GUIDE,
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

        sheet, styles = self.sheets["ReadMe"], self.styles
        lines = readme_lines(self.capture, self.plan, self.command)
        (_, title), *rest = lines
        self.header(
            sheet,
            title,
            "What this workbook is, how to audit with it and its limits.",
            tab=TAB_GUIDE,
        )
        widths = (12, 26, 104)
        for j, width in enumerate(widths):
            sheet.set_column(j, j, width)
        swatches = {
            "input": styles.input,
            "calc": styles.calc,
            "link": styles.link,
            "avk": styles.avk,
            "pass": styles.pass_,
        }
        row = 2
        for kind, *content in rest:
            if kind == "heading":
                row += 1
                sheet.set_row(row, 22)
                sheet.write_string(row, 0, content[0], styles.heading)
                for j in (1, 2):
                    sheet.write_blank(row, j, None, styles.heading)
            elif kind == "text":
                # A merged cell never sizes its own row, so the height comes from the length.
                sheet.set_row(row, 14.0 * lines_needed(content[0], sum(widths)) + 4)
                sheet.merge_range(row, 0, row, 2, content[0], styles.wrap)
            elif kind == "pair":
                sheet.set_row(row, 14.0 * lines_needed(content[1], widths[2]) + 2)
                sheet.merge_range(row, 0, row, 1, content[0], styles.strong_ruled)
                sheet.write_string(row, 2, content[1], styles.wrap_ruled)
            elif kind == "swatch":
                sheet.merge_range(row, 0, row, 1, content[1], swatches[content[0]])
                sheet.write_string(row, 2, content[2], styles.wrap_ruled)
            elif kind == "item":
                sheet.set_row(row, 14.0 * lines_needed(content[1], sum(widths[1:])) + 4)
                sheet.write_string(row, 0, content[0], styles.step)
                sheet.merge_range(row, 1, row, 2, content[1], styles.wrap)
            row += 1
        self.sheets["Control"].activate()


CHECK_HEAD = 7  # first data row (0-based) of Checks; row 7 (1-based) holds the headings
CHECK_HEADINGS = (
    "Check",
    "AVK name",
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
NAME_COL = CHECK_HEADINGS.index("AVK name")
BASIS_COL = CHECK_HEADINGS.index("Basis")
OWN_COL = CHECK_HEADINGS.index("Own scale")
SCALE_COL = CHECK_HEADINGS.index("Scale")
ERROR_COL = CHECK_HEADINGS.index("Error ÷ tolerance")
STATUS_COL = CHECK_HEADINGS.index("Status")
FIRST_MONTH_COL = CHECK_HEADINGS.index("First failing month")
EXCEL_COL = CHECK_HEADINGS.index("Excel")
AVK_COL = CHECK_HEADINGS.index("AVK")
