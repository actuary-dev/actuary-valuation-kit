"""The output dictionary: what each output column measures and how it may be combined.

One row per output column of a product's Valuation files. The product's output schema
declares the keys, the source formula column and basis of every value, the seriatim steps
and the book ratios (numerator, denominator and sign); the formula's owner, expression and
description come from the compiled definition. The kind of measure (a flow in the month, an
opening or closing stock, a present value, a ratio) is then read from the formula's
structure, its name and its description, in that order; `Evidence` says which rule decided,
so an inferred row can be checked against the formula.
"""

import re
from collections.abc import Container, Iterable, Mapping
from dataclasses import asdict, dataclass

import polars as pl

from avk.model.compiler.explain import render
from avk.model.ir import (
    BinOp,
    BoolOp,
    Call,
    Col,
    Compare,
    Const,
    Field,
    Node,
    Quantity,
    RunParam,
    UnaryOp,
)
from avk.model.ir import walk as walk_nodes
from avk.outputs.labels import MONEY, column_label, readable
from avk.outputs.schema import CALENDAR, POLICY, STEP, OutputSchema
from avk.products.registry import ProductFactory, ProductRegistry
from avk.runs.compile import product_ir
from avk.runs.operator.kinds import (
    AGGREGATION,
    ATTRIBUTE,
    BOOK_RATIO,
    CLOSING,
    FLOW,
    KEY,
    KINDS,
    OPENING,
    PER_POLICY,
    PRESENT_VALUE,
    summable,
)
from avk.runs.operator.measures import AGGREGATE, REGISTER, SERIATIM

TABLE_BOTH = "aggregate, policy-month"
TABLE_DETAIL = "policy-month"
TABLE_SERIATIM = "seriatim"

COLUMNS = {
    "Product": pl.String,
    "Table": pl.String,
    "Output": pl.String,
    "Name": pl.String,
    "Source": pl.String,
    "Basis": pl.String,
    "Owner": pl.String,
    "Kind": pl.String,
    "Units": pl.String,
    "Sign": pl.String,
    "Step": pl.String,
    "Aggregation": pl.String,
    "Numerator": pl.String,
    "Denominator": pl.String,
    "Numerator_Output": pl.String,
    "Ratio_Sign": pl.Float64,
    "Description": pl.String,
    "Formula": pl.String,
    "Evidence": pl.String,
    "Summable": pl.Boolean,
}

_KEY_UNITS = {
    POLICY: "identifier",
    STEP: "projection step (0 is the valuation instant, 1 the valuation-date row)",
    CALENDAR: "calendar month (1 to 12)",
    "policy_month": "policy month since issue",
    "modal_factor": "factor",
}

# Name rules, applied after the structural ones: a change or interest is a flow even when it
# names a stock; then stock names; then flow words.
_CHANGE = re.compile(r"(^|_)(increase|interest)(_|$)")
_STOCK = re.compile(
    r"(^|_)(reserves?|be_reserves|mc_reserves|sar|gross_sar|net_sar|sum_at_risk|sum_assured|"
    r"required_solvency_capital|solvency_capital|part[12]_sm|capital_if|estate|"
    r"asset_shares?_if|fund_assets|unit_reserve(_a)?|non_unit_reserve|total_reserve|"
    r"gf_reserve_(held|floor|dcf)|revival_provision|vested_bonus_if|claim_stock|upr|"
    r"res_held_if|res_raw_if|res_unfloored_if|liability_if|liability_summed|"
    r"[a-z]+_stock|tax_loss_(bf|cf))$"
)
_FLOW = re.compile(
    r"(income|outgo|charges?|premiums?|commissions?|expenses?|benefits?|deaths?|lapses?|"
    r"maturit(y|ies)|surrenders?|tax|profit|transfer|recoveries|payments?|claims?|flow|"
    r"_cf$|cashflows|exits|conversions|vests|vesting|withdrawals?|purchase|distribution|"
    r"appropriation|surplus|additions|instalment|cost|movement|return|commutation|_in$|"
    r"to_dpf|to_rpu|to_settlement)"
)
_LIVES = re.compile(r"(lives|in_force|_begin|_end|maturities)")
_POSITIVE = re.compile(r"positive (when|if|for) [^.;:]*")
_END = re.compile(
    r"(at the end of (the )?month|end-of-month|after exits|after all decrements|"
    r"at the close|^closing|^total closing)"
)


