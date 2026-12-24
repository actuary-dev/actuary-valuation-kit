"""The product check passes a sound product and names each kind of fault that is put into one."""

import json
import math
import re
import shutil
from dataclasses import replace
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from avk import api, cli
from avk.analysis import projection
from avk.conformance import Figure, check_product, checks, load_figures
from avk.conformance.checks import BATCHES, DEFINED, FIGURES, ORDER
from avk.demo.generate import generate
from avk.model.lang import if_, override
from avk.products.registry import ProductRegistry
from avk.products.term.factory import TermFactory
from avk.products.term.formulas import Term
from avk.runtime.errors import ConfigError, InputError

GUIDE = Path(__file__).parents[2] / "docs" / "developer" / "checking-a-product.md"
RATIO = "CASHFLOWS_NET_RESERVE_PP_RESERVING"
AMOUNT = "CASHFLOWS_PREMIUMS_RESERVING"
DUE = 2  # the first step at which this demo book pays premiums
CASES = [{"Name": "lapse up", "Shocks": {"lapse": {"Multiplicative": 1.5}}}]


@pytest.fixture(scope="module")
def term(tmp_path_factory) -> Path:
    """A Term book of more than one block, with a case, and its results."""
    file = generate(tmp_path_factory.mktemp("term"), "TERM", 1100, 209)
    config = json.loads(file.read_text()) | {"Cases": CASES}
    file.write_text(json.dumps(config))
    api.run(file, output=file.parent / "results")
    return file


@pytest.fixture(scope="module")
def results(term) -> dict[str, pl.DataFrame]:
    folder = term.parent / "results"
    found = {}
    for case, pattern in (("Base", "TERM_Base_aggregate*.csv"), ("lapse up", "*lapse*aggregate*")):
        (path,) = [p for p in folder.rglob(pattern) if p.suffix == ".csv"]
        found[case] = pl.read_csv(path, infer_schema_length=None)
    return found


def outcomes(found) -> dict[tuple[str, str], str]:
    return {(item.case, item.check): item.outcome for item in found.findings}


def figure(column: str, step: int, value: float, tolerance: float = 1e-9, **more) -> Figure:
    return Figure(2, None, more.get("case"), more.get("policy"), column, step, value, tolerance)


def test_a_sound_product_passes_for_the_base_and_each_case(term):
    found = check_product(term, policies=30)
    assert found.ok and not found.compared
    assert outcomes(found) == {
        **{
            (case, check): "passed"
            for case in ("Base", "lapse up")
            for check in (DEFINED, BATCHES, ORDER)
        },
        ("Base", FIGURES): "not checked",
    }
    assert found.policies == {"TERM": (30, 1100)}
    assert "Not every product was compared" in found.report().splitlines()[0]
    json.loads(found.json())


def test_published_results_agree_as_figures(term, results):
    """Totals, book ratios and a case, over a book of more than one block."""
    figures = [
        figure(column, step, float(table[column][step]), 1e-6, case=case)
        for case, table in results.items()
        for column in (AMOUNT, RATIO, "MCEV_BEL_BE")
        for step in (0, 1, DUE, 13, 371)
        if table[column][step] is not None
    ]
    assert len(figures) > 18
    found = check_product(term, figures=figures, policies=5)
    assert found.ok and found.compared
    assert outcomes(found)["lapse up", FIGURES] == "passed"
    # A case is a case: the base's figure does not pass for it.
    base = float(results["Base"][AMOUNT][DUE])
    wrong = check_product(term, figures=[figure(AMOUNT, DUE, base, case="lapse up")], policies=5)
    assert not wrong.ok


def test_the_tolerance_is_the_stated_one(term, results):
    actual = float(results["Base"][AMOUNT][DUE])
    assert actual > 0
    for offset, tolerance, ok in ((0.5, 0.51, True), (0.5, 0.49, False), (-0.5, 0.49, False)):
        found = check_product(term, figures=[figure(AMOUNT, DUE, actual + offset, tolerance)])
        assert found.ok is ok
    lower = figure(AMOUNT.lower(), DUE, actual, 0.01)
    assert check_product(term, figures=[lower]).ok  # a file written before the capitals
    (detail,) = [item.detail for item in found.findings if item.check == FIGURES]
    assert "1 of 1 figures differ" in detail and f"{AMOUNT} at step {DUE} of the book" in detail


