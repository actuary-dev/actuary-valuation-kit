"""Compare stored workbook results with the same policies in a checked AVK valuation."""

import csv
import math
from argparse import Namespace
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import numpy.typing as npt

from avk.onboarding.contracts import policy_contract
from avk.onboarding.xlsx import Cells, cell_reference, model_cells
from avk.products.registry import ProductRegistry
from avk.replication.capture import MAX_POLICIES, Capture, capture
from avk.runs.config import RunConfig
from avk.runtime.errors import AvkError, InputError

type Rows = dict[int, dict[int, str]]
type Point = tuple[str, int, str]
_MONEY = {
    "premiums",
    "death_benefits",
    "renewal_expenses",
    "maturity_benefits",
    "surrender_benefits",
    "monthly_income",
    "payments",
    "commissions",
}
_SCOPE = (
    "Only listed best-estimate and shared monthly results are checked. "
    "AVK reads saved values. It cannot verify whether Excel recalculated them "
    "or translate arbitrary formulas. Other bases and unlisted figures are outside this check."
)
_BUILD = (
    "If the product is missing, ask a connected AI to use build_product with your "
    "benefit rules and invented checks. Review and enable the product, then try again."
)


def _take(rows: Rows, row: int, column: int) -> str:
    try:
        return rows[row].pop(column)
    except KeyError:
        raise InputError(f"Fill in Assumptions!{cell_reference(column, row)}.") from None


def _table(book: Cells, sheet: str, fields: set[str]) -> dict[int, dict[str, str]]:
    """Leave every unmapped cell in the book, at its original address."""
    rows = book.get(sheet, {})
    header = rows.get(1, {})
    columns = {i: name for i, name in header.items() if name in fields}
    if not columns or len(set(columns.values())) != len(columns):
        raise InputError(f"Check the column headings on {sheet}, row 1.")
    for i in columns:
        header.pop(i)
    return {
        r: {columns[i]: row.pop(i) for i in list(row) if i in columns}
        for r, row in rows.items()
        if r > 1 and row.keys() & columns.keys()
    }


def _write(path: Path, rows: dict[int, dict[str, str]]) -> None:
    if not rows:
        raise InputError("Each input sheet needs at least one row of data.")
    with path.open("w", encoding="utf-8", newline="") as stream:
        fields = dict.fromkeys(key for row in rows.values() for key in row)
        writer = csv.DictWriter(stream, fieldnames=list(fields))
        writer.writeheader()
        writer.writerows(rows.values())


def _run(book: Cells, root: Path, product: str | None) -> tuple[Capture, dict[int, dict[str, str]]]:
    settings = book.get("Assumptions", {})
    for r, label in enumerate(("Product", "Valuation date", "Projection years", "Table"), 1):
        if _take(settings, r, 0) != label:
            raise InputError(f"Put {label} in Assumptions!A{r}.")
    code = _take(settings, 1, 1)
    factory = ProductRegistry.default().for_code(product or code)
    contract = policy_contract(factory.code)
    try:
        when = date.fromisoformat(_take(settings, 2, 1))
        years = int(_take(settings, 3, 1))
        if not 1 <= years <= 100:
            raise ValueError
    except ValueError:
        raise InputError("Use YYYY-MM-DD in Assumptions!B2 and 1 to 100 years in B3.") from None
    if _take(settings, 4, 1) != "Sheet":
        raise InputError("Put Sheet in Assumptions!B4.")
    policies = _table(book, "Policies", {f.name for f in contract.fields})
    numbers = [row.get("Policy Number", "") for row in policies.values()]
    if not 1 <= len(numbers) <= MAX_POLICIES or not all(numbers):
        raise InputError(f"Give each of 1 to {MAX_POLICIES} policies a Policy Number.")
    policy_path = root / "policies.csv"
    _write(policy_path, policies)
    locations = {factory.policy_table: str(policy_path)}
    spec = factory.assumption_spec()
    wanted = {b.logical_name or name for name, b in spec.tables.items()} | {"product_parameters"}
    for r, entry in settings.items():
        if r <= 4 or entry.get(0) not in wanted:
            continue
        name, sheet = _take(settings, r, 0), _take(settings, r, 1)
        if name in locations or sheet in {"Assumptions", "Policies", "Results"}:
            raise InputError(f"Check the table and sheet at Assumptions!A{r}:B{r}.")
        fields = set(
            "age year channel section index field value key product parameter "
            "frequency lower upper smoker".split()
        )
        rows = _table(book, sheet, fields)
        for i, row in rows.items():
            for axis in ("age", "year"):
                if axis in row and not (row[axis].isdecimal() and int(row[axis]) <= 10000):
                    raise InputError(f"Check {axis} on {sheet}, row {i}. Use 0 to 10000.")
        path = root / f"table{r}.csv"
        _write(path, rows)
        locations[name] = str(path)
    config = RunConfig.model_validate(
        {
            "Valuation_Date": when,
            "fiscal_start_month": 1,
            "Projection_Term": years,
            "Run_Type": "Valuation",
            "Products_to_run": [factory.code],
            "Output_path": root,
            "Output_seriatim_cf_flag": 0,
            "Batch_Size": MAX_POLICIES,
            "Inputs": {"Replace": locations},
        }
    )
    return capture(config, policies=numbers), policies


