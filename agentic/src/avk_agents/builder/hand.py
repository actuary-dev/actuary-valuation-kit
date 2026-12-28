"""The hand calculation: the model gives the steps, this code looks up the inputs and does the
arithmetic, so that no figure in it comes from the model."""

import ast
import csv
import io
import math
import operator
from collections.abc import Callable, Mapping
from typing import Any

from avk_agents.builder.shapes import Hand

Rows = list[dict[str, str]]
OPERATIONS: Mapping[type[ast.AST], Callable[..., float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


class HandError(Exception):
    """The steps cannot be worked out. The message says which one and why."""


def _value(node: ast.AST, names: Mapping[str, float]) -> float:
    match node:
        case ast.Expression():
            return _value(node.body, names)
        case ast.Constant(value=int() | float() as number) if not isinstance(number, bool):
            return float(number)
        case ast.Name() if node.id in names:
            return names[node.id]
        case ast.Name():
            raise HandError(f"{node.id} is not an input or an earlier step")
        case ast.BinOp() if type(node.op) in OPERATIONS:
            return OPERATIONS[type(node.op)](_value(node.left, names), _value(node.right, names))
        case ast.UnaryOp() if type(node.op) in OPERATIONS:
            return OPERATIONS[type(node.op)](_value(node.operand, names))
        case ast.Call(func=ast.Name(id="min" | "max" as name), keywords=[]) if node.args:
            return (min if name == "min" else max)(_value(item, names) for item in node.args)
    raise HandError("only + - * / ** min and max may be used")


def arithmetic(formula: str, names: Mapping[str, float]) -> float:
    """The value of one formula, or `HandError` with what is wrong with it."""
    try:
        return _value(ast.parse(formula, mode="eval"), names)
    except (SyntaxError, ArithmeticError, TypeError, ValueError) as error:
        raise HandError(str(error)) from error


def _matches(held: str | None, wanted: str) -> bool:
    if held == wanted:
        return True
    try:
        return held is not None and float(held) == float(wanted)
    except ValueError:
        return False


def _shown(value: float) -> str:
    return f"{value:.10g}"


def work_out(hand: Hand, tables: Mapping[str, Rows], title: str) -> tuple[str, str]:
    """`checks/hand.csv` and `checks/hand.md`."""
    names: dict[str, float] = {}
    lines = [f"# {title}: the figures by hand", "", "## Inputs", ""]
    for item in hand.inputs:
        rows = tables.get(item.table)
        if rows is None:
            raise HandError(f"Input {item.name}: the example has no table {item.table}")
        found = [r for r in rows if all(_matches(r.get(w.column), w.value) for w in item.where)]
        if len(found) != 1 or item.column not in found[0]:
            raise HandError(
                f"Input {item.name}: {len(found)} rows of {item.table} fit, and column "
                f"{item.column} must be in the one that does"
            )
        try:
            value = float(found[0][item.column])
        except ValueError as error:
            raise HandError(f"Input {item.name} is not a number") from error
        _add(names, item.name, value)
        picked = ", ".join(f"{w.column} {w.value}" for w in item.where)
        lines.append(f"- {item.meaning} (`{item.name}`): {_shown(value)}, {item.table}, {picked}")
    lines += ["", "## Steps", ""]
    for number, step in enumerate(hand.steps, 1):
        try:
            value = arithmetic(step.formula, names)
        except HandError as error:
            raise HandError(f"Step {step.name}: {error}") from error
        _add(names, step.name, value)
        lines += [
            f"{number}. {step.meaning}",
            f"   `{step.name} = {step.formula}` = **{_shown(value)}**",
        ]
    if not hand.figures:
        raise HandError("The hand calculation proves no result; give at least one figure")
    table = io.StringIO()
    writer = csv.writer(table, lineterminator="\n")
    writer.writerow(("Column", "Step", "Value", "Tolerance", "Policy"))
    lines += ["", "## Figures compared with the product", ""]
    for figure in hand.figures:
        if figure.name not in names:
            raise HandError(f"Figure {figure.column}: {figure.name} is not a step")
        value = names[figure.name]
        money = figure.column.startswith(("CASHFLOWS_", "MCEV_"))
        tolerance = max(0.005, 1e-8 * abs(value)) if money else 1e-9
        writer.writerow((figure.column, figure.step, repr(value), tolerance, figure.policy))
        lines.append(
            f"- {figure.column}, policy {figure.policy}, step {figure.step}: **{_shown(value)}**"
        )
    return table.getvalue(), "\n".join(lines) + "\n"


def _add(names: dict[str, Any], name: str, value: float) -> None:
    if not name.isidentifier() or name in names or name in ("min", "max"):
        raise HandError(f"{name!r} is not a new, plain name")
    if isinstance(value, complex) or not math.isfinite(value):
        raise HandError(f"{name} has no finite value")
    names[name] = value
