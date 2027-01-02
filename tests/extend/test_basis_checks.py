"""The two proofs written with a described basis: they agree with each other, and the engine
agrees with them."""

import csv
import json
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from avk.cli import main
from avk.extend.basis_checks import HAND, write_basis_checks
from avk.extend.checks import check_package
from avk.extend.child import rows_of
from avk.extend.code_rules import breaches
from avk.extend.create import new_package
from avk.extend.held import results_that_move
from avk.extend.second_basis import Policy, ceded
from avk.runtime.errors import ConfigError

GROSS = 'name = "Gross premium reserve"\nkey = "gpr"\nmethod = "gross premium"\n'
NET = 'name = "Net premium reserve"\nkey = "npr"\nmethod = "net premium"\n'
LEVEL = "[interest]\nrate = 0.03\n[mortality]\nmargin = 0.1\n"
MARGINS = "[mortality]\nmargin = 0.2\n[lapse]\nmargin = -0.2\n[expenses]\nmargin = 0.1\n"
CASES = {
    "term-gross": ("TERM", GROSS + '[interest]\ncurve = "vroi"\nmargin = -0.005\n' + MARGINS),
    "term-net": ("TERM", NET + LEVEL + "[zillmer]\nrate = 0.02\n"),
    "savings-gross": (
        "NONPAR_SAVINGS",
        GROSS + 'floor = "surrender value"\n[interest]\ncurve = "roi"\n' + MARGINS,
    ),
    "term-gross-reinsured": (
        "TERM",
        GROSS + "reinsurance = true\ncapital = true\nheld = true\n" + LEVEL + "[lapse]\n",
    ),
    "term-net-reinsured": ("TERM", NET + "reinsurance = true\ncapital = true\n" + LEVEL),
    "savings-capital": (
        "NONPAR_SAVINGS",
        GROSS + 'capital = true\nheld = true\nfloor = "surrender value"\n' + LEVEL,
    ),
    "annuity": (
        "IMMEDIATE_ANNUITY",
        GROSS + '[interest]\ncurve = "vroi"\nmargin = -0.005\n[mortality]\nmargin = -0.2\n'
        "[expenses]\nmargin = 0.1\ninflation = 0.03\n",
    ),
    "annuity-level": ("IMMEDIATE_ANNUITY", GROSS + LEVEL + "[expenses]\ninclude = false\n"),
    "savings-net": ("NONPAR_SAVINGS", NET + 'floor = "surrender value"\nheld = true\n' + LEVEL),
}


def described(tmp_path: Path, name: str, base: str, text: str) -> Path:
    (tmp_path / "basis.toml").write_text(text, encoding="utf-8")
    return new_package(tmp_path, name, base, basis=tmp_path / "basis.toml")


@pytest.mark.parametrize("name", CASES)
def test_the_second_calculation_gives_the_hand_figure(name: str, tmp_path: Path) -> None:
    folder = described(tmp_path, name, *CASES[name])
    write_basis_checks(folder)
    source = (folder / "checks" / "independent.py").read_bytes()
    assert not breaches("checks/independent.py", source, "independent")
    space: dict[str, object] = {"__name__": "independent"}
    exec(compile(source, "independent", "exec"), space)  # noqa: S102
    run = json.loads((folder / "example" / "run.json").read_text(encoding="utf-8"))
    places = run["Inputs"]["Replace"]
    tables = {key: rows_of(folder / "example" / at["Path"]) for key, at in places.items()}
    policies = tables.pop(next(key for key in tables if key.startswith("policies")))
    found = {
        (row["Policy"], row["Column"], row["Step"]): row["Value"]
        for row in space["calculate"](policies, tables, run)  # type: ignore[operator]
    }
    with (folder / "checks" / "hand.csv").open(encoding="utf-8") as file:
        by_hand = list(csv.DictReader(file))
    told = (folder / "checks" / "hand.md").read_text(encoding="utf-8")
    text = CASES[name][1]
    assert len(by_hand) == 1 + ("reinsurance" in text) + ("capital" in text)
    for hand in by_hand:
        second = found[HAND, hand["Column"], int(hand["Step"])]
        assert second == pytest.approx(float(hand["Value"]), abs=1e-6) and second > 0
        assert f"**{second:.4f}**" in told


def test_an_added_basis_cedes_the_share_that_the_product_names() -> None:
    """By hand: a cover of 100,000 and a retention of 60,000 leave 40,000, of which 0.75 is
    30,000. A reserve of 2,000 at the end of last month leaves 38,000, of which 0.75 is 28,500."""
    rule = {
        "Reinsurance Retention Limit abs": 60_000.0,
        "Reinsurance Retention Limit proportion": 0.75,
    }
    policy = cast(Policy, SimpleNamespace(savings=False, amount=100_000.0, settings=rule))
    assert ceded(policy, [0.0, 2_000.0], 1) == 30_000
    assert ceded(policy, [0.0, 2_000.0], 2) == 28_500


@pytest.mark.slow
@pytest.mark.parametrize("name", CASES)
def test_the_engine_agrees_with_both(name: str, tmp_path: Path) -> None:
    folder = described(tmp_path, name, *CASES[name])
    write_basis_checks(folder)
    report = check_package(folder, compare=True)
    assert report.proven, report.checks
    base, text = CASES[name]
    moved = {item["column"] for item in report.changed}
    assert moved == (set(results_that_move(base)) if "held = true" in text else set())


def test_a_product_without_reinsurance_refuses_it(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="has no reinsurance"):
        described(tmp_path, "own", "NONPAR_SAVINGS", GROSS + "reinsurance = true\n" + LEVEL)


@pytest.mark.parametrize(
    ("text", "told"),
    [
        (NET + LEVEL, "one premium is already paid"),
        (GROSS + "held = true\n" + LEVEL, "no other result"),
        (GROSS + "capital = true\n" + LEVEL, "no required capital"),
        (GROSS + LEVEL + "[lapse]\nmargin = 0.1\n", "no lapses"),
        (GROSS + '[interest]\ncurve = "roi"\n', "vroi"),
    ],
)
def test_an_annuity_refuses_what_it_cannot_carry(text: str, told: str, tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=told):
        described(tmp_path, "own", "IMMEDIATE_ANNUITY", text)


def test_own_benefit_formulas_need_own_checks(tmp_path: Path) -> None:
    text = GROSS + LEVEL + '[benefits]\ndeath = "self.policy.Sum_Assured * 2"\n'
    with pytest.raises(ConfigError, match="its own checks"):
        write_basis_checks(described(tmp_path, "own", "TERM", text))


@pytest.mark.parametrize("own", [False, True])
def test_the_command_writes_both_proofs(own: bool, tmp_path: Path, capsys) -> None:
    file = tmp_path / "basis.toml"
    benefits = '[benefits]\ndeath = "self.policy.Sum_Assured"\n' if own else ""
    file.write_text(GROSS + LEVEL + "[lapse]\n" + benefits, encoding="utf-8")
    command = ["extend", "new", "mine", "--from", "TERM", "--basis", str(file)]
    command += ["--workspace", str(tmp_path)]
    assert main(command) != 0  # nothing says how fast expenses rise
    assert "Write inflation under [expenses]" in capsys.readouterr().err
    with file.open("a", encoding="utf-8") as text:
        text.write("[expenses]\ninflation = 0.025\n")
    assert main(command) == 0
    told = capsys.readouterr().out
    checks = tmp_path / "extensions" / "mine" / "checks"
    assert all((checks / name).is_file() for name in ("hand.csv", "independent.py")) != own
    assert ("avk extend test mine" in told) != own
    assert ("needs its own checks" in told) == own
