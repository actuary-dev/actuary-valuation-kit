"""Excel formula text from the IR: the auditable sibling of the Numba emitter.

`ExcelEmitter` translates every quantity of a `ProductIR` into the formula a worksheet cell
holds at each projection month. Nothing about a product is written here: the translation is
driven by the IR alone, so a formula change in a product definition reaches the workbook
the next time one is generated, and a construct this module cannot translate fails loudly.

Where cells live is the caller's decision, through `Addresses`. The emitter never writes a
file. A quantity compiles once to a `Template`: formula text with row markers, rendered for
the first month, the months in between and the last month (where `prev` and `nxt` read
their defaults).

The translation keeps the IR's evaluation order. Every binary operation is parenthesised and
`**` becomes `POWER`, so Excel's operator precedence (unary minus binds tighter than `^`)
cannot regroup an expression. Excel differs from the compiled kernel only where IEEE
arithmetic leaves the finite numbers:
- a division by zero, an overflow, `LN` of zero or `SQRT` of a negative number is an Excel
  error value where the kernel holds an infinity or NaN;
- `0 ** 0` is 1.0 in the kernel and `#NUM!` in Excel;
- `fma(a, b, c)` is rounded once in the kernel and twice in Excel (`a*b+c`);
- `//` and `%` are `INT(a/b)` and `MOD(a, b)`, NumPy's floor division and remainder for
  every finite value whose quotient is exact (integer months and counts).
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import partial
from typing import Protocol

from avk.model.ir import (
    BinOp,
    BoolOp,
    Bound,
    Call,
    Col,
    Compare,
    Const,
    DefinitionError,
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
from avk.model.lang import AxisRule

# Excel's limits on one formula.
MAX_FORMULA_CHARS = 8192
MAX_NESTING = 64
# Excel reads at most 15 significant digits of a number typed in a formula. A constant
# needing more is placed in a cell, whose stored value keeps all 17.
FORMULA_DIGITS = 15
EXCEL_OPERATORS = {"==": "=", "!=": "<>", "<": "<", "<=": "<=", ">": ">", ">=": ">="}


@dataclass(frozen=True)
class Row:
    """A row marker in a template: the formula's own month plus `offset`."""

    offset: int


type Part = str | Row


@dataclass(frozen=True)
class Template:
    """Formula text (without the leading '=') with row markers, rendered per row."""

    parts: tuple[Part, ...]

    def render(self, row: int) -> str:
        return "".join(
            part if isinstance(part, str) else str(row + part.offset) for part in self.parts
        )

    @property
    def text(self) -> str:
        """The template with `{r}` for the formula's own row, for documentation."""
        return "".join(
            part
            if isinstance(part, str)
            else "{r}"
            if part.offset == 0
            else f"{{r{part.offset:+d}}}"
            for part in self.parts
        )


@dataclass(frozen=True)
class TableRef:
    """Where a table's values sit: a named range laid out by `table_grid`, and per axis the
    name of the cell holding its first integer key (None for a keymap axis)."""

    values: str
    starts: tuple[str | None, ...]
    sizes: tuple[int, ...]


class Addresses(Protocol):
    """Cell and range references for one policy's projection, in A1 notation.

    A reference to a projection row returns parts: text and `Row` markers relative to the
    formula's own row (`Row(-1)` is the previous month).
    """

    def time(self) -> tuple[Part, ...]: ...

    def column(self, key: tuple[str, str | None], offset: int) -> tuple[Part, ...]: ...

    def field(self, name: str) -> str: ...

    def param(self, basis: str, name: str) -> str: ...

    def run_param(self, name: str) -> str: ...

    def monthly(self, name: str) -> str: ...

    def curve(self, name: str) -> str: ...

    def scenario(self, name: str) -> str: ...

    def table(self, name: str) -> TableRef: ...

    def key(self, table: str, axis: int) -> str: ...

    def constant(self, value: float) -> str: ...


def table_grid(shape: tuple[int, ...]) -> tuple[int, int]:
    """Rows and columns of a table's value block: the last axis runs across, the others
    down, row-major (the first axis outermost). A one-axis table is a single column."""
    if len(shape) == 1:
        return shape[0], 1
    rows = 1
    for size in shape[:-1]:
        rows *= size
    return rows, shape[-1]


