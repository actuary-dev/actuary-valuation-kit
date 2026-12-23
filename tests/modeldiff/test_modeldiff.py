"""What a comparison of two models lists, what it leaves out and what it never decides."""

import dataclasses
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import polars as pl
import pytest

from avk import api
from avk.model.lang import on, override, param, run_param
from avk.modeldiff import compare_models
from avk.modeldiff.__main__ import main
from avk.products.registry import ProductRegistry
from avk.products.term.factory import TermFactory
from avk.products.term.formulas import Term

ROOT = Path(__file__).parents[2]
EXAMPLE = ROOT / "examples" / "model-comparison" / "loyalty_term.py"
GUIDE = ROOT / "docs" / "developer" / "comparing-models.md"
BOTH = ("reserving", "be")


def factory(definition: type[Term], **settings) -> TermFactory:
    return type("Company", (TermFactory,), {"definition_class": definition, **settings})()


def names(changes) -> list[tuple[str, str]]:
    return sorted((item.column, item.kind) for item in changes)


@pytest.fixture(scope="module")
def example():
    spec = importlib.util.spec_from_file_location("loyalty_term", EXAMPLE)
    module = importlib.util.module_from_spec(spec)
    sys.modules["loyalty_term"] = module
    spec.loader.exec_module(module)
    yield module
    del sys.modules["loyalty_term"]


@pytest.fixture(scope="module")
def found(example):
    return compare_models("TERM", example.LoyaltyTermFactory())


class SameTerm(Term):
    @override
    def commissions(self, t):
        """Other words about the same thing."""
        # A comment, other brackets and other lines are no change.
        return (
            (self.premiums(t))
            * (self.commission_rate(t))
        )  # fmt: skip


class OneBasisTerm(Term):
    best_share = param("Best Share")

    @on("be", overrides="commissions")
    def commissions_be(self, t):
        return self.premiums(t) * self.commission_rate(t) * self.best_share


class RunFactorTerm(Term):
    factor = run_param("company_factor")

    @override
    def commissions(self, t):
        return self.premiums(t) * self.commission_rate(t) * self.factor


class FirstSecond(Term):
    def first(self, t):
        return self.premiums(t)

    def second(self, t):
        return self.commissions(t)


class SecondFirst(Term):
    def second(self, t):
        return self.commissions(t)

    def first(self, t):
        return self.premiums(t)


def test_the_same_model_has_no_difference():
    found = compare_models("TERM", TermFactory())
    assert found.same
    assert (found.formulas, found.affected, found.items) == ((), (), ())
    assert found.template == found.extension
    assert found.report().endswith("\n\nNo difference.\n")


def test_the_example_adds_replaces_and_names_the_input(found):
    assert names(found.formulas) == [("commissions", "changed"), ("loyalty_credit", "added")]
    replaced, added = found.formulas
    assert replaced.bases == added.bases == BOTH
    assert replaced.before.formula == "premiums * commission_rate"
    assert replaced.after.formula == "premiums * commission_rate + loyalty_credit"
    assert (replaced.before.owner, replaced.after.owner) == ("TermCashflows", "LoyaltyTerm")
    assert replaced.before.documentation == "Commission on the premiums collected."
    assert added.before is None
    assert [(item.group, item.name, item.kind) for item in found.items] == [
        ("component", "loyalty_term.LoyaltyTerm", "added"),
        ("parameter", "Loyalty Share", "added"),
    ]


def test_the_other_way_round_everything_is_removed(example):
    back = compare_models(example.LoyaltyTermFactory(), "TERM")
    assert names(back.formulas) == [("commissions", "changed"), ("loyalty_credit", "removed")]
    assert {item.kind for item in back.items} == {"removed"}


def test_a_formula_that_reads_a_change_is_affected_and_not_replaced(found):
    affected = {(item.column, basis): item for item in found.affected for basis in item.bases}
    assert affected["acquisition_cost", "be"].reads == ("commissions",)  # reads it directly
    assert ("be_reserves", "reserving") in affected  # reads it through other formulas
    assert ("commissions", "be") not in affected
    for untouched in ("premiums", "lives_begin", "commission_rate"):
        assert (untouched, "be") not in affected


def test_layout_comments_and_documentation_are_no_change():
    found = compare_models("TERM", factory(SameTerm))
    assert (found.formulas, found.affected) == ((), ())
    assert [(item.group, item.kind) for item in found.items] == [("component", "added")]


