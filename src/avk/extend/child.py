"""What the limited process does: the engine checks of a package, and its second calculation.

Each kind of job is a function that imports what it needs and returns the work, so that the
imports happen before the process is confined and the package's code after.
"""

import contextlib
import csv
import math
import traceback
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

PASSED, FAILED, NOT_CHECKED = "passed", "failed", "not checked"
MONEY = ("CASHFLOWS_", "MCEV_")
KEYS = ("Policy", "Column", "Step", "Value")
LARGEST_BOOK = 200  # policies of a package's own example
COLUMNS = "Its own policy columns are read"
AT_RISK = "The sum at risk follows the benefits"
COVER = ("sum_assured", "sa_on_death")  # what a death costs, as the starting products call it
DECREMENTS = ("lives.py", "decrements.py")  # where the engine counts who dies, lapses and stays
HAND = "The figures worked out by hand"
SECOND = "The second calculation agrees"
FIGURES = "The independent figures agree"  # the name in `avk.conformance.checks`
THEIRS = "in checks/"

Check = dict[str, str]
Work = Callable[[dict[str, Any]], dict[str, Any]]


def check(name: str, status: str, detail: str, theirs: bool = False) -> Check:
    """`theirs`: the figures to compare with cannot be used, which says nothing of the product."""
    found = {"name": name, "status": status, "detail": detail}
    return found | {"fault": THEIRS} if theirs else found


def rows_of(path: Path) -> list[dict[str, Any]]:
    """A CSV table as plain rows: numbers as float, everything else as text."""

    def value(text: str) -> float | str:
        try:
            number = float(text)
        except ValueError:
            return text
        return number if math.isfinite(number) else text

    with path.open(encoding="utf-8-sig", newline="") as stream:
        return [
            {str(key): value(text or "") for key, text in row.items()}
            for row in csv.DictReader(stream)
        ]


# The second calculation.


def _independent(job: dict[str, Any]) -> Work:
    folder = Path(job["folder"])
    source = (folder / "checks" / "independent.py").read_bytes()
    policies = rows_of(folder / job["policies"])
    tables = {name: rows_of(folder / path) for name, path in job["tables"].items()}

    def work(job: dict[str, Any]) -> dict[str, Any]:
        space: dict[str, Any] = {"__name__": "independent"}
        try:
            exec(compile(source, "checks/independent.py", "exec"), space)  # noqa: S102
            found = list(space["calculate"](policies, tables, dict(job["run"])))
        except Exception as error:
            told = traceback.format_exception_only(error)[-1].strip()
            lines = [
                str(frame.lineno)
                for frame in traceback.extract_tb(error.__traceback__)
                if frame.filename == "checks/independent.py"
            ]
            where = f" at line {lines[-1]}" if lines else ""
            return {"error": f"checks/independent.py{where}: {told}"}
        clean = []
        for row in found:
            if not isinstance(row, Mapping) or set(row) != set(KEYS):
                return {"error": f"calculate must return rows with {', '.join(KEYS)}"}
            value = float(row["Value"])
            if not math.isfinite(value):
                return {"error": f"calculate gave an undefined value for {row['Column']}"}
            clean.append([str(row["Policy"]), str(row["Column"]).upper(), int(row["Step"]), value])
        return {"rows": clean}

    return work


# The engine.