def test_one_policy_can_have_a_figure(term):
    """Also one in the second block; the figures of all policies add up to the book's."""
    sides = projection.product_cases(term)["TERM"]
    numbers = sides[0].numbers(0, 1100)
    api.policy_contributions(term, output=term.parent / "each", measures=[AMOUNT], step=DUE)
    (path,) = (term.parent / "each").glob("*.parquet")
    each = pl.read_parquet(path)
    assert (each[AMOUNT] > 0).any()
    for row in (0, 1099):
        value = float(each[AMOUNT][row])
        good = figure(AMOUNT, DUE, value, policy=str(numbers[row]))
        assert check_product(term, figures=[good], policies=1).compared
        bad = replace(good, value=value + 1)
        assert f"policy {numbers[row]} is" in check_product(term, figures=[bad]).report()


def test_an_undefined_value_that_a_formula_uses_is_a_failure(tmp_path, monkeypatch):
    """The fault this check exists for: the run finishes, with lapses of zero."""
    from avk.products.credit_life.factory import CreditLifeFactory

    file = generate(tmp_path / "book", "CREDIT_LIFE", 20, 209)
    config = json.loads(file.read_text())
    lapse = {"Additive": 0.9, "Start_Month": 13, "End_Month": 24}
    file.write_text(json.dumps(config | {"Cases": [{"Name": "high", "Shocks": {"lapse": lapse}}]}))
    table = Path(config["Inputs"]["Replace"]["product_parameters"]["Path"])
    margin = pl.col("parameter") == "prudent_margin_lapse"
    pl.read_csv(table).with_columns(
        pl.when(margin).then(0.2).otherwise("value").alias("value")
    ).write_csv(table)
    monkeypatch.setattr(CreditLifeFactory, "decrement_issues", lambda *args: [])
    found = check_product(file)
    assert not found.ok
    assert outcomes(found)["Base", DEFINED] == "passed"
    assert outcomes(found)["high", DEFINED] == "failed"
    (detail,) = [f.detail for f in found.findings if (f.case, f.check) == ("high", DEFINED)]
    # The cause comes first, and no total shows it: the lapses read as zero.
    assert "The earliest: monthly_lapse@reserving: 20 policies, first at step 13" in detail
    assert "DECREMENTS_" not in detail
    # Undefined values agree with themselves: they are not also reported as a changed result.
    assert outcomes(found)["high", BATCHES] == outcomes(found)["high", ORDER] == "passed"


def test_every_product_of_a_run_is_checked_in_every_case(tmp_path):
    file = generate(tmp_path / "term", "TERM", 8, 209)
    config = json.loads(file.read_text()) | {"Cases": CASES}
    rider = json.loads(generate(tmp_path / "rider", "ACCIDENTAL_DEATH_RIDER", 8, 209).read_text())
    table = "policies_accidental_death"
    config["Products_to_run"].append("ACCIDENTAL_DEATH_RIDER")
    config["Inputs"]["Replace"][table] = rider["Inputs"]["Replace"][table]
    file.write_text(json.dumps(config))
    found = check_product(file)
    assert found.ok
    assert {(item.product, item.case) for item in found.findings if item.check == DEFINED} == {
        (product, case)
        for product in ("TERM", "ACCIDENTAL_DEATH_RIDER")
        for case in ("Base", "lapse up")
    }


def _replaced(monkeypatch, definition) -> None:
    factory = type("Company", (TermFactory,), {"definition_class": definition})
    registry = ProductRegistry()
    registry.register(factory())
    monkeypatch.setattr(ProductRegistry, "default", lambda: registry)


