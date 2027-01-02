"""Finding, enabling and loading product packages, without compiling a kernel."""

import json
import sys

import polars as pl
import pytest

from avk.cli import main
from avk.extend import label
from avk.extend.checks import check_package, passed
from avk.extend.child import (
    AT_RISK,
    FAILED,
    FIGURES,
    HAND,
    NOT_CHECKED,
    PASSED,
    SECOND,
    _left_out,
    _second,
    check,
)
from avk.extend.create import BASES, for_product, new_package
from avk.extend.label import Label, Second, after_checks, comparison, last_report
from avk.extend.packages import disable, enable, find_packages, on_trial, read_package
from avk.products.registry import ProductRegistry
from avk.runs.compile import product_ir
from avk.runtime.errors import ConfigError


def formulas(folder):
    return folder / "src" / f"avk_ext_{folder.name.replace('-', '_')}" / "formulas.py"


def test_an_enabled_package_is_a_product_and_a_disabled_one_is_not(package):
    assert "PLAIN_TERM" not in ProductRegistry.default().codes()
    enable(read_package(package))
    factory = ProductRegistry.default().for_code("PLAIN_TERM")
    assert factory.definition().LABEL == "Plain term"
    assert "PLAIN_TERM" not in ProductRegistry.default(extensions=False).codes()
    assert disable(package)
    assert not disable(package)
    with pytest.raises(ConfigError, match="Unknown product code: PLAIN_TERM$"):
        ProductRegistry.default().for_code("PLAIN_TERM")


def test_code_changed_after_enabling_is_never_executed(package, tmp_path):
    enable(read_package(package))
    ProductRegistry.default().for_code("PLAIN_TERM")
    mark = tmp_path / "ran"
    with formulas(package).open("a") as stream:
        stream.write(f"open({str(mark)!r}, 'w').close()\n")
    registry = ProductRegistry.default()
    assert "TERM" in registry.codes()  # the other products still run
    with pytest.raises(ConfigError, match="changed after it was enabled.*avk extend enable"):
        registry.for_code("PLAIN_TERM")
    assert not mark.exists()


def test_a_revised_package_replaces_the_old_code_in_the_same_process(package):
    enable(read_package(package))
    old = ProductRegistry.default().for_code("PLAIN_TERM").definition()
    text = formulas(package).read_text().replace('LABEL = "Plain term"', 'LABEL = "Second"')
    formulas(package).write_text(text)
    enable(read_package(package))
    new = ProductRegistry.default().for_code("PLAIN_TERM").definition()
    assert (old.LABEL, new.LABEL) == ("Plain term", "Second")


def test_a_compiled_file_beside_the_code_is_not_used(package):
    cache = formulas(package).parent / "__pycache__"
    cache.mkdir()
    (cache / "formulas.cpython-313.pyc").write_bytes(b"not what was enabled")
    enable(read_package(package))
    assert ProductRegistry.default().for_code("PLAIN_TERM").code == "PLAIN_TERM"


def test_two_enabled_packages_may_not_share_a_name_or_code(package, tmp_path):
    enable(read_package(package))
    other = new_package(tmp_path / "other", "plain-term", "TERM", code="ANOTHER", policies=2)
    with pytest.raises(ConfigError, match="same name"):
        enable(read_package(other))
    third = new_package(tmp_path / "other", "third", "TERM", code="PLAIN_TERM", policies=2)
    with pytest.raises(ConfigError, match="same code"):
        enable(read_package(third))


def test_a_folder_that_is_gone_does_not_stop_other_products(package):
    enable(read_package(package))
    package.rename(package.with_name("moved"))
    registry = ProductRegistry.default()
    assert "TERM" in registry.codes()
    with pytest.raises(ConfigError, match="no pyproject.toml"):
        registry.for_code("PLAIN_TERM")


