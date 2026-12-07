"""The IR-to-Excel translation: every construct, the row rules and every product's columns."""

from pathlib import Path

import pytest

from avk.model.compiler import build_ir
from avk.model.emit.excel import (
    MAX_FORMULA_CHARS,
    ExcelEmitter,
    Part,
    Row,
    TableRef,
    number,
    strides,
    table_grid,
)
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
    Pass,
    ProductIR,
    Quantity,
    RunParam,
    SourceRef,
    Time,
    UnaryOp,
)
from avk.model.lang import AxisRule
from avk.model.manifest import Manifest
from avk.products.registry import ProductRegistry

EMPTY = Manifest(frozenset(), frozenset(), frozenset(), frozenset(), frozenset())
SOURCE = SourceRef(str(Path(__file__)), 1)


class Stub:
    """Addresses with recognisable names; columns live on this sheet, column = name."""

    def __init__(self) -> None:
        self.constants: list[float] = []

    def time(self) -> tuple[Part, ...]:
        return ("$A", Row(0))

    def column(self, key: tuple[str, str | None], offset: int) -> tuple[Part, ...]:
        sheet = "" if key[1] is None else f"'Proj {key[1]}'!"
        return (f"{sheet}{key[0].upper()}", Row(offset))

    def field(self, name: str) -> str:
        return f"fld_{name}"

    def param(self, basis: str, name: str) -> str:
        return f"prm_{basis}_{name}"

    def run_param(self, name: str) -> str:
        return f"run_{name}"

    def monthly(self, name: str) -> str:
        return f"mth_{name}"

    def curve(self, name: str) -> str:
        return f"crv_{name}"

    def scenario(self, name: str) -> str:
        return f"scn_{name}"

    def table(self, name: str) -> TableRef:
        shapes = {"t1": (5,), "t2": (4, 3), "t3": (2, 3, 4)}
        shape = shapes[name]
        return TableRef(
            f"tbl_{name}", tuple(f"tbl_{name}_start{i}" for i in range(len(shape))), shape
        )

    def key(self, table: str, axis: int) -> str:
        return f"key_{table}_{axis}"

    def constant(self, value: float) -> str:
        self.constants.append(value)
        return f"const_{len(self.constants)}"


def quantity(name: str, expr: Node, basis: str | None = None) -> Quantity:
    return Quantity(name, basis, "Owner", expr, (), "policy", (), "formula", SOURCE, "")


def binding(kind: str, name: str, axes: tuple[AxisRule, ...]) -> Quantity:
    return Quantity(
        name,
        None,
        "Owner",
        Bound(kind, name, None, axes),
        (),
        "policy",
        (),
        "binding",  # type: ignore[arg-type]
        SOURCE,
        "",
    )


def product(*columns: Quantity, bindings: tuple[Quantity, ...] = ()) -> ProductIR:
    return ProductIR(
        "TEST",
        ("be",),
        (*columns, *bindings),
        (Pass(0, "forward", tuple(q.key for q in columns)),),
        {"be": EMPTY},
    )


def middle(expr: Node, *, months: int = 10, bindings: tuple[Quantity, ...] = ()) -> str:
    ir = product(
        quantity("x", expr),
        quantity("y", Const(1.0)),
        quantity("z", Const(2.0), "reserving"),
        bindings=bindings,
    )
    return ExcelEmitter(ir, months).templates(("x", None), Stub())[1].render(20)


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (12.0, "12"),
        (0.5, "0.5"),
        (-0.25, "(-0.25)"),
        (-3.0, "(-3)"),
        (1e-05, "1E-05"),
        (2.5e20, "2.5E+20"),
        (1 / 12, None),  # 16 significant digits: kept in a cell
        (float("nan"), None),
        (float("inf"), None),
    ],
)
def test_number_literals_keep_full_precision(value: float, text: str | None) -> None:
    assert number(value) == text