@dataclass(frozen=True)
class Entry:
    """One output column: the dictionary row."""

    Product: str
    Table: str
    Output: str
    Name: str
    Source: str
    Basis: str | None
    Owner: str | None
    Kind: str
    Units: str
    Sign: str
    Step: str
    Aggregation: str
    Numerator: str | None
    Denominator: str | None
    Numerator_Output: str | None
    Ratio_Sign: float | None
    Description: str
    Formula: str | None
    Evidence: str
    Summable: bool


def _zero(node: Node) -> bool:
    return isinstance(node, Const) and node.value == 0.0


def _mask(node: Node) -> bool:
    """A 0/1 indicator: a comparison, a boolean, or one minus a run switch."""
    if isinstance(node, Compare | BoolOp):
        return True
    if isinstance(node, UnaryOp) and node.op == "not":
        return True
    if isinstance(node, BinOp) and node.op == "*":
        return all(_mask(side) or isinstance(side, RunParam) for side in (node.left, node.right))
    return (
        isinstance(node, BinOp)
        and node.op == "-"
        and isinstance(node.left, Const)
        and node.left.value == 1.0
        and (isinstance(node.right, RunParam) or _mask(node.right))
    )


def core(node: Node, dropped: list[Node] | None = None) -> tuple[Node, bool]:
    """The expression without indicator masks, zero-else branches and a zero floor; True
    when a zero floor was removed. The conditions left out are added to `dropped`."""
    floored = False
    conditions = [] if dropped is None else dropped
    while True:
        if isinstance(node, BinOp) and node.op == "*":
            if _mask(node.right):
                conditions.append(node.right)
                node = node.left
                continue
            if _mask(node.left):
                conditions.append(node.left)
                node = node.right
                continue
        if (
            isinstance(node, Call)
            and node.fn == "if_"
            and len(node.args) == 3
            and any(map(_zero, node.args[1:]))
        ):
            conditions.append(node.args[0])
            if _zero(node.args[2]):
                node = node.args[1]
            else:
                node = node.args[2]
            continue
        if isinstance(node, Call) and node.fn == "max" and any(_zero(a) for a in node.args):
            rest = [a for a in node.args if not _zero(a)]
            floored = True
            if len(rest) == 1:
                node = rest[0]
                continue
        return node, floored


def _by_policy(node: Node) -> bool:
    """Whether a value can differ between two policies at the same projection step."""
    return any(isinstance(part, Col | Field) for part in walk_nodes(node))


def _leaves(node: Node) -> list[Node] | None:
    """The terms of a sum or difference; None when the node is not a sum of columns."""
    if isinstance(node, BinOp) and node.op in "+-":
        left, right = _leaves(node.left), _leaves(node.right)
        return None if left is None or right is None else left + right
    if isinstance(node, UnaryOp) and node.op in "+-":
        return _leaves(node.operand)
    if isinstance(node, Col):
        return [node]
    return None


