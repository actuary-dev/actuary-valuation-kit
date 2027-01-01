"""The lane kernel: a product's formulas as LLVM vector code over lanes of `LANES` policies.

`numba_cpu` writes the formulas as scalar Python, one policy at a time. This module writes the
same operations, in the same order, on vectors that hold one value for each policy of a lane, so
the processor works on several policies at once. Every helper of `emit.common.HELPERS` has
its exact vector counterpart here and no operation is reordered, contracted or approximated,
so each value has the bits the scalar kernel gives it. The scalar kernel is the test oracle.

Work is shared where the formulas allow it, never by assumption:
- a column that no policy value reaches (a discount factor, say) is computed once for all
  policies of a work item; one that no scenario variable reaches, once for all its paths;
- an operand that no month changes is computed once per lane, before the month loop;
- `pow`, `exp` and `log` are the same library functions the scalar kernel calls. Each call site
  remembers its last arguments, so an annual rate is converted once a year, not every month.

One work item is a tile of paths and a block of policies. A month's columns go to a frame that
holds two months, or in a large stage, when only the same month reads them, to a small buffer
that is used again and again. Requested columns are added from there, one policy after another
in input order, skipping NaN: four columns at a time, into sums that lie month by month and
become the block's partial at the end. Only columns that another stage reads are kept for every
month. The item's inputs, sizes and scratch addresses are the
64-bit words of one array, named by `Words`.
"""

import struct
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import NamedTuple

from avk.model.emit.common import Layout, scenario_dependent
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
    RunParam,
    Time,
    UnaryOp,
    walk,
)

LANES = 4
# Rows of the buffer for values that no later month and no other stage reads: small enough to
# stay in the fastest cache.
BRIEF = 128
SEEN = 4  # words of one remembered call: at most two arguments and the result
SUMS = 4  # columns whose totals are added together
Key = tuple[str, str | None]
_COMPARE = {"<": "olt", "<=": "ole", ">": "ogt", ">=": "oge", "==": "oeq", "!=": "une"}
_ARITHMETIC = {"+": "fadd", "-": "fsub", "*": "fmul"}


class Val(NamedTuple):
    """An SSA value or literal; `vector` when it holds one value per policy of the lane."""

    type: str  # double, i1, i32 or i64
    vector: bool
    text: str


@dataclass(frozen=True)
class StagePlan:
    """One stage function: a pass's members of one class, in evaluation order."""

    name: str
    backward: bool
    varying: bool  # one value per policy; otherwise one value for every policy
    dependent: bool  # one value per path; otherwise one value for every path
    members: tuple[Key, ...]
    # Varying members by where their month is stored: the rows held for the month beside it,
    # then the rows that share the brief buffer in turn.
    groups: tuple[tuple[Key, ...], ...]


@dataclass(frozen=True)
class LanePlan:
    """How a lane kernel stores its columns, for the caller that packs its requests."""

    lanes: int
    stages: tuple[StagePlan, ...]
    kept: tuple[Key, ...]  # varying columns another stage reads: every month is stored
    common: tuple[Key, ...]  # columns no policy changes: every month is stored
    common_shared: int  # how many of `common` no path changes (they come first)
    sites: tuple[float, ...]  # each call site's first arguments and result, one per lane
    seen: int  # call sites that also remember one result for each month of each path
    frame: int  # most rows one varying stage holds for the month beside
    brief: int  # rows of the brief buffer
    words: tuple[str, ...]


def _double(value: float) -> str:
    return f"0x{struct.unpack('<Q', struct.pack('<d', float(value)))[0]:016X}"


NAN = _double(float("nan"))
ZERO, ONE = Val("double", False, _double(0.0)), Val("double", False, _double(1.0))


def _ir_type(val_type: str, vector: bool, lanes: int) -> str:
    return f"<{lanes} x {val_type}>" if vector else val_type


class Function:
    """Text of one LLVM function. Pure operations are numbered by value, and one whose
    operands are all known before the month loop is written there."""

    def __init__(self, lanes: int) -> None:
        self.lanes = lanes
        self.before: list[str] = []
        self.lines: list[str] = []
        self.early: dict[str, str] = {}
        self.memo: dict[str, str] = {}
        self.known: set[str] = set()
        self.count = 0
        self.label = "body"

    def fresh(self, prefix: str = "x") -> str:
        self.count += 1
        return f"%{prefix}{self.count}"

    def type(self, val: Val) -> str:
        return _ir_type(val.type, val.vector, self.lanes)

    def constant(self, val: Val) -> bool:
        return not val.text.startswith("%")

    def pure(
        self, result: str, vector: bool, template: str, *operands: Val, early: bool = True
    ) -> Val:
        """`template` with the operands' texts; computed once per block or before the loop."""
        text = template.format(*(o.text for o in operands))
        name = self.early.get(text) or self.memo.get(text)
        if name is None:
            name = self.fresh()
            if early and all(self.constant(o) or o.text in self.known for o in operands):
                self.before.append(f"{name} = {text}")
                self.early[text] = name
                self.known.add(name)
            else:
                self.lines.append(f"{name} = {text}")
                self.memo[text] = name
        return Val(result, vector, name)

    def splat(self, val: Val) -> Val:
        if val.vector:
            return val
        if self.constant(val):
            body = ", ".join(f"{val.type} {val.text}" for _ in range(self.lanes))
            return Val(val.type, True, f"<{body}>")
        whole = _ir_type(val.type, True, self.lanes)
        one = self.pure(
            val.type, True, f"insertelement {whole} poison, {val.type} {{0}}, i64 0", val
        )
        return self.pure(
            val.type,
            True,
            f"shufflevector {whole} {{0}}, {whole} poison, <{self.lanes} x i32> zeroinitializer",
            one,
        )

    def same(self, *vals: Val) -> tuple[Val, ...]:
        if any(v.vector for v in vals):
            return tuple(self.splat(v) for v in vals)
        return vals

    def op(self, code: str, a: Val, b: Val) -> Val:
        a, b = self.same(a, b)
        return self.pure(a.type, a.vector, f"{code} {self.type(a)} {{0}}, {{1}}", a, b)

    def compare(self, code: str, a: Val, b: Val, kind: str = "fcmp") -> Val:
        a, b = self.same(a, b)
        return self.pure("i1", a.vector, f"{kind} {code} {self.type(a)} {{0}}, {{1}}", a, b)

    def select(self, test: Val, a: Val, b: Val) -> Val:
        if a.text == b.text:
            return a
        if a.vector or b.vector or test.vector:
            test, a, b = self.splat(test), self.splat(a), self.splat(b)
        kind = self.type(a)
        return self.pure(
            a.type,
            a.vector,
            f"select {self.type(test)} {{0}}, {kind} {{1}}, {kind} {{2}}",
            test,
            a,
            b,
        )

    def invoke(self, name: str, *args: Val, result: str = "double") -> Val:
        """A call of a pure function or intrinsic, every argument of one shape."""
        args = self.same(*args)
        vector = bool(args) and args[0].vector
        listed = ", ".join(f"{self.type(a)} {{{i}}}" for i, a in enumerate(args))
        return self.pure(
            result, vector, f"call {_ir_type(result, vector, self.lanes)} @{name}({listed})", *args
        )

    # Integers and memory (scalars only, except whole-lane loads).

    def integer(self, code: str, a: "Val | int", b: "Val | int") -> Val:
        left, right = (v if isinstance(v, Val) else Val("i64", False, str(v)) for v in (a, b))
        return self.pure("i64", False, f"{code} i64 {{0}}, {{1}}", left, right)

    def address(self, base: Val, index: "Val | int", unit: str = "double") -> Val:
        at = index if isinstance(index, Val) else Val("i64", False, str(index))
        return self.pure("ptr", False, f"getelementptr {unit}, ptr {{0}}, i64 {{1}}", base, at)

    def load(self, address: Val, kind: str = "double", vector: bool = False) -> Val:
        name = self.fresh()
        whole = _ir_type(kind, vector, self.lanes)
        self.lines.append(f"{name} = load {whole}, ptr {address.text}, align 8")
        return Val(kind, vector, name)

    def store(self, val: Val, address: Val) -> None:
        self.lines.append(f"store {self.type(val)} {val.text}, ptr {address.text}, align 8")

    def store_result(self, val: Val, address: Val) -> None:
        """Store one value of a grid the caller reads; every NaN gets the same bits (see
        `avk.model.executor._one_nan`)."""
        undefined = self.compare("uno", val, val)
        self.store(self.select(undefined, Val("double", False, NAN), val), address)

    @contextmanager
    def block(self) -> Iterator[None]:
        """Values computed inside are not reused after it."""
        kept, self.memo = self.memo, dict(self.memo)
        try:
            yield
        finally:
            self.memo = kept

    @contextmanager
    def loop(self, count: Val, step: int = 1, start: "Val | None" = None) -> Iterator[Val]:
        """`for i in range(start, count, step)`."""
        n = self.fresh("l")[1:]
        origin = start.text if start is not None else "0"
        self.lines += [f"br label %{n}.pre", f"{n}.pre:", f"br label %{n}.head", f"{n}.head:"]
        self.lines.append(f"%{n} = phi i64 [ {origin}, %{n}.pre ], [ %{n}.next, %{n}.end ]")
        self.lines += [
            f"%{n}.go = icmp slt i64 %{n}, {count.text}",
            f"br i1 %{n}.go, label %{n}.body, label %{n}.exit",
            f"{n}.body:",
        ]
        with self.block():
            yield Val("i64", False, f"%{n}")
        self.lines += [
            f"br label %{n}.end",
            f"{n}.end:",
            f"%{n}.next = add i64 %{n}, {step}",
            f"br label %{n}.head",
            f"{n}.exit:",
        ]

    @contextmanager
    def when(self, test: Val) -> Iterator[None]:
        n = self.fresh("w")[1:]
        self.lines += [f"br i1 {test.text}, label %{n}.then, label %{n}.done", f"{n}.then:"]
        with self.block():
            yield
        self.lines += [f"br label %{n}.done", f"{n}.done:"]