def test_operations_keep_avk_order_and_excel_precedence() -> None:
    t = Time()
    one = Const(1.0)
    assert middle(BinOp("+", t, one)) == "($A20+1)"
    assert middle(BinOp("-", BinOp("*", t, one), Col("y", None))) == "(($A20*1)-Y20)"
    assert middle(BinOp("**", UnaryOp("-", t), Const(2.0))) == "POWER((-$A20),2)"
    assert middle(BinOp("//", t, Const(12.0))) == "INT(($A20/12))"
    assert middle(BinOp("%", t, Const(12.0))) == "MOD($A20,12)"
    assert middle(BinOp("/", t, Const(12.0))) == "($A20/12)"


def test_logic_gives_one_or_zero() -> None:
    t = Time()
    assert middle(Compare("<=", t, Const(3.0))) == "IF($A20<=3,1,0)"
    assert middle(Compare("!=", t, Const(3.0))) == "IF($A20<>3,1,0)"
    assert middle(Compare("==", t, Const(3.0))) == "IF($A20=3,1,0)"
    assert middle(UnaryOp("not", t)) == "IF($A20=0,1,0)"
    assert middle(BoolOp("and", (t, Col("y", None)))) == "IF(AND($A20<>0,Y20<>0),1,0)"
    assert middle(BoolOp("or", (t, Const(0.0)))) == "IF(OR($A20<>0,0<>0),1,0)"


def test_functions() -> None:
    t, y = Time(), Col("y", None)
    assert middle(Call("if_", (t, y, Const(0.0)))) == "IF($A20<>0,Y20,0)"
    assert middle(Call("clip", (t, Const(1.0), Const(5.0)))) == "MIN(MAX($A20,1),5)"
    assert middle(Call("max", (t, y, Const(2.0)))) == "MAX($A20,Y20,2)"
    assert middle(Call("min", (t, y))) == "MIN($A20,Y20)"
    assert middle(Call("abs", (t,))) == "ABS($A20)"
    assert middle(Call("exp", (t,))) == "EXP($A20)"
    assert middle(Call("log", (t,))) == "LN($A20)"
    assert middle(Call("sqrt", (t,))) == "SQRT($A20)"
    assert middle(Call("floor", (t,))) == "INT($A20)"
    assert middle(Call("fma", (t, y, Const(1.0)))) == "($A20*Y20+1)"


def test_inputs_use_named_cells_and_the_quantity_basis() -> None:
    assert middle(Field("Sum_Assured")) == "fld_Sum_Assured"
    assert middle(Param("Tax Rate")) == "prm_be_Tax Rate"
    assert middle(RunParam("mask")) == "run_mask"
    assert middle(Col("z", "reserving")) == "'Proj reserving'!Z20"


def test_prev_and_nxt_read_neighbouring_rows_and_defaults_at_the_ends() -> None:
    ir = product(
        quantity("x", BinOp("+", Col("x", None, -1, Const(7.0)), Col("y", None, 1, Const(9.0)))),
        quantity("y", Const(1.0)),
    )
    first, mid, last = ExcelEmitter(ir, 5).templates(("x", None), Stub())
    assert first.render(9) == "((7)+Y10)"
    assert mid.render(12) == "(X11+Y13)"
    assert last.render(13) == "(X12+(9))"
    assert mid.text == "(X{r-1}+Y{r+1})"
    single = ExcelEmitter(ir, 1).templates(("x", None), Stub())
    assert single[0].render(9) == "((7)+(9))"


def test_constants_beyond_fifteen_digits_live_in_cells() -> None:
    addresses = Stub()
    ir = product(quantity("x", BinOp("*", Time(), Const(1 / 12))), quantity("y", Const(1.0)))
    first, _, _ = ExcelEmitter(ir, 3).templates(("x", None), addresses)
    assert first.render(9) == "($A9*const_1)"
    assert addresses.constants[0] == 1 / 12


