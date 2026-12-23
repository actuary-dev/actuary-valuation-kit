"""Write the tables of `docs/reference-cases.md` from `coverage.json`.

Run from the project root: `python tests/reference_cases/render.py`
"""

import json
from pathlib import Path

HERE = Path(__file__).parent
ROOT = HERE.parent.parent
DOCUMENT = ROOT / "docs" / "reference-cases.md"
START, END = "<!-- cases: start -->", "<!-- cases: end -->"


def entries() -> list[dict[str, object]]:
    return json.loads((HERE / "coverage.json").read_text(encoding="utf-8"))


def tables(rows: list[dict[str, object]]) -> str:
    lines: list[str] = []
    for product in dict.fromkeys(str(row["product"]) for row in rows):
        own = [row for row in rows if row["product"] == product]
        proven = [row for row in own if row["evidence"] != "open"]
        lines += [
            f"### {product}",
            "",
            f"{len(proven)} of {len(own)} proven, {len(own) - len(proven)} open.",
            "",
            "| Option | Value or state | What it means | Evidence |",
            "| --- | --- | --- | --- |",
        ]
        for row in own:
            what = str(row["what"]) + (f" {row['note']}" if "note" in row else "")
            lines.append(f"| {row['dimension']} | {row['value']} | {what} | {row['evidence']} |")
        lines.append("")
    return "\n".join(lines)


def document(text: str, rows: list[dict[str, object]]) -> str:
    before, rest = text.split(START)
    return f"{before}{START}\n\n{tables(rows)}\n{END}{rest.split(END)[1]}"


if __name__ == "__main__":
    text = document(DOCUMENT.read_text(encoding="utf-8"), entries())
    DOCUMENT.write_text(text, encoding="utf-8", newline="\n")