def strides(shape: tuple[int, ...]) -> tuple[int, ...]:
    """Row strides of the leading axes in `table_grid`'s layout."""
    leading = shape[:-1] if len(shape) > 1 else shape
    result = []
    stride = 1
    for size in reversed(leading):
        result.append(stride)
        stride *= size
    return tuple(reversed(result))


def number(value: float) -> str | None:
    """`value` as an Excel formula literal, or None when it needs more than 15 significant
    digits (or is not finite) and must live in a cell."""
    value = float(value)
    if value != value or value in (float("inf"), float("-inf")):
        return None
    if value.is_integer() and abs(value) < 1e15:
        text = str(int(value))
    else:
        text = repr(value)
        mantissa = text.split("e")[0].lstrip("-").replace(".", "").lstrip("0")
        if len(mantissa.rstrip("0")) > FORMULA_DIGITS:
            return None
        if "e" in text:
            base, exponent = text.split("e")
            text = f"{base}E{exponent}"
    return f"({text})" if value < 0 or text.startswith("-") else text


class ExcelEmitter:
    """Formula templates for every quantity of `ir` on `months` projection months."""

    def __init__(self, ir: ProductIR, months: int) -> None:
        if months < 1:
            raise ValueError("A projection has at least one month")
        self.ir = ir
        self.months = months
        self.quantities = {q.key: q for q in ir.quantities}
        self.columns = tuple(key for stage in ir.passes for key in stage.members)
        self.rules: dict[str, tuple[AxisRule, ...]] = {
            q.expr.name: q.expr.axes
            for q in ir.quantities
            if isinstance(q.expr, Bound)
            and (q.expr.kind in ("tables", "curves", "policy_schedules") or q.expr.axes)
        }
        self.policy_schedules = set().union(*(m.policy_schedules for m in ir.manifest.values()))

    def templates(
        self, key: tuple[str, str | None], addresses: Addresses
    ) -> tuple[Template, Template, Template]:
        """The quantity's formula at the first month, any middle month and the last month
        (identical when the projection has one or two months where they coincide)."""
        quantity = self.quantities[key]
        first = self._template(quantity, addresses, first=True, last=self.months == 1)
        middle = self._template(quantity, addresses, first=False, last=False)
        last = self._template(quantity, addresses, first=self.months == 1, last=True)
        return first, middle, last

    def formulas(
        self, key: tuple[str, str | None], addresses: Addresses, first_row: int
    ) -> Iterator[str]:
        """Every month's formula (with '='), the first month on `first_row`."""
        first, middle, last = self.templates(key, addresses)
        for t in range(self.months):
            template = first if t == 0 else last if t == self.months - 1 else middle
            yield "=" + template.render(first_row + t)

    def _template(
        self, quantity: Quantity, addresses: Addresses, *, first: bool, last: bool
    ) -> Template:
        writer = _Writer(self, quantity, addresses, first=first, last=last)
        parts = writer.expr(quantity.expr)
        merged: list[Part] = []
        for part in parts:
            if isinstance(part, str) and merged and isinstance(merged[-1], str):
                merged[-1] += part
            else:
                merged.append(part)
        template = Template(tuple(merged))
        text = template.render(1_048_576)  # the longest row number Excel has
        if len(text) + 1 > MAX_FORMULA_CHARS:
            raise writer.fail(f"its Excel formula has {len(text) + 1} characters (Excel's limit")
        if writer.deepest > MAX_NESTING:
            raise writer.fail(f"its Excel formula nests {writer.deepest} functions (Excel's limit")
        return template


