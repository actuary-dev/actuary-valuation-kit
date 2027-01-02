"""The figures in the pages for a first session are those of the demo that `avk start` opens."""

import json

import polars as pl
import pytest

from avk import start
from avk.api import generate_demo, run
from scripts.check_links import ROOT


@pytest.fixture(scope="module")
def demo(tmp_path_factory: pytest.TempPathFactory) -> dict[str, dict[str, float]]:
    folder = tmp_path_factory.mktemp("first-session")
    config = generate_demo(folder, start.PRODUCT, 1000)
    settings = json.loads((folder / "cases.json").read_text(encoding="utf-8"))
    settings["Cases"] = [
        {"Name": name, "Shocks": {"mortality": {"Multiplicative": factor}}}
        for name, factor in (("plus 10", 1.1), ("plus 15", 1.15))
    ]
    config.write_text(json.dumps(settings), encoding="utf-8")
    run(config, output=folder / "out")
    table = pl.read_csv(folder / "out/cases_impact.csv")
    return {row["Case"]: row for row in table.iter_rows(named=True)}


def text(page: str) -> str:
    return " ".join((ROOT / page).read_text(encoding="utf-8").split())


def test_the_ten_minutes_page_shows_the_figures_on_the_screen(demo) -> None:
    page = text("docs/tutorials/ten-minutes.md")
    base, more, most = (demo[case]["MCEV_BEL_BE"] for case in ("Base", "plus 10", "plus 15"))
    assert page.count(f"{base / 1e6:.2f}m") == 2
    assert f"With Mortality increase ({(base - most) / 1e3:.1f}k)" in page
    fall = f"fell by INR {base - more:,.0f} ({(base - more) / base:.1%})"
    assert f"{fall}, from {base:,.0f} to {more:,.0f}." in page


def test_getting_started_shows_the_reserve_on_the_screen(demo) -> None:
    assert f"**{demo['Base']['CASHFLOWS_BE_RESERVES_BE']:,.2f}**" in text("docs/getting-started.md")
