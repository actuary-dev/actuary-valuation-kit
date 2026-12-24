"""Slot formulas written once for `K` are repeated for every slot."""

import ast
import inspect
from pathlib import Path

import pytest

from avk.model.compiler.parse import read
from avk.model.lang import Component
from avk.products.unit_linked import bindings, fund_slots
from avk.products.unit_linked.formulas import UnitLinked
from avk.products.unit_linked.slots import per_slot, slot_any, slot_sum

SLOTS = range(1, bindings.MAX_FUND_SLOTS + 1)


def expression(function):
    """The syntax tree of a repeated formula's return expression."""
    result = ast.parse(inspect.getsource(function)).body[0].body[-1]
    assert isinstance(result, ast.Return)
    return ast.dump(result.value)


def parsed(text):
    return ast.dump(ast.parse(text, mode="eval").body)


def test_every_slot_of_the_catalogue_has_its_formulas():
    assert len(SLOTS) == fund_slots.SLOTS
    names = {name for cls in UnitLinked.__mro__ for name in vars(cls)}
    assert {f"{state}_{k}_close" for state in ("fund", "rpu", "pfb", "stl") for k in SLOTS} <= names
    assert not any("_K_" in name for name in names)
    assert "fund_5_close" in fund_slots.FundedSlots.REQUIRES


@pytest.mark.parametrize("slots", [1, len(SLOTS) + 1])
def test_slot_count_is_an_argument(slots):
    @per_slot(slots)
    class Holdings(Component):
        """A holding per slot and their total."""

        REQUIRES = ("growth", "bought_K")

        def held_K(self, t):
            """Holding in slot K."""
            return self.policy.Fund_K_Value + self.bought_K(t)

        def held_total(self, t):
            """Total holding."""
            return slot_sum(self.held_K(t)) * self.growth(t)

        def any_held(self, t):
            """Whether any slot is held."""
            return slot_any(self.held_K(t) > 0)

    numbers = range(1, slots + 1)
    assert Holdings.REQUIRES == ("growth", *(f"bought_{k}" for k in numbers))
    formulas = [name for name, item in vars(Holdings).items() if inspect.isfunction(item)]
    assert formulas == [*(f"held_{k}" for k in numbers), "held_total", "any_held"]
    last = getattr(Holdings, f"held_{slots}")
    assert last.__doc__ == f"Holding in slot {slots}."
    assert expression(last) == parsed(f"self.policy.Fund_{slots}_Value + self.bought_{slots}(t)")
    total = " + ".join(f"self.held_{k}(t)" for k in numbers)
    assert expression(Holdings.held_total) == parsed(f"({total}) * self.growth(t)")


@pytest.mark.parametrize(
    ("prefix", "totals"),
    [
        ("pfb", ("open", "after_premium", "growth", "fmc", "after_fmc", "close")),
        ("stl", ("open", "growth", "fmc", "inflow", "death", "first", "later", "close")),
    ],
)
def test_state_totals_sum_the_slots(prefix, totals):
    for stage in totals:
        expected = " + ".join(f"self.{prefix}_{k}_{stage}(t)" for k in SLOTS)
        assert expression(getattr(UnitLinked, f"{prefix}_{stage}_total")) == parsed(expected)


def test_an_error_location_names_the_slot_and_the_line_to_edit():
    methods = {method.name: method for method in read(UnitLinked).methods}
    source = methods["fund_3_close"].source
    file, _, slot = source.file.partition("#")
    assert slot == "FundSlots-3"
    line = Path(file).read_text(encoding="utf-8").splitlines()[source.line - 1]
    assert line.strip() == "def fund_K_close(self, t):"
