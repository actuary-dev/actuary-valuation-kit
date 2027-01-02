"""Check the local landing page against the launcher and the saved term cases."""

import argparse
import json
import re
from xml.etree import ElementTree

import polars as pl
import yaml

from avk import start
from scripts import build_site, check_links, generate_site

ROOT = check_links.ROOT
PAGE = ROOT / "site/index.html"
HTML = PAGE.read_text(encoding="utf-8")
DOC = ElementTree.fromstring(HTML.removeprefix("<!doctype html>"))
CASES = ROOT / "tests/saved/demo/10000/TERM/cases"


def test_site_links_and_local_assets():
    assert check_links.broken(ROOT, [PAGE]) == []
    ids = [node.attrib["id"] for node in DOC.iter() if "id" in node.attrib]
    assert len(ids) == len(set(ids))
    for node in DOC.iter():
        for name in ("href", "src"):
            href = node.get(name, "")
            assert not href.startswith("/") and ":" not in href
            if href.startswith("#"):
                assert href[1:] in ids
    css = (PAGE.parent / "site.css").read_text(encoding="utf-8")
    assert "@import" not in css and DOC.find(".//script") is None
    fonts = re.findall(r'url\("([^"]+)"\)', css)
    assert css.count("url(") == len(fonts)
    assert len(fonts) == 3
    for font in fonts:
        assert (PAGE.parent / font).is_file()


def test_published_page_leads_to_built_pages_or_to_github(tmp_path):
    page = tmp_path / "index.html"
    page.write_text(build_site.published(HTML), encoding="utf-8")
    html = page.read_text(encoding="utf-8")
    assert "../" not in html
    assert re.findall(r'"([^"]+\.md[^"]*)"', html) == [f"{build_site.GITHUB}CONTRIBUTING.md"]
    assert f'href="{build_site.GITHUB}LICENSE"' in html
    assert 'href="docs/getting-started.html#1-install-uv"' in html
    css, files = build_site.fonts((PAGE.parent / "site.css").read_text(encoding="utf-8"))
    assert "../" not in css and len(files) == 3

    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/getting-started.html").write_text('<h2 id="2-start-avk">', encoding="utf-8")
    problems = build_site.broken(page)
    assert "docs/getting-started.html#1-install-uv (no such heading)" in problems
    assert "docs/index.html (no such file)" in problems


def test_the_website_is_published_only_by_hand():
    workflow = yaml.safe_load((ROOT / ".github/workflows/pages.yml").read_text("utf-8"))
    assert workflow[True] == {"workflow_dispatch": None}  # YAML reads the key "on" as true
    assert "python scripts/build_site.py" in str(workflow["jobs"]["publish"]["steps"])


def test_first_reserve_uses_the_documented_commands():
    check, launch = DOC.findall(".//ol/li/textarea")
    assert check.text == "uvx --version"
    guide = (ROOT / "docs/getting-started.md").read_text(encoding="utf-8")
    assert check.text in guide and start.INSTALL in guide
    assert launch.text == f"{start.INSTALL} --policies 10000"
    parser = argparse.ArgumentParser()
    start.add_start_arguments(parser)
    args = parser.parse_args(launch.text.removeprefix(start.INSTALL).split())
    assert CASES.parts[-3:] == (str(args.policies), start.PRODUCT, "cases")
    assert len(DOC.findall(".//ol/li")) == 3
    valuation = pl.read_parquet(
        CASES.parent / "valuation/TERM_Base_aggregate_output.parquet",
        columns=["Projection_Step", "cashflows_be_reserves_BE"],
    )
    reserve = valuation.filter(pl.col("Projection_Step") == 1).item(0, "cashflows_be_reserves_BE")
    assert DOC.findtext(".//section[@id='start']//output") == f"INR {reserve:,.0f}"


def test_site_describes_the_term_case(policy_book, tmp_path):
    book = policy_book(tmp_path, start.PRODUCT)
    assert book.frame["Currency"].unique().to_list() == ["INR"]
    (case,) = json.loads((tmp_path / "cases.json").read_text(encoding="utf-8"))["Cases"]
    assert case["Name"] == "mortality increase"
    factor = case["Shocks"]["mortality"]["Multiplicative"]
    assert DOC.findtext(".//h1/em") == f"{factor - 1:.0%}?"
    assert DOC.findtext(".//figure//th[@class='higher']") == f"+{factor - 1:.0%}"


def test_site_curves_and_tables_match_the_saved_demo():
    assert generate_site.render(HTML) == HTML, "Run python scripts/generate_site.py"
    rows = DOC.findall(".//figure/table/tbody/tr")
    curves = DOC.findall(".//polyline")
    amounts = []
    for case, row, curve in zip(("Base", "mortality increase"), rows, curves, strict=True):
        (file,) = CASES.rglob(f"TERM_{case}_aggregate_output.parquet")
        table = pl.read_parquet(file, columns=["Projection_Step", "cashflows_be_reserves_BE"]).sort(
            "Projection_Step"
        )
        assert table["Projection_Step"].to_list() == list(range(372))
        values = table["cashflows_be_reserves_BE"].to_list()
        amounts.append(values)
        assert values.index(max(values[1:])) == 111
        assert [cell.text for cell in row.findall("td")] == [
            f"{values[1]:,.0f}",
            f"{values[111]:,.0f}",
        ]
        points = curve.attrib["points"].split()
        assert points == [
            f"{40 + i * 400 / 370:.2f},{176 - value / 100_000:.2f}"
            for i, value in enumerate(values[1:])
        ]
        peak = DOC.find(f".//circle[@class='{curve.attrib['class']}']")
        assert points[110] == f"{peak.get('cx')},{peak.get('cy')}"

    base, higher = amounts
    impact = pl.read_parquet(CASES / "cases_impact.parquet").filter(
        pl.col("Case") == "mortality increase"
    )
    assert DOC.findtext(".//figcaption/p/strong") == (
        f"{impact.item(0, 'cashflows_be_reserves_BE_change_pct'):.2f}%"
    )
    gaps = DOC.findall(".//table[@class='gaps']/tbody/tr")
    steps = [int(row.findtext("th")) for row in gaps]
    assert steps == [1, 60, 120, 180, 240, 300, 360]
    changes = [higher[i] - base[i] for i in steps]
    for row, change in zip(gaps, changes, strict=True):
        assert row.findall("td")[-1].text == f"{change:,.0f}"
        assert row.find("td/svg").attrib["width"] == f"{change / max(changes):.2%}"
