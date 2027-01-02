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
from avk.onboarding.xlsx import Cells, Number, cell_reference, model_cells
from avk.outputs.labels import readable
from avk.products.registry import ProductRegistry
from avk.replication.capture import MAX_POLICIES, Capture, capture
from avk.replication.labels import rate_column
from avk.runs.config import RunConfig
from avk.runtime.errors import AvkError, InputError

type Rows = dict[int, dict[int, str]]
type Point = tuple[str, int, str]
# Two right models that add up in another order differ by about 1e-12 of an amount, rarely more.
_SAME = 1e-9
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


def _table(
    book: Cells,
    sheet: str,
    fields: set[str],
    numeric: set[str],
    rates: set[str],
) -> dict[int, dict[str, str]]:
    """Leave every unmapped cell in the book, at its original address."""
    rows = book.get(sheet, {})
    header = rows.get(1, {})
    columns = {i: name for i, name in header.items() if name in fields}
    if not columns or len(set(columns.values())) != len(columns):
        raise InputError(f"Check the column headings on {sheet}, row 1.")
    for i in columns:
        header.pop(i)
    data: dict[int, dict[str, str]] = {}
    for r, row in rows.items():
        for i in list(row):
            if r == 1 or i not in columns:
                continue
            name, value = columns[i], row[i]
            if name in numeric and not isinstance(value, Number):
                raise InputError(f"Enter a number at {sheet}!{cell_reference(i, r)} for {name}.")
            if isinstance(value, Number) and value.percent and name not in rates:
                raise InputError(
                    f"Remove the percent sign at {sheet}!{cell_reference(i, r)} for {name}."
                )
            data.setdefault(r, {})[name] = row.pop(i)
    return data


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
        term = _take(settings, 3, 1)
        years = int(term)
        if not isinstance(term, Number) or term.percent or not 1 <= years <= 100:
            raise ValueError
    except ValueError:
        raise InputError("Use YYYY-MM-DD in Assumptions!B2 and 1 to 100 years in B3.") from None
    if _take(settings, 4, 1) != "Sheet":
        raise InputError("Put Sheet in Assumptions!B4.")
    policies = _table(
        book,
        "Policies",
        {f.name for f in contract.fields},
        {
            f.name
            for f in contract.fields
            if f.kind in {"amount", "rate", "quantity", "count", "months", "years"}
        },
        {f.name for f in contract.fields if f.kind == "rate"},
    )
    numbers = [row.get("Policy Number", "") for row in policies.values()]
    if not 1 <= len(numbers) <= MAX_POLICIES or not all(numbers):
        raise InputError(f"Give each of 1 to {MAX_POLICIES} policies a Policy Number.")
    policy_path = root / "policies.csv"
    _write(policy_path, policies)
    locations = {factory.policy_table: str(policy_path)}
    spec = factory.assumption_spec()
    wanted = {b.logical_name or name for name, b in spec.tables.items()} | {"product_parameters"}
    fiscal = None
    for r, entry in settings.items():
        if r > 4 and entry.get(0) == "Fiscal start month":
            _take(settings, r, 0)
            month = _take(settings, r, 1)
            if (
                fiscal is not None
                or not isinstance(month, Number)
                or month.percent
                or not month.isdecimal()
                or not 1 <= int(month) <= 12
            ):
                raise InputError(f"Give one fiscal start month from 1 to 12 at Assumptions!B{r}.")
            fiscal = int(month)
            continue
        if r <= 4 or entry.get(0) not in wanted:
            continue
        name, sheet = _take(settings, r, 0), _take(settings, r, 1)
        if name in locations or sheet in {"Assumptions", "Policies", "Results"}:
            raise InputError(f"Check the table and sheet at Assumptions!A{r}:B{r}.")
        fields = set(
            "age year channel section index field value key product parameter "
            "frequency lower upper smoker".split()
        )
        rows = _table(book, sheet, fields, {"age", "year"}, {"value"})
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
            "fiscal_start_month": fiscal or 1,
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
) -> tuple[str, str]:
    policy, month, name = point
    avk = values[point]
    trials = {"": avk}
    if point in switched:
        trials[f"Pay the annuity in {timing[policy].lower()}"] = switched[point]
    for label, amount in list(trials.items()):
        source = switched if label else values
        opening = source.get((policy, month, "lives_begin"), 0)
        closing = source.get((policy, month, "lives_end"))
        if name == "renewal_expenses" and opening > 0 and closing is not None:
            trials[
                (label + " then " if label else "") + "Charge renewal expenses on closing lives"
            ] = amount / opening * closing
    if name in _MONEY:
        for label, amount in list(trials.items()):
            trials[(label + " then " if label else "") + "Round the amount to cents"] = float(
                (Decimal(str(amount)) * 100).to_integral_value(rounding=ROUND_HALF_UP) / 100
            )
    del trials[""]
    found = [label for label, value in trials.items() if math.isclose(excel, value, rel_tol=_SAME)]
    details = "<br>".join(
        f"{label} = {value!r}" + (" (matches)" if label in found else "")
        for label, value in trials.items()
    )
    if math.isclose(excel, avk, rel_tol=_SAME):
        return "Numerical match with AVK", details
    if not found:
        return "Unexplained", details
    return (
        "Numerical match with several trials"
        if len(found) > 1
        else "Numerical match with " + found[0]
    ), details