# The scalar routines behind a slow or remembered lane, each the helper of the same name.
_SCALAR = """
define internal double @one_mod(double %a, double %b) {
  %bz = fcmp oeq double %b, 0.0
  %an = fcmp uno double %a, %b
  %aa = call double @llvm.fabs.f64(double %a)
  %ai = fcmp oeq double %aa, 0x7FF0000000000000
  %x1 = or i1 %bz, %an
  %x = or i1 %x1, %ai
  br i1 %x, label %bad, label %good
bad:
  ret double 0x7FF8000000000000
good:
  %m = frem double %a, %b
  %nz = fcmp une double %m, 0.0
  %bn = fcmp olt double %b, 0.0
  %mn = fcmp olt double %m, 0.0
  %ne = icmp ne i1 %bn, %mn
  %mb = fadd double %m, %b
  %m2 = select i1 %ne, double %mb, double %m
  %m0 = select i1 %bn, double -0.0, double 0.0
  %r = select i1 %nz, double %m2, double %m0
  ret double %r
}

define internal double @one_fdiv(double %a, double %b) {
  %bz = fcmp oeq double %b, 0.0
  %an = fcmp uno double %a, %b
  %aa = call double @llvm.fabs.f64(double %a)
  %ai = fcmp oeq double %aa, 0x7FF0000000000000
  %x1 = or i1 %bz, %an
  %x = or i1 %x1, %ai
  br i1 %x, label %bad, label %good
bad:
  %q = fdiv double %a, %b
  %qn = fcmp uno double %q, %q
  %qz = and i1 %qn, %bz
  %qr = select i1 %qz, double 0x7FF8000000000000, double %q
  ret double %qr
good:
  %m = frem double %a, %b
  %am = fsub double %a, %m
  %d = fdiv double %am, %b
  %nz = fcmp une double %m, 0.0
  %bn = fcmp olt double %b, 0.0
  %mn = fcmp olt double %m, 0.0
  %ne = icmp ne i1 %bn, %mn
  %adj = and i1 %nz, %ne
  %d1 = fsub double %d, 1.0
  %d2 = select i1 %adj, double %d1, double %d
  %t = fcmp one double %d2, 0.0
  br i1 %t, label %whole, label %zero
whole:
  %f = call double @llvm.floor.f64(double %d2)
  %fd = fsub double %d2, %f
  %f1 = fadd double %f, 1.0
  %up = fcmp ogt double %fd, 0.5
  %fr = select i1 %up, double %f1, double %f
  ret double %fr
zero:
  %dd = fmul double %d2, %d2
  %da = fmul double %dd, %a
  %dz = fdiv double %da, %b
  ret double %dz
}

define internal double @one_exp(double %a) {
  %big = fcmp ogt double %a, 0x40862E42FEFA39EF
  %e = call double @llvm.exp.f64(double %a)
  %r = select i1 %big, double 0x7FF0000000000000, double %e
  ret double %r
}

define internal double @one_log(double %a) {
  %nan = fcmp uno double %a, %a
  %inf = fcmp oeq double %a, 0x7FF0000000000000
  %same = or i1 %nan, %inf
  br i1 %same, label %keep, label %test
keep:
  ret double %a
test:
  %pos = fcmp ogt double %a, 0.0
  br i1 %pos, label %log, label %edge
log:
  %l = call double @llvm.log.f64(double %a)
  ret double %l
edge:
  %zero = fcmp oeq double %a, 0.0
  %r = select i1 %zero, double 0xFFF0000000000000, double 0x7FF8000000000000
  ret double %r
}
"""

# `_pow`, with a constant exponent written into the body so that LLVM simplifies it exactly
# as it does in the scalar kernel. The logarithm only guards against overflow: it is skipped
# where the bounds of `a` and `b` already prove that the power cannot overflow.
_POW = """
define internal double @{name}(double %a, double %b0) {{
  %b = fadd double {b}, -0.0
  %half = fcmp oge double %a, 0.5
  %two = fcmp ole double %a, 2.0
  %ab = call double @llvm.fabs.f64(double {b})
  %small = fcmp ole double %ab, 1000.0
  %e1 = and i1 %half, %two
  %easy = and i1 %e1, %small
  br i1 %easy, label %plain, label %checks
checks:
  %aneg = fcmp olt double %a, 0.0
  br i1 %aneg, label %negative, label %nonnegative
negative:
  %bo = fcmp ord double {b}, {b}
  %bfin = fcmp one double %ab, 0x7FF0000000000000
  %br = call double @one_mod(double {b}, double 1.0)
  %frac = fcmp une double %br, 0.0
  %n1 = and i1 %bo, %bfin
  %n2 = and i1 %n1, %frac
  br i1 %n2, label %nan, label %nonnegative
nan:
  ret double 0x7FF8000000000000
nonnegative:
  %az = fcmp oeq double %a, 0.0
  %bneg = fcmp olt double {b}, 0.0
  %pole = and i1 %az, %bneg
  br i1 %pole, label %atpole, label %finite
atpole:
  %b2 = call double @one_mod(double {b}, double 2.0)
  %odd = fcmp oeq double %b2, 1.0
  %signed = call double @llvm.copysign.f64(double 0x7FF0000000000000, double %a)
  %pr = select i1 %odd, double %signed, double 0x7FF0000000000000
  ret double %pr
finite:
  %aa = call double @llvm.fabs.f64(double %a)
  %af = fcmp one double %aa, 0x7FF0000000000000
  %bf = fcmp one double %ab, 0x7FF0000000000000
  %anz = fcmp une double %a, 0.0
  %f1 = and i1 %af, %bf
  %f2 = and i1 %f1, %anz
  br i1 %f2, label %size, label %plain
size:
  %la = call double @llvm.log.f64(double %aa)
  %e = fmul double {b}, %la
  %large = fcmp ogt double %e, 709.0
  br i1 %large, label %over, label %plain
over:
  %o2 = call double @one_mod(double {b}, double 2.0)
  %oodd = fcmp oeq double %o2, 1.0
  %oneg = and i1 %aneg, %oodd
  %sign = select i1 %oneg, double -1.0, double 1.0
  %huge = fcmp ogt double %e, 1400.0
  br i1 %huge, label %infinite, label %square
infinite:
  %si = fmul double %sign, 0x7FF0000000000000
  ret double %si
square:
  %hb = fmul double 0.5, {b}
  %h = call double @llvm.pow.f64(double %aa, double %hb)
  %hh = fmul double %h, %h
  %sh = fmul double %sign, %hh
  ret double %sh
plain:
  %r = call double @llvm.pow.f64(double %a, double {b})
  ret double %r
}}
"""