def test_a_policy_figure_is_the_value_written_for_the_policy(tmp_path, monkeypatch):
    """Not the quotient of its amounts, which a fault in the column would not change."""

    class Broken(Term):
        @override
        def net_reserve_pp(self, t):
            return 777.0

    _replaced(monkeypatch, Broken)
    file = generate(tmp_path / "book", "TERM", 3, 209)
    for value, ok in ((777.0, True), (0.0, False)):
        found = check_product(file, figures=[figure(RATIO, 0, value, policy="DEMO0")])
        assert found.ok is ok, found.report()


def test_a_total_beyond_the_largest_number_is_a_failure(tmp_path, monkeypatch):
    class Huge(Term):
        @override
        def commissions(self, t):
            return 1e308

    _replaced(monkeypatch, Huge)
    found = check_product(generate(tmp_path / "book", "TERM", 1, 209))
    assert "totals are not a number" not in found.report()
    found = check_product(generate(tmp_path / "books", "TERM", 2, 209))
    assert outcomes(found)["Base", DEFINED] == "failed"
    assert "totals are not a number: CASHFLOWS_COMMISSIONS" in found.report()


@pytest.mark.parametrize(
    "amounts, outcome",
    [([30_000, 20_000, 40_000, 10_000], "failed"), ([10_000, 20_000, 30_000, 40_000], "passed")],
)
def test_totals_are_added_up_as_a_run_adds_them(tmp_path, monkeypatch, amounts, outcome):
    """Two policies are looked at together. Their subtotals would overflow in the other order."""

    class Extreme(Term):
        def extreme(self, t):
            return if_(
                self.policy.Sum_Assured < 20_000,
                -1e308,
                if_(self.policy.Sum_Assured < 30_000, 0.0, 1e308),
            )

    class Company(TermFactory):
        definition_class = Extreme

        def output_schema(self, run_type):
            schema = super().output_schema(run_type)
            return replace(schema, entries=(*schema.entries, ("Extreme", "extreme", "reserving")))

    registry = ProductRegistry()
    registry.register(Company())
    monkeypatch.setattr(ProductRegistry, "default", lambda: registry)
    file = generate(tmp_path / "book", "TERM", 4, 209)
    table = Path(json.loads(file.read_text())["Inputs"]["Replace"]["policies_term"]["Path"])
    frame = pl.read_csv(table, infer_schema_length=None)
    frame.with_columns(pl.Series("Sum Assured", amounts)).write_csv(table)
    (side,) = projection.product_cases(file)["TERM"]
    pair = len(side.kernel.columns) * side.months * 8 * 2
    monkeypatch.setattr(checks, "GRID_BYTES", pair)
    found = check_product(file)
    assert outcomes(found)["Base", DEFINED] == outcome, found.report()


@pytest.mark.parametrize(
    "change", [{"step": -1}, {"tolerance": math.inf}, {"tolerance": -1.0}, {"value": math.nan}]
)
def test_a_figure_made_in_python_follows_the_same_rules(change):
    with pytest.raises(InputError, match="row 2"):
        replace(figure(AMOUNT, DUE, 1.0), **change)


@pytest.mark.parametrize("product", ["UNIT_LINKED", "NONPAR_SAVINGS", "DISABILITY_RIDER"])
def test_a_ratio_that_nothing_uses_may_be_undefined(product, tmp_path):
    """A reserve per policy has no value once no lives are left. That is not a fault."""
    found = check_product(generate(tmp_path / "book", product, 12, 209))
    assert found.ok, found.report()


def test_a_result_that_depends_on_the_batch_or_the_order_is_a_failure(term, monkeypatch):
    original = projection.project

    def by_batch(kernel, inputs, request, **more):
        found = original(kernel, inputs, request, **more)
        if request.batch_size is not None and found.grids is not None:
            found.grids[0, 0, 0, 1] = np.nextafter(found.grids[0, 0, 0, 1], np.inf)
        return found

    def by_place(kernel, inputs, request, **more):
        found = original(kernel, inputs, request, **more)
        if found.grids is not None:
            found.grids[0, 0, 0, 1] = np.nextafter(found.grids[0, 0, 0, 1], np.inf)
        return found

    for fault, failed in ((by_batch, BATCHES), (by_place, ORDER)):
        monkeypatch.setattr(projection, "project", fault)
        found = outcomes(check_product(term, policies=10))
        assert {check for (case, check), told in found.items() if told == "failed"} == {failed}


