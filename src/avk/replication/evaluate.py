"""Recalculate an .xlsx workbook without Excel: a reader and an evaluator for the formula
subset AVK's replica workbooks use.

`Workbook.load` reads the file with `zipfile` and `xml.etree` alone; formulas are evaluated
on demand by `get` and memoised until an input changes (`set`). The semantics are Excel's,
not Python's, wherever the replica depends on them: operator precedence (unary minus binds
tighter than `^`, which is left-associative), coercions (booleans are 1 and 0 and an empty
cell is 0 in arithmetic and "" in `&`), error values that propagate from the left operand
first, `IF` and `IFERROR` that evaluate only the branch they return, and `INDEX` that
returns a reference so only the chosen cell is evaluated. Arithmetic is plain IEEE double
arithmetic in the formula's order: Excel's display rounding and its snapping of results
near zero are deliberately not emulated, so a value read here is the value the formula
computes. A non-finite result is `#NUM!`, a division by zero `#DIV/0!`.

Array formulas (`<f t="array">`) evaluate ranges as 2-D arrays element by element; a range
reaching an operator in an ordinary formula is evaluated the same way, and an ordinary
formula whose result is more than one cell is `#VALUE!` (no implicit intersection inside
expressions). A function or construct outside the subset raises `FormulaError` when a cell
using it is evaluated, never a silently wrong value.

Evaluation never recurses from cell to cell: a formula that reads a cell not yet computed
stops, the cell goes on an explicit work stack, and the formula is evaluated again once its
inputs are known; cells are first queued with every cell their formula names, so a column
recurrence of any depth evaluates each cell once. A circular reference raises
`FormulaError`. Formulas are parsed once per relative shape (row and column offsets of
their references), so the rows of one projection column share one compiled formula.
"""

import math
import posixpath
import re
import zipfile
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final
from xml.etree import ElementTree as ET


@dataclass(frozen=True, slots=True)
class ExcelError:
    """An Excel error value such as `#DIV/0!`, equal to another with the same code."""

    code: str

    def __str__(self) -> str:
        return self.code


DIV0: Final = ExcelError("#DIV/0!")
NUM: Final = ExcelError("#NUM!")
VALUE: Final = ExcelError("#VALUE!")
NA: Final = ExcelError("#N/A")
REF: Final = ExcelError("#REF!")
NAME: Final = ExcelError("#NAME?")
NULL: Final = ExcelError("#NULL!")
ERRORS: Final = {e.code: e for e in (DIV0, NUM, VALUE, NA, REF, NAME, NULL)}

type Value = float | str | bool | ExcelError | None
"""A cell's value; None is an empty cell."""


class FormulaError(ValueError):
    """A formula outside the evaluator's subset, one that cannot be parsed, or a circular
    reference."""


@dataclass(frozen=True, slots=True)
class Area:
    """A rectangular reference (1-based rows and columns) on sheet `sheet`."""

    sheet: int
    top: int
    left: int
    bottom: int
    right: int


@dataclass(slots=True)
class Arr:
    """An array value: rows of values, every row the same length."""

    rows: list[list[Value]]


type _Any = Value | Area | Arr
type _Fn = Callable[[int, int], _Any]
type _Hint = tuple[int, bool, int, bool, int]  # sheet, row absolute, row, col absolute, col
type _Node = tuple[Any, ...]


class _Pending(Exception):
    """A formula read cells that are not computed yet."""

    def __init__(self, cells: list[tuple[int, int]]) -> None:
        self.cells = cells


SHIFT: Final = 15  # a cell's key is row << SHIFT | column
MASK: Final = (1 << SHIFT) - 1
MAX_ROWS: Final = 1_048_576
MAX_COLS: Final = 16_384
_MISSING: Final = object()

# -- coercion and scalar operations ------------------------------------------------------

_NUMERIC_TEXT = re.compile(r"\s*[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?\s*\Z")


def _num(v: _Any) -> float | ExcelError:
    """`v` in arithmetic: booleans are 1 and 0, empty is 0, numeric text is its number."""
    t = type(v)
    if t is float:
        return v  # type: ignore[return-value]
    if t is bool:
        return 1.0 if v else 0.0
    if v is None:
        return 0.0
    if t is ExcelError:
        return v  # type: ignore[return-value]
    if t is str and _NUMERIC_TEXT.match(v):  # type: ignore[arg-type]
        x = float(v)  # type: ignore[arg-type]
        return x if x - x == 0 else VALUE
    return VALUE


def _truth(v: _Any) -> bool | ExcelError:
    t = type(v)
    if t is bool:
        return v  # type: ignore[return-value]
    if t is float:
        return v != 0
    if v is None:
        return False
    if t is ExcelError:
        return v  # type: ignore[return-value]
    if t is str:
        upper = v.upper()  # type: ignore[union-attr]
        if upper in ("TRUE", "FALSE"):
            return upper == "TRUE"
    return VALUE


def _text(v: _Any) -> str | ExcelError:
    """`v` in `&`: numbers as Excel's General format writes them (15 significant digits)."""
    t = type(v)
    if t is str:
        return v  # type: ignore[return-value]
    if t is float:
        x: float = v  # type: ignore[assignment]
        if x == 0:
            return "0"
        if x.is_integer() and abs(x) < 1e15:
            return str(int(x))
        return f"{x:.15G}"
    if t is bool:
        return "TRUE" if v else "FALSE"
    if v is None:
        return ""
    if t is ExcelError:
        return v  # type: ignore[return-value]
    return VALUE


def _finite(x: float) -> float | ExcelError:
    return x if x - x == 0 else NUM


def _k_add(x: float, y: float) -> Value:
    return _finite(x + y)


def _k_sub(x: float, y: float) -> Value:
    return _finite(x - y)


def _k_mul(x: float, y: float) -> Value:
    return _finite(x * y)


def _k_div(x: float, y: float) -> Value:
    if y == 0:
        return DIV0
    return _finite(x / y)


def _k_pow(x: float, y: float) -> Value:
    if x == 0:
        if y == 0:
            return NUM
        if y < 0:
            return DIV0
    elif x < 0 and not y.is_integer():
        return NUM
    try:
        return _finite(math.pow(x, y))
    except (OverflowError, ValueError):
        return NUM


def _k_mod(x: float, y: float) -> Value:
    if y == 0:
        return DIV0
    q = x / y
    if q - q != 0:
        return NUM
    return _finite(x - y * math.floor(q))


def _numeric2(kernel: Callable[[float, float], Value]) -> Callable[[_Any, _Any], Value]:
    def scalar(a: _Any, b: _Any) -> Value:
        x = a if type(a) is float else _num(a)
        if type(x) is ExcelError:
            return x
        y = b if type(b) is float else _num(b)
        if type(y) is ExcelError:
            return y
        return kernel(x, y)  # type: ignore[arg-type]

    return scalar