def test_a_change_on_one_basis_is_listed_for_that_basis_only():
    found = compare_models("TERM", factory(OneBasisTerm))
    assert found.formulas
    assert {item.bases for item in found.formulas} == {("be",)}
    assert ("parameter", "Best Share", "added") in [
        (item.group, item.name, item.kind) for item in found.items
    ]


def test_a_new_run_parameter_is_an_input():
    found = compare_models("TERM", factory(RunFactorTerm))
    assert ("run parameter", "company_factor", "added") in [
        (item.group, item.name, item.kind) for item in found.items
    ]


def test_a_table_that_is_read_in_another_way_changes_and_affects_its_readers():
    class Clamped(TermFactory):
        def assumption_spec(self):
            spec = super().assumption_spec()
            tables = dict(spec.tables)
            tables["lapse_rates_term"] = dataclasses.replace(
                tables["lapse_rates_term"], unknown="first"
            )
            return dataclasses.replace(spec, tables=tables)

    found = compare_models("TERM", Clamped())
    (table,) = found.items
    assert (table.group, table.name, table.kind) == ("table", "lapse_rates_term", "changed")
    assert "unknown error" in table.before and "unknown first" in table.after
    assert not found.formulas
    assert any("table lapse_rates_term" in item.reads for item in found.affected)
    assert found.template.definition_sha256 != found.extension.definition_sha256


def test_outputs_policy_tables_modes_and_shocks_are_compared():
    class Fewer(TermFactory):
        policy_table = "policies_company"
        supported_shocks = frozenset(TermFactory.supported_shocks) - {"lapse"}

        def output_schema(self, run_type):
            schema = super().output_schema(run_type)
            return dataclasses.replace(schema, entries=schema.entries[1:])

    changes = {(i.group, i.name): i.kind for i in compare_models("TERM", Fewer()).items}
    assert changes["policy table", "policies_company"] == "added"
    assert changes["policy table", "policies_term"] == "removed"
    assert changes["shock", "lapse"] == "removed"
    assert changes["output", "Valuation: DECREMENTS_DEATHS_RESERVING"] == "removed"
    modes = {
        i.name: i for i in compare_models("TERM", "NONPAR_SAVINGS").items if i.group == "run mode"
    }
    assert modes["not declared"].kind == "removed"
    assert modes["Valuation"].after.startswith("bases ")


def test_a_column_called_t_is_not_the_month():
    class Month(Term):
        def t(self, t):
            return 9.0

        @override
        def commissions(self, t):
            return self.premiums(t) * t

    class Column(Month):
        @override
        def commissions(self, t):
            return self.premiums(t) * self.t(t)

    found = compare_models(factory(Month), factory(Column))
    assert {item.column for item in found.formulas} == {"commissions"}
    assert found.formulas[0].before.formula == "premiums * t"
    assert found.formulas[0].after.formula == "premiums * t(t)"
    assert found.affected
    assert found.template.definition_sha256 != found.extension.definition_sha256


def test_the_totals_and_sign_of_a_book_ratio_are_part_of_the_output():
    class Reversed(TermFactory):
        def aggregate_ratios(self, schema):
            ratios = super().aggregate_ratios(schema)
            return {name: (a, b, basis, -sign) for name, (a, b, basis, sign) in ratios.items()}

    found = compare_models("TERM", Reversed())
    changes = {item.name: item for item in found.items}
    change = changes["Valuation: CASHFLOWS_NET_RESERVE_PP_RESERVING"]
    assert change.before == (
        "net_reserve_pp on reserving; for the book "
        "+1 x net_reserve_amount / eligible_reserve_lives on reserving"
    )
    assert "for the book -1 x" in change.after
    assert found.template.definition_sha256 != found.extension.definition_sha256


def test_the_order_in_which_formulas_are_written_does_not_matter():
    first, second = (compare_models("TERM", factory(kind)) for kind in (FirstSecond, SecondFirst))
    assert [dataclasses.replace(i.after, owner="") for i in first.formulas] == [
        dataclasses.replace(i.after, owner="") for i in second.formulas
    ]
    assert first.affected == second.affected