def _lanes_routine(name: str, scalar: str, arguments: int, lanes: int, seen: bool) -> str:
    """Recompute the lanes whose arguments changed. `%s` holds, one lane vector each: the
    remembered arguments, the remembered result, then the new arguments. With `seen`, `%m`
    holds the last arguments and result of any policy in this month of this path. Its memory
    starts as zeros, so arguments of zero are always computed."""
    row = ", ptr %m" if seen else ""
    lines = [f"define internal void @{name}(ptr %s{row}) noinline {{", "br label %head", "head:"]
    lines += ["%u = phi i64 [ 0, %0 ], [ %next, %end ]"]
    changed = []
    for k in range(arguments):
        lines += [
            f"%o{k} = add i64 %u, {k * lanes}",
            f"%n{k} = add i64 %u, {(arguments + 1 + k) * lanes}",
            f"%po{k} = getelementptr double, ptr %s, i64 %o{k}",
            f"%pn{k} = getelementptr double, ptr %s, i64 %n{k}",
            f"%io{k} = load i64, ptr %po{k}, align 8",
            f"%in{k} = load i64, ptr %pn{k}, align 8",
            f"%c{k} = icmp ne i64 %io{k}, %in{k}",
            f"%v{k} = bitcast i64 %in{k} to double",
        ]
        changed.append(f"%c{k}")
    test = changed[0]
    if arguments == 2:
        lines.append("%any = or i1 %c0, %c1")
        test = "%any"
    listed = ", ".join(f"double %v{k}" for k in range(arguments))
    lines += [f"br i1 {test}, label %work, label %end", "work:"]
    lines += [f"store i64 %in{k}, ptr %po{k}, align 8" for k in range(arguments)]
    if seen:
        for k in range(arguments):
            lines += [
                f"%pk{k} = getelementptr double, ptr %m, i64 {k}",
                f"%key{k} = load i64, ptr %pk{k}, align 8",
                f"%equal{k} = icmp eq i64 %key{k}, %in{k}",
            ]
        second = arguments == 2
        lines += [
            f"%filled = {'or' if second else 'add'} i64 %in0, {'%in1' if second else '0'}",
            "%some = icmp ne i64 %filled, 0",
            f"%equal = and i1 %equal0, {'%equal1' if second else 'true'}",
            "%hit = and i1 %equal, %some",
            f"%pm = getelementptr double, ptr %m, i64 {arguments}",
            "br i1 %hit, label %again, label %call",
            "again:",
            "%rm = load double, ptr %pm, align 8",
            "br label %done",
            "call:",
            f"%rc = call double @{scalar}({listed})",
            *(f"store i64 %in{k}, ptr %pk{k}, align 8" for k in range(arguments)),
            "store double %rc, ptr %pm, align 8",
            "br label %done",
            "done:",
            "%r = phi double [ %rm, %again ], [ %rc, %call ]",
        ]
    else:
        lines.append(f"%r = call double @{scalar}({listed})")
    lines += [
        f"%ro = add i64 %u, {arguments * lanes}",
        "%pr = getelementptr double, ptr %s, i64 %ro",
        "store double %r, ptr %pr, align 8",
        "br label %end",
        "end:",
        "%next = add i64 %u, 1",
        f"%more = icmp ult i64 %next, {lanes}",
        "br i1 %more, label %head, label %out",
        "out:",
        "ret void",
        "}",
    ]
    return "\n".join(lines)