@pytest.mark.parametrize("base", BASES)
def test_every_offered_base_gives_a_package_that_reads_only_its_own_tables(base, tmp_path, trial):
    folder = new_package(tmp_path, "variant", base, policies=2)
    factory = trial(folder)
    settings = json.loads((folder / "example" / "run.json").read_text())
    tables = {item.logical_name for item in factory.assumption_spec().tables.values()}
    named = set(settings["Inputs"]["Replace"])
    own = {factory.policy_table, *factory.companion_tables, "product_parameters"}
    assert named <= tables | own
    assert settings["Products_to_run"] == ["VARIANT"]
    assert str(tmp_path) not in (folder / "example" / "run.json").read_text()


@pytest.mark.parametrize(
    ("change", "told"),
    [
        (("avk_ext_plain_term.factory:", "os:"), "must name a class in avk_ext_plain_term"),
        (('code = "PLAIN_TERM"', 'code = "plain"'), "code and base in capitals"),
        (("[project.entry-points", "[project.other"), "exactly one avk.products entry point"),
    ],
)
def test_a_wrong_declaration_is_told(package, change, told):
    path = package / "pyproject.toml"
    path.write_text(path.read_text().replace(*change))
    with pytest.raises(ConfigError, match=told):
        read_package(package)


@pytest.mark.parametrize("slug", ["../out", "Term", "a--b", "", "a/b", "1st"])
def test_a_package_name_stays_inside_the_workspace(slug, tmp_path):
    with pytest.raises(ConfigError, match="not a package name"):
        new_package(tmp_path, slug, "TERM")


def test_only_a_tested_package_can_be_enabled(package, tmp_path, capsys):
    where = ["plain-term", "--workspace", str(tmp_path)]
    assert main(["extend", "enable", *where]) == 1
    assert "Run avk extend test plain-term first" in capsys.readouterr().err
    held = read_package(package)
    (package / ".build").mkdir()
    report = package / ".build" / "report.json"
    report.write_text(json.dumps({"digest": held.digest, "proven": True}))
    assert main(["extend", "enable", *where]) == 0
    assert main(["extend", "list", "--workspace", str(tmp_path)]) == 0
    assert "plain-term: Plain term (PLAIN_TERM, from TERM): enabled" in capsys.readouterr().out
    formulas(package).write_text(formulas(package).read_text() + "\n")
    assert last_report(read_package(package)) is None
    assert main(["extend", "enable", *where]) == 1
    assert main(["extend", "disable", *where]) == 0


def test_a_second_calculation_is_the_persons_choice(package, tmp_path, capsys):
    """AVK's own checks are always needed. What others found goes on the label."""

    def reported(compared, **checks):
        names = {"own": "The product loads", "second": SECOND}
        (package / ".build").mkdir(exist_ok=True)
        held = read_package(package)
        found = [{"name": names[key], "status": was, "detail": "x"} for key, was in checks.items()]
        content = {"digest": held.digest, "compared": compared, "checks": found}
        (package / ".build" / "report.json").write_text(json.dumps(content))
        code = main(["extend", "enable", "plain-term", "--workspace", str(tmp_path)])
        return code, (label.of(held) or {}).get("headline"), capsys.readouterr()

    code, headline, told = reported(False, own=PASSED)
    assert (code, headline) == (0, "No second calculation")
    assert "Nobody has worked out the figures a second time." in told.out
    assert reported(True, own=PASSED, second=PASSED)[:2] == (0, "A second calculation agrees")
    code, headline, told = reported(True, own=PASSED, second=FAILED)
    assert (code, headline) == (0, "A second calculation differs")
    assert "The figures in checks/ differ from the product. x" in told.out
    code, headline, told = reported(True, own=FAILED, second=PASSED)
    assert (code, headline) == (1, "AVK's own checks found a fault")
    assert "The product loads: x" in told.err
    assert main(["extend", "list", "--workspace", str(tmp_path)]) == 0