def _engine(job: dict[str, Any]) -> Work:
    import llvmlite.binding  # type: ignore[import-untyped]
    import numba
    import polars as pl

    from avk import api
    from avk.conformance.checks import check_product
    from avk.extend.column_file import refuse_taken
    from avk.extend.own_columns import WithOwnColumns
    from avk.extend.packages import on_trial, read_package
    from avk.extend.units import unit_faults
    from avk.model.ir import Field, walk
    from avk.products.registry import ProductRegistry
    from avk.runs.compile import product_ir
    from avk.runtime.errors import AvkError, InputError

    numba.njit(lambda x: x + 1.0)(1.0)  # the compiler loads its libraries now
    assert llvmlite.binding.llvm_version_info

    def work(job: dict[str, Any]) -> dict[str, Any]:
        with contextlib.ExitStack() as trial:
            return examine(job, trial)

    def examine(job: dict[str, Any], trial: "contextlib.ExitStack[bool | None]") -> dict[str, Any]:
        folder = Path(job["folder"])
        checks: list[Check] = []
        found: dict[str, Any] = {"checks": checks, "added": [], "changed": []}
        config = folder / "example" / "run.json"
        stage = "The product loads"
        try:
            package = read_package(folder)
            factory = trial.enter_context(on_trial(package))
            told = f"{package.code} is built on {package.base}."
            if factory.capabilities is not None:
                told += f" It runs in {', '.join(factory.capabilities.modes)}."
            checks.append(check(stage, PASSED, told))

            stage = "Every column has one owner, and every replacement is marked"
            base = ProductRegistry.default(extensions=False).for_code(package.base)
            before = product_ir(base.definition())
            after = product_ir(factory.definition())
            own = sorted({q.name for q in after.quantities if _is_own(q.source.file, package)})
            told = f"Its own formulas: {', '.join(own) if own else 'none'}."
            checks.append(check(stage, PASSED, told))

            columns = factory.own_columns if isinstance(factory, WithOwnColumns) else ()
            if columns:
                stage = COLUMNS
                refuse_taken(columns, package.base)
                read = {
                    node.name
                    for quantity in after.quantities
                    for node in walk(quantity.expr)
                    if isinstance(node, Field)
                }
                idle = [column.name for column in columns if column.field not in read]
                told = f"The policy file needs {', '.join(column.name for column in columns)}."
                status = PASSED
                if idle:
                    told = f"No formula reads {', '.join(idle)} yet."
                    status = FAILED if job["compare"] else NOT_CHECKED
                checks.append(check(stage, status, told))

            stage = "Amounts and rates are not mixed"
            if any(True for _ in unit_faults(before, before, _place(before))):
                told = f"{package.base} reads fields whose units are not known to this check."
                checks.append(check(stage, NOT_CHECKED, told))
            else:
                faults = [
                    f"{quantity.source}: {quantity.label}: {told}"
                    for quantity, told in unit_faults(
                        after,
                        before,
                        package.module,
                        {c.field: int(c.type == "amount") for c in columns if c.type != "number"},
                    )
                ]
                told = " ".join(faults[:5]) or "Every amount is added to an amount."
                checks.append(check(stage, FAILED if faults else PASSED, told))

            stage = "The results are declared"
            schema, usual = factory.output_schema("Valuation"), base.output_schema("Valuation")
            computed = {q.key for q in after.quantities if q.kind != "binding"}
            missing = [
                f"{name} reads {column}, which no formula defines"
                for name, column, basis in schema.entries
                if (column, basis) not in computed and (column, None) not in computed
            ]
            names, held = [e[0] for e in schema.entries], {e[0] for e in usual.entries}
            lost = sorted(held - set(names))
            missing += [f"{name} of {package.base} is no longer written" for name in lost]
            found["added"] = [name for name in names if name not in held]
            told = "; ".join(missing[:5]) or (
                f"{len(names)} results, {len(found['added'])} of them new"
                + (f": {', '.join(found['added'])}." if found["added"] else ".")
            )
            checks.append(check(stage, FAILED if missing else PASSED, told))
            if missing:
                return found
            if left := _left_out(after.quantities, set(own), schema.entries):
                checks.append(check(AT_RISK, NOT_CHECKED, left))

            stage = "The example is valid and projects"
            result = api.run(config, output=folder / ".build" / "output")
            output = Path(result.files[0]).parent
            detail = output / f"{package.code}_Base_output.csv"
            mine = pl.read_csv(detail, infer_schema_length=None)
            policies = mine["Policy_Number"].n_unique()
            told = f"{policies} policies, {mine['Projection_Step'].n_unique() - 1} months."
            checks.append(check(stage, PASSED, told))
            if policies > LARGEST_BOOK:
                told = f"The example has {policies} policies; keep it below {LARGEST_BOOK}."
                checks[-1] = check(stage, FAILED, told)
                return found

            stage = "The engine's own checks pass"
            figures = folder / "checks" / "hand.csv"
            wanted = figures if job["compare"] and figures.is_file() else None
            try:
                found_by = check_product(config, figures=wanted, policies=policies)
            except InputError as error:  # with figures that cannot be used, the rest still counts
                if wanted is None:
                    raise
                checks.append(check(HAND, FAILED, " ".join(str(error).split())[:1500], True))
                wanted = None
                found_by = check_product(config, policies=policies)
            for item in found_by.findings:
                if wanted is None and item.outcome == NOT_CHECKED:
                    continue
                checks.append(check(item.check, item.outcome, item.detail))

            if job["compare"]:
                stage = SECOND
                compared = bool(job["base_output"])
                checks.append(_second(mine, job["second"], found["added"], stage, compared))
                if job["base_output"]:
                    stage = f"What changed from {package.base}"
                    usual_rows = pl.read_csv(job["base_output"], infer_schema_length=None)
                    checks.append(_changes(mine, usual_rows, job["second"], stage, found))
        except AvkError as error:
            checks.append(check(stage, FAILED, " ".join(str(error).split())[:1500]))
        except Exception as error:
            told = "".join(traceback.format_exception_only(error)).strip()
            checks.append(check(stage, FAILED, told[:1500]))
        return found

    return work


