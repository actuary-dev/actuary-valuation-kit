"""Refresh the figures in site/index.html with python scripts/generate_site.py."""

from pathlib import Path

import polars as pl

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "site/index.html"
CASES = ROOT / "tests/saved/demo/10000/TERM/cases"
RESERVE = "cashflows_be_reserves_BE"


def render(page: str) -> str:
    curves, amounts, series = [], [], []
    for case, label, style in [
        ("Base", "Base", "base"),
        ("mortality increase", "+15%", "higher"),
    ]:
        folder = CASES if case == "Base" else CASES / case
        table = pl.read_parquet(
            folder / f"TERM_{case}_aggregate_output.parquet", columns=["Projection_Step", RESERVE]
        )
        values = dict(table.filter(pl.col("Projection_Step") >= 1).sort("Projection_Step").rows())
        series.append(values)
        # Plot step 1 at x=40, step 371 at x=440 and one million at ten SVG units.
        points = {
            step: (f"{40 + (step - 1) * 400 / 370:.2f}", f"{176 - value / 100_000:.2f}")
            for step, value in values.items()
        }
        line = " ".join(f"{x},{y}" for x, y in points.values())
        x, y = points[111]
        curves.append(f'<polyline class="{style}" points="{line}"/>')
        curves.append(f'<circle class="{style}" cx="{x}" cy="{y}" r="4"/>')
        amounts.append(
            f'<tr><th scope="row" class="{style}">{label}</th>'
            f"<td>{values[1]:,.0f}</td><td>{values[111]:,.0f}</td></tr>"
        )

    base, higher = series
    changes = {step: higher[step] - base[step] for step in (1, 60, 120, 180, 240, 300, 360)}
    largest = max(changes.values())
    gaps = [
        f'<tr><th scope="row">{step}</th><td aria-hidden="true">'
        f'<svg width="{value / largest:.2%}" height="12"><rect width="100%" height="12"/></svg>'
        f"</td><td>{value:,.0f}</td></tr>"
        for step, value in changes.items()
    ]
    impact = f"<p>At step 1 the reserve rises by <strong>{changes[1] / base[1]:.2%}</strong>.</p>"
    target = (
        '<output aria-label="Step 1 reserve rounded to the nearest rupee">'
        f"INR {base[1]:,.0f}</output>"
    )
    sections = {
        "impact": [impact],
        "curves": curves,
        "amounts": amounts,
        "gaps": gaps,
        "target": [target],
    }
    for name, lines in sections.items():
        start, end = f"<!-- {name} -->", f"<!-- /{name} -->"
        before, rest = page.split(start)
        _, after = rest.split(end)
        indent = before.split("\n")[-1]
        page = before + ("\n" + indent).join([start, *lines, end]) + after
    return page


if __name__ == "__main__":
    PAGE.write_text(render(PAGE.read_text(encoding="utf-8")), encoding="utf-8")