class LaneEmitter:
    """Writes the whole module. With `single`, every column belongs to the one path of the
    run and the split into path-independent and path-dependent stages disappears. With
    `wanted`, only those columns can be requested: what they do not need is left out."""

    def __init__(
        self,
        ir: ProductIR,
        *,
        single: bool,
        wanted: frozenset[Key] | None = None,
        lanes: int = LANES,
    ) -> None:
        self.ir = ir
        self.lanes = lanes
        self.layout = Layout.of(ir)
        self.expr_of = {q.key: q.expr for q in ir.quantities if q.kind != "binding"}
        self.basis_of = {q.key: q.basis for q in ir.quantities}
        self.rules = dict(self.layout.tables)
        self.table_slot = {name: k for k, (name, _) in enumerate(self.layout.tables)}
        dependent = frozenset[Key]() if single else scenario_dependent(ir)
        varying = self._varying()
        beside = {
            (node.name, node.basis)
            for expr in self.expr_of.values()
            for node in walk(expr)
            if isinstance(node, Col) and node.offset
        }
        every = frozenset(self.expr_of)
        needed = every if wanted is None else self._reached(wanted)
        stored = every if wanted is None else wanted | beside
        stages: list[StagePlan] = []
        for on_policy, on_path in ((False, False), (False, True), (True, False), (True, True)):
            for index, stage in enumerate(ir.passes):
                members = tuple(
                    key
                    for key in stage.members
                    if key in needed
                    and (key in varying) == on_policy
                    and (key in dependent) == on_path
                )
                if members:
                    name = f"stage_{'pv'[on_policy]}{'id'[on_path]}{index}"
                    backward = stage.direction == "backward"
                    rows = tuple(key for key in members if key in stored)
                    groups: tuple[tuple[Key, ...], ...] = (rows,) if on_policy else ()
                    if on_policy and len(rows) > BRIEF:
                        rest = [key for key in rows if key not in beside]
                        groups = (
                            tuple(key for key in rows if key in beside),
                            *(tuple(rest[k : k + BRIEF]) for k in range(0, len(rest), BRIEF)),
                        )
                    stages.append(StagePlan(name, backward, on_policy, on_path, members, groups))
        self.stage_of = {key: k for k, stage in enumerate(stages) for key in stage.members}
        reads: dict[tuple[Key, int], set[str]] = {}
        crossing: set[Key] = set()
        for key in self.stage_of:
            for node in walk(self.expr_of[key]):
                if isinstance(node, Col):
                    source = (node.name, node.basis)
                    if self.stage_of[source] != self.stage_of[key]:
                        crossing.add(source)
                    if node.offset:
                        default = (
                            _double(node.default.value) if isinstance(node.default, Const) else ""
                        )
                        reads.setdefault((source, node.offset), set()).add(default)
        # A month outside the horizon can hold the default itself when every reader has the same.
        self.outside = {
            at: next(iter(texts))
            for at, texts in reads.items()
            if len(texts) == 1 and "" not in texts
        }
        self.read_ahead = {(key, offset) for key, offset in reads}
        kept = tuple(k for s in stages if s.varying for k in s.members if k in crossing)
        common = tuple(k for s in stages if not s.varying for k in s.members)
        self.kept = {key: k for k, key in enumerate(kept)}
        self.common = {key: k for k, key in enumerate(common)}
        self.row = {
            key: k for stage in stages for group in stage.groups for k, key in enumerate(group)
        }
        self.stages = tuple(stages)
        self.words: dict[str, int] = {}
        self.sites: list[float] = []
        self.seen = 0  # call sites that remember a result for each month of each path
        self.routines: dict[str, str] = {}
        self.shared = sum(len(s.members) for s in stages if not s.varying and not s.dependent)
        self.plan_kept, self.plan_common = kept, common

    def _reached(self, wanted: frozenset[Key]) -> frozenset[Key]:
        """The wanted columns and every column they read, directly or through others."""
        found, new = wanted, wanted
        while new:
            read = {
                (node.name, node.basis)
                for key in new
                for node in walk(self.expr_of[key])
                if isinstance(node, Col)
            }
            new = frozenset(read) - found
            found |= new
        return found

    def _varying(self) -> frozenset[Key]:
        """The formulas a policy value reaches, directly or through any dependency."""
        schedules = {
            q.expr.name
            for q in self.ir.quantities
            if isinstance(q.expr, Bound) and q.expr.kind == "policy_schedules"
        }

        def direct(node: Node) -> bool:
            if isinstance(node, Field):
                return True
            return isinstance(node, Lookup) and (
                node.name in schedules
                or any(
                    rule.kind == "keymap"
                    for rule in (self.rules.get(node.name, ()) if node.kind == "tables" else ())
                )
            )

        found = {key for key, expr in self.expr_of.items() if any(direct(n) for n in walk(expr))}
        reads = {
            key: {(n.name, n.basis) for n in walk(expr) if isinstance(n, Col)}
            for key, expr in self.expr_of.items()
        }
        while more := {key for key, read in reads.items() if key not in found and read & found}:
            found |= more
        return frozenset(found)

    # The words every function reads its inputs from.

    def word(self, name: str) -> int:
        return self.words.setdefault(name, len(self.words))

    def input(self, name: str, kind: str = "i64") -> Val:
        """A word of the item, read before the month loop."""
        f = self.f
        text = f"@word {name} {kind}"
        found = f.early.get(text)
        if found is None:
            at, found = f.fresh("p"), f.fresh("i")
            f.before.append(f"{at} = getelementptr i64, ptr %W, i64 {self.word(name)}")
            f.before.append(f"{found} = load {kind}, ptr {at}, align 8")
            f.early[text] = found
            f.known.add(found)
        return Val(kind, False, found)

    def early_load(self, address: Val, kind: str = "double", vector: bool = False) -> Val:
        """A load of an input that never changes, before the month loop."""
        f = self.f
        text = f"@load {address.text} {kind} {vector}"
        found = f.early.get(text)
        if found is None:
            found = f.fresh()
            whole = _ir_type(kind, vector, self.lanes)
            f.before.append(f"{found} = load {whole}, ptr {address.text}, align 8")
            f.early[text] = found
            f.known.add(found)
        return Val(kind, vector, found)

    # Formulas.

    def number(self, val: Val) -> Val:
        return self.f.select(val, ONE, ZERO) if val.type == "i1" else val

    def truth(self, val: Val) -> Val:
        return val if val.type == "i1" else self.f.compare("une", val, ZERO)

    def value(self, node: Node) -> Val:
        return self.number(self.lower(node))

    def lower(self, node: Node) -> Val:
        f = self.f
        if isinstance(node, Const):
            return Val("double", False, _double(node.value))
        if isinstance(node, Time):
            return f.pure("double", False, "sitofp i64 {0} to double", self.t)
        if isinstance(node, Field):
            slot = self.layout.fields.index(node.name)
            at = f.address(self.input("fields", "ptr"), slot * self.lanes)
            return self.early_load(at, vector=True)
        if isinstance(node, Param | RunParam):
            if isinstance(node, Param):
                basis = self.basis_of[self.current] or self.layout.bases[0]
                slot = self.layout.params.index((basis, node.name))
            else:
                slot = len(self.layout.params) + self.layout.run_params.index(node.name)
            return self.early_load(f.address(self.input("prm", "ptr"), slot))
        if isinstance(node, Col):
            return self.column(node)
        if isinstance(node, Lookup):
            return self.lookup(node)
        if isinstance(node, BinOp):
            a, b = self.value(node.left), self.value(node.right)
            if node.op in _ARITHMETIC:
                return f.op(_ARITHMETIC[node.op], a, b)
            if node.op == "/":
                return self.divide(a, b)
            if node.op == "**":
                return self.power(a, b)
            return self.whole_division(node.op, a, b)
        if isinstance(node, UnaryOp):
            if node.op == "not":
                val = self.lower(node.operand)
                if val.type == "i1":
                    return f.op("xor", val, Val("i1", False, "true"))
                return f.compare("oeq", val, ZERO)
            val = self.value(node.operand)
            if node.op == "+":
                return val
            return f.pure("double", val.vector, f"fneg {f.type(val)} {{0}}", val)
        if isinstance(node, Compare):
            return f.compare(_COMPARE[node.op], self.value(node.left), self.value(node.right))
        if isinstance(node, BoolOp):
            tests = [self.truth(self.lower(v)) for v in node.values]
            result = tests[0]
            for test in tests[1:]:
                result = f.op(node.op, result, test)
            return result
        assert isinstance(node, Call), type(node).__name__
        return self.call(node)

    def divide(self, a: Val, b: Val) -> Val:
        f = self.f
        quotient = f.op("fdiv", a, b)
        if f.constant(b) and b.text not in (_double(0.0), _double(-0.0)):
            return quotient
        undefined = f.op("and", f.compare("oeq", b, ZERO), f.compare("uno", quotient, quotient))
        return f.select(undefined, Val("double", False, NAN), quotient)

    def remembered(self, scalar: str, start: tuple[float, ...], *args: Val) -> Val:
        """A library function of a lane, recomputed only for policies whose arguments changed
        since this place last ran. `start` is one valid set of arguments and its result.
        On a path, a policy also takes the result of the policy before it in the same month
        when their arguments are the same: a rate of the path's own is converted once."""
        f, n = self.f, self.lanes
        args = tuple(f.splat(a) for a in args)
        site = f.address(self.input("sites", "ptr"), len(self.sites))
        for number in (*start, *(0.0 for _ in args)):
            self.sites += [number] * n
        slots = [f.address(site, k * n) for k in range(2 * len(args) + 1)]
        early = all(f.constant(a) or a.text in f.known for a in args)
        seen = not early and self.stages[self.stage_index].dependent
        row = ""
        if seen:
            at = f.integer("add", f.integer("mul", self.input("M"), self.seen), self.t)
            at = f.integer("mul", at, SEEN)
            row = f", ptr {f.address(self.input('seen', 'ptr'), at).text}"
            self.seen += 1
        routine = f"lanes_{scalar}{'_seen' * seen}"
        self.routines.setdefault(routine, _lanes_routine(routine, scalar, len(args), n, seen=seen))
        lines = f.lines
        if early:  # no month changes an argument
            f.lines = f.before
        tests = []
        for k, arg in enumerate(args):
            old, bits, test = f.fresh(), f.fresh(), f.fresh()
            f.lines += [
                f"{old} = load <{n} x i64>, ptr {slots[k].text}, align 8",
                f"{bits} = bitcast {f.type(arg)} {arg.text} to <{n} x i64>",
                f"{test} = icmp ne <{n} x i64> {old}, {bits}",
            ]
            tests.append(test)
        changed = tests[0]
        if len(tests) == 2:
            changed = f.fresh()
            f.lines.append(f"{changed} = or <{n} x i1> {tests[0]}, {tests[1]}")
        some, block, result = f.fresh(), f.fresh("w")[1:], f.fresh()
        f.lines += [
            f"{some} = call i1 @llvm.vector.reduce.or.v{n}i1(<{n} x i1> {changed})",
            f"br i1 {some}, label %{block}.new, label %{block}.known",
            f"{block}.new:",
        ]
        for k, arg in enumerate(args):
            f.store(arg, slots[len(args) + 1 + k])
        f.lines += [
            f"call void @{routine}(ptr {site.text}{row})",
            f"br label %{block}.known",
            f"{block}.known:",
            f"{result} = load <{n} x double>, ptr {slots[len(args)].text}, align 8",
        ]
        f.lines = lines
        if early:
            f.known.add(result)
        return Val("double", True, result)

    def power(self, a: Val, b: Val) -> Val:
        f = self.f
        fixed = f.constant(b)
        name = f"one_pow_{b.text}" if fixed else "one_pow"
        self.routines.setdefault(name, _POW.format(name=name, b=b.text if fixed else "%b0"))
        if not a.vector and not b.vector:
            return f.invoke(name, a, b)
        if fixed:  # the exponent is part of the routine: remember the base alone
            wrapper = f"{name}_of"
            self.routines.setdefault(
                wrapper,
                f"define internal double @{wrapper}(double %a) {{\n"
                f"%r = call double @{name}(double %a, double 0.0)\nret double %r\n}}",
            )
            return self.remembered(wrapper, (1.0, 1.0), a)
        return self.remembered(name, (1.0, 1.0, 1.0), a, b)

    def whole_division(self, op: str, a: Val, b: Val) -> Val:
        """`//` and `%`. For whole numbers below 2**40 and a whole divisor from 1 to 2**31 the
        quotient's floor is exact, so no `fmod` is needed; anything else takes the scalar route."""
        f = self.f
        name = "one_fdiv" if op == "//" else "one_mod"
        if not a.vector and not b.vector:
            return f.invoke(name, a, b)
        a, b = f.splat(a), f.splat(b)
        kind = f.type(a)
        suffix = f"v{self.lanes}f64"

        def floor(x: Val) -> Val:
            return f.invoke(f"llvm.floor.{suffix}", x)

        limit = f.compare(
            "olt",
            f.invoke(f"llvm.fabs.{suffix}", a),
            Val("double", False, _double(2.0**40)),
        )
        whole = f.op("and", limit, f.compare("oeq", floor(a), a))
        size = f.op(
            "and",
            f.compare("oge", b, ONE),
            f.compare("ole", b, Val("double", False, _double(2.0**31))),
        )
        whole = f.op("and", whole, f.op("and", size, f.compare("oeq", floor(b), b)))
        quotient = floor(f.op("fdiv", a, b))
        exact = quotient if op == "//" else f.op("fsub", a, f.op("fmul", b, quotient))
        all_whole = f.pure(
            "i1",
            False,
            f"call i1 @llvm.vector.reduce.and.v{self.lanes}i1(<{self.lanes} x i1> {{0}})",
            whole,
        )
        n = f.fresh("d")[1:]
        f.lines += [f"br label %{n}.top", f"{n}.top:"]
        f.lines.append(f"br i1 {all_whole.text}, label %{n}.done, label %{n}.slow")
        f.lines.append(f"{n}.slow:")
        with f.block():
            start = (1.0, 1.0, 1.0 if op == "//" else 0.0)
            slow = self.remembered(name, start, a, b)
        f.lines += [f"br label %{n}.last", f"{n}.last:", f"br label %{n}.done", f"{n}.done:"]
        result = f.fresh()
        f.lines.append(
            f"{result} = phi {kind} [ {exact.text}, %{n}.top ], [ {slow.text}, %{n}.last ]"
        )
        return Val("double", True, result)

    def extreme(self, name: str, a: Val, b: Val) -> Val:
        """`_max` or `_min`: the first NaN argument wins, and a tie returns `a`."""
        f = self.f
        code = "ge" if name == "max" else "le"
        if f.constant(b) and b.text != NAN:
            return f.select(f.compare(f"u{code}", a, b), a, b)
        test = f.compare(f"o{code}", a, b)
        if not f.constant(a) or a.text == NAN:
            test = f.op("or", test, f.compare("uno", a, a))
        return f.select(test, a, b)

    def call(self, node: Call) -> Val:
        f = self.f
        if node.fn == "if_":
            test = self.truth(self.lower(node.args[0]))
            return f.select(test, self.value(node.args[1]), self.value(node.args[2]))
        args = [self.value(arg) for arg in node.args]
        vector = any(a.vector for a in args)
        suffix = f"v{self.lanes}f64" if vector else "f64"
        if node.fn == "clip":
            return self.extreme("min", self.extreme("max", args[0], args[1]), args[2])
        if node.fn in ("min", "max"):
            result = args[0]
            for arg in args[1:]:
                result = self.extreme(node.fn, result, arg)
            return result
        if node.fn == "fma":
            return f.invoke(f"llvm.fma.{suffix}", *args)
        if node.fn == "abs":
            return f.invoke(f"llvm.fabs.{suffix}", *args)
        (x,) = args
        if node.fn == "floor":  # `_floor` never returns -0.0
            return f.op("fadd", f.invoke(f"llvm.floor.{suffix}", x), ZERO)
        if node.fn == "sqrt":
            root = f.invoke(f"llvm.sqrt.{suffix}", x)
            return f.select(f.compare("olt", x, ZERO), Val("double", False, NAN), root)
        assert node.fn in ("exp", "log")
        name = f"one_{node.fn}"
        if not x.vector:
            return f.invoke(name, x)
        start = (0.0, 1.0) if node.fn == "exp" else (1.0, 0.0)
        return self.remembered(name, start, x)

    # Columns and tables.

    def month(self, offset: int) -> Val:
        return self.t if not offset else self.f.integer("add", self.t, offset)

    def place(self, key: Key, offset: int) -> Val:
        """The address of a column at month `t + offset`."""
        f = self.f
        if key in self.common:
            slot, base = self.common[key], self.input("common", "ptr")
            if slot >= self.shared:  # one copy for each path of the tile
                slot, base = slot - self.shared, self.input("common_path", "ptr")
            column = f.address(base, f.integer("mul", f.integer("add", self.input("M"), 2), slot))
            return f.address(column, f.integer("add", self.month(offset), 1))
        elif self.stage_of[key] == self.stage_index:
            base = self.frames[offset != 0]
            return f.address(base, self.row[key] * self.lanes)
        else:
            base, width = self.input("kept", "ptr"), len(self.kept) * self.lanes
            start = f.integer("mul", f.integer("add", self.month(offset), 1), width)
            return f.address(f.address(base, start), self.kept[key] * self.lanes)

    def column(self, node: Col) -> Val:
        f = self.f
        key = (node.name, node.basis)
        if not node.offset and key in self.done:
            return self.done[key]
        varying = key not in self.common
        text = f"@column {key} {node.offset}"
        found = f.memo.get(text)
        if found is None:
            found = f.load(self.place(key, node.offset), vector=varying).text
            f.memo[text] = found
        val = Val("double", varying, found)
        if not node.offset or (key, node.offset) in self.outside:
            return val
        assert node.default is not None
        inside = (
            f.compare("sgt", self.t, Val("i64", False, "0"), "icmp")
            if node.offset < 0
            else f.compare("slt", self.month(1), self.input("M"), "icmp")
        )
        return f.select(inside, val, self.value(node.default))

    def position(self, value: Val, start: Val, size: Val) -> Val:
        """`_clamp`: a value's index on an integer axis, as i32."""
        f = self.f
        first = f.pure("double", False, "sitofp i64 {0} to double", start)
        last = f.pure(
            "double",
            False,
            "sitofp i64 {0} to double",
            f.integer("sub", f.integer("add", start, size), 1),
        )
        low = f.select(f.compare("ogt", value, first), value, first)
        held = f.select(f.compare("olt", low, last), low, last)
        name = f"llvm.floor.{f'v{self.lanes}f64' if held.vector else 'f64'}"
        whole = f.op("fsub", f.invoke(name, held), first)
        kind = _ir_type("i32", whole.vector, self.lanes)
        return f.pure("i32", whole.vector, f"fptosi {f.type(whole)} {{0}} to {kind}", whole)

    def read(self, base: Val, index: Val) -> Val:
        """An input array at an i32 or i64 index: before the month loop when that is known."""
        f = self.f
        kind = index.type
        if not index.vector:
            at = f.pure("ptr", False, f"getelementptr double, ptr {{0}}, {kind} {{1}}", base, index)
            if at.text in f.known:
                return self.early_load(at)
            return f.pure("double", False, "load double, ptr {0}, align 8", at, early=False)
        n = self.lanes
        at = f.pure(
            "ptr", True, f"getelementptr double, ptr {{0}}, <{n} x {kind}> {{1}}", base, index
        )
        ones = ", ".join("i1 true" for _ in range(n))
        return f.pure(
            "double",
            True,
            f"call <{n} x double> @llvm.masked.gather.v{n}f64.v{n}p0(<{n} x ptr> {{0}}, i32 8, "
            f"<{n} x i1> <{ones}>, <{n} x double> poison)",
            at,
        )

    def lookup(self, node: Lookup) -> Val:
        f = self.f
        if node.kind in ("curves", "run_params"):
            slot = [name for name, _ in self.layout.curves].index(node.name)
            base = self.input(f"curve {slot}", "ptr")
            if node.kind == "run_params" and isinstance(node.index[0], Time):
                return self.read(base, self.t)
            rule = self.layout.curves[slot][1]
            value = self.value(node.index[0])
            zero, size = Val("i64", False, "0"), self.input(f"curve size {slot}")
            found = self.read(base, self.position(value, zero, size))
            return self.bounded(found, value, rule.below, rule.above, zero, size)
        if node.kind == "scen_vars":
            slot = self.layout.scen_vars.index(node.name)
            base = f.address(
                self.input("path", "ptr"), f.integer("mul", self.input("variable size"), slot)
            )
            if isinstance(node.index[0], Time):
                return self.read(base, self.t)
            value = self.value(node.index[0])
            return self.read(base, self.position(value, Val("i64", False, "0"), self.input("M")))
        table = self.table_slot[node.name]
        rules = self.rules[node.name]
        place: Val | None = None
        guards: list[tuple[Val, str | None, str | None, Val, Val]] = []
        absent: list[Val] = []
        for axis, (rule, index) in enumerate(zip(rules, node.index, strict=True)):
            size = self.input(f"table size {table} {axis}")
            if rule.kind == "keymap":
                slot = self.layout.keymaps.index((node.name, axis))
                at = f.address(self.input("keys", "ptr"), slot * self.lanes, "i32")
                step = self.early_load(at, "i32", True)
                if rule.above == "zero":
                    zero32 = Val("i32", False, "0")
                    present = f.compare("sge", step, zero32, "icmp")
                    absent.append(present)
                    step = f.select(present, step, zero32)
            else:
                start = self.early_load(
                    f.address(
                        self.input("ist", "ptr"),
                        self.layout.starts.index((node.name, axis)),
                        "i64",
                    ),
                    "i64",
                )
                value = self.value(index)
                step = self.position(value, start, size)
                guards.append((value, rule.below, rule.above, start, size))
            if place is None:
                place = step
            else:
                width = f.pure("i32", False, "trunc i64 {0} to i32", size)
                place = f.op("add nsw", f.op("mul nsw", place, width), step)
        assert place is not None
        found = self.read(self.input(f"table {table}", "ptr"), place)
        for present in absent:
            found = f.select(present, found, ZERO)
        for value, below, above, start, size in guards:
            found = self.bounded(found, value, below, above, start, size)
        return found

    def bounded(
        self, found: Val, value: Val, below: str | None, above: str | None, start: Val, size: Val
    ) -> Val:
        """Zero outside the axis, where its rule says so (a NaN index is outside)."""
        f = self.f
        if below == "zero_rows":
            first = f.pure("double", False, "sitofp i64 {0} to double", start)
            found = f.select(f.compare("oge", value, first), found, ZERO)
        if above == "zero":
            end = f.pure("double", False, "sitofp i64 {0} to double", f.integer("add", start, size))
            found = f.select(f.compare("olt", value, end), found, ZERO)
        return found

    # Functions.

    def stage(self, index: int) -> str:
        """One stage: every month of its members, then this month's requested values."""
        stage = self.stages[index]
        f = self.f = Function(self.lanes)
        self.stage_index = index
        self.t = Val("i64", False, "%t")
        months = self.input("M")
        self.done: dict[Key, Val] = {}
        if stage.varying:
            size = len(stage.groups[0]) * self.lanes
            frame, brief = self.input("frame", "ptr"), self.input("brief", "ptr")
            first_group = sum(len(before.groups) for before in self.stages[:index])
            group_of = {key: g for g, group in enumerate(stage.groups) for key in group}

            def side(month: Val) -> Val:
                return f.address(frame, f.integer("mul", f.integer("and", month, 1), size))

            self.frames = (side(self.t), side(f.integer("add", self.t, 1)))

        def month_out(rows: Val, group: int) -> None:
            f.lines.append(
                f"call void @month_out(ptr %W, ptr {rows.text}, i64 {first_group + group}, i64 %t)"
            )

        self.edges(stage)
        for key in stage.members:
            self.current = key
            val = self.value(self.expr_of[key])
            if stage.varying:
                val = f.splat(val)
                group = group_of.get(key, 0)
                if key in self.row:
                    base = brief if group else self.frames[0]
                    f.store(val, f.address(base, self.row[key] * self.lanes))
                if key in self.kept:
                    here, self.stage_index = self.stage_index, -1
                    f.store(val, self.place(key, 0))
                    self.stage_index = here
            else:
                f.store(val, self.place(key, 0))
            self.done[key] = val
            if stage.varying and group and key == stage.groups[group][-1]:
                month_out(brief, group)
        if stage.varying:
            month_out(self.frames[0], 0)
        if stage.backward:
            first, step, test = f.integer("sub", months, 1).text, -1, "icmp sge i64 %t.next, 0"
        else:
            first, step, test = "0", 1, f"icmp slt i64 %t.next, {months.text}"
        return "\n".join(
            [
                f"define internal void @{stage.name}(ptr noalias %W) noinline {{",
                "entry:",
                *f.before,
                "br label %start",
                "start:",
                "br label %body",
                "body:",
                f"%t = phi i64 [ {first}, %start ], [ %t.next, %latch ]",
                *f.lines,
                "br label %latch",
                "latch:",
                f"%t.next = add i64 %t, {step}",
                f"%t.go = {test}",
                "br i1 %t.go, label %body, label %exit",
                "exit:",
                "ret void",
                "}",
            ]
        )

    def edges(self, stage: StagePlan) -> None:
        """Store the readers' default in the month before the first or after the last."""
        f = self.f
        loop, f.lines = f.lines, []
        body = self.t
        for key in stage.members:
            for offset in (-1, 1):
                default = self.outside.get((key, offset))
                if default is None:
                    continue
                val = Val("double", False, default)
                varying = key not in self.common
                if varying:
                    val = f.splat(val)
                edge = Val("i64", False, "-1") if offset < 0 else self.input("M")
                self.t = edge
                if varying and offset == (1 if stage.backward else -1):
                    size = len(stage.groups[0]) * self.lanes
                    side = f.integer("mul", f.integer("and", edge, 1), size)
                    at = f.address(self.input("frame", "ptr"), side)
                    f.store(val, f.address(at, self.row[key] * self.lanes))
                if not varying or key in self.kept:
                    here, self.stage_index = self.stage_index, -1
                    f.store(val, self.place(key, 0))
                    self.stage_index = here
        self.t = body
        f.before += f.lines
        f.lines = loop
        f.memo.clear()

    def _helper(self, name: str, parameters: str, body: Callable[[], None]) -> str:
        self.f = Function(self.lanes)
        body()
        return "\n".join(
            [
                f"define internal void @{name}({parameters}) noinline {{",
                "entry:",
                *self.f.before,
                "br label %body",
                "body:",
                *self.f.lines,
                "ret void",
                "}",
            ]
        )

    def _entry(self, base: Val, index: Val, field: int, width: int, kind: str = "i64") -> Val:
        """Field `field` of record `index` of a request list of `width` words a record."""
        f = self.f
        at = f.address(base, f.integer("add", f.integer("mul", index, width), field), "i64")
        return f.load(at, kind)

    def _range(self, name: str, stage: Val) -> tuple[Val, Val]:
        """The records of a request list that belong to a group of rows."""
        f = self.f
        base = self.input(f"{name} ranges", "ptr")
        return (
            f.load(f.address(base, stage, "i64"), "i64"),
            f.load(f.address(base, f.integer("add", stage, 1), "i64"), "i64"),
        )

    def _month_out(self) -> None:
        """Add this month's requested columns, policy by policy, and copy requested values."""
        f, n = self.f, self.lanes
        stage, t = Val("i64", False, "%stage"), Val("i64", False, "%t")
        frame = Val("ptr", False, "%frame")
        f.known |= {"%stage", "%t", "%frame"}
        lane_mask = self.early_load(self.input("lane mask", "ptr"), "i64", True)
        used = f.compare("ne", lane_mask, Val("i64", False, "0"), "icmp")
        nothing = Val("double", False, _double(-0.0))  # adding -0.0 changes no value
        start, stop = self._range("sums", stage)
        # The group's own sums, month by month.
        width = f.integer("sub", stop, start)
        month = f.integer(
            "add", f.integer("mul", start, self.input("M")), f.integer("mul", t, width)
        )
        month = f.address(self.input("month sums", "ptr"), f.integer("sub", month, start))
        sums = self.input("sums", "ptr")
        with f.loop(stop, step=SUMS, start=start) as j:
            vals = []
            for k in range(SUMS):
                source = self._entry(sums, f.integer("add", j, k), 0, 4)
                val = f.load(f.address(frame, source), vector=True)
                use = f.op("and", used, f.compare("ord", val, val))
                vals.append(f.select(use, val, nothing))
            at = f.address(month, j)
            total = f.fresh()
            f.lines.append(f"{total} = load <{SUMS} x double>, ptr {at.text}, align 8")
            for first in range(0, n, SUMS):
                for policy in self._turned(vals, first):
                    line = f.fresh()
                    f.lines.append(f"{line} = fadd <{SUMS} x double> {total}, {policy}")
                    total = line
            f.lines.append(f"store <{SUMS} x double> {total}, ptr {at.text}, align 8")
        copies = f.compare("ne", self.input("copies"), Val("i64", False, "0"), "icmp")
        with f.when(copies):
            self._copy(stage, t, frame)

    def _turned(self, vals: Sequence[Val], first: int) -> list[str]:
        """Lanes `first` to `first + 3` of four columns: for each lane, its four values."""
        f = self.f

        def shuffle(a: str, b: str, picks: Sequence[int], width: int = 4) -> str:
            line, kind = f.fresh(), f"<{width} x double>"
            mask = ", ".join(f"i32 {k}" for k in picks)
            f.lines.append(f"{line} = shufflevector {kind} {a}, {kind} {b}, <4 x i32> <{mask}>")
            return line

        part = range(first, first + 4)
        a, b, c, d = (shuffle(val.text, "poison", part, self.lanes) for val in vals)
        pairs = [
            (shuffle(a, b, picks), shuffle(c, d, picks)) for picks in ((0, 4, 2, 6), (1, 5, 3, 7))
        ]
        return [shuffle(*pair, picks) for picks in ((0, 1, 4, 5), (2, 3, 6, 7)) for pair in pairs]

    def _copy(self, stage: Val, t: Val, frame: Val) -> None:
        f = self.f
        count, paths = self.input("lane size"), self.input("copy paths")
        start, stop = self._range("grids", stage)
        with f.loop(stop, start=start) as j:
            source = f.address(frame, self._entry(self.input("grids", "ptr"), j, 0, 2))
            out = f.address(
                self.input("grid out", "ptr"), self._entry(self.input("grids", "ptr"), j, 1, 2)
            )
            with f.loop(paths) as s, f.loop(count) as u:
                at = f.address(out, f.integer("mul", s, self.input("grid path step")))
                at = f.address(at, f.integer("add", f.integer("mul", u, self.input("M")), t))
                f.store_result(f.load(f.address(source, u)), at)
        start, stop = self._range("picks", stage)
        with f.loop(stop, start=start) as j:
            picks = self.input("picks", "ptr")
            here = f.compare("eq", self._entry(picks, j, 2, 3), t, "icmp")
            with f.when(here):
                source = f.address(frame, self._entry(picks, j, 0, 3))
                out = f.address(self.input("pick out", "ptr"), self._entry(picks, j, 1, 3))
                with f.loop(paths) as s, f.loop(count) as u:
                    at = f.address(out, f.integer("mul", s, self.input("pick path step")))
                    f.store(f.load(f.address(source, u)), f.address(at, u))

    def _common_out(self) -> None:
        """Add and copy the requested columns that every policy shares."""
        f, n = self.f, self.lanes
        group = Val("i64", False, "%group")
        f.known.add("%group")
        size, first, last = self.input("M"), self.input("first"), self.input("last")
        width = 4 * n  # months added at once
        start, stop = self._range("common sums", group)
        sums = self.input("common sums", "ptr")
        whole = f.integer("sub", size, f.integer("srem", size, width))

        def add(j: Val, t: Val, count: int) -> None:
            """The same value once for each policy: the additions a loop over them makes."""
            vector = count > 1
            source = f.address(self._common_row(self._entry(sums, j, 0, 2), group, t), 0)
            out = f.address(f.address(self.input("partial", "ptr"), self._entry(sums, j, 1, 2)), t)
            vals, olds = [], []
            for k in range(max(1, count // n)):
                val = f.load(f.address(source, k * n), vector=vector)
                val = f.select(f.compare("ord", val, val), val, Val("double", False, _double(-0.0)))
                vals.append(val)
                olds.append(f.load(f.address(out, k * n), vector=vector))
            name = f.fresh("a")[1:]
            kind = f.type(vals[0])
            f.lines += [f"br label %{name}.pre", f"{name}.pre:", f"br label %{name}.add"]
            f.lines.append(f"{name}.add:")
            f.lines.append(
                f"%{name}.i = phi i64 [ {first.text}, %{name}.pre ], [ %{name}.n, %{name}.add ]"
            )
            for k, old in enumerate(olds):
                f.lines.append(
                    f"%{name}.t{k} = phi {kind} [ {old.text}, %{name}.pre ], "
                    f"[ %{name}.s{k}, %{name}.add ]"
                )
            for k, val in enumerate(vals):
                f.lines.append(f"%{name}.s{k} = fadd {kind} %{name}.t{k}, {val.text}")
            f.lines += [
                f"%{name}.n = add i64 %{name}.i, 1",
                f"%{name}.go = icmp slt i64 %{name}.n, {last.text}",
                f"br i1 %{name}.go, label %{name}.add, label %{name}.done",
                f"{name}.done:",
            ]
            for k in range(len(vals)):
                f.store(Val("double", vector, f"%{name}.s{k}"), f.address(out, k * n))

        with f.loop(stop, start=start) as j:
            with f.loop(whole, step=width) as t:
                add(j, t, width)
            with f.loop(size, start=whole) as t:
                add(j, t, 1)
        copies = f.compare("ne", self.input("copies"), Val("i64", False, "0"), "icmp")
        with f.when(copies):
            paths = self.input("copy paths")
            start, stop = self._range("common grids", group)
            grids, picks = self.input("common grids", "ptr"), self.input("common picks", "ptr")
            count = f.integer("sub", last, first)
            with f.loop(stop, start=start) as j, f.loop(size) as t:
                val = f.load(self._common_row(self._entry(grids, j, 0, 2), group, t))
                out = f.address(self.input("grid out", "ptr"), self._entry(grids, j, 1, 2))
                with f.loop(paths) as s, f.loop(count) as i:
                    at = f.address(out, f.integer("mul", s, self.input("grid path step")))
                    f.store_result(
                        val, f.address(at, f.integer("add", f.integer("mul", i, size), t))
                    )
            start, stop = self._range("common picks", group)
            with f.loop(stop, start=start) as j:
                val = f.load(
                    self._common_row(
                        self._entry(picks, j, 0, 3), group, self._entry(picks, j, 2, 3)
                    )
                )
                out = f.address(self.input("pick out", "ptr"), self._entry(picks, j, 1, 3))
                with f.loop(paths) as s, f.loop(last, start=first) as i:
                    at = f.address(out, f.integer("mul", s, self.input("pick path step")))
                    f.store(val, f.address(at, i))

    def _common_row(self, slot: Val, group: Val, t: Val) -> Val:
        """Common column `slot` of a group (0: shared by the paths, 1: one path's) at `t`."""
        f = self.f
        shared = f.compare("eq", group, Val("i64", False, "0"), "icmp")
        base = f.pure(
            "ptr",
            False,
            "select i1 {0}, ptr {1}, ptr {2}",
            shared,
            self.input("common", "ptr"),
            self.input("common_path", "ptr"),
        )
        return f.address(
            f.address(base, f.integer("mul", slot, f.integer("add", self.input("M"), 2))),
            f.integer("add", t, 1),
        )

    def _set(self, name: str, val: Val) -> None:
        at = self.f.address(Val("ptr", False, "%W"), self.word(name), "i64")
        self.f.store(val, at)

    def _calls(self, varying: bool, dependent: bool) -> None:
        for stage in self.stages:
            if stage.varying == varying and stage.dependent == dependent:
                self.f.lines.append(f"call void @{stage.name}(ptr %W)")

    def _item(self) -> None:
        """One work item: common columns, then every lane of policies on every path."""
        f, n = self.f, self.lanes
        f.known.add("%W")
        paths, first, last = self.input("paths"), self.input("first"), self.input("last")
        size = self.input("M")
        path0, partial0 = self.input("path 0", "ptr"), self.input("partial 0", "ptr")
        common0 = self.input("common_path 0", "ptr")
        one = Val("i64", False, "1")
        dependent = any(stage.dependent for stage in self.stages)

        def on_path(s: Val) -> None:
            self._set("path", f.address(path0, f.integer("mul", s, size)))
            self._set(
                "partial", f.address(partial0, f.integer("mul", s, self.input("partial step")))
            )
            self._set(
                "month sums",
                f.address(
                    self.input("month sums 0", "ptr"),
                    f.integer("mul", s, f.integer("mul", size, self.input("sum count"))),
                ),
            )
            self._set(
                "common_path",
                f.address(common0, f.integer("mul", s, self.input("common_path step"))),
            )
            self._set(
                "seen",
                f.address(
                    self.input("seen 0", "ptr"),
                    f.integer("mul", s, f.integer("mul", size, SEEN * self.seen)),
                ),
            )

        def turn_sums(back: bool) -> None:
            """Copy the partial's rows to the groups' months, or `back`."""
            sums, count = self.input("sums", "ptr"), self.input("sum count")
            with f.loop(paths) as s, f.loop(count) as j:
                row, place, width = (self._entry(sums, j, field, 4) for field in (1, 2, 3))
                with f.when(f.compare("sge", row, Val("i64", False, "0"), "icmp")):
                    shift = f.integer("mul", s, self.input("partial step"))
                    rows = f.address(f.address(partial0, shift), row)
                    path = f.integer("mul", s, f.integer("mul", size, count))
                    months = f.address(f.address(self.input("month sums 0", "ptr"), path), place)
                    with f.loop(size) as t:
                        ats = f.address(rows, t), f.address(months, f.integer("mul", t, width))
                        f.store(f.load(ats[back]), ats[not back])

        turn_sums(back=False)
        zero = Val("i64", False, "0")
        on_path(zero)
        self._calls(False, False)
        self._set("copy paths", paths)
        self._set("pick out", self.input("pick 0", "ptr"))
        self._set("grid out", self.input("grid 0", "ptr"))
        f.lines.append("call void @common_out(ptr %W, i64 0)")
        if dependent:
            self._set("copy paths", one)
            with f.loop(paths) as s:
                on_path(s)
                self._calls(False, True)
                grid = f.integer("mul", s, self.input("grid path step"))
                pick = f.integer("mul", s, self.input("pick path step"))
                self._set("grid out", f.address(self.input("grid 0", "ptr"), grid))
                self._set("pick out", f.address(self.input("pick 0", "ptr"), pick))
                f.lines.append("call void @common_out(ptr %W, i64 1)")
            on_path(zero)
        fields, keys = self.input("fields", "ptr"), self.input("keys", "ptr")
        mask = self.input("lane mask", "ptr")
        with f.loop(last, step=n, start=first) as i:
            left = f.integer("sub", last, i)
            full = f.compare("sgt", left, Val("i64", False, str(n)), "icmp")
            count = f.select(full, Val("i64", False, str(n)), left)
            self._set("lane size", count)
            for u in range(n):  # lanes past the last policy repeat it and are never added
                use = f.compare("slt", Val("i64", False, str(u)), count, "icmp")
                bit = f.pure("i64", False, "sext i1 {0} to i64", use)
                f.store(bit, f.address(mask, u, "i64"))
                policy = f.select(use, f.integer("add", i, u), f.integer("sub", last, 1))
                for slot in range(len(self.layout.fields)):
                    at = f.integer("add", f.integer("mul", self.input("policies"), slot), policy)
                    val = f.load(f.address(self.input("fld", "ptr"), at))
                    f.store(val, f.address(fields, slot * n + u))
                for slot in range(len(self.layout.keymaps)):
                    at = f.integer("add", f.integer("mul", self.input("policies"), slot), policy)
                    whole = f.load(f.address(self.input("key", "ptr"), at, "i64"), "i64")
                    short = f.pure("i32", False, "trunc i64 {0} to i32", whole)
                    f.lines.append(
                        f"store i32 {short.text}, "
                        f"ptr {f.address(keys, slot * n + u, 'i32').text}, align 4"
                    )
            row = f.integer("sub", i, self.input("first"))
            lane_grid = f.address(self.input("grid 0", "ptr"), f.integer("mul", row, size))
            lane_pick = f.address(self.input("pick 0", "ptr"), i)
            self._set("grid out", lane_grid)
            self._set("pick out", lane_pick)
            self._set("copy paths", paths)
            self._calls(True, False)
            if dependent:
                self._set("copy paths", one)
                with f.loop(paths) as s:
                    on_path(s)
                    grid = f.integer("mul", s, self.input("grid path step"))
                    pick = f.integer("mul", s, self.input("pick path step"))
                    self._set("grid out", f.address(lane_grid, grid))
                    self._set("pick out", f.address(lane_pick, pick))
                    self._calls(True, True)
                on_path(zero)
        turn_sums(back=True)
        # A column no path changes was added on the first path alone: every path has its sums.
        with f.loop(paths, start=one) as s:
            shift = f.integer("mul", s, self.input("partial step"))
            with f.loop(self.input("mirror count")) as j:
                row = f.address(partial0, self._entry(self.input("mirrors", "ptr"), j, 0, 1))
                other = f.address(row, shift)
                with f.loop(size) as t:
                    f.store(f.load(f.address(row, t)), f.address(other, t))

    def module(self) -> tuple[str, LanePlan]:
        """The module's text, with its entry point `item(words)`, and its storage plan."""
        n = self.lanes
        parts = [self.stage(index) for index in range(len(self.stages))]
        parts.append(
            self._helper(
                "month_out", "ptr noalias %W, ptr %frame, i64 %stage, i64 %t", self._month_out
            )
        )
        parts.append(self._helper("common_out", "ptr noalias %W, i64 %group", self._common_out))
        item = self._helper("item", "ptr %W", self._item)
        parts.append(item.replace("define internal void", "define void"))
        declares = [
            f"declare double @llvm.{fn}.f64({', '.join(['double'] * arity)})"
            for fn, arity in (
                ("fabs", 1), ("floor", 1), ("exp", 1), ("log", 1), ("sqrt", 1),
                ("copysign", 2), ("pow", 2), ("fma", 3),
            )
        ]  # fmt: skip
        wide = f"<{n} x double>"
        declares += [
            f"declare {wide} @llvm.{fn}.v{n}f64({', '.join([wide] * arity)})"
            for fn, arity in (("fabs", 1), ("floor", 1), ("sqrt", 1), ("fma", 3))
        ]
        declares += [
            f"declare i1 @llvm.vector.reduce.or.v{n}i1(<{n} x i1>)",
            f"declare i1 @llvm.vector.reduce.and.v{n}i1(<{n} x i1>)",
            f"declare {wide} @llvm.masked.gather.v{n}f64.v{n}p0"
            f"(<{n} x ptr>, i32, <{n} x i1>, {wide})",
        ]
        text = "\n\n".join(["\n".join(declares), _SCALAR, *self.routines.values(), *parts])
        plan = LanePlan(
            n,
            self.stages,
            self.plan_kept,
            self.plan_common,
            self.shared,
            tuple(self.sites),
            self.seen,
            max((len(s.groups[0]) for s in self.stages if s.varying), default=0),
            BRIEF,
            tuple(self.words),
        )
        return text + "\n", plan