def _values(run: Capture, points: dict[Point, str]) -> dict[Point, float]:
    names = {name for _, _, name in points}
    if "renewal_expenses" in names:
        names.update(("lives_begin", "lives_end"))
    keys = [key for key in run.columns if key[0] in names and key[1] in (None, "be")]
    results: dict[Point, float] = {}
    indices = {key[0]: i for i, key in enumerate(keys)}
    wanted: dict[str, list[tuple[int, str]]] = {}
    for policy, month, name in points:
        items = wanted.setdefault(policy, [])
        items.append((month, name))
        if name == "renewal_expenses":
            items.extend((month, k) for k in ("lives_begin", "lives_end") if k in indices)

    def collect(start: int, stop: int, grids: npt.NDArray[np.float64]) -> None:
        for i, policy in enumerate(run.policies[start:stop]):
            for month, name in wanted.get(policy, []):
                results[policy, month, name] = float(grids[indices[name], i, month])

    run.each_batch(keys, collect)
    return results


def _cause(
    point: Point,
    excel: float,
    values: dict[Point, float],
    switched: dict[Point, float],
    timing: dict[str, str],
) -> str:
    policy, month, name = point
    avk = values[point]
    if math.isclose(excel, avk, rel_tol=1e-12):
        return "Match"
    trials = {}
    if name in _MONEY:
        trials["Round the amount to cents"] = float(
            (Decimal(str(avk)) * 100).to_integral_value(rounding=ROUND_HALF_UP) / 100
        )
    opening = values.get((policy, month, "lives_begin"), 0)
    if name == "renewal_expenses" and opening > 0 and (policy, month, "lives_end") in values:
        trials["Charge renewal expenses on closing lives"] = (
            avk / opening * values[policy, month, "lives_end"]
        )
    if point in switched:
        trials[f"Pay the annuity in {timing[policy].lower()}"] = switched[point]
    found = [label for label, value in trials.items() if math.isclose(excel, value, rel_tol=1e-12)]
    return found[0] if len(found) == 1 else "Unexplained"