class Classifier:
    """Reads the kind of each formula column of one product's definition."""

    def __init__(self, quantities: Iterable[Quantity]) -> None:
        self.quantities = {q.key: q for q in quantities}
        self._memo: dict[tuple[str, str | None], tuple[str, str]] = {}

    def quantity(self, name: str, basis: str | None) -> Quantity | None:
        return self.quantities.get((name, basis)) or self.quantities.get((name, None))

    def kind(self, name: str, basis: str | None, depth: int = 0) -> tuple[str, str]:
        """(kind, evidence) of one formula column."""
        key = (name, basis)
        if key not in self._memo:
            self._memo[key] = self._classify(name, basis, depth)
        return self._memo[key]

    def _classify(self, name: str, basis: str | None, depth: int) -> tuple[str, str]:
        quantity = self.quantity(name, basis)
        if quantity is None:
            return FLOW, "default: no formula column (a prepared policy value)"
        doc = " ".join(quantity.doc.split()).lower()
        if quantity.kind == "state":
            return CLOSING, "structure: a state carried to the next month"
        if quantity.kind == "binding":
            return FLOW, "structure: a basis binding"
        node, _floored = core(quantity.expr)
        if isinstance(node, UnaryOp) and node.op == "-":
            node = node.operand
        if isinstance(node, Col) and node.offset > 0:
            return PRESENT_VALUE, "structure: next month's prospective value"
        terms = _leaves(node)
        if terms and all(isinstance(t, Col) and t.offset > 0 for t in terms):
            return PRESENT_VALUE, "structure: sum of next month's prospective values"
        if _CHANGE.search(name):
            return FLOW, "name: a change or interest in the month"
        if _STOCK.search(name):
            return CLOSING, "name: a reserve, capital or sum-at-risk stock"
        if _FLOW.search(name):
            return FLOW, "name: an amount arising in the month"
        if isinstance(node, Col) and node.offset < 0:
            return OPENING, "structure: last month's value"
        if isinstance(node, BinOp) and node.op == "/":
            numerator, _ = core(node.left)
            if isinstance(numerator, Col) and numerator.offset > 0:
                return PRESENT_VALUE, "structure: next month's prospective value, scaled"
            if _LIVES.search(render(node.right)):
                return PER_POLICY, "structure: a quotient by lives"
        if terms and depth < 8:
            kinds = {
                self.kind(t.name, t.basis if t.basis is not None else basis, depth + 1)[0]
                if isinstance(t, Col) and t.offset == 0
                else (OPENING if isinstance(t, Col) and t.offset < 0 else "")
                for t in terms
            }
            if len(kinds) == 1 and (only := kinds.pop()) in (CLOSING, OPENING, PRESENT_VALUE):
                return only, f"structure: sum of {only}s"
        if "present value" in doc:
            return PRESENT_VALUE, "description: present value"
        if "per policy" in doc or "per surviving" in doc:
            return PER_POLICY, "description: per policy"
        if doc.startswith("opening") or "at the opening of the month" in doc:
            return OPENING, "description: opening"
        if _END.search(doc):
            return CLOSING, "description: end of month"
        return FLOW, "default: an amount arising in the month"

    def sign(self, name: str, basis: str | None, kind: str, lives: bool) -> str:
        quantity = self.quantity(name, basis)
        if lives:
            return "never negative"
        if quantity is None:
            return "as computed"
        doc = " ".join(quantity.doc.split())
        if match := _POSITIVE.search(doc.lower()):
            return match.group(0)
        node, floored = core(quantity.expr)
        lowered = doc.lower()
        if floored or "never negative" in lowered or "never below zero" in lowered:
            return "never negative"
        if (isinstance(node, BinOp) and node.op == "-") or isinstance(node, UnaryOp):
            return "may be negative"
        return "as computed"


def _tables(quantity: Quantity | None) -> set[str]:
    from avk.model.ir import Bound, Lookup

    found: set[str] = set()
    if quantity is None:
        return found
    for node in walk_nodes(quantity.expr):
        if isinstance(node, Lookup) and node.kind == "tables":
            found.add(node.name)
        if isinstance(node, Bound) and node.kind == "tables":
            found.add(node.value or node.name)
    return found


@dataclass(frozen=True)
class Formula:
    """A formula column as an operator reads it: owner, expression and what it uses."""

    name: str
    basis: str | None
    owner: str
    kind: str
    expression: str
    description: str
    dependencies: tuple[str, ...]
    tables: tuple[str, ...]  # every table the column's formulas look up, directly or not


def _ir(factory: ProductFactory) -> Classifier:
    key = (factory.code, type(factory).__module__, type(factory).__qualname__)
    cached = _CLASSIFIERS.get(key)
    if cached is None:
        cached = Classifier(product_ir(factory.definition()).quantities)
        _CLASSIFIERS[key] = cached
    return cached


_CLASSIFIERS: dict[tuple[str, str, str], Classifier] = {}