def test_a_label_keeps_what_is_still_true_and_tells_the_latest_comparison(package):
    held = read_package(package)
    by = (Second("One AI", "agrees"), Second("Other AI", "differs", "The premium differs."))
    Label(held.digest, "2026-12-28T10:00:00+05:30", "Writer AI", by).write(package)
    loads, units = check("The product loads", PASSED, ""), check("Units", NOT_CHECKED, "Unknown.")

    after_checks(held, [loads, units]).write(package)  # avk extend check
    kept = label.read(package)
    assert (kept.writer, kept.second, kept.unchecked) == ("Writer AI", by, ("Units: Unknown.",))

    after_checks(held, [loads, check(SECOND, FAILED, "The reserve differs.")]).write(package)
    told = label.of(held)
    assert told["headline"] == "A second calculation differs"
    assert "The figures in checks/ differ from the product. The reserve differs." in told["lines"]
    after_checks(held, [loads, check(SECOND, PASSED, "")]).write(package)
    assert [item.by for item in label.read(package).second] == ["One AI", "Other AI", ""]

    formulas(package).write_text(formulas(package).read_text() + "\n")
    after_checks(read_package(package), [loads]).write(package)  # other formulas
    assert (label.read(package).writer, label.read(package).second) == ("Writer AI", ())


MORE_ON_DEATH = """
    @override
    def death_benefits(self, t):
        \"\"\"A twentieth more on each death.\"\"\"
        return 1.05 * self.policy.Sum_Assured * self.deaths(t) * (t > 0)
"""
MORE_AT_RISK = """
    @override
    def sum_assured(self, t):
        \"\"\"The amount paid on a death.\"\"\"
        return 1.05 * self.policy.Sum_Assured
"""
OTHER_DEATHS = """
    @override
    def mortality_rate(self, t):
        \"\"\"Another death rate.\"\"\"
        return 0.001
"""


@pytest.mark.parametrize(
    ("added", "told"),
    [
        (MORE_ON_DEATH, True),
        (MORE_ON_DEATH + MORE_AT_RISK, False),
        (OTHER_DEATHS, False),
    ],
)
def test_a_benefit_that_the_sum_at_risk_does_not_follow_is_named(added, told, package, trial):
    path = formulas(package)
    text = path.read_text(encoding="utf-8").replace(
        "from avk.products", "from avk.model.lang import override\nfrom avk.products", 1
    )
    path.write_text(text + added, encoding="utf-8")
    factory = trial(package)
    quantities = product_ir(factory.definition()).quantities
    own = {q.name for q in quantities if "avk_ext_plain_term" in q.source.file}
    left = _left_out(quantities, own, factory.output_schema("Valuation").entries)
    assert bool(left) is told
    if told:
        label = after_checks(read_package(package), [check(AT_RISK, NOT_CHECKED, left)])
        said = " ".join(label.lines())
        assert "CASHFLOWS_REINS_SUM_ASSURED_BE" in said
        assert "CASHFLOWS_GROSS_SAR_BE" in said
        assert "replace `sum_assured` as well" in said


@pytest.mark.parametrize(("changed", "told"), [("death_benefit", True), ("deaths_active", False)])
def test_a_participating_product_has_its_own_sum_at_risk(changed, told):
    factory = ProductRegistry.default(extensions=False).for_code("PARTICIPATING")
    quantities = product_ir(factory.definition()).quantities
    left = _left_out(quantities, {changed}, factory.output_schema("Valuation").entries)
    assert ("CASHFLOWS_SAR_IF_RESERVING" in left) is told
    assert ("replace `sa_on_death` as well" in left) is told


@pytest.mark.parametrize(
    ("checks", "outcome"),
    [
        ([], None),
        ([check(HAND, FAILED, "Add it.", True)], "open"),
        ([check(HAND, FAILED, "Add it.", True), check(SECOND, FAILED, "x")], "differs"),
        ([check(SECOND, FAILED, "It took too long.", True), check(FIGURES, PASSED, "")], "open"),
        ([check(SECOND, PASSED, ""), check(FIGURES, FAILED, "1 of 2 figures differ")], "open"),
        ([check(SECOND, NOT_CHECKED, ""), check("What changed from TERM", PASSED, "")], "open"),
        ([check(SECOND, NOT_CHECKED, ""), check(FIGURES, PASSED, "")], "agrees"),
    ],
)
def test_only_a_figure_that_can_be_used_can_differ_or_agree(checks, outcome):
    found = comparison(checks)
    assert (found.outcome if found else None) == outcome


