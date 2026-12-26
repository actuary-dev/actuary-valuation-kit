"""Units of the columns a package adds: is an amount of money ever added to a rate?

Each column gets a power of money: 1 for an amount, 0 for a rate, a number of lives, months or
an indicator. The powers follow from the policy fields and assumptions a formula reads. What
cannot be told stays unknown and is never reported. Only the package's own formulas are judged.
"""

from collections.abc import Iterator, Mapping

from avk.model.ir import (
    BinOp,
    BoolOp,
    Bound,
    Call,
    Col,
    Compare,
    Const,
    Field,
    Lookup,
    Node,
    Param,
    ProductIR,
    Quantity,
    RunParam,
    Time,
    UnaryOp,
)

type Unit = int | None  # the power of money; None: not known
_ANY = object()  # zero is an amount and a rate alike

MONEY = frozenset(
    """
    Sum_Assured Premium_Amount Maturity_Sum_Assured Death_Sum_Assured Premiums_Paid Face_Amount
    Account_Value Planned_Premium Annualised_Premium Instalment_Premium Premium Loan_Amount
    loan_os EMI_amount Base_Premium Monthly_Income Vested_Bonus Opening_Asset_Share
    Premiums_Paid_To_Date Paid_Up_Sum_Assured Payout_Alive Payout_Certain
    initial_fixed_expense_rate renewal_fixed_expense expense_add
    ifrs17_renewal_fixed ifrs17_renewal_claim expense_per_payment maintenance_expense_pa
    initial_expense initial_fixed_expense claim_expense monthly_policy_fee deferral_expense
    upr_commission
    """.split()  # noqa: SIM905 - a name list reads better than a column of strings
) | {"Reinsurance Retention Limit abs"}


class _Mixed(Exception):
    def __init__(self, told: str) -> None:
        self.told = told


def unit_faults(
    ir: ProductIR, base: ProductIR, module: str, own: Mapping[str, int] | None = None
) -> Iterator[tuple[Quantity, str]]:
    """The package's formulas (their source lies in `module`'s folder) that mix units. `own` is
    the power of money of the policy columns that the package declares."""
    names = {node.name for quantity in base.quantities for node in _leaves(quantity.expr)}
    known = {**dict.fromkeys(names, 0), **dict.fromkeys(MONEY, 1), **(own or {})}
    units: dict[tuple[str, str | None], Unit] = {}
    formulas = [quantity for quantity in ir.quantities if quantity.kind != "binding"]
    for _ in range(len(formulas)):  # a column may read a later one, or itself last month
        changed = False
        for quantity in formulas:
            if units.get(quantity.key) is None:
                try:
                    found = _unit(quantity.expr, units, known)
                except _Mixed:
                    continue
                if isinstance(found, int):
                    units[quantity.key] = found
                    changed = True
        if not changed:
            break
    for quantity in formulas:
        if f"/{module}/" in quantity.source.file.replace("\\", "/"):
            try:
                _unit(quantity.expr, units, known)
            except _Mixed as mixed:
                yield quantity, mixed.told


def _leaves(node: Node) -> Iterator["Field | Param | RunParam | Lookup | Bound"]:
    from avk.model.ir import walk

    for item in walk(node):
        if isinstance(item, Field | Param | RunParam | Lookup | Bound):
            yield item


def _unit(
    node: Node, units: dict[tuple[str, str | None], Unit], known: Mapping[str, int]
) -> object:
    """An int, None (unknown) or `_ANY` (zero); raises `_Mixed` where units do not fit."""

    def of(item: Node) -> object:
        return _unit(item, units, known)

    def same(items: tuple[Node, ...], what: str) -> object:
        found = [unit for unit in map(of, items) if unit is not _ANY]
        told = {unit for unit in found if unit is not None}
        if len(told) > 1:
            raise _Mixed(f"{what} an amount of money with a number that is not one")
        if told and None not in found:
            return told.pop()
        return None if found else _ANY

    match node:
        case Const(value):
            return _ANY if value == 0 else 0
        case Time() | Bound():
            return 0
        case Field(name) | Param(name) | RunParam(name):
            return known.get(name)
        case Lookup(name=name, index=index):
            for item in index:
                of(item)
            return known.get(name)
        case Col(name=name, basis=basis, default=default):
            if default is not None:
                of(default)
            return units.get((name, basis))
        case UnaryOp(op, operand):
            unit = of(operand)
            return 0 if op == "not" else unit
        case BoolOp(values=values):
            for item in values:
                of(item)
            return 0
        case Compare(left=left, right=right):
            same((left, right), "it compares")
            return 0
        case BinOp(op, left, right):
            if op in ("+", "-", "%"):
                return same((left, right), "it adds or subtracts")
            a, b = of(left), of(right)
            if op == "**":
                if isinstance(a, int) and a != 0:
                    raise _Mixed("it raises an amount of money to a power")
                return 0
            if a is _ANY:
                return _ANY
            if not isinstance(a, int) or not isinstance(b, int):
                return _ANY if b is _ANY and op == "*" else None
            total = a + b if op == "*" else a - b
            if total > 1:
                raise _Mixed("it multiplies one amount of money by another")
            return total
        case Call(fn, args):
            if fn == "if_":
                of(args[0])
                return same(args[1:], "it chooses between")
            if fn in ("min", "max", "clip"):
                return same(args, "it compares")
            if fn == "fma":
                return same((BinOp("*", args[0], args[1]), args[2]), "it adds")
            unit = of(args[0])
            if fn in ("exp", "log", "sqrt"):
                if isinstance(unit, int) and unit != 0:
                    raise _Mixed(f"it takes {fn} of an amount of money")
                return 0
            return unit
    return None