def formula(factory: ProductFactory, name: str, basis: str | None) -> Formula | None:
    """The formula column `name` on `basis`, with the tables it reads transitively."""
    classifier = _ir(factory)
    quantity = classifier.quantity(name, basis)
    if quantity is None:
        return None
    tables: set[str] = set()
    seen: set[tuple[str, str | None]] = set()
    stack = [quantity]
    while stack:
        current = stack.pop()
        if current.key in seen:
            continue
        seen.add(current.key)
        tables |= _tables(current)
        for dep in current.deps:
            found = classifier.quantity(dep.name, dep.basis)
            if found is not None:
                stack.append(found)
    return Formula(
        name=quantity.name,
        basis=quantity.basis,
        owner=quantity.owner,
        kind=quantity.kind,
        expression=render(quantity.expr),
        description=" ".join(quantity.doc.split()),
        dependencies=tuple(
            dict.fromkeys(
                dep.name if dep.basis is None else f"{dep.name}@{dep.basis}"
                for dep in quantity.deps
            )
        ),
        tables=tuple(sorted(tables)),
    )


@dataclass(frozen=True)
class Reference:
    """A formula column another formula reads, `offset` months later (negative: earlier)."""

    name: str
    basis: str | None
    offset: int
    description: str

    @property
    def label(self) -> str:
        return self.name if self.basis is None else f"{self.name}@{self.basis}"


def references(factory: ProductFactory, name: str, basis: str | None) -> tuple[Reference, ...]:
    """The columns a formula reads directly, each once per month it is read at."""
    classifier = _ir(factory)
    quantity = classifier.quantity(name, basis)
    found: dict[tuple[str, str | None, int], Reference] = {}
    for dep in quantity.deps if quantity is not None else ():
        source = classifier.quantity(dep.name, dep.basis)
        doc = " ".join(source.doc.split()) if source is not None else ""
        key = (dep.name, dep.basis, dep.offset)
        found.setdefault(key, Reference(*key, doc))
    return tuple(found.values())


def signed_terms(
    factory: ProductFactory, name: str, basis: str | None, exported: Container[str]
) -> tuple[tuple[int, str], ...] | None:
    """The formula as a plain sum of `exported` columns (`name@basis`) of the same month:
    (sign, column) of each term. None when it is not such a sum.

    A term that is not exported is replaced by its own formula while that is a plain sum too.
    A condition on the projection step or a run switch is ignored: it holds for all policies or
    for none. A condition that depends on the policy is not, as it leaves some of them out of the
    amount but not out of the other columns. Neither is a floor, as a floored sum of policies is
    not the floor of their sum.
    """
    classifier = _ir(factory)

    def expand(node: Node, sign: int, home: str | None, depth: int) -> list[tuple[int, str]] | None:
        conditions: list[Node] = []
        node, floored = core(node, conditions)
        if floored or depth > 16 or any(map(_by_policy, conditions)):
            return None
        if _zero(node):
            return []
        if isinstance(node, BinOp) and node.op in "+-":
            left = expand(node.left, sign, home, depth + 1)
            right = expand(node.right, sign if node.op == "+" else -sign, home, depth + 1)
            return None if left is None or right is None else left + right
        if isinstance(node, UnaryOp) and node.op in "+-":
            return expand(node.operand, sign if node.op == "+" else -sign, home, depth + 1)
        if not isinstance(node, Col) or node.offset:
            return None
        quantity = classifier.quantity(node.name, node.basis or home)
        if quantity is None:
            return None
        if quantity.label in exported:
            return [(sign, quantity.label)]
        return expand(quantity.expr, sign, quantity.basis or home, depth + 1)

    quantity = classifier.quantity(name, basis)
    terms = None if quantity is None else expand(quantity.expr, 1, quantity.basis or basis, 0)
    return tuple(terms) if terms else None


def _quotient(sign: float, numerator: str, denominator: str) -> str:
    """How a ratio is worked out, in plain words; the variables are in columns of their own."""
    above, below = (name[:1].lower() + name[1:] for name in map(readable, (numerator, denominator)))
    return f"{'' if sign > 0 else 'minus '}{above} / {below}"


