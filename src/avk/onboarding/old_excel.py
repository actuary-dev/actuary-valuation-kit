"""Compare stored workbook results with the same policies in a checked AVK valuation."""

import csv
import math
from argparse import Namespace
from collections import Counter
from dataclasses import replace
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import numpy as np
import numpy.typing as npt

from avk.onboarding.contracts import policy_contract
from avk.onboarding.excel_map import (
    Model,
    Point,
    Reader,
    Table,
    WorkbookMap,
    compare_command,
    confirm,
    describe,
    guesses,
    parse_map,
    read_json,
    read_model,
    unsure,
    write_json,
)
from avk.onboarding.excel_suggest import suggest_map
from avk.onboarding.xlsx import Cells, Number, Stored, cell_reference, model_cells
from avk.outputs.labels import readable
from avk.products.registry import ProductRegistry
from avk.replication.capture import MAX_POLICIES, Capture, capture
from avk.replication.labels import rate_column
from avk.runs.config import RunConfig
from avk.runtime.errors import AvkError, InputError

type Rows = dict[int, dict[int, str]]
# Two right models that add up in another order differ by about 1e-12 of an amount, rarely more.
_SAME = 1e-9
_MATCH = "Numerical match with AVK"
_LAYOUT = ("Product", "Valuation date", "Projection years", "Table")  # Assumptions, A1 to A4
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
) -> Table:
    """Leave every unmapped cell in the book, at its original address."""
    rows = book.get(sheet, {})
    header = rows.get(1, {})
    columns = {i: name for i, name in header.items() if name in fields}
    if not columns or len(set(columns.values())) != len(columns):
        raise InputError(f"Check the column headings on {sheet}, row 1.")
    for i in columns:
        header.pop(i)
    data: Table = {}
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


def _write(path: Path, rows: Table) -> None:
    if not rows:
        raise InputError("Each input sheet needs at least one row of data.")
    with path.open("w", encoding="utf-8", newline="") as stream:
        fields = dict.fromkeys(key for row in rows.values() for key in row)
        writer = csv.DictWriter(stream, fieldnames=list(fields))
        writer.writeheader()
        writer.writerows(rows.values())


def _fixed(book: Cells, product: str | None) -> Model:
    """The inputs of a workbook that follows AVK's own sheet layout."""
    settings = book.get("Assumptions", {})
    for r, label in enumerate(_LAYOUT, 1):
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
    spec = factory.assumption_spec()
    wanted = {b.logical_name or name for name, b in spec.tables.items()} | {"product_parameters"}
    tables: dict[str, Table] = {}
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
        if name in tables or sheet in {"Assumptions", "Policies", "Results"}:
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
        tables[name] = rows
    return Model(factory.code, when, years, fiscal or 1, policies, tables)


def _run(model: Model, root: Path) -> Capture:
    factory = ProductRegistry.default().for_code(model.product)
    numbers = [row.get("Policy Number", "") for row in model.policies.values()]
    if not 1 <= len(numbers) <= MAX_POLICIES or not all(numbers):
        raise InputError(f"Give each of 1 to {MAX_POLICIES} policies a Policy Number.")
    locations = {}
    for i, (name, rows) in enumerate(
        {factory.policy_table: model.policies, **model.tables}.items()
    ):
        path = root / f"table{i}.csv"
        _write(path, rows)
        locations[name] = str(path)
    config = RunConfig.model_validate(
        {
            "Valuation_Date": model.when,
            "fiscal_start_month": model.fiscal,
            "Projection_Term": model.years,
            "Run_Type": "Valuation",
            "Products_to_run": [factory.code],
            "Output_path": root,
            "Output_seriatim_cf_flag": 0,
            "Batch_Size": MAX_POLICIES,
            "Inputs": {"Replace": locations},
        }
    )
    return capture(config, policies=numbers)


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
) -> tuple[str, str, list[str]]:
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
        return _MATCH, details, found
    if not found:
        return "Unexplained", details, found
    return (
        (
            "Numerical match with several trials"
            if len(found) > 1
            else "Numerical match with " + found[0]
        ),
        details,
        found,
    )


