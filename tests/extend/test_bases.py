"""Descriptions of a reserving basis: what they accept, and the formulas they become."""

import tomllib

import polars as pl
import pytest

from avk.extend.bases import formulas, parse_basis, unsaid
from avk.extend.code_rules import package_breaches
from avk.extend.create import new_package
from avk.extend.packages import load, read_package
from avk.extend.units import unit_faults
from avk.products.term.factory import TermFactory
from avk.runs.compile import product_ir
from avk.runtime.errors import ConfigError

NET = """
name = "Statutory net premium"
key = "npr"
method = "net premium"
[interest]
rate = 0.03
[mortality]
margin = 0.1
[zillmer]
rate = 0.02
"""
GROSS = """
name = "Second gross premium basis"
key = "gpr"
method = "gross premium"
floor = "none"
[interest]
curve = "vroi"
margin = -0.005
minimum = 0.0
[lapse]
margin = -0.1
[expenses]
margin = 0.1
inflation = 0.025
"""


def test_a_gross_premium_basis_says_how_fast_expenses_rise():
    silent = GROSS.replace("inflation = 0.025", "")
    assert "expenses of TERM itself rise" in unsaid(silent, "TERM")
    assert "inflation" in unsaid(silent.partition("[expenses]")[0], "TERM")
    for text in (GROSS, NET, silent + "include = false\n", silent + "inflation = 0.0\n", "= 1"):
        assert not unsaid(text, "TERM")


def build(tmp_path, text, base):
    path = tmp_path / "basis.toml"
    path.write_text(text)
    return new_package(tmp_path, "with-basis", base, basis=path, policies=2)


@pytest.mark.parametrize("base", ["TERM", "NONPAR_SAVINGS"])
@pytest.mark.parametrize("text", [NET, GROSS, NET.replace('"npr"', '"npr"\nheld = true')])
def test_a_description_becomes_formulas_that_keep_every_rule(tmp_path, text, base, trial):
    folder = build(tmp_path, text, base)
    package = read_package(folder)
    assert package_breaches(package) == []
    factory = trial(folder)
    ir = product_ir(factory.definition())
    assert list(unit_faults(ir, ir, package.module)) == []
    computed = {q.name for q in ir.quantities}
    key = "npr" if "npr" in text else "gpr"
    assert {column for _, column in factory.added_basis.results} <= computed
    own = {q.name for q in ir.quantities if "with_basis" in q.source.file}
    assert ("net_reserve_pp" in own) == ("held" in text)
    spec = factory.assumption_spec()
    assert spec.parameter_defaults[f"{key}_mortality_margin"] == (0.1 if key == "npr" else 0.0)
    ratio = factory.aggregate_ratios(factory.output_schema("Valuation"))
    assert ratio[f"CASHFLOWS_RESERVE_PP_{key.upper()}"][:2] == (
        f"{key}_reserve",
        "eligible_reserve_lives",
    )


def test_a_reserve_held_needs_its_opening_reserve(tmp_path):
    """A package made before `opening_reserve_pp` existed would open with the reserve of term."""
    folder = build(tmp_path, NET.replace('"npr"', '"npr"\nheld = true'), "TERM")
    (path,) = [p for p in folder.rglob("*.py") if "def opening_reserve_pp" in p.read_text()]
    before, rest = path.read_text().split("    @override\n    def opening_reserve_pp")
    path.write_text(before + "    @override\n" + rest.split("    @override\n", 1)[1])
    with pytest.raises(ConfigError, match="must also replace opening_reserve_pp"):
        load(read_package(folder))


def test_the_surrender_value_can_be_the_floor_only_where_there_is_one(tmp_path):
    text = GROSS.replace('"none"', '"surrender value"')
    assert "surrender_value_pp" in formulas(parse_basis(tomllib.loads(text)), "NONPAR_SAVINGS")
    with pytest.raises(ConfigError, match="TERM has no surrender value"):
        formulas(parse_basis(tomllib.loads(text)), "TERM")
    with pytest.raises(ConfigError, match="not for UNIVERSAL_LIFE yet"):
        formulas(parse_basis(tomllib.loads(text)), "UNIVERSAL_LIFE")


@pytest.mark.parametrize(
    ("change", "told"),
    [
        (('"net premium"', '"net"'), "method must be one of net premium, gross premium"),
        (("rate = 0.03", ""), "needs either rate or curve"),
        (("rate = 0.03", 'curve = "vroi"'), "a net premium needs a level"),
        (("rate = 0.03", "rate = 3"), r"\[interest\] rate must be a number from -0.05 to 0.5"),
        (("rate = 0.03", "rate = true"), "must be a number"),
        (("margin = 0.1", "load = 0.1"), r"\[mortality\] load is not known"),
        (("[zillmer]", "[lapse]\nmargin = 0.1\n[zillmer]"), "no lapses and no expenses"),
        (("[zillmer]", "[tax]"), r"\[tax\] is not known"),
        (('"npr"', '"N P"'), "key must be 2 to 12 small letters"),
        (('"Statutory net premium"', '"a{b}c"'), "name must be a few plain words"),
        (('"npr"', '"npr"\nheld = 1'), "held must be true or false"),
    ],
)
def test_a_wrong_description_says_what_to_change(change, told):
    with pytest.raises(ConfigError, match=told):
        parse_basis(tomllib.loads(NET.replace(*change, 1)))


def test_a_net_premium_refuses_a_projection_that_cuts_the_term(tmp_path, monkeypatch, trial):
    factory = trial(build(tmp_path, NET, "TERM"))
    monkeypatch.setattr(TermFactory, "decrement_issues", lambda *given: [])
    points = pl.DataFrame({"Policy_Number": ["A", "B"], "Policy_Term": [9.0, 10.0]})
    assert factory.decrement_issues({}, points, {}, 121) == []
    (issue,) = factory.decrement_issues({}, points, {}, 120)
    assert issue.severity == "error"
    assert "at least 11 years" in issue.action