def _units(output: str) -> str:
    if output.startswith("DECREMENTS_"):
        return "lives"
    return MONEY


def product_entries(factory: ProductFactory, run_type: str = "Valuation") -> list[Entry]:
    """The dictionary rows of one product's output files."""
    schema: OutputSchema = factory.output_schema(run_type)
    classifier = _ir(factory)
    ratios = factory.aggregate_ratios(schema)
    sources = {(source, basis): output for output, source, basis in schema.entries}
    rows: list[Entry] = []

    def describe(source: str, basis: str | None) -> tuple[str | None, str, str | None]:
        quantity = classifier.quantity(source, basis)
        if quantity is None:
            return None, "", None
        return quantity.owner, " ".join(quantity.doc.split()), render(quantity.expr)

    for output, source, basis in schema.keys:
        owner, description, expression = describe(source, basis)
        table = TABLE_BOTH if source == STEP else TABLE_DETAIL
        rows.append(
            Entry(
                factory.code,
                table,
                output,
                column_label(output),
                source,
                basis,
                owner,
                KEY,
                _KEY_UNITS.get(source, "key"),
                "-",
                "all",
                AGGREGATION[KEY],
                None,
                None,
                None,
                None,
                description or "Row key.",
                expression,
                "declared: schema key",
                False,
            )
        )

    def entry(table: str, output: str, source: str, basis: str | None, step: str) -> Entry:
        owner, description, expression = describe(source, basis)
        lives = output.startswith("DECREMENTS_")
        ratio = ratios.get(output)
        if ratio is not None:
            ratio_numerator, ratio_denominator, ratio_basis, sign = ratio
            kind = BOOK_RATIO if table == TABLE_BOTH else PER_POLICY
            evidence = "declared: book ratio" if kind == BOOK_RATIO else "declared: policy ratio"
            return Entry(
                factory.code,
                table,
                output,
                column_label(output),
                source,
                basis,
                owner,
                kind,
                _units(output),
                _quotient(sign, ratio_numerator, ratio_denominator),
                step,
                AGGREGATION[kind],
                ratio_numerator,
                ratio_denominator,
                sources.get((ratio_numerator, ratio_basis)),
                sign,
                description,
                expression,
                evidence,
                False,
            )
        declared = REGISTER.get(
            (factory.code, SERIATIM if table == TABLE_SERIATIM else AGGREGATE, output)
        )
        if declared is not None:
            kind, units = declared.kind, declared.units
            evidence = f"register ({declared.status}): {declared.note}"
        else:
            kind, evidence = classifier.kind(source, basis)
            units = _units(output)
        numerator = denominator = None
        if kind == PER_POLICY:
            quantity = classifier.quantity(source, basis)
            node = core(quantity.expr)[0] if quantity is not None else None
            if isinstance(node, BinOp) and node.op == "/":
                numerator, denominator = render(node.left), render(node.right)
        aggregation = AGGREGATION[kind]
        if kind == PER_POLICY and table == TABLE_BOTH:
            aggregation += "; the aggregate file holds the sum of policy values (not a ratio)"
        if kind == ATTRIBUTE and table == TABLE_BOTH:
            aggregation += "; the aggregate file holds the sum over policies (a count for 0/1)"
        sign_text = (
            declared.sign
            if declared is not None and declared.sign is not None
            else classifier.sign(source, basis, kind, lives)
        )
        return Entry(
            factory.code,
            table,
            output,
            column_label(output),
            source,
            basis,
            owner,
            kind,
            units,
            sign_text,
            step,
            aggregation,
            numerator,
            denominator,
            sources.get((numerator, basis)) if numerator else None,
            None,
            description,
            expression,
            evidence,
            summable(kind),
        )

    for output, source, basis in schema.entries:
        rows.append(entry(TABLE_BOTH, output, source, basis, "all"))
    for output, source, basis, step in schema.seriatim:
        rows.append(entry(TABLE_SERIATIM, output, source, basis, str(step)))
    return rows