class _Writer:
    """One quantity's formula at the first, a middle or the last month."""

    def __init__(
        self,
        emitter: ExcelEmitter,
        quantity: Quantity,
        addresses: Addresses,
        *,
        first: bool,
        last: bool,
    ) -> None:
        self.emitter = emitter
        self.quantity = quantity
        self.addresses = addresses
        self.first = first
        self.last = last
        self.depth = 0
        self.deepest = 0

    def fail(self, reason: str) -> DefinitionError:
        if reason.endswith("(Excel's limit"):
            limit = MAX_FORMULA_CHARS if "characters" in reason else MAX_NESTING
            reason = f"{reason} is {limit})"
        return DefinitionError(
            self.quantity.source, self.quantity.owner, self.quantity.label, reason
        )

    def call(self, name: str, *args: tuple[Part, ...]) -> tuple[Part, ...]:
        parts: list[Part] = [f"{name}("]
        for i, arg in enumerate(args):
            if i:
                parts.append(",")
            parts.extend(arg)
        parts.append(")")
        return tuple(parts)

    def nested(self, build: Callable[[], tuple[Part, ...]]) -> tuple[Part, ...]:
        self.depth += 1
        self.deepest = max(self.deepest, self.depth)
        try:
            return build()
        finally:
            self.depth -= 1

    def expr(self, node: Node) -> tuple[Part, ...]:
        if isinstance(node, Const):
            literal = number(node.value)
            if literal is None:
                if node.value != node.value or abs(node.value) == float("inf"):
                    raise self.fail(f"the constant {node.value!r} has no Excel value")
                return (self.addresses.constant(node.value),)
            return (literal,)
        if isinstance(node, Time):
            return self.addresses.time()
        if isinstance(node, Field):
            return (self.addresses.field(node.name),)
        if isinstance(node, Param):
            basis = self.quantity.basis or self.emitter.ir.bases[0]
            return (self.addresses.param(basis, node.name),)
        if isinstance(node, RunParam):
            return (self.addresses.run_param(node.name),)
        if isinstance(node, Col):
            return self.column(node)
        if isinstance(node, Lookup):
            return self.nested(lambda: self.lookup(node))
        if isinstance(node, BinOp):
            left, right = self.expr(node.left), self.expr(node.right)
            if node.op in ("+", "-", "*", "/"):
                return ("(", *left, node.op, *right, ")")
            if node.op == "**":
                return self.nested(lambda: self.call("POWER", left, right))
            if node.op == "%":
                return self.nested(lambda: self.call("MOD", left, right))
            return self.nested(lambda: self.call("INT", ("(", *left, "/", *right, ")")))
        if isinstance(node, UnaryOp):
            operand = self.expr(node.operand)
            if node.op == "not":
                return self.nested(lambda: self.call("IF", (*operand, "=0"), ("1",), ("0",)))
            if node.op == "-":
                return ("(-", *operand, ")")
            return operand
        if isinstance(node, Compare):
            left, right = self.expr(node.left), self.expr(node.right)
            test = (*left, EXCEL_OPERATORS[node.op], *right)
            return self.nested(lambda: self.call("IF", test, ("1",), ("0",)))
        if isinstance(node, BoolOp):
            tests = [(*self.expr(value), "<>0") for value in node.values]
            name = "AND" if node.op == "and" else "OR"
            return self.nested(
                lambda: self.call(
                    "IF", self.nested(lambda: self.call(name, *tests)), ("1",), ("0",)
                )
            )
        if isinstance(node, Call):
            return self.nested(lambda: self.function(node))
        raise self.fail(f"cannot translate {type(node).__name__} to Excel")

    def function(self, node: Call) -> tuple[Part, ...]:
        args = [self.expr(arg) for arg in node.args]
        if node.fn == "if_":
            return self.call("IF", (*args[0], "<>0"), args[1], args[2])
        if node.fn == "clip":
            return self.call(
                "MIN", self.nested(lambda: self.call("MAX", args[0], args[1])), args[2]
            )
        if node.fn in ("min", "max"):
            return self.call(node.fn.upper(), *args)
        if node.fn == "fma":
            return ("(", *args[0], "*", *args[1], "+", *args[2], ")")
        excel = {"abs": "ABS", "exp": "EXP", "log": "LN", "sqrt": "SQRT", "floor": "INT"}
        if node.fn in excel:
            return self.call(excel[node.fn], args[0])
        raise self.fail(f"cannot translate {node.fn}() to Excel")

    def column(self, node: Col) -> tuple[Part, ...]:
        key = (node.name, node.basis)
        if key not in self.emitter.quantities:
            raise self.fail(f"reads '{node.name}', which is not a column of this product")
        if node.offset == 0:
            return self.addresses.column(key, 0)
        if node.default is None:
            raise self.fail(f"'{node.name}' is read at another month without a default")
        if (node.offset < 0 and self.first) or (node.offset > 0 and self.last):
            return ("(", *self.expr(node.default), ")")
        return self.addresses.column(key, node.offset)

    def index(self, value: tuple[Part, ...], start: str | None, size: int) -> tuple[Part, ...]:
        """The zero-based position the kernel's `_clamp(value, start, size)` reads."""
        shifted: tuple[Part, ...] = self.nested(lambda: self.call("INT", value))
        if start is not None and start != "0":
            shifted = (*shifted, "-", start)
        low = self.nested(lambda: self.call("MAX", shifted, ("0",)))
        return self.call("MIN", low, (str(size - 1),))

    def guarded(self, read: tuple[Part, ...], inside: list[tuple[Part, ...]]) -> tuple[Part, ...]:
        if not inside:
            return read
        test = inside[0] if len(inside) == 1 else self.nested(lambda: self.call("AND", *inside))
        return self.call("IF", test, read, ("0",))

    def lookup(self, node: Lookup) -> tuple[Part, ...]:
        if node.kind == "scen_vars":
            month = self.expr(node.index[0])
            position = self.index(month, None, self.emitter.months)
            return self.call("INDEX", (self.addresses.scenario(node.name),), ("1+", *position))
        if node.kind in ("curves", "run_params"):
            if node.kind == "run_params" and isinstance(node.index[0], Time):
                # A monthly run parameter has a value for every projection month.
                time = self.addresses.time()
                return self.call("INDEX", (self.addresses.monthly(node.name),), ("1+", *time))
            name = (
                self.addresses.monthly(node.name)
                if node.kind == "run_params"
                else self.addresses.curve(node.name)
            )
            rule = self.emitter.rules[node.name][0]
            value = self.expr(node.index[0])
            size: tuple[Part, ...] = self.call("ROWS", (name,))
            position = self.nested(lambda: self.call("INT", value))
            low = self.nested(lambda: self.call("MAX", position, ("0",)))
            clamped = self.call("MIN", low, (*size, "-1"))
            read = self.call("INDEX", (name,), ("1+", *clamped))
            inside: list[tuple[Part, ...]] = []
            if rule.below == "zero_rows":
                inside.append((*value, ">=0"))
            if rule.above == "zero":
                inside.append((*value, "<", *size))
            return self.guarded(read, inside)
        return self.table(node)

    def table(self, node: Lookup) -> tuple[Part, ...]:
        rules = self.emitter.rules[node.name]
        ref = self.addresses.table(node.name)
        shape = ref.sizes
        if len(rules) != len(shape) or len(node.index) != len(shape):
            raise self.fail(f"table '{node.name}' is read with the wrong number of indices")
        positions: list[tuple[Part, ...]] = []
        inside: list[tuple[Part, ...]] = []
        for axis, (rule, index) in enumerate(zip(rules, node.index, strict=True)):
            if rule.kind == "keymap":
                key = self.addresses.key(node.name, axis)
                if rule.above == "zero":
                    inside.append((key, ">=0"))
                    positions.append(self.nested(partial(self.call, "MAX", (key,), ("0",))))
                else:
                    positions.append((key,))
                continue
            value = self.expr(index)
            start = ref.starts[axis]
            assert start is not None
            positions.append(self.index(value, start, shape[axis]))
            # 'error' rules are proven by preparation; the clamp is the kernel's safety net.
            if rule.below == "zero_rows":
                inside.append((*value, ">=", start))
            if rule.above == "zero":
                inside.append((*value, "<", start, f"+{shape[axis]}"))
        if len(shape) == 1:
            read = self.call("INDEX", (ref.values,), ("1+", *positions[0]))
        else:
            row: list[Part] = ["1"]
            for position, stride in zip(positions[:-1], strides(shape), strict=True):
                row.extend(["+", *position] if stride == 1 else ["+", *position, f"*{stride}"])
            read = self.call("INDEX", (ref.values,), tuple(row), ("1+", *positions[-1]))
        return self.guarded(read, inside)