def _is_own(file: str, package: Any) -> bool:
    return f"/{package.module}/" in file.replace("\\", "/")


def _place(ir: Any) -> str:
    """The folder of the product's own formula file."""
    definition = ir.quantities[-1].source.file.replace("\\", "/")
    return str(Path(definition).parent.name)


def _left_out(quantities: Iterable[Any], own: set[str], entries: Iterable[Any]) -> str:
    """The results that a changed benefit does not reach. What is at risk on a death comes from a
    column of `COVER`, not from the benefits that are paid, so a product can change these alone."""
    reads: dict[str, set[str]] = {}
    counts = set()
    for quantity in quantities:
        reads.setdefault(quantity.name, set()).update(dep.name for dep in quantity.deps)
        if Path(quantity.source.file).name in DECREMENTS:
            counts.add(quantity.name)
    results: dict[str, list[str]] = {}
    for name, column, _ in entries:
        results.setdefault(column, []).append(name)

    def behind(name: str) -> set[str]:
        """What makes an amount. Another death rate moves the total, not the amount of each."""
        seen, waiting = {name}, [name]
        while waiting:
            new = reads.get(waiting.pop(), set()) - seen - counts
            seen |= new
            waiting += new
        return seen

    benefits = behind("benefit_outgo")
    if not benefits & own:
        return ""
    for cover in COVER:
        if behind(cover) & own:
            continue
        left: set[str] = set()
        seen, waiting = {cover}, [cover]
        while waiting:
            name = waiting.pop()
            new = {reader for reader, columns in reads.items() if name in columns}
            for reader in new - seen - own - benefits:
                seen.add(reader)
                (left.add if reader in results else waiting.append)(reader)
        if left:
            named = ", ".join(
                name for column in results if column in left for name in results[column]
            )
            return (
                f"The formulas change a benefit, but not `{cover}`. {named}, and what follows "
                f"from them, such as the solvency margin, still use the unchanged `{cover}`. That "
                "is right for an amount that goes to survivors, such as a maturity or surrender "
                f"value. If it is paid on a death or another insured event, replace `{cover}` as "
                "well."
            )
    return ""