def output_dictionary(
    codes: Iterable[str] = (),
    *,
    run_type: str = "Valuation",
    registry: ProductRegistry | None = None,
) -> pl.DataFrame:
    """The dictionary of every registered product (or `codes`), one row per output column."""
    registry = registry or ProductRegistry.default()
    selected = tuple(codes) or registry.codes()
    rows = [
        asdict(row)
        for code in selected
        for row in product_entries(registry.for_code(code), run_type)
    ]
    return pl.DataFrame(rows, schema=COLUMNS, orient="row")


def as_mapping(frame: pl.DataFrame) -> Mapping[tuple[str, str], dict[str, object]]:
    """(product, output) to its aggregate-file row (seriatim rows when only seriatim)."""
    found: dict[tuple[str, str], dict[str, object]] = {}
    for row in frame.iter_rows(named=True):
        key = (str(row["Product"]), str(row["Output"]))
        if key not in found or found[key]["Table"] == TABLE_SERIATIM:
            found[key] = row
    return found


def _cell(value: object) -> str:
    return "-" if value is None or value == "" else str(value).replace("|", r"\|")


def reference_page(frame: pl.DataFrame) -> str:
    """The generated output dictionary page (`docs/reference/output-dictionary.md`)."""
    lines = [
        "# Output dictionary",
        "",
        "Generated by `uv run python scripts/generate_reference.py`; do not edit.",
        "Read it with `avk outputs dictionary` or `avk.api.output_dictionary()`, which also",
        "return each formula and its description. The [operator guide](../operator.md)",
        "shows how the comparison and the trace use it.",
        "",
        "`Name` is the plain name the apps and reports show for the variable in `Output`.",
        "Amounts are in the currency of the inputs, written `$`. Step 0 is the internal",
        "valuation instant and step 1 the valuation-date row; a seriatim column holds one",
        "step per policy.",
        "Schema keys, the seriatim steps and book ratios are declared by the product.",
        "Every other seriatim column, and every column whose formula gives no clear",
        "reading, is declared in the measure register (`avk/runs/operator/measures.py`):",
        "`Evidence` then starts with `register` and its review status, followed by the",
        "formula reading behind it. The kind of the remaining columns is read from the",
        "formula, and `Evidence` names the rule (`structure`, `name` or `description`).",
        "`Summable` says whether policy values add up to a book amount at one step: only",
        "summable seriatim columns receive book totals in a policy comparison.",
        "",
        "| Kind | Summable | How to combine |",
        "|---|---|---|",
    ]
    lines += [
        f"| {kind} | {'yes' if summable(kind) else 'no'} | {AGGREGATION[kind]} |" for kind in KINDS
    ]
    lines.append("")
    for product in frame["Product"].unique(maintain_order=True):
        rows = frame.filter(pl.col("Product") == product)
        lines += [
            f"## {product}",
            "",
            "| Name | Output | Table | Kind | Units | Sign | Basis | Step | Owner | Evidence |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
        for row in rows.iter_rows(named=True):
            cells = [
                _cell(row["Name"]),
                f"`{row['Output']}`",
                *(
                    _cell(row[name])
                    for name in ("Table", "Kind", "Units", "Sign", "Basis", "Step", "Owner")
                ),
                _cell(row["Evidence"]),
            ]
            lines.append("| " + " | ".join(cells) + " |")
        ratios = rows.filter(pl.col("Kind") == BOOK_RATIO)
        if ratios.height:
            lines += [
                "",
                "Book ratios: the numerator, the denominator and the output that holds the",
                "numerator, where one does (compare those, not the ratio alone).",
                "",
                "| Ratio | Numerator | Denominator | Sign | Numerator output |",
                "|---|---|---|---|---|",
            ]
            for row in ratios.iter_rows(named=True):
                exported = row["Numerator_Output"]
                lines.append(
                    f"| `{row['Output']}` | `{row['Numerator']}` | `{row['Denominator']}` | "
                    f"{row['Ratio_Sign']:+g} | {f'`{exported}`' if exported else '-'} |"
                )
        lines.append("")
    return "\n".join(lines)