def test_the_same_models_give_the_same_bytes_in_another_process():
    texts = set()
    for seed in ("1", "2"):
        words = [sys.executable, "-m", "avk.modeldiff", "TERM", "CREDIT_LIFE", "--json"]
        done = subprocess.run(
            words, capture_output=True, check=True, env=os.environ | {"PYTHONHASHSEED": seed}
        )
        texts.add(done.stdout)
    (text,) = texts
    record = json.loads(text)
    assert record["schema"] == "avk.model-comparison/1"
    assert record["template"]["package"] == "actuary-valuation-kit"
    assert record["template"]["version"] == api.distribution_version("actuary-valuation-kit")
    assert re.fullmatch("[0-9a-f]{64}", record["extension"]["definition_sha256"])


def test_a_comparison_ends_with_zero_and_never_replaces_a_file(tmp_path, capsys):
    out = tmp_path / "comparison.txt"
    assert main(["TERM", "CREDIT_LIFE", "--out", str(out)]) == 0
    before = out.read_bytes()
    assert before.startswith(b"Template: TERM")
    assert main(["TERM", "TERM", "--out", str(out)]) == 1
    assert "already exists" in capsys.readouterr().err
    assert out.read_bytes() == before
    assert main(["TERM", "NO_SUCH_PRODUCT"]) == 1
    assert "NO_SUCH_PRODUCT" in capsys.readouterr().err


def test_a_console_that_cannot_show_a_character_still_shows_the_report(tmp_path):
    (tmp_path / "company.py").write_text(
        "from avk.modeldiff import __main__ as command, compare_models\n"
        "from avk.products.term.factory import TermFactory\n"
        "from avk.products.term.formulas import Term\n"
        "class Company(Term):\n"
        "    def bonus(self, t):\n"
        '        """\u0928\u092e\u0942\u0928\u093e"""\n'
        "        return self.premiums(t)\n"
        "class Factory(TermFactory):\n"
        "    definition_class = Company\n"
        "command.compare_models = lambda a, b: compare_models(a, Factory())\n"
        "raise SystemExit(command.main(['TERM', 'COMPANY']))\n",
        encoding="utf-8",
    )
    done = subprocess.run(
        [sys.executable, str(tmp_path / "company.py")],
        capture_output=True,
        check=False,
        env=os.environ | {"PYTHONIOENCODING": "cp1252"},
    )
    assert (done.returncode, done.stderr) == (0, b"")
    assert b"\\u0928" in done.stdout


def test_the_guide_shows_the_real_report(example, monkeypatch, capsys):
    text = GUIDE.read_text(encoding="utf-8")
    blocks = re.findall(r"```(\w+)(?: title=\"[^\"]+\")?\n(.*?)```", text, re.S)
    source = EXAMPLE.read_text(encoding="utf-8")
    shown = [body for kind, body in blocks if kind == "python"]
    assert shown[0].strip() in source
    monkeypatch.syspath_prepend(EXAMPLE.parent)
    exec(compile(shown[1], str(GUIDE), "exec"), {})
    report = capsys.readouterr().out
    (part,) = [body for kind, body in blocks if kind == "text"]
    for line in filter(None, part.splitlines()):
        assert line in report.splitlines()


def test_the_example_can_be_valued(example, tmp_path, monkeypatch):
    """The credit is the share times the premiums, on top of the template's commission."""

    class Loyalty(example.LoyaltyTermFactory):
        code = "TERM"  # so that the demo book needs no other product code

    share, columns = 0.02, ("reserving", "BE")
    path = api.generate_demo(tmp_path / "book", "TERM", 6)
    api.run(path, output=tmp_path / "template")
    parameters = path.parent / "basis" / "product_parameters.csv"
    with parameters.open("a", encoding="utf-8", newline="") as stream:
        stream.write(f"TERM,Loyalty Share,{share}\n")
    registry = ProductRegistry()
    registry.register(Loyalty())
    monkeypatch.setattr(ProductRegistry, "default", lambda: registry)
    api.run(path, output=tmp_path / "extension")
    before, after = (
        pl.read_csv(tmp_path / side / "TERM_Base_aggregate_output.csv")
        for side in ("template", "extension")
    )
    for basis in columns:
        prefix = "CASHFLOWS_BE_" if basis == "BE" else "CASHFLOWS_"
        premiums, commissions = (
            f"{prefix}{name}_{basis}".upper() for name in ("premiums", "commissions")
        )
        assert after[premiums].to_list() == before[premiums].to_list()
        assert before[premiums].sum() > 0
        credit = (after[commissions] - before[commissions]).to_list()
        assert credit == pytest.approx([share * value for value in before[premiums]], abs=1e-9)