@pytest.mark.parametrize(
    "text,told",
    [
        ("Column,Step,Value\nA,1,2\n", "no column Tolerance"),
        ("Column,Step,Value,Tolerance,Note\nA,1,2,0,x\n", "unknown column Note"),
        ("Column,Step,Value,Tolerance\n", "has no figures"),
        ("Column,Step,Value,Tolerance\n,1,2,0\n", "row 2: Column is empty"),
        ("Column,Step,Value,Tolerance\nA,1,2,0\nA,1.5,2,0\n", "row 3: Step '1.5'"),
        ("Column,Step,Value,Tolerance\nA,-1,2,0\n", "row 2: Step '-1'"),
        ("Column,Step,Value,Tolerance\nA,1,nan,0\n", "row 2: Value 'nan'"),
        ("Column,Step,Value,Tolerance\nA,1,2,\n", "row 2: Tolerance ''"),
        ("Column,Step,Value,Tolerance\nA,1,2,-1\n", "row 2: Tolerance is below 0"),
    ],
)
def test_a_figures_file_with_a_fault_is_refused(text, told, tmp_path):
    (tmp_path / "f.csv").write_text(text)
    with pytest.raises(InputError, match=re.escape(told)):
        load_figures(tmp_path / "f.csv")


def test_a_figure_without_a_place_is_refused(term):
    good = figure(AMOUNT, 1, 1.0)
    for change, told in (
        ({"column": "CASHFLOWS_PREMIUM_RESERVING"}, "did you mean"),
        ({"step": 372}, "the last step of this run is 371"),
        ({"case": "lapse down"}, "no case 'lapse down'"),
        ({"product": "UNIT_LINKED"}, "no product UNIT_LINKED"),
        ({"policy": "nobody"}, "no policy nobody"),
    ):
        with pytest.raises(InputError, match=told):
            check_product(term, figures=[replace(good, **change)], policies=1)
    with pytest.raises(ConfigError, match="at least one policy"):
        check_product(term, policies=0)


def test_the_command_and_its_exit_codes(term, results, tmp_path, capsys):
    value = float(results["Base"][AMOUNT][DUE])
    file = tmp_path / "figures.csv"
    file.write_text(f"Column,Step,Value,Tolerance\n{AMOUNT},{DUE},{value!r},0.01\n")
    words = ["check-product", str(term), "--figures", str(file), "--policies", "5"]
    assert cli.main(words) == 0
    assert capsys.readouterr().out.startswith("Passed, and compared with independent figures.")
    file.write_text(f"Column,Step,Value,Tolerance\n{AMOUNT},{DUE},{value + 1!r},0.01\n")
    out = tmp_path / "check.json"
    assert cli.main([*words, "--json", "--out", str(out)]) == 1
    told = json.loads(out.read_text(encoding="utf-8"))
    assert told["ok"] is False and told["compared_with_figures"] is True
    assert cli.main([*words, "--out", str(out)]) != 0
    assert "already exists" in capsys.readouterr().err


def test_the_guide_works_as_written(tmp_path, monkeypatch, capsys):
    """Its commands and its figures file, on the demo book it names."""
    text = GUIDE.read_text(encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    figures = text.split('title="figures.csv"\n')[1].split("```")[0]
    Path("figures.csv").write_text(figures)
    commands = [line for line in text.splitlines() if line.startswith("avk ")]
    assert len(commands) == 2
    for line in commands:
        assert cli.main(line.split()[1:]) == 0, line
    shown = text.split("```text\n")[1].split("```")[0].splitlines()
    printed = capsys.readouterr().out
    for line in shown:
        assert re.sub(r"kernel \S+", "", line) in re.sub(r"kernel \S+", "", printed), line
    shutil.rmtree(tmp_path, ignore_errors=True)