def test_table_reads_follow_the_kernels_rules() -> None:
    clamp = AxisRule("age", "int", "clamp", "clamp", None)
    zero = AxisRule("year", "int", "zero_rows", "zero", None)
    keyed = AxisRule("sex", "keymap", None, "zero", "error")
    exact = AxisRule("sex", "keymap", None, "error", "first")
    t = Time()
    one = middle(Lookup("tables", "t1", (t,)), bindings=(binding("tables", "t1", (clamp,)),))
    assert one == "INDEX(tbl_t1,1+MIN(MAX(INT($A20)-tbl_t1_start0,0),4))"
    two = middle(
        Lookup("tables", "t2", (t, Const(0.0))),
        bindings=(binding("tables", "t2", (zero, keyed)),),
    )
    assert two == (
        "IF(AND($A20>=tbl_t2_start0,$A20<tbl_t2_start0+4,key_t2_1>=0),"
        "INDEX(tbl_t2,1+MIN(MAX(INT($A20)-tbl_t2_start0,0),3),1+MAX(key_t2_1,0)),0)"
    )
    three = middle(
        Lookup("tables", "t3", (Const(0.0), t, Const(0.0))),
        bindings=(binding("tables", "t3", (exact, clamp, exact)),),
    )
    assert strides((2, 3, 4)) == (3, 1)
    assert table_grid((2, 3, 4)) == (6, 4)
    assert three == ("INDEX(tbl_t3,1+key_t3_0*3+MIN(MAX(INT($A20)-tbl_t3_start1,0),2),1+key_t3_2)")


def test_monthly_inputs_and_scenarios() -> None:
    t = Time()
    month = AxisRule("month", "int", "clamp", "clamp", None)
    zero = AxisRule("month", "int", "zero_rows", "zero", None)
    assert (
        middle(
            Lookup("run_params", "lapse_mult", (t,)),
            bindings=(binding("run_params", "lapse_mult", (month,)),),
        )
        == "INDEX(mth_lapse_mult,1+$A20)"
    )
    shifted = BinOp("-", t, Const(1.0))
    assert middle(
        Lookup("curves", "fees", (shifted,)), bindings=(binding("curves", "fees", (zero,)),)
    ) == (
        "IF(AND(($A20-1)>=0,($A20-1)<ROWS(crv_fees)),"
        "INDEX(crv_fees,1+MIN(MAX(INT(($A20-1)),0),ROWS(crv_fees)-1)),0)"
    )
    assert (
        middle(Lookup("scen_vars", "roi", (t,)), months=24)
        == "INDEX(scn_roi,1+MIN(MAX(INT($A20),0),23))"
    )


def test_a_formula_longer_than_excel_allows_is_refused() -> None:
    expr = Call("max", tuple(Col("y", None) for _ in range(MAX_FORMULA_CHARS // 4)))
    ir = product(quantity("x", expr), quantity("y", Const(1.0)))
    with pytest.raises(DefinitionError, match="characters"):
        ExcelEmitter(ir, 3).templates(("x", None), Stub())


def test_every_ir_node_type_has_a_translation() -> None:
    """A new IR construct must be taught to the Excel emitter (and to this test)."""
    handled = {Const, Time, Field, Param, RunParam, Col, Lookup, BinOp, UnaryOp, Compare}
    handled |= {BoolOp, Call, Bound}
    found = {kind for kind in Node.__subclasses__() if kind.__module__ == "avk.model.ir"}
    assert found == handled


@pytest.mark.parametrize("code", ProductRegistry.default().codes())
def test_every_product_column_translates_within_excels_limits(code: str) -> None:
    """Any formula change in a product must stay replicable in Excel."""
    definition = ProductRegistry.default().for_code(code).definition()
    ir = build_ir(definition, bases=tuple(definition.BASES))
    emitter = ExcelEmitter(ir, 1200)

    class Tables(Stub):
        def table(self, name: str) -> TableRef:
            rules = emitter.rules[name]
            return TableRef(
                f"tbl_{name}",
                tuple(f"start{i}" if r.kind == "int" else None for i, r in enumerate(rules)),
                tuple(10 for _ in rules),
            )

    addresses = Tables()
    for key in emitter.columns:
        first, mid, last = emitter.templates(key, addresses)
        assert mid.render(1_048_576)
        assert first.render(9) and last.render(1208)