def _compare(book: Cells, root: Path, product: str | None) -> str:
    run, policies = _run(book, root, product)
    names = {name for name, basis in run.columns if basis in (None, "be")}
    headers = book.get("Results", {}).get(1, {})
    columns = {name: i for i, name in headers.items() if name in names}
    rows = _table(
        book,
        "Results",
        names | {"Policy Number", "Month"},
        names | {"Month"},
        {n for n in names if rate_column(n)},
    )
    seen: set[tuple[str, int]] = set()
    compared = blank = 0
    count = sum(r > 1 for r in book["Results"])
    points: dict[Point, str] = {}
    addresses: dict[Point, str] = {}
    for r, row in rows.items():
        policy = row.get("Policy Number", "")
        step = row.get("Month", "")
        if policy not in run.policies or not step.isdecimal() or int(step) >= run.months:
            raise InputError(f"Check the policy number and projection month on Results, row {r}.")
        key = policy, int(step)
        if key in seen:
            raise InputError(f"Duplicate policy and month on Results, row {r}. Keep one row.")
        seen.add(key)
        if row.keys() & columns.keys():
            compared += 1
        elif not book["Results"][r]:
            blank += 1
        for name, value in row.items():
            if name in columns:
                point = policy, int(step), name
                address = cell_reference(columns[name], r)
                points[point] = value
                addresses[point] = address
    coverage = (
        ", ".join(
            f"{n} {label} ({n / count:.1%})"
            for n, label in (
                (compared, "compared"),
                (blank, "blank"),
                (count - compared - blank, "unmapped"),
            )
        )
        if count
        else "No data rows"
    )
    if not points:
        raise InputError(f"{coverage}. Add monthly results to Results. Check the column names.")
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
        f"<p>Fiscal start month {run.config.fiscal_start_month}. "
        f"Scenario {escape(run.scenario_title)}.</p>",
        f"<p>Results rows with data include {coverage}.</p>",
        "<p>Difference is Excel less AVK. AVK tries changes alone and together. "
        "Numerical matches cannot prove which rules Excel used. Check all matching trials. "
        "For unexplained figures, check the first affected month and the inputs it uses.</p>",
        "<table><tr><th>Policy<th>Month<th>Result<th>Excel<th>AVK<th>Difference"
        "<th>Results cell<th>Meaning<th>Trial values<th>Finding</tr>",
    ]
    matches = unexplained = 0
    for point, raw in points.items():
        policy, month, name = point
        excel = float(raw)
        avk = values[point]
        if math.isfinite(excel) and math.isfinite(avk):
            cause, details = _cause(point, excel, values, switched, timing)
            delta = f"{excel - avk:.12g}"
        else:
            cause, delta, details = "Unexplained. Check the number.", "Unavailable", ""
        matches += cause == "Numerical match with AVK"
        unexplained += cause.startswith("Unexplained")
        lines.append(
            f"<tr><td>{escape(policy)}<td>{month}<td>{escape(name)}<td>{escape(raw)}"
            f"<td>{avk:.15g}<td>{delta}<td>{addresses[point]}<td>{escape(readable(name))}"
            f"<td>{details}<td>{cause}</tr>"
        )
    lines.append("</table>")
    lines.insert(
        1,
        f"<p>{len(points)} results. {matches} match directly. "
        f"{len(points) - matches - unexplained} match trials only. {unexplained} unexplained.</p>",
    )
    for number in sorted(set(run.policies) - {p for p, _, _ in points}):
        lines.append(f"<p>No results for {escape(number)}. Add them to Results.</p>")
    return "\n".join(lines)


def excel_command(args: Namespace) -> int:
    try:
        if args.output.suffix.lower() != ".html" or (
            args.output.exists() and args.output.samefile(args.workbook)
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
        with TemporaryDirectory(dir=args.output.parent) as folder:
            draft = Path(folder) / "comparison.html"
            draft.write_text(page, encoding="utf-8")
            draft.replace(args.output)
    except OSError as error:
        raise InputError("Check the workbook and the folder for the comparison.") from error
    print(f"{'Comparison stopped' if status else 'Comparison written'}. See {args.output}")
    return status