def _numeric1(kernel: Callable[[float], Value]) -> Callable[[_Any], Value]:
    def scalar(a: _Any) -> Value:
        x = a if type(a) is float else _num(a)
        if type(x) is ExcelError:
            return x
        return kernel(x)  # type: ignore[arg-type]

    return scalar


def _k_exp(x: float) -> Value:
    try:
        return _finite(math.exp(x))
    except OverflowError:
        return NUM


def _k_ln(x: float) -> Value:
    return NUM if x <= 0 else math.log(x)


def _k_sqrt(x: float) -> Value:
    return NUM if x < 0 else math.sqrt(x)


_RANK: Final[dict[type, int]] = {float: 0, str: 1, bool: 2}


def _compare(a: _Any, b: _Any) -> int | ExcelError:
    """-1, 0 or 1 in Excel's order: numbers < text < booleans; text ignores case."""
    if type(a) is ExcelError:
        return a
    if type(b) is ExcelError:
        return b
    if a is None:
        if b is None:
            return 0
        a = 0.0 if type(b) is float else "" if type(b) is str else False
    elif b is None:
        b = 0.0 if type(a) is float else "" if type(a) is str else False
    ra, rb = _RANK.get(type(a)), _RANK.get(type(b))
    if ra is None or rb is None:
        return VALUE
    if ra != rb:
        return -1 if ra < rb else 1
    if ra == 1:
        a, b = a.lower(), b.lower()  # type: ignore[union-attr]
    return 0 if a == b else (-1 if a < b else 1)  # type: ignore[operator]


_COMPARE_TESTS: Final[dict[str, Callable[[int], bool]]] = {
    "=": lambda c: c == 0,
    "<>": lambda c: c != 0,
    "<": lambda c: c < 0,
    "<=": lambda c: c <= 0,
    ">": lambda c: c > 0,
    ">=": lambda c: c >= 0,
}
_FLOAT_TESTS: Final[dict[str, Callable[[float, float], bool]]] = {
    "=": lambda x, y: x == y,
    "<>": lambda x, y: x != y,
    "<": lambda x, y: x < y,
    "<=": lambda x, y: x <= y,
    ">": lambda x, y: x > y,
    ">=": lambda x, y: x >= y,
}


def _comparison(op: str) -> Callable[[_Any, _Any], Value]:
    test = _COMPARE_TESTS[op]

    def scalar(a: _Any, b: _Any) -> Value:
        c = _compare(a, b)
        return c if type(c) is ExcelError else test(c)  # type: ignore[arg-type]

    return scalar


def _concat(a: _Any, b: _Any) -> Value:
    x = _text(a)
    if type(x) is ExcelError:
        return x
    y = _text(b)
    if type(y) is ExcelError:
        return y
    return x + y  # type: ignore[operator]


def _negate(a: _Any) -> Value:
    x = a if type(a) is float else _num(a)
    return x if type(x) is ExcelError else -x  # type: ignore[operator]


def _percent(a: _Any) -> Value:
    x = a if type(a) is float else _num(a)
    return x if type(x) is ExcelError else x / 100  # type: ignore[operator]


def _not(a: _Any) -> Value:
    t = _truth(a)
    return t if type(t) is ExcelError else not t


def _isnumber(a: _Any) -> Value:
    return type(a) is float


def _int(x: float) -> Value:
    return float(math.floor(x))


SCALAR1: Final[dict[str, Callable[[_Any], Value]]] = {
    "INT": _numeric1(_int),
    "ABS": _numeric1(abs),
    "EXP": _numeric1(_k_exp),
    "LN": _numeric1(_k_ln),
    "SQRT": _numeric1(_k_sqrt),
    "NOT": _not,
    "ISNUMBER": _isnumber,
}
SCALAR2: Final[dict[str, Callable[[_Any, _Any], Value]]] = {
    "MOD": _numeric2(_k_mod),
    "POWER": _numeric2(_k_pow),
}
_ARITHMETIC: Final[dict[str, Callable[[float, float], Value]]] = {
    "+": _k_add,
    "-": _k_sub,
    "*": _k_mul,
    "/": _k_div,
    "^": _k_pow,
}

# -- arrays ---------------------------------------------------------------------------


def _shape(v: _Any) -> tuple[int, int]:
    if type(v) is Arr:
        return len(v.rows), len(v.rows[0]) if v.rows else 0
    return 1, 1


def _element(v: _Any, i: int, j: int) -> _Any:
    if type(v) is not Arr:
        return v
    rows = v.rows
    h, w = len(rows), len(rows[0])
    ii = 0 if h == 1 else i
    jj = 0 if w == 1 else j
    if ii >= h or jj >= w:
        return NA
    return rows[ii][jj]


def _lift(fn: Callable[..., Value], *args: _Any) -> Arr:
    """`fn` element by element over arrays (and scalars repeated), Excel's broadcast: a
    single row or column is repeated, cells beyond a shorter array are #N/A."""
    shapes = [_shape(a) for a in args]
    h = max(s[0] for s in shapes)
    w = max(s[1] for s in shapes)
    if len(args) == 1 and type(args[0]) is Arr:
        return Arr([[fn(x) for x in row] for row in args[0].rows])
    if len(args) == 2 and shapes[0] == shapes[1] == (h, w):
        a, b = args
        return Arr(
            [
                [fn(x, y) for x, y in zip(ra, rb, strict=True)]
                for ra, rb in zip(a.rows, b.rows, strict=True)  # type: ignore[union-attr]
            ]
        )
    return Arr([[fn(*(_element(a, i, j) for a in args)) for j in range(w)] for i in range(h)])


def _flat(v: Arr) -> Iterator[Value]:
    for row in v.rows:
        yield from row


# -- reading --------------------------------------------------------------------------

_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_DOC_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_CELL_RE = re.compile(r"\$?([A-Za-z]{1,3})\$?(\d+)\Z")
_SHEET_PART = r"(?:'(?:[^']|'')+'|[^\W\d][\w.]*)"
_A1 = r"(\$?)([A-Za-z]{1,3})(\$?)(\d+)"
# References in formula text, and strings so that their contents are left alone.
_REFERENCE = re.compile(
    rf'"(?:[^"]|"")*"|(?<![\w.$#\x01])(?:({_SHEET_PART})!)?{_A1}(?::{_A1})?(?![\w.(!\x02])'
)
_TOKEN = re.compile(
    r"""
    (?P<ws>\s+)
    |(?P<str>"(?:[^"]|"")*")
    |(?P<ref>(?:(?P<sheet>'(?:[^']|'')+'|[^\W\d][\w.]*)!)?
        \x01(?P<r1>[ar]-?\d+);(?P<c1>[ar]-?\d+)\x02
        (?::\x01(?P<r2>[ar]-?\d+);(?P<c2>[ar]-?\d+)\x02)?)
    |(?P<num>(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)
    |(?P<err>\#(?:DIV/0!|NUM!|VALUE!|N/A|REF!|NAME\?|NULL!))
    |(?P<func>[^\W\d][\w.]*)\(
    |(?P<qname>(?:'(?:[^']|'')+'|[^\W\d][\w.]*))!(?P<qn>[^\W\d][\w.]*)
    |(?P<name>[^\W\d][\w.]*|\\[\w.]*)
    |(?P<op><>|<=|>=|[-+*/^&=<>%(),{}])
    """,
    re.X,
)


