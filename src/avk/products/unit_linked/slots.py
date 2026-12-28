"""Repeat formulas written once for fund slot `K` across every slot.

`per_slot` replaces each `..._K_...` method of a component with one method per slot, and
expands `slot_sum(...)` and `slot_any(...)` over the slots. The compiler reads formulas as
source text, so each slot's text is registered under `<module file>#<class>-<slot>` with every
formula on its original line: an error in slot 3 points at the line to edit.
"""

import ast
import linecache
import re
import sys
from collections.abc import Callable
from inspect import getsourcelines
from itertools import groupby
from textwrap import dedent
from types import ModuleType
from typing import Any

from avk.model.lang import Component

K = 0  # the slot number inside a formula, replaced before anything is compiled
_SLOT = re.compile(r"(?<![A-Za-z])K(?![A-Za-z])")


def slot_sum(term: float) -> float:
    """The sum of `term` over the slots."""
    raise NotImplementedError("slot_sum is expanded by per_slot")


def slot_any(term: float) -> float:
    """Whether `term` holds for any slot."""
    raise NotImplementedError("slot_any is expanded by per_slot")


def _copied(node: Any) -> Any:
    """A copy of a syntax tree, in a tenth of `deepcopy`'s time."""
    if isinstance(node, list):
        return [_copied(item) for item in node]
    if not isinstance(node, ast.AST):
        return node
    copy = type(node).__new__(type(node))
    vars(copy).update({name: _copied(value) for name, value in vars(node).items()})
    return copy


class _Slot(ast.NodeTransformer):
    """Write the slot number into names, attributes and text."""

    def __init__(self, k: int, slots: int) -> None:
        self.k, self.slots = k, slots

    def text(self, value: str) -> str:
        return _SLOT.sub(str(self.k), value)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.AST:
        node.name = self.text(node.name)
        return self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> ast.AST:
        node.attr = self.text(node.attr)
        return self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> ast.AST:
        return ast.Constant(self.text(node.value)) if isinstance(node.value, str) else node

    def visit_Name(self, node: ast.Name) -> ast.AST:
        return ast.Constant(self.k) if node.id == "K" else node

    def visit_Call(self, node: ast.Call) -> ast.AST:
        name = node.func.id if isinstance(node.func, ast.Name) else ""
        if name not in ("slot_sum", "slot_any"):
            return self.generic_visit(node)
        terms: list[ast.expr] = [
            _Slot(k, self.slots).visit(_copied(node.args[0])) for k in range(1, self.slots + 1)
        ]
        if name == "slot_any":
            return ast.BoolOp(ast.Or(), terms)
        total = terms[0]
        for term in terms[1:]:
            total = ast.BinOp(total, ast.Add(), term)
        return total


def _compile(formulas: list[ast.FunctionDef], module: ModuleType, label: str) -> dict[str, Any]:
    """One slot's formulas, compiled from text the formula compiler can read back."""
    lines: list[str] = []
    for node in formulas:
        first = min([node.lineno, *(decorator.lineno for decorator in node.decorator_list)])
        lines += [""] * (first - 1 - len(lines))
        lines += ast.unparse(node).splitlines()
    text = "\n".join(lines) + "\n"
    file = f"{module.__file__}#{label}"
    # No modification time: the entry is never checked against a file on disk.
    linecache.cache[file] = (len(text), None, text.splitlines(keepends=True), file)
    found: dict[str, Any] = {}
    exec(compile(text, file, "exec"), vars(module), found)
    return found


def per_slot[C: type[Component]](slots: int) -> Callable[[C], C]:
    """Class decorator: one copy of each `..._K_...` formula per slot, 1 to `slots`."""

    def named(text: str) -> list[str]:
        numbers = range(1, slots + 1) if _SLOT.search(text) else range(1, 2)
        return [_SLOT.sub(str(k), text) for k in numbers]

    def expand(cls: C) -> C:
        module = sys.modules[cls.__module__]
        lines, first = getsourcelines(cls)
        definition = ast.parse(dedent("".join(lines))).body[0]
        assert isinstance(definition, ast.ClassDef)
        ast.increment_lineno(definition, first - 1)
        formulas = [node for node in definition.body if isinstance(node, ast.FunctionDef)]
        copies = {}
        for k in range(1, slots + 1):
            written = [node for node in formulas if k == 1 or _SLOT.search(node.name)]
            copy = [_Slot(k, slots).visit(_copied(node)) for node in written]
            copies[k] = _compile(copy, module, f"{cls.__name__}-{k}")
        for node in formulas:
            delattr(cls, node.name)
        # Neighbouring slot formulas stay together: all of slot 1, then all of slot 2.
        for repeated, group in groupby(formulas, lambda node: bool(_SLOT.search(node.name))):
            names = [node.name for node in group]
            for k in range(1, slots + 1) if repeated else (1,):
                for name in names:
                    name = _SLOT.sub(str(k), name)
                    setattr(cls, name, copies[k][name])
        required = getattr(cls, "REQUIRES", ())
        setattr(cls, "REQUIRES", tuple(port for name in required for port in named(name)))  # noqa: B010
        return cls

    return expand