def _compare(book: Cells, root: Path, product: str | None) -> str:
    run, policies = _run(book, root, product)
    names = {name for name, basis in run.columns if basis in (None, "be")}
    headers = book.get("Results", {}).get(1, {})
    columns = {name: i for i, name in headers.items() if name in names}
    rows = _table(book, "Results", names | {"Policy Number", "Month"})
    points: dict[Point, str] = {}
    addresses: dict[Point, str] = {}
    for r, row in rows.items():
        policy = row.get("Policy Number", "")
        step = row.get("Month", "")
        if policy not in run.policies or not step.isdecimal() or int(step) >= run.months:
            raise InputError(f"Check the policy number and projection month on Results, row {r}.")
        for name, value in row.items():
            if name in columns:
                point = policy, int(step), name
                address = cell_reference(columns[name], r)
                if point in points:
                    raise InputError(f"Duplicate result at Results!{address}.")
                points[point] = value
                addresses[point] = address
    if not points:
        raise InputError("Add monthly results to Results. Check the column names.")
    values = _values(run, points)
    timing: dict[str, str] = {}
    switched: dict[Point, float] = {}
    if run.factory.made_from == "DEFERRED_ANNUITY":
        for row in policies.values():
            row["Payment Timing"] = "Advance" if row["Payment Timing"] == "Arrears" else "Arrears"
            timing[row["Policy Number"]] = row["Payment Timing"]
        _write(root / "policies.csv", policies)
        switched = _values(capture(run.config, policies=run.policies), points)
    lines = [
        f"<h2>{escape(run.code)} on {run.config.valuation_date}</h2>",
        "<p>Difference is Excel less AVK. Each change is tried alone. A single match "
        "shows what reproduces the figure. It does not prove how the workbook was written. "
        "For unexplained figures, check the first affected month and the inputs it uses.</p>",
        "<table><tr><th>Policy<th>Month<th>Result<th>Excel<th>AVK<th>Difference"
        "<th>Results cell<th>Finding</tr>",
    ]
    matches = unexplained = 0
    for point, raw in points.items():
        policy, month, name = point
        try:
            excel = float(raw)
        except ValueError:
            excel = math.nan
        avk = values[point]
        if math.isfinite(excel) and math.isfinite(avk):
            cause = _cause(point, excel, values, switched, timing)
            delta = f"{excel - avk:.12g}"
        else:
            cause, delta = "Unexplained. Check the number.", "Unavailable"
        matches += cause == "Match"
        unexplained += cause.startswith("Unexplained")
        lines.append(
            f"<tr><td>{escape(policy)}<td>{month}<td>{escape(name)}<td>{escape(raw)}"
            f"<td>{avk:.15g}<td>{delta}<td>{addresses[point]}<td>{cause}</tr>"
        )
    lines.append("</table>")
    lines.insert(
        1,
        f"<p>{len(points)} results. {matches} match directly. "
        f"{len(points) - matches - unexplained} match one change. {unexplained} unexplained.</p>",
    )
    for number in sorted(set(run.policies) - {p for p, _, _ in points}):
        lines.append(f"<p>No results for {escape(number)}. Add them to Results.</p>")
    return "\n".join(lines)


def excel_command(args: Namespace) -> int:
    try:
        if (
            args.output.suffix.lower() != ".html"
            or args.output.resolve() == args.workbook.resolve()
        ):
            raise InputError("Choose a separate .html file for the comparison.")
        book = model_cells(args.workbook)
        try:
            with TemporaryDirectory() as folder:
                body = _compare(book, Path(folder), args.product)
            status = 0
        except AvkError as error:
            body = f"<p>Comparison stopped. {escape(str(error))}</p><p>{_BUILD}</p>"
            status = 1
        unused = [
            f"{sheet}!{cell_reference(c, r)}"
            for sheet, rows in book.items()
            for r, row in rows.items()
            for c in row
        ]
        page = (
            '<!doctype html><meta charset="utf-8"><title>Excel and AVK</title>'
            "<style>body{font:16px system-ui;margin:3%}td,th{padding:.4em;text-align:left}"
            "tr:nth-child(odd){background:#edf5f5}th{background:#165466;color:white}</style>"
            f"<h1>Excel and AVK</h1><p>{_SCOPE}</p>{body}"
            f"<h2>Cells AVK could not map</h2><p>{escape(', '.join(unused)) or 'None'}</p>"
        )
        args.output.write_text(page, encoding="utf-8")
    except OSError as error:
        raise InputError("Check the workbook and the folder for the comparison.") from error
    print(f"{'Comparison stopped' if status else 'Comparison written'}. See {args.output}")
    return status