def column_number(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        n = n * 26 + ord(ch) - 64
    return n


def parse_cell(ref: str) -> tuple[int, int]:
    """1-based (row, column) of an A1 reference such as `B4` or `$B$4`."""
    m = _CELL_RE.match(ref.strip())
    if not m:
        raise ValueError(f"{ref!r} is not a cell reference")
    row, col = int(m.group(2)), column_number(m.group(1))
    if not (1 <= row <= MAX_ROWS and 1 <= col <= MAX_COLS):
        raise ValueError(f"{ref!r} is outside a worksheet")
    return row, col


def _encode(text: str, row: int, col: int) -> str:
    """`text` with each reference in relative form: the cache key of the formula's shape."""

    def part(dollar: str, value: int, anchor: int) -> str:
        return f"a{value}" if dollar else f"r{value - anchor}"

    def replace(m: re.Match[str]) -> str:
        if m.group(2) is None:
            return m.group(0)
        sheet = m.group(1)
        out = "" if sheet is None else sheet + "!"
        g = m.groups()
        for k in (1, 5):
            if g[k] is None:
                break
            if k == 5:
                out += ":"
            r = part(g[k + 2], int(g[k + 3]), row)
            c = part(g[k], column_number(g[k + 1]), col)
            out += f"\x01{r};{c}\x02"
        return out

    return _REFERENCE.sub(replace, text)


def _unquote(sheet: str) -> str:
    if sheet.startswith("'"):
        return sheet[1:-1].replace("''", "'")
    return sheet


@dataclass(slots=True)
class _Shape:
    fn: _Fn | None
    hints: tuple[_Hint, ...]
    error: str | None = None


type _Formula = tuple[_Shape, int, int, bool, int, int]  # shape, anchor, array, element


class _Parser:
    """Recursive descent over one formula's tokens, in Excel's precedence."""

    def __init__(self, text: str) -> None:
        self.tokens: list[tuple[str, Any]] = []
        pos = 0
        while pos < len(text):
            m = _TOKEN.match(text, pos)
            if m is None:
                raise FormulaError(f"cannot read the formula at {text[pos:pos + 20]!r}")
            pos = m.end()
            kind = m.lastgroup
            if kind == "ws":
                continue
            if kind in ("ref", "c2", "r2"):
                self.tokens.append(("ref", m))
            elif kind == "func":
                self.tokens.append(("func", m.group("func").upper()))
            elif kind in ("qname", "qn"):
                self.tokens.append(("qname", (_unquote(m.group("qname")), m.group("qn"))))
            elif kind == "op" and m.group("op") in "{}":
                raise FormulaError("array constants are not supported")
            else:
                assert kind is not None
                self.tokens.append((kind, m.group(kind)))
        self.pos = 0

    def peek(self) -> tuple[str, Any] | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def take_op(self, *ops: str) -> str | None:
        token = self.peek()
        if token is not None and token[0] == "op" and token[1] in ops:
            self.pos += 1
            return str(token[1])
        return None

    def parse(self) -> _Node:
        node = self.expr(0)
        if self.peek() is not None:
            raise FormulaError(f"unexpected {self.peek()!r}")
        return node

    LEVELS: Final = (("=", "<>", "<", "<=", ">", ">="), ("&",), ("+", "-"), ("*", "/"), ("^",))

    def expr(self, level: int) -> _Node:
        if level == len(self.LEVELS):
            return self.unary()
        node = self.expr(level + 1)
        while (op := self.take_op(*self.LEVELS[level])) is not None:
            node = ("bin", op, node, self.expr(level + 1))
        return node

    def unary(self) -> _Node:
        op = self.take_op("-", "+")
        if op is not None:
            operand = self.unary()
            return ("neg", operand) if op == "-" else operand
        node = self.primary()
        while self.take_op("%"):
            node = ("pct", node)
        return node

    def primary(self) -> _Node:
        token = self.peek()
        if token is None:
            raise FormulaError("the formula ends early")
        kind, value = token
        self.pos += 1
        if kind == "num":
            return ("const", float(value))
        if kind == "str":
            return ("const", value[1:-1].replace('""', '"'))
        if kind == "err":
            return ("const", ERRORS[value])
        if kind == "ref":
            return self.reference(value)
        if kind == "name":
            upper = value.upper()
            if upper in ("TRUE", "FALSE"):
                return ("const", upper == "TRUE")
            return ("name", None, value)
        if kind == "qname":
            return ("name", value[0], value[1])
        if kind == "func":
            name = value
            for prefix in ("_XLFN.", "_XLWS."):
                name = name.removeprefix(prefix)
            args: list[_Node] = []
            if not self.take_op(")"):
                while True:
                    token = self.peek()
                    if token is not None and token[0] == "op" and token[1] in ",)":
                        args.append(("missing",))
                    else:
                        args.append(self.expr(0))
                    if self.take_op(")"):
                        break
                    if not self.take_op(","):
                        raise FormulaError(f"{name}( is not closed")
            return ("call", name, tuple(args))
        if kind == "op" and value == "(":
            node = self.expr(0)
            if not self.take_op(")"):
                raise FormulaError("a parenthesis is not closed")
            return node
        raise FormulaError(f"unexpected {value!r}")

    @staticmethod
    def reference(m: re.Match[str]) -> _Node:
        sheet = m.group("sheet")
        sheet = None if sheet is None else _unquote(sheet)

        def part(text: str) -> tuple[bool, int]:
            return text[0] == "a", int(text[1:])

        first = (*part(m.group("r1")), *part(m.group("c1")))
        if m.group("r2") is None:
            return ("ref", sheet, first)
        return ("area", sheet, first, (*part(m.group("r2")), *part(m.group("c2"))))


def _read_xml(z: zipfile.ZipFile, name: str) -> ET.Element:
    return ET.fromstring(z.read(name))


def _rels(z: zipfile.ZipFile, part: str) -> dict[str, str]:
    folder, base = posixpath.split(part)
    rels = posixpath.join(folder, "_rels", base + ".rels")
    if rels not in z.namelist():
        return {}
    targets = {}
    for rel in _read_xml(z, rels).iter(f"{_PKG_REL}Relationship"):
        target = rel.get("Target", "")
        if target.startswith("/"):
            target = target[1:]
        else:
            target = posixpath.normpath(posixpath.join(folder, target))
        targets[rel.get("Id", "")] = target
    return targets


def _inline_text(element: ET.Element) -> str:
    # Rich text runs (<r><t>) and plain <t>, without phonetic runs (<rPh>).
    return "".join(
        t.text or ""
        for child in element
        if child.tag in (f"{_MAIN}t", f"{_MAIN}r")
        for t in ([child] if child.tag == f"{_MAIN}t" else child.iter(f"{_MAIN}t"))
    )


# -- the workbook ---------------------------------------------------------------------


class Workbook:
    """A workbook's values and formulas, evaluated on demand."""

    def __init__(self) -> None:
        self._sheets: list[str] = []
        self._index: dict[str, int] = {}
        self._inputs: list[dict[int, Value]] = []
        self._cells: list[dict[int, Value]] = []
        self._formulas: list[dict[int, _Formula]] = []
        self._global: dict[str, tuple[str, str]] = {}  # folded name -> (name, target)
        self._local: dict[tuple[int, str], tuple[str, str]] = {}
        self._shapes: dict[tuple[int, str], _Shape] = {}
        self._name_nodes: dict[tuple[int, str], _Node] = {}

    # -- loading ----------------------------------------------------------------------

    @classmethod
    def load(cls, path: str | Path) -> "Workbook":
        book = cls()
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            part = "xl/workbook.xml"
            if "_rels/.rels" in names:
                for target in _rels(z, "").values():
                    if target.endswith("workbook.xml"):
                        part = target
            root = _read_xml(z, part)
            rels = _rels(z, part)
            strings: list[str] = []
            for target in rels.values():
                if target.endswith("sharedStrings.xml") and target in names:
                    strings = [
                        _inline_text(si) for si in _read_xml(z, target).iter(f"{_MAIN}si")
                    ]
            parts = []
            for sheet in root.iter(f"{_MAIN}sheet"):
                name = sheet.get("name", "")
                book._index[name.casefold()] = len(book._sheets)
                book._sheets.append(name)
                book._inputs.append({})
                book._cells.append({})
                book._formulas.append({})
                parts.append(rels[sheet.get(f"{_DOC_REL}id", "")])
            for defined in root.iter(f"{_MAIN}definedName"):
                name = defined.get("name", "")
                entry = (name, (defined.text or "").removeprefix("="))
                local = defined.get("localSheetId")
                if local is None:
                    book._global[name.casefold()] = entry
                else:
                    book._local[(int(local), name.casefold())] = entry
            for si, target in enumerate(parts):
                with z.open(target) as stream:
                    book._read_sheet(si, stream, strings)
        book._reset()
        return book

    def _read_sheet(self, si: int, stream: Any, strings: Sequence[str]) -> None:
        inputs = self._inputs[si]
        formulas = self._formulas[si]
        covered: set[int] = set()
        shared: dict[str, tuple[str, int, int]] = {}
        pending_shared: list[tuple[int, int, str]] = []
        row = 0
        col = 0
        c_tag, row_tag, f_tag, v_tag, is_tag = (
            f"{_MAIN}c",
            f"{_MAIN}row",
            f"{_MAIN}f",
            f"{_MAIN}v",
            f"{_MAIN}is",
        )
        for event, elem in ET.iterparse(stream, events=("start", "end")):
            tag = elem.tag
            if event == "start":
                if tag == row_tag:
                    row = int(elem.get("r", row + 1))
                    col = 0
                continue
            if tag != c_tag:
                if tag == row_tag:
                    elem.clear()
                continue
            ref = elem.get("r")
            if ref is not None:
                row, col = parse_cell(ref)
            else:
                col += 1
            key = row << SHIFT | col
            f = elem.find(f_tag)
            if f is not None:
                kind = f.get("t")
                text = f.text or ""
                if kind == "array":
                    top, left, bottom, right = self._bounds(f.get("ref") or ref or "")
                    shape = self._shape(si, text, row, col)
                    for r in range(top, bottom + 1):
                        for c in range(left, right + 1):
                            k = r << SHIFT | c
                            covered.add(k)
                            inputs.pop(k, None)
                            formulas[k] = (shape, row, col, True, r - top, c - left)
                elif kind == "shared":
                    group = f.get("si", "")
                    if text:
                        shared[group] = (text, row, col)
                    if group in shared:
                        master, mr, mc = shared[group]
                        # The child's formula is the master's shape at the child's cell.
                        encoded = _encode(master, mr, mc)
                        formulas[key] = (self._shape_encoded(si, encoded), row, col, False, 0, 0)
                    else:
                        pending_shared.append((row, col, group))
                elif text:
                    formulas[key] = (self._shape(si, text, row, col), row, col, False, 0, 0)
            elif key not in covered:
                value = self._cell_value(elem, v_tag, is_tag, strings)
                if value is not None:
                    inputs[key] = value
            elem.clear()
        for r, c, group in pending_shared:
            if group not in shared:
                raise FormulaError(f"{self._sheets[si]}: shared formula {group} has no master")
            master, mr, mc = shared[group]
            shape = self._shape_encoded(si, _encode(master, mr, mc))
            formulas[r << SHIFT | c] = (shape, r, c, False, 0, 0)

    @staticmethod
    def _cell_value(
        elem: ET.Element, v_tag: str, is_tag: str, strings: Sequence[str]
    ) -> Value:
        kind = elem.get("t", "n")
        if kind == "inlineStr":
            inline = elem.find(is_tag)
            return "" if inline is None else _inline_text(inline)
        v = elem.find(v_tag)
        if v is None or v.text is None:
            return "" if kind == "str" and v is not None else None
        text = v.text
        if kind == "n":
            return float(text)
        if kind == "s":
            return strings[int(text)]
        if kind == "b":
            return text.strip() in ("1", "true")
        if kind == "e":
            return ERRORS.get(text, ExcelError(text))
        return text  # "str", "d"

    @staticmethod
    def _bounds(area: str) -> tuple[int, int, int, int]:
        first, _, last = area.partition(":")
        top, left = parse_cell(first)
        bottom, right = parse_cell(last) if last else (top, left)
        return min(top, bottom), min(left, right), max(top, bottom), max(left, right)

    # -- public API -------------------------------------------------------------------

    @property
    def sheets(self) -> tuple[str, ...]:
        return tuple(self._sheets)

    def names(self) -> dict[str, str]:
        """Defined name -> target text; a sheet-local name is keyed `Sheet!Name`."""
        result = {name: target for name, target in self._global.values()}
        for (si, _), (name, target) in self._local.items():
            result[f"{self._sheets[si]}!{name}"] = target
        return result

    def set(self, sheet: str, ref: str, value: Value) -> None:
        """Replace an input cell's value (or a formula) and forget every computed result."""
        if isinstance(value, bool) or value is None:
            pass
        elif isinstance(value, int | float):
            value = float(value)
            if not math.isfinite(value):
                raise ValueError("A cell holds a finite number")
        elif not isinstance(value, str | ExcelError):
            raise TypeError(f"A cell cannot hold {type(value).__name__}")
        si = self._sheet(sheet)
        row, col = parse_cell(ref)
        key = row << SHIFT | col
        self._formulas[si].pop(key, None)
        if value is None:
            self._inputs[si].pop(key, None)
        else:
            self._inputs[si][key] = value
        self._reset()

    def get(self, sheet: str, ref: str) -> Value:
        """The cell's value, evaluating its formula and whatever it reads if needed."""
        si = self._sheet(sheet)
        row, col = parse_cell(ref)
        return self._get(si, row << SHIFT | col)

    def get_area(self, sheet: str, area: str) -> list[list[Value]]:
        """Values of a rectangle such as `B9:B380`, row by row."""
        si = self._sheet(sheet)
        top, left, bottom, right = self._bounds(area)
        return [
            [self._get(si, r << SHIFT | c) for c in range(left, right + 1)]
            for r in range(top, bottom + 1)
        ]

    def formula_cells(self, sheet: str) -> list[str]:
        """A1 references of the sheet's formula cells, in row order."""
        si = self._sheet(sheet)
        return [
            f"{_column_letters(k & MASK)}{k >> SHIFT}" for k in sorted(self._formulas[si])
        ]

    def calculate(self) -> int:
        """Evaluate every formula of the workbook; returns how many were evaluated."""
        count = 0
        for si, formulas in enumerate(self._formulas):
            for key in sorted(formulas):
                self._get(si, key)
                count += 1
        return count

    # -- evaluation -------------------------------------------------------------------

    def _sheet(self, sheet: str) -> int:
        try:
            return self._index[sheet.casefold()]
        except KeyError:
            raise KeyError(f"The workbook has no sheet {sheet!r}") from None

    def _reset(self) -> None:
        for cells, inputs in zip(self._cells, self._inputs, strict=True):
            cells.clear()
            cells.update(inputs)

    def _get(self, si: int, key: int) -> Value:
        cells = self._cells[si]
        if key not in cells:
            if key not in self._formulas[si]:
                return None
            self._run(si, key)
        return cells[key]

    def _run(self, si: int, key: int) -> None:
        """Evaluate one cell with an explicit work stack (never recursing per dependency).

        A cell is `active` once the cells it reads are queued above it; everything above an
        active cell is something it reads, so reading an active cell is a circular
        reference (as Excel, which counts the references of both branches of an IF)."""
        cells_by_sheet = self._cells
        formulas_by_sheet = self._formulas
        stack: list[tuple[int, int]] = [(si, key)]
        active: set[tuple[int, int]] = set()
        while stack:
            item = stack[-1]
            s, k = item
            cells = cells_by_sheet[s]
            if k in cells:
                stack.pop()
                active.discard(item)
                continue
            shape, ar, ac, array, ei, ej = formulas_by_sheet[s][k]
            if item not in active:
                active.add(item)
                queued = False
                for hs, rabs, rv, cabs, cv in shape.hints:
                    hk = (rv if rabs else ar + rv) << SHIFT | (cv if cabs else ac + cv)
                    if hk in cells_by_sheet[hs] or hk not in formulas_by_sheet[hs]:
                        continue
                    dep = (hs, hk)
                    if dep in active:
                        raise self._cycle(dep, item)
                    stack.append(dep)
                    queued = True
                if queued:
                    continue
            if shape.fn is None:
                raise FormulaError(f"{self._where(s, k)}: {shape.error}")
            try:
                result = shape.fn(ar, ac)
                value = self._final(result, array, ei, ej, k >> SHIFT, k & MASK)
            except _Pending as pending:
                for dep in pending.cells:
                    if dep in active:
                        raise self._cycle(dep, item) from None
                    stack.append(dep)
                continue
            except RecursionError:
                raise FormulaError(f"{self._where(s, k)}: the formula nests too deeply") from None
            cells[k] = value
            stack.pop()
            active.discard(item)

    def _cycle(self, dep: tuple[int, int], item: tuple[int, int]) -> FormulaError:
        return FormulaError(
            f"circular reference: {self._where(*item)} reads {self._where(*dep)}, "
            "which depends on it"
        )

    def _where(self, si: int, key: int) -> str:
        return f"'{self._sheets[si]}'!{_column_letters(key & MASK)}{key >> SHIFT}"

    def _final(self, v: _Any, array: bool, ei: int, ej: int, row: int, col: int) -> Value:
        if type(v) is Area:
            if v.top == v.bottom and v.left == v.right:
                v = self._cell(v.sheet, v.top, v.left)
            elif array:
                v = self._materialize(v)
            elif v.left == v.right and v.top <= row <= v.bottom:
                v = self._cell(v.sheet, row, v.left)  # implicit intersection
            elif v.top == v.bottom and v.left <= col <= v.right:
                v = self._cell(v.sheet, v.top, col)
            else:
                return VALUE
        if type(v) is Arr:
            h, w = _shape(v)
            if not array and (h, w) != (1, 1):
                return VALUE
            v = _element(v, ei, ej) if array else v.rows[0][0]
        if v is None:
            return 0.0
        return v  # type: ignore[return-value]

    def _cell(self, si: int, row: int, col: int) -> Value:
        if not (1 <= row <= MAX_ROWS and 1 <= col <= MAX_COLS):
            return REF
        k = row << SHIFT | col
        v = self._cells[si].get(k, _MISSING)
        if v is _MISSING:
            if k in self._formulas[si]:
                raise _Pending([(si, k)])
            return None
        return v  # type: ignore[return-value]

    def _materialize(self, a: Area) -> Arr:
        cells = self._cells[a.sheet]
        formulas = self._formulas[a.sheet]
        rows: list[list[Value]] = []
        missing: list[tuple[int, int]] = []
        for r in range(a.top, a.bottom + 1):
            base = r << SHIFT
            row: list[Value] = []
            for c in range(a.left, a.right + 1):
                k = base | c
                v = cells.get(k, _MISSING)
                if v is _MISSING:
                    if k in formulas:
                        missing.append((a.sheet, k))
                    v = None
                row.append(v)  # type: ignore[arg-type]
            rows.append(row)
        if missing:
            raise _Pending(missing)
        return Arr(rows)

    def _array(self, v: _Any) -> _Any:
        return self._materialize(v) if type(v) is Area else v

    # -- compiling --------------------------------------------------------------------

    def _shape(self, si: int, text: str, row: int, col: int) -> _Shape:
        return self._shape_encoded(si, _encode(text, row, col))

    def _shape_encoded(self, si: int, encoded: str) -> _Shape:
        cache_key = (si, encoded)
        shape = self._shapes.get(cache_key)
        if shape is None:
            hints: list[_Hint] = []
            try:
                node = _Parser(encoded).parse()
                fn = self._compile(node, si, hints, as_ref=False, names=())
                shape = _Shape(fn, tuple(dict.fromkeys(hints)))
            except FormulaError as exc:
                shape = _Shape(None, (), str(exc))
            except RecursionError:
                shape = _Shape(None, (), "the formula nests too deeply")
            self._shapes[cache_key] = shape
        return shape

    def _sheet_of(self, sheet: str | None, si: int) -> int | None:
        if sheet is None:
            return si
        return self._index.get(sheet.casefold())

    def _name_node(self, si: int, sheet: str | None, name: str) -> _Node | None:
        folded = name.casefold()
        if sheet is not None:
            scope = self._index.get(sheet.casefold())
            entry = None if scope is None else self._local.get((scope, folded))
        else:
            entry = self._local.get((si, folded)) or self._global.get(folded)
        if entry is None:
            return None
        cache_key = (si, f"{sheet or ''}!{folded}".casefold())
        if cache_key not in self._name_nodes:
            self._name_nodes[cache_key] = _Parser(_encode(entry[1], 1, 1)).parse()
        return self._name_nodes[cache_key]

    def _compile(
        self,
        node: _Node,
        si: int,
        hints: list[_Hint],
        *,
        as_ref: bool,
        names: tuple[str, ...],
    ) -> _Fn:
        kind = node[0]
        if kind == "const":
            value = node[1]
            return lambda r, c: value
        if kind == "missing":
            return lambda r, c: None
        if kind == "ref":
            target = self._sheet_of(node[1], si)
            if target is None:
                return lambda r, c: REF
            rabs, rv, cabs, cv = node[2]
            hints.append((target, rabs, rv, cabs, cv))
            if as_ref:
                return self._area_fn(target, node[2], node[2])
            return self._ref_fn(target, rabs, rv, cabs, cv)
        if kind == "area":
            target = self._sheet_of(node[1], si)
            if target is None:
                return lambda r, c: REF
            return self._area_fn(target, node[2], node[3])
        if kind == "name":
            folded = f"{node[1]}!{node[2]}".casefold()
            if folded in names:
                raise FormulaError(f"the name {node[2]} refers to itself")
            target_node = self._name_node(si, node[1], node[2])
            if target_node is None:
                return lambda r, c: NAME
            return self._compile(
                target_node, si, hints, as_ref=as_ref, names=(*names, folded)
            )
        if kind == "neg":
            return self._unary_fn(self._compile(node[1], si, hints, as_ref=False, names=names))
        if kind == "pct":
            operand = self._compile(node[1], si, hints, as_ref=False, names=names)
            return self._lifted(_percent, [operand])
        if kind == "bin":
            left = self._compile(node[2], si, hints, as_ref=False, names=names)
            right = self._compile(node[3], si, hints, as_ref=False, names=names)
            return self._binary_fn(node[1], left, right)
        if kind == "call":
            return self._call(node[1], node[2], si, hints, names)
        raise FormulaError(f"cannot evaluate {kind}")  # pragma: no cover - parser output

    def _ref_fn(self, si: int, rabs: bool, rv: int, cabs: bool, cv: int) -> _Fn:
        cells = self._cells[si]
        formulas = self._formulas[si]
        missing = _MISSING

        if rabs and cabs:
            fixed = rv << SHIFT | cv

            def absolute(r: int, c: int) -> _Any:
                v = cells.get(fixed, missing)
                if v is missing:
                    if fixed in formulas:
                        raise _Pending([(si, fixed)])
                    return None
                return v  # type: ignore[return-value]

            return absolute
        if not rabs and not cabs:

            def relative(r: int, c: int) -> _Any:
                k = (r + rv) << SHIFT | (c + cv)
                v = cells.get(k, missing)
                if v is missing:
                    if k in formulas:
                        raise _Pending([(si, k)])
                    return None
                return v  # type: ignore[return-value]

            return relative

        def mixed(r: int, c: int) -> _Any:
            k = (rv if rabs else r + rv) << SHIFT | (cv if cabs else c + cv)
            v = cells.get(k, missing)
            if v is missing:
                if k in formulas:
                    raise _Pending([(si, k)])
                return None
            return v  # type: ignore[return-value]

        return mixed

    @staticmethod
    def _area_fn(
        si: int, first: tuple[bool, int, bool, int], last: tuple[bool, int, bool, int]
    ) -> _Fn:
        r1abs, r1, c1abs, c1 = first
        r2abs, r2, c2abs, c2 = last

        def area(r: int, c: int) -> _Any:
            top = r1 if r1abs else r + r1
            bottom = r2 if r2abs else r + r2
            left = c1 if c1abs else c + c1
            right = c2 if c2abs else c + c2
            return Area(si, min(top, bottom), min(left, right), max(top, bottom),
                        max(left, right))

        return area

    def _lifted(self, scalar: Callable[..., Value], args: list[_Fn]) -> _Fn:
        """A function applied to scalars, or element by element when an argument is an
        array or a range."""
        array = self._array
        if len(args) == 1:
            (only,) = args

            def one(r: int, c: int) -> _Any:
                v = only(r, c)
                if type(v) is Area or type(v) is Arr:
                    return _lift(scalar, array(v))
                return scalar(v)

            return one

        def many(r: int, c: int) -> _Any:
            values = [f(r, c) for f in args]
            if any(type(v) is Area or type(v) is Arr for v in values):
                return _lift(scalar, *(array(v) for v in values))
            return scalar(*values)

        return many

    def _unary_fn(self, operand: _Fn) -> _Fn:
        array = self._array

        def negate(r: int, c: int) -> _Any:
            v = operand(r, c)
            if type(v) is float:
                return -v  # type: ignore[operator]
            if type(v) is Area or type(v) is Arr:
                return _lift(_negate, array(v))
            return _negate(v)

        return negate

    def _binary_fn(self, op: str, left: _Fn, right: _Fn) -> _Fn:
        array = self._array
        scalar: Callable[[_Any, _Any], Value]
        if op in _ARITHMETIC:
            scalar = _numeric2(_ARITHMETIC[op])
        elif op == "&":
            scalar = _concat
        else:
            scalar = _comparison(op)

        def general(a: _Any, b: _Any) -> _Any:
            if type(a) is Area or type(a) is Arr or type(b) is Area or type(b) is Arr:
                return _lift(scalar, array(a), array(b))
            return scalar(a, b)

        if op == "+":

            def add(r: int, c: int) -> _Any:
                a = left(r, c)
                b = right(r, c)
                if type(a) is float and type(b) is float:
                    x = a + b  # type: ignore[operator]
                    return x if x - x == 0 else NUM
                return general(a, b)

            return add
        if op == "-":

            def sub(r: int, c: int) -> _Any:
                a = left(r, c)
                b = right(r, c)
                if type(a) is float and type(b) is float:
                    x = a - b  # type: ignore[operator]
                    return x if x - x == 0 else NUM
                return general(a, b)

            return sub
        if op == "*":

            def mul(r: int, c: int) -> _Any:
                a = left(r, c)
                b = right(r, c)
                if type(a) is float and type(b) is float:
                    x = a * b  # type: ignore[operator]
                    return x if x - x == 0 else NUM
                return general(a, b)

            return mul
        if op in _ARITHMETIC:
            kernel = _ARITHMETIC[op]

            def arithmetic(r: int, c: int) -> _Any:
                a = left(r, c)
                b = right(r, c)
                if type(a) is float and type(b) is float:
                    return kernel(a, b)  # type: ignore[arg-type]
                return general(a, b)

            return arithmetic
        if op in _FLOAT_TESTS:
            test = _FLOAT_TESTS[op]

            def compare(r: int, c: int) -> _Any:
                a = left(r, c)
                b = right(r, c)
                if type(a) is float and type(b) is float:
                    return test(a, b)  # type: ignore[arg-type]
                return general(a, b)

            return compare

        def binary(r: int, c: int) -> _Any:
            return general(left(r, c), right(r, c))

        return binary

    # -- functions --------------------------------------------------------------------

    def _call(
        self,
        name: str,
        nodes: tuple[_Node, ...],
        si: int,
        hints: list[_Hint],
        names: tuple[str, ...],
    ) -> _Fn:
        def arg(i: int, *, as_ref: bool = False) -> _Fn:
            return self._compile(nodes[i], si, hints, as_ref=as_ref, names=names)

        count = len(nodes)

        def arity(low: int, high: int) -> None:
            if not low <= count <= high:
                raise FormulaError(f"{name} takes {low} to {high} arguments, not {count}")

        if name in SCALAR1:
            arity(1, 1)
            return self._lifted(SCALAR1[name], [arg(0)])
        if name in SCALAR2:
            arity(2, 2)
            return self._lifted(SCALAR2[name], [arg(0), arg(1)])
        if name == "IF":
            arity(1, 3)
            return self._if(arg(0), arg(1) if count > 1 else (lambda r, c: True),
                            arg(2) if count > 2 else (lambda r, c: False))
        if name == "IFERROR":
            arity(2, 2)
            return self._iferror(arg(0), arg(1))
        if name == "INDEX":
            arity(2, 3)
            return self._index(arg(0, as_ref=True), arg(1), arg(2) if count > 2 else None)
        if name == "MATCH":
            arity(2, 3)
            return self._match(arg(0), arg(1, as_ref=True), arg(2) if count > 2 else None)
        if name in ("ROWS", "COLUMNS"):
            arity(1, 1)
            return self._rows(arg(0, as_ref=True), name == "ROWS")
        if name == "COUNTIF":
            arity(2, 2)
            return self._countif(arg(0, as_ref=True), arg(1))
        if name in ("NA", "TRUE", "FALSE"):
            arity(0, 0)
            constant: Value = NA if name == "NA" else name == "TRUE"
            return lambda r, c: constant
        args = [arg(i, as_ref=True) for i in range(count)]
        if name in ("MIN", "MAX", "SUM"):
            arity(1, 255)
            return self._aggregate(name, args)
        if name in ("AND", "OR"):
            arity(1, 255)
            return self._logical(name == "AND", args)
        if name == "SUMPRODUCT":
            arity(1, 255)
            return self._sumproduct(args)
        raise FormulaError(f"the evaluator does not implement {name}()")

    def _if(self, test: _Fn, yes: _Fn, no: _Fn) -> _Fn:
        array = self._array

        def pick(t: _Any, a: _Any, b: _Any) -> Value:
            truth = _truth(t)
            if type(truth) is ExcelError:
                return truth
            return a if truth else b  # type: ignore[return-value]

        def choose(r: int, c: int) -> _Any:
            t = test(r, c)
            if t is True:
                return yes(r, c)
            if t is False:
                return no(r, c)
            if type(t) is Area or type(t) is Arr:
                return _lift(pick, array(t), array(yes(r, c)), array(no(r, c)))
            truth = _truth(t)
            if type(truth) is ExcelError:
                return truth
            return yes(r, c) if truth else no(r, c)

        return choose

    def _iferror(self, value: _Fn, fallback: _Fn) -> _Fn:
        array = self._array

        def iferror(r: int, c: int) -> _Any:
            v = value(r, c)
            if type(v) is Area or type(v) is Arr:
                v = array(v)
                if not any(type(x) is ExcelError for x in _flat(v)):  # type: ignore[arg-type]
                    return v
                alt = array(fallback(r, c))
                return _lift(lambda x, y: y if type(x) is ExcelError else x, v, alt)
            if type(v) is ExcelError:
                return fallback(r, c)
            return v

        return iferror

    @staticmethod
    def _position(v: _Any) -> int | ExcelError:
        if type(v) is Area or type(v) is Arr:
            return VALUE
        x = v if type(v) is float else _num(v)
        if type(x) is ExcelError:
            return x
        if x < 0:  # type: ignore[operator]
            return VALUE
        return int(x)  # type: ignore[arg-type]

    def _index(self, source: _Fn, row_fn: _Fn, col_fn: _Fn | None) -> _Fn:
        def index(r: int, c: int) -> _Any:
            s = source(r, c)
            i = self._position(row_fn(r, c))
            if type(i) is ExcelError:
                return i
            j: int | ExcelError
            if col_fn is None:
                j = -1
            else:
                j = self._position(col_fn(r, c))
                if type(j) is ExcelError:
                    return j
            if type(s) is ExcelError:
                return s
            if type(s) is Area:
                h, w = s.bottom - s.top + 1, s.right - s.left + 1
            elif type(s) is Arr:
                h, w = _shape(s)
            else:
                h, w = 1, 1
            if j == -1:  # one index: along the area's only row or column
                if h == 1:
                    i, j = 1, i
                elif w == 1:
                    j = 1
                else:
                    return REF
            if i > h or j > w:  # type: ignore[operator]
                return REF
            if type(s) is Area:
                top, bottom = (s.top, s.bottom) if i == 0 else (s.top + i - 1,) * 2  # type: ignore[operator]
                left, right = (s.left, s.right) if j == 0 else (s.left + j - 1,) * 2  # type: ignore[operator]
                if top == bottom and left == right:
                    return self._cell(s.sheet, top, left)
                return Area(s.sheet, top, left, bottom, right)
            if i == 0 or j == 0:
                return VALUE
            if type(s) is Arr:
                return s.rows[i - 1][j - 1]  # type: ignore[operator]
            return s

        return index

    def _rows(self, source: _Fn, rows: bool) -> _Fn:
        def count(r: int, c: int) -> _Any:
            s = source(r, c)
            if type(s) is Area:
                return float(s.bottom - s.top + 1 if rows else s.right - s.left + 1)
            if type(s) is ExcelError:
                return s
            h, w = _shape(s)
            return float(h if rows else w)

        return count

    def _vector(self, v: _Any) -> list[Value] | None:
        """The values of a single row or column (None for anything wider)."""
        v = self._array(v)
        if type(v) is not Arr:
            return [v]  # type: ignore[list-item]
        h, w = _shape(v)
        if h != 1 and w != 1:
            return None
        return list(_flat(v))

    def _match(self, value_fn: _Fn, lookup_fn: _Fn, type_fn: _Fn | None) -> _Fn:
        def match(r: int, c: int) -> _Any:
            v = self._final_scalar(value_fn(r, c))
            if type_fn is None:
                raise FormulaError("MATCH without match_type 0 is not supported")
            kind = _num(self._final_scalar(type_fn(r, c)))
            if type(kind) is ExcelError:
                return kind
            if kind != 0:
                raise FormulaError("MATCH without match_type 0 is not supported")
            lookup = lookup_fn(r, c)
            if type(lookup) is ExcelError:
                return lookup
            items = self._vector(lookup)
            if type(v) is ExcelError:
                return v
            if items is None or v is None:
                return NA
            t = type(v)
            if t is str:
                pattern = _wildcard(v)  # type: ignore[arg-type]
                for n, x in enumerate(items, 1):
                    if type(x) is str and pattern(x):
                        return float(n)
                return NA
            for n, x in enumerate(items, 1):
                if type(x) is t and x == v:
                    return float(n)
            return NA

        return match

    def _final_scalar(self, v: _Any) -> _Any:
        if type(v) is Area:
            if v.top == v.bottom and v.left == v.right:
                return self._cell(v.sheet, v.top, v.left)
            return VALUE
        if type(v) is Arr:
            return v.rows[0][0] if _shape(v) == (1, 1) else VALUE
        return v

    def _countif(self, range_fn: _Fn, criteria_fn: _Fn) -> _Fn:
        def countif(r: int, c: int) -> _Any:
            source = range_fn(r, c)
            if type(source) is not Area and type(source) is not Arr:
                return VALUE if type(source) is not ExcelError else source
            test = _criterion(self._final_scalar(criteria_fn(r, c)))
            return float(sum(1 for x in _flat(self._array(source)) if test(x)))

        return countif

    def _items(self, args: list[_Fn], r: int, c: int) -> Iterator[tuple[_Any, bool]]:
        """Each argument's values, flagged True when they come from a reference or array."""
        for f in args:
            v = f(r, c)
            if type(v) is Area or type(v) is Arr:
                for x in _flat(self._array(v)):  # type: ignore[arg-type]
                    yield x, True
            else:
                yield v, False

    def _aggregate(self, name: str, args: list[_Fn]) -> _Fn:
        def aggregate(r: int, c: int) -> _Any:
            numbers: list[float] = []
            for v, referenced in self._items(args, r, c):
                if type(v) is float:
                    numbers.append(v)  # type: ignore[arg-type]
                elif type(v) is ExcelError:
                    return v
                elif not referenced:
                    x = _num(v)
                    if type(x) is ExcelError:
                        return x
                    numbers.append(x)  # type: ignore[arg-type]
            if name == "SUM":
                total = 0.0
                for x in numbers:
                    total += x
                return _finite(total)
            if not numbers:
                return 0.0
            return max(numbers) if name == "MAX" else min(numbers)

        return aggregate

    def _logical(self, conjunction: bool, args: list[_Fn]) -> _Fn:
        def logical(r: int, c: int) -> _Any:
            seen = False
            result = conjunction
            for v, referenced in self._items(args, r, c):
                if type(v) is ExcelError:
                    return v
                if referenced and type(v) not in (float, bool):
                    continue
                if v is None:
                    continue
                truth = _truth(v)
                if type(truth) is ExcelError:
                    return truth
                seen = True
                result = (result and truth) if conjunction else (result or truth)  # type: ignore[assignment]
            return result if seen else VALUE

        return logical

    def _sumproduct(self, args: list[_Fn]) -> _Fn:
        def sumproduct(r: int, c: int) -> _Any:
            arrays = [self._array(f(r, c)) for f in args]
            for a in arrays:
                if type(a) is ExcelError:
                    return a
            shapes = {_shape(a) for a in arrays}
            if len(shapes) != 1:
                return VALUE
            columns = [list(_flat(a)) if type(a) is Arr else [a] for a in arrays]
            total = 0.0
            for values in zip(*columns, strict=True):
                product = 1.0
                for x in values:
                    if type(x) is ExcelError:
                        return x
                    product *= x if type(x) is float else 0.0  # type: ignore[operator]
                total += product
            return _finite(total)

        return sumproduct


def _column_letters(col: int) -> str:
    letters = ""
    while col:
        col, rest = divmod(col - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def _wildcard(text: str) -> Callable[[str], bool]:
    """Excel's text equality for MATCH and COUNTIF: case-insensitive, `*` and `?` wildcards
    and `~` escaping them."""
    if not any(ch in text for ch in "*?~"):
        folded = text.lower()
        return lambda x: x.lower() == folded
    parts = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "~" and i + 1 < len(text) and text[i + 1] in "*?~":
            parts.append(re.escape(text[i + 1]))
            i += 2
            continue
        parts.append(".*" if ch == "*" else "." if ch == "?" else re.escape(ch))
        i += 1
    pattern = re.compile("".join(parts) + r"\Z", re.IGNORECASE | re.DOTALL)
    return lambda x: pattern.match(x) is not None


def _criterion(criteria: _Any) -> Callable[[Value], bool]:
    """COUNTIF's test for one cell: equality, or a leading comparison operator."""
    if type(criteria) is ExcelError:
        return lambda x: type(x) is ExcelError and x == criteria
    if type(criteria) is not str:
        if criteria is None:
            criteria = 0.0
        return lambda x: type(x) is type(criteria) and x == criteria
    text: str = criteria  # type: ignore[assignment]
    op = "="
    for candidate in ("<>", "<=", ">=", "=", "<", ">"):
        if text.startswith(candidate):
            op, text = candidate, text[len(candidate) :]
            break
    operand: Value
    if _NUMERIC_TEXT.match(text):
        operand = float(text)
    elif text.upper() in ("TRUE", "FALSE"):
        operand = text.upper() == "TRUE"
    elif text in ERRORS:
        operand = ERRORS[text]
    else:
        operand = text
    if operand == "":
        if op == "=":
            return lambda x: x is None or x == ""
        if op == "<>":
            return lambda x: not (x is None or x == "")
    test = _COMPARE_TESTS[op]
    if type(operand) is str and op in ("=", "<>"):
        equal = _wildcard(operand)
        if op == "=":
            return lambda x: type(x) is str and equal(x)
        return lambda x: not (type(x) is str and equal(x))

    def matches(x: Value) -> bool:
        if op == "<>":
            return not (type(x) is type(operand) and _compare(x, operand) == 0)
        if type(x) is not type(operand):
            return False
        c = _compare(x, operand)
        return type(c) is int and test(c)

    return matches