def _fixed_results(book: Cells, run: Capture) -> tuple[dict[Point, str], str]:
    """The figures on Results that AVK also calculates, and how many rows hold one."""
    names = {name for name, basis in run.columns if basis in (None, "be")}
    headers = book.get("Results", {}).get(1, {})
    columns = {name for name in headers.values() if name in names}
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
    for r, row in rows.items():
        policy = row.get("Policy Number", "")
        step = row.get("Month", "")
        if policy not in run.policies or not step.isdecimal() or int(step) >= run.months:
            raise InputError(f"Check the policy number and projection month on Results, row {r}.")
        key = policy, int(step)
        if key in seen:
            raise InputError(f"Duplicate policy and month on Results, row {r}. Keep one row.")
        seen.add(key)
        if row.keys() & columns:
            compared += 1
        elif not book["Results"][r]:
            blank += 1
        points.update(((*key, name), value) for name, value in row.items() if name in columns)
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
    return points, f"Results rows with data include {coverage}."


def _mapped_results(points: dict[Point, Stored], run: Capture) -> tuple[dict[Point, str], str]:
    names = {name for name, basis in run.columns if basis in (None, "be")}
    for policy, _, name in points:
        if name not in names:
            raise InputError(f"{run.code} has no monthly figure {name}. Check figures in the map.")
        if policy not in run.policies:
            raise InputError(f"Results name policy {policy}, which is not in the policy block.")
    kept: dict[Point, str] = {p: v for p, v in points.items() if 0 <= p[1] < run.months}
    if not kept:
        raise InputError("No mapped result falls in the projection. Check the months in the map.")
    months = {month for _, month, _ in kept}
    text = f"The map gives {len(kept)} figures between month {min(months)} and month {max(months)}."
    if len(points) > len(kept):
        text += f" {len(points) - len(kept)} more fall outside the projection and are left out."
    return kept, text


def _filled_in(model: Model, points: dict[Point, str], values: dict[Point, float]) -> str:
    """Name AVK's example values in the run, and prove which compared figures they move."""
    groups: dict[str, dict[str, set[int]]] = {}
    fixed: dict[str, None] = {}
    for table, rows in model.filled.items():
        for i in rows:
            row = model.tables[table][i]
            label = (v for k, v in row.items() if k not in ("age", "year", "value", "product"))
            # An expense band starts at its own key, so that value cannot move alone.
            if row.get("field") != "sa" and float(row["value"]):
                groups.setdefault(table, {}).setdefault(" ".join(label), set()).add(i)
            else:
                fixed[table] = None
    if not groups and not fixed:
        return ""

    def moved(chosen: dict[str, set[int]], share: float = 0.5) -> set[str] | None:
        tables = {
            table: {
                i: row | {"value": repr(float(row["value"]) * share)}
                if i in chosen.get(table, ())
                else row
                for i, row in rows.items()
            }
            for table, rows in model.tables.items()
        }
        try:
            with TemporaryDirectory() as folder:
                trial = _values(_run(replace(model, tables=tables), Path(folder)), points)
        except AvkError:
            return None
        return {point[2] for point in points if trial[point] != values[point]}

    found, untested = [], []
    whole = {table: set().union(*parts.values()) for table, parts in groups.items()}
    for table in groups if moved(whole) != set() else ():
        if moved({table: whole[table]}) == set():
            continue
        for keys, rows in groups[table].items():
            # A switch is on or off and an age is whole, so half of one may be no value at all.
            trials = (moved({table: rows}, share) for share in (0.5, 0.9, 0.0))
            names = next((names for names in trials if names is not None), None)
            if names is None:
                untested.append(f"{table} {keys}".strip())
            elif names:
                found.append(f"{table} {keys}".strip() + f": {', '.join(sorted(names))}")
    text = (
        "<p>Your map does not give every value AVK needs. AVK's invented example fills values in "
        f"{escape(', '.join(dict.fromkeys([*groups, *fixed])))}. AVK changed them and ran again"
    )
    if fixed:
        text += f", but not the zeros and the starts of expense bands in {escape(', '.join(fixed))}"
    text += ". "
    if untested:
        text += f"It could not change {escape(', '.join(untested))}. Check that value. "
    if not found:
        return text + "No compared figure moved.</p>"
    return (
        text + "These move compared figures. Add each to the map with the value in your model. "
        "If it has none, use 0 for an amount and 1 for a loading.</p><ul>"
        + "".join(f"<li>{escape(line)}</li>" for line in found)
        + "</ul>"
    )