def test_checks_that_stopped_early_prove_nothing(package):
    """Whatever stopped them, and although the checks until then passed."""

    def broken(item):
        raise OSError("the disk is full")

    (package / "checks" / "hand.csv").write_text("Column,Step,Value,Tolerance\n")
    with pytest.raises(OSError, match="disk is full"):
        check_package(package, compare=True, told=broken)
    with pytest.raises(ConfigError, match="did not pass AVK's own checks"):
        passed(read_package(package))

    config = package / "example" / "run.json"
    settings = json.loads(config.read_text(encoding="utf-8"))
    settings["Inputs"]["Replace"] = {}
    config.write_text(json.dumps(settings), encoding="utf-8")
    with pytest.raises(ConfigError, match="names no table"):
        check_package(package, compare=True)
    with pytest.raises(ConfigError, match="did not pass AVK's own checks"):
        passed(read_package(package))
    report = last_report(read_package(package))
    assert report["checks"][-1]["status"] == FAILED
    assert "names no table" in report["checks"][-1]["detail"]


def test_without_the_base_product_the_second_calculation_is_needed():
    """Else nothing would show that a result of the base product moved."""
    assert _second(None, None, [], "x", compared=False)["status"] == FAILED
    assert _second(None, "It took too long.", [], "x")["fault"]
    run = pl.DataFrame({"Policy_Number": ["1"], "Projection_Step": [0], "PREMIUM_BE": [5.0]})
    for policy, column, value, unusable in (
        ("1", "OTHER_BE", 5.0, True),
        ("9", "PREMIUM_BE", 5.0, True),
        ("1", "PREMIUM_BE", 6.0, False),
    ):
        found = _second(run, [[policy, column, 0, value]], [], "x")
        assert (found["status"], "fault" in found) == (FAILED, unusable)
    assert _second(None, None, [], "x", compared=True)["status"] != FAILED


def test_a_broken_package_is_listed_with_its_reason(package, tmp_path):
    (package / "pyproject.toml").write_text("not toml")
    ((slug, told),) = find_packages(tmp_path)
    assert slug == "plain-term"
    assert "Cannot read" in told


def test_a_trial_leaves_nothing_behind(package):
    with on_trial(read_package(package)) as factory:
        assert ProductRegistry.default().for_code("PLAIN_TERM") is factory
        assert "avk_ext_plain_term.factory" in sys.modules
    assert "PLAIN_TERM" not in ProductRegistry.default().codes()
    assert not [name for name in sys.modules if name.startswith("avk_ext_plain_term")]


def test_the_starting_product_runs_on_the_same_policies_under_its_own_name(tmp_path):
    folder = new_package(tmp_path, "variant", "UNIT_LINKED", policies=2)
    example = folder / "example"
    settings = json.loads((example / "run.json").read_text())
    usual = for_product(settings, example, "UNIT_LINKED", example)
    assert usual["Products_to_run"] == ["UNIT_LINKED"]
    replaced = usual["Inputs"]["Replace"]
    changed = {name for name in replaced if replaced[name] != settings["Inputs"]["Replace"][name]}
    assert "policies_ul" in changed and "mortality" not in changed
    for name in changed:
        mine = pl.read_csv(example / settings["Inputs"]["Replace"][name]["Path"])
        theirs = pl.read_csv(example / replaced[name]["Path"])
        assert set(mine["Product Code"]) == {"VARIANT"}
        assert set(theirs["Product Code"]) == {"UNIT_LINKED"}
        assert mine.drop("Product Code").equals(theirs.drop("Product Code"))