def _second(mine: Any, rows: Any, added: Iterable[str], name: str, compared: bool = True) -> Check:
    """Compare every row of the second calculation, and require one for every new result. The
    two agree to one part in a billion, with a floor of 0.00001 for amounts of money. The file
    may be absent only if the results are also `compared` with those of the base product."""
    import polars as pl

    if rows is None:
        told = "There is no checks/independent.py."
        return check(name, FAILED if tuple(added) or not compared else NOT_CHECKED, told, True)
    if isinstance(rows, str):
        return check(name, FAILED, rows, True)
    keys = ["Policy_Number", "Projection_Step"]
    other = pl.DataFrame(rows, schema=["Policy_Number", "Column", "Projection_Step", "Value"],
                         orient="row")  # fmt: skip
    mine = mine.with_columns(pl.col("Policy_Number").cast(pl.String))
    if other.is_empty():
        return check(name, FAILED, "The second calculation returned no figures.", True)
    if other.select(*keys, "Column").is_duplicated().any():
        return check(name, FAILED, "The second calculation gives a figure twice.", True)
    wrong: list[str] = []
    counted = 0
    for column in other["Column"].unique(maintain_order=True):
        if column not in mine.columns:
            return check(name, FAILED, f"The product writes no result {column}.", True)
        theirs = other.filter(pl.col("Column") == column).select(
            *keys, pl.col("Value").alias(column)
        )
        both = theirs.join(mine.select(*keys, pl.col(column).alias("Mine")), on=keys, how="left")
        if both["Mine"].null_count():
            row = both.filter(pl.col("Mine").is_null()).row(0, named=True)
            told = f"{column}: the run has no policy {row[keys[0]]} at step {row[keys[1]]}."
            return check(name, FAILED, told, True)
        counted += both.height
        gap, size = (pl.col("Mine") - pl.col(column)).abs(), pl.col(column).abs()
        allowed = 1e-9 * size + (1e-5 if column.startswith(MONEY) else 1e-10)
        # An undefined value fails too: it is not within anything.
        worst = both.with_columns(gap.alias("Gap")).filter(
            ~((pl.col("Gap") <= allowed) & pl.col("Gap").is_finite())
        )
        if worst.height:
            first = worst.sort("Gap", descending=True).row(0, named=True)
            wrong.append(
                f"{column} differs, most for policy {first[keys[0]]} at step {first[keys[1]]}: "
                f"the product gives {first['Mine']:.10g}, the second calculation "
                f"{first[column]:.10g}"
            )
    if wrong:
        return check(name, FAILED, "; ".join(wrong[:5]) + ".")
    for column in added:
        nonzero = mine.filter(pl.col(column) != 0).select(*keys, column)
        covered = other.filter(pl.col("Column") == column).select(keys)
        open_rows = nonzero.join(covered, on=keys, how="anti")
        if open_rows.height:
            policy, step, value = open_rows.row(0)
            told = f"The second calculation leaves out {open_rows.height} values of the new result "
            told += f"{column}, the first for policy {policy} at step {step}, where the product "
            return check(name, FAILED, f"{told}gives {value:.10g}.", True)
    columns = other["Column"].n_unique()
    return check(name, PASSED, f"{counted:,} figures of {columns} results agree, step by step.")


def _changes(mine: Any, usual: Any, rows: Any, name: str, found: dict[str, Any]) -> Check:
    """The base product on the same policies: which results moved. One of them at least needs
    a figure from the second calculation; the report lists the others."""
    import numpy as np

    keys = {"Policy_Number", "Policy_Month", "Calendar_Month", "Projection_Step"}
    shared = [column for column in usual.columns if column in mine.columns and column not in keys]
    if usual.height != mine.height:
        return check(name, FAILED, "The two runs have different policies or months.")
    changed, same = [], 0
    for column in shared:
        a, b = mine[column].to_numpy(), usual[column].to_numpy()
        if np.array_equal(a, b, equal_nan=True):
            same += 1
        else:
            changed.append((column, float(np.nansum(a) - np.nansum(b))))
    found["changed"] = [{"column": column, "sum_of_changes": move} for column, move in changed]
    names = ", ".join(column for column, _ in changed[:12])
    told = f"{same} results are the same to the last digit; {len(changed)} moved"
    second = {row[1] for row in rows} if isinstance(rows, list) else set()
    if changed and second.isdisjoint(column for column, _ in changed):
        told += ". checks/independent.py works out none of them. Add one, a reserve if it moved"
        return check(name, FAILED, f"{told}: {names}.", True)
    return check(name, PASSED, f"{told}: {names}{', ...' if len(changed) > 12 else ''}." if changed
                 else f"{told}.")  # fmt: skip


KINDS: Mapping[str, Callable[[dict[str, Any]], Work]] = {
    "engine": _engine,
    "independent": _independent,
}