def _summary(findings: dict[str, list[tuple[str, list[str], float]]]) -> str:
    """One line for each figure: the change that accounts for every month that differs."""
    lines = ["<table><tr><th>Figure<th>Compared<th>Match AVK<th>What accounts for the rest</tr>"]
    for name, rows in findings.items():
        rest = [(found, ratio) for cause, found, ratio in rows if cause != _MATCH]
        fits = Counter(label for found, _ in rest for label in set(found))
        ratios = [ratio for _, ratio in rest]
        text = "No change that AVK tried" if rest else "Nothing differs"
        if fits:
            best = [label for label in sorted(fits) if fits[label] == max(fits.values())]
            least = min(label.count(" then ") for label in best)
            text = " or ".join(label for label in best if label.count(" then ") == least)
            text += f" ({max(fits.values())} of {len(rest)})"
        elif rest and all(math.isclose(r, ratios[0], rel_tol=_SAME) for r in ratios):
            text = f"Where they differ, Excel is {ratios[0]:.9g} times AVK. Check unit and sign"
        cells = (readable(name), len(rows), len(rows) - len(rest), text)
        lines.append("<tr class=figure><td>" + "<td>".join(escape(str(c)) for c in cells) + "</tr>")
    return "\n".join([*lines, "</table>"])


def _compare(
    model: Model, run: Capture, points: dict[Point, str], coverage: str, root: Path
) -> str:
    values = _values(run, points)
    timing: dict[str, str] = {}
    switched: dict[Point, float] = {}
    if run.factory.made_from == "DEFERRED_ANNUITY":
        policies = {i: dict(row) for i, row in model.policies.items()}
        for row in policies.values():
            row["Payment Timing"] = "Advance" if row["Payment Timing"] == "Arrears" else "Arrears"
            timing[row["Policy Number"]] = row["Payment Timing"]
        _write(root / "table0.csv", policies)
        switched = _values(capture(run.config, policies=run.policies), points)
    lines = [
        "<h2>Every figure</h2>",
        "<p>Difference is Excel less AVK. AVK tries changes alone and together. "
        "Numerical matches cannot prove which rules Excel used. Check all matching trials. "
        "For unexplained figures, check the first affected month and the inputs it uses.</p>",
        "<table><tr><th>Policy<th>Month<th>Result<th>Excel<th>AVK<th>Difference"
        "<th>Results cell<th>Meaning<th>Trial values<th>Finding</tr>",
    ]
    findings: dict[str, list[tuple[str, list[str], float]]] = {}
    for point, raw in points.items():
        policy, month, name = point
        excel = float(raw)
        avk = values[point]
        found: list[str] = []
        if math.isfinite(excel) and math.isfinite(avk):
            cause, details, found = _cause(point, excel, values, switched, timing)
            delta = f"{excel - avk:.12g}"
        else:
            cause, delta, details = "Unexplained. Check the number.", "Unavailable", ""
        findings.setdefault(name, []).append((cause, found, excel / avk if avk else math.nan))
        address = raw.at.removeprefix("Results!") if isinstance(raw, Stored) else ""
        lines.append(
            f"<tr><td>{escape(policy)}<td>{month}<td>{escape(name)}<td>{escape(raw)}"
            f"<td>{avk:.15g}<td>{delta}<td>{escape(address)}<td>{escape(readable(name))}"
            f"<td>{details}<td>{cause}</tr>"
        )
    lines.append("</table>")
    for number in sorted(set(run.policies) - {p for p, _, _ in points}):
        lines.append(f"<p>No results for {escape(number)}. Add them to Results.</p>")
    causes = [cause for rows in findings.values() for cause, _, _ in rows]
    matches = causes.count(_MATCH)
    unexplained = sum(cause.startswith("Unexplained") for cause in causes)
    head = [
        f"<h2>{escape(run.code)} on {run.config.valuation_date}</h2>",
        f"<p>{len(points)} results. {matches} match directly. "
        f"{len(points) - matches - unexplained} match trials only. {unexplained} unexplained.</p>",
        f"<p>Fiscal start month {run.config.fiscal_start_month}. "
        f"Scenario {escape(run.scenario_title)}.</p>",
        f"<p>{coverage}</p>",
        _summary(findings),
        _filled_in(model, points, values),
    ]
    return "\n".join([*head, *lines])


def _unused(book: Cells) -> str:
    cells = (
        f"{sheet}!{cell_reference(c, r)}"
        for sheet, rows in book.items()
        for r, row in rows.items()
        for c in row
    )
    return f"<h2>Cells AVK could not map</h2><p>{escape(', '.join(cells)) or 'None'}</p>"


def _left_out(reader: Reader, chosen: WorkbookMap) -> str:
    """Cells of a mapped workbook outside the map, by sheet: a whole model has too many to list."""
    lines = [f"<li>{escape(line)}</li>" for line in chosen.not_placed]
    for sheet, rows in reader.cells.items():
        places = dict.fromkeys(
            value.at
            for row in rows.values()
            for value in row.values()
            if isinstance(value, Stored) and value.at not in reader.used
        )
        if places:
            some = ", ".join(place.rpartition("!")[2] for place in list(places)[:6])
            more = ", ..." if len(places) > 6 else ""
            lines.append(f"<li>{escape(sheet)}: {len(places)} cells ({some}{more})</li>")
    return f"<h2>What the map leaves out</h2><ul>{''.join(lines) or '<li>Nothing</li>'}</ul>"


