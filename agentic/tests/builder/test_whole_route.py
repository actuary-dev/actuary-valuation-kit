"""A build with the engine itself: a wrong product is found, corrected, proven and enabled."""

from pathlib import Path

import pytest

from avk_agents.builder import engine
from avk_agents.builder.builds import BuildError, Builds
from avk_agents.builder.prompts import reference
from avk_agents.builder.shapes import Hand

from ..conftest import REPOSITORY
from .scripted import Scripted, code, second, spec

pytestmark = pytest.mark.engine
EXAMPLE = REPOSITORY / "docs" / "tutorials" / "extending" / "extensions" / "decreasing-term"
SOURCE = "src/avk_ext_decreasing_term/formulas.py"


def row(name: str, table: str, column: str = "value", **where: str) -> dict[str, object]:
    picked = [{"column": key.replace("_", " "), "value": value} for key, value in where.items()]
    return {"name": name, "meaning": name, "table": table, "where": picked, "column": column}


def parameter(name: str, key: str) -> dict[str, object]:
    return row(name, "product_parameters", parameter=key)


HAND = Hand.model_validate(
    {
        "inputs": [
            row("cover", "policies", "Sum Assured", Policy_Number="HAND"),
            row("premium", "policies", "Premium Amount", Policy_Number="HAND"),
            row("death", "mortality", age="44", field="male"),
            row("interest", "interest_rates", year="3", field="vroi"),
            row("fixed", "expenses_term", section="renewal", index="0", field="fixed_expenses"),
            row("share", "expenses_term", section="renewal", index="0", field="of_prem"),
            row("claiming", "expenses_term", section="renewal", index="0", field="claim_expenses"),
            parameter("prudence", "prudent_margin_mortality"),
            parameter("margin", "prudent_margin_expense"),
            parameter("inflation", "Inflation"),
        ],
        "steps": [
            {"name": name, "meaning": name, "formula": formula}
            for name, formula in (
                ("cover_now", "cover * 3 / 5"),
                ("last_cover", "cover / 5"),
                ("monthly", "1 - (1 - death * (1 + prudence)) ** (1 / 12)"),
                ("claims", "last_cover * monthly * (1 + claiming / 100)"),
                ("month_of_growth", "(1 + inflation) ** (35 / 12)"),
                ("costs", "(fixed + share * premium) / 12 * month_of_growth * (1 + margin)"),
                ("reserve", "claims / (1 + interest) ** (1 / 12) + costs"),
            )
        ],
        "figures": [
            {
                "name": "cover_now",
                "column": "CASHFLOWS_COVER_IN_FORCE_BE",
                "policy": "HAND",
                "step": 1,
            },
            {
                "name": "reserve",
                "column": "CASHFLOWS_GROSS_RESERVE_PP_RESERVING",
                "policy": "HAND",
                "step": 35,
            },
        ],
    }
)


@pytest.fixture(autouse=True)
def own_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AVK_EXTENSIONS_FILE", str(tmp_path / "enabled.json"))


def wrong_then_right() -> Scripted:
    """A model that first forgets one formula of the decreasing term example."""
    files = {
        path: (EXAMPLE / path).read_text(encoding="utf-8")
        for path in engine.editable(EXAMPLE)
        if path.startswith("src/") or path.endswith(("policies.csv", "interest_rates.csv"))
    }
    right = files[SOURCE]
    start = right.index("    @override\n    def claim_expenses")
    end = right.index("    @override\n    def coverage_units")
    return Scripted(
        spec(),
        code(files | {SOURCE: right[:start] + right[end:]}, projection_years=31),
        second((EXAMPLE / "checks" / "independent.py").read_text(encoding="utf-8"), HAND),
        code({SOURCE: right}, projection_years=31, note="Claim expenses follow the cover too."),
    )


def test_a_wrong_product_is_corrected_and_only_then_enabled(tmp_path: Path) -> None:
    model = wrong_then_right()
    builds = Builds(tmp_path, model=lambda: model)
    made = builds.start("A term policy whose cover falls each year.")
    builds.wait()
    shown = builds.shown(made)
    assert shown["status"] == "ready", (shown["detail"], shown["checks"])
    assert "GROSS_RESERVE_PP_RESERVING differs" in str(model.asked[3][1][-1])
    assert not shown["enabled"]
    builds.enable(made)
    assert builds.shown(made)["enabled"]
    path = builds.package(builds.state(made)) / SOURCE
    path.write_text(path.read_text(encoding="utf-8") + "\n# changed\n", encoding="utf-8")
    assert not builds.shown(made)["enabled"]
    with pytest.raises(BuildError, match="not been tested as it is now"):
        builds.enable(made)


@pytest.mark.parametrize("base", ["TERM", "NONPAR_SAVINGS"])
def test_the_calculation_given_to_the_second_author_is_right(base: str, tmp_path: Path) -> None:
    folder = engine.new_package(tmp_path, "same", base, policies=6)
    (folder / "checks").mkdir(exist_ok=True)
    (folder / "checks" / "independent.py").write_text(reference(f"{base}.txt"), encoding="utf-8")
    report = engine.check_package(folder, compare=True)
    [found] = [item for item in report.checks if item["name"] == engine.SECOND]
    assert found["status"] == "passed", found["detail"]