def _checked_map(args: Namespace) -> WorkbookMap | None:
    """The map, once every guess in it is confirmed. Otherwise list what waits."""
    if args.confirm:
        confirm(args.map, args.confirm)
    data = read_json(args.map)
    chosen = parse_map(data)
    waiting = unsure(data)
    if not waiting:
        return chosen
    print(f"Nothing was compared. {args.map} has guesses that wait for you.")
    _ask(waiting, args.workbook, args.map)
    return None


def _ask(waiting: list[tuple[int, str, dict[str, Any]]], workbook: Path, file: Path) -> None:
    """List the unsure guesses, and the command that confirms them."""
    print(f"Unsure: {len(waiting)}. Check each one in your workbook.")
    for number, name, item in waiting:
        print(f"  {number}. {name}: {describe(item)}")
    print(
        f"Correct {file} where a guess is wrong. Then confirm the numbers that are right, or all:"
    )
    print(f"  {compare_command(workbook, file)}")


def _suggest(args: Namespace) -> int:
    """Write a first map. Show what is sure, what found no place and what waits for a person."""
    if args.map or args.confirm or args.output:
        raise InputError("Use --suggest-map first. Compare with --map after you checked the map.")
    file = args.suggest_map
    if file.exists():
        raise InputError(f"{file} exists. Choose another name, so that your map stays.")
    book = model_cells(args.workbook, as_is=True)
    settings = book.get("Assumptions", {})
    if tuple(settings.get(r, {}).get(0) for r in range(1, 5)) == _LAYOUT:
        raise InputError("This workbook follows AVK's own layout. Compare it without a map.")
    data = suggest_map(book, args.product)
    write_json(file, data)
    sure = [(name, item) for name, item in guesses(data) if item["confirmed"]]
    print(f"Sure: {len(sure)}")
    for name, item in sure:
        print(f"  {name}: {describe({**item, 'reason': ''})}")
    print(f"Not placed: {len(data['not_placed'])}")
    for line in data["not_placed"]:
        print(f"  {line}")
    _ask(unsure(data), args.workbook, file)
    print(f"Map written. See {file}")
    return 0


def excel_command(args: Namespace) -> int:
    try:
        if args.suggest_map:
            return _suggest(args)
        if args.confirm and not args.map:
            raise InputError("Use --confirm with --map.")
        if args.output is None:
            raise InputError("Add --output and a name for the page, such as comparison.html.")
        if args.output.suffix.lower() != ".html" or (
            args.output.exists() and args.output.samefile(args.workbook)
        ):
            raise InputError("Choose a separate .html file for the comparison.")
        chosen = _checked_map(args) if args.map else None
        if args.map and chosen is None:
            return 1
        book = model_cells(args.workbook, as_is=chosen is not None)
        reader = Reader(book)
        try:
            with TemporaryDirectory() as folder:
                root = Path(folder)
                if chosen is None:
                    model = _fixed(book, args.product)
                    run = _run(model, root)
                    points, coverage = _fixed_results(book, run)
                else:
                    model, found = read_model(reader, chosen, args.product, root)
                    run = _run(model, root)
                    points, coverage = _mapped_results(found, run)
                body = _compare(model, run, points, coverage, root)
            status = 0
        except AvkError as error:
            body = f"<p>Comparison stopped. {escape(str(error))}</p><p>{_BUILD}</p>"
            status = 1
        rest = _unused(book) if chosen is None else _left_out(reader, chosen)
        page = (
            '<!doctype html><meta charset="utf-8"><title>Excel and AVK</title>'
            "<style>body{font:16px system-ui;margin:3%}td,th{padding:.4em;text-align:left}"
            "tr:nth-child(odd){background:#edf5f5}th{background:#165466;color:white}</style>"
            f"<h1>Excel and AVK</h1><p>{_SCOPE}</p>{body}{rest}"
        )
        with TemporaryDirectory(dir=args.output.parent) as folder:
            draft = Path(folder) / "comparison.html"
            draft.write_text(page, encoding="utf-8")
            draft.replace(args.output)
    except OSError as error:
        raise InputError("Check the workbook and the folder for the comparison.") from error
    print(f"{'Comparison stopped' if status else 'Comparison written'}. See {args.output}")
    return status
