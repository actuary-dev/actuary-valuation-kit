"""The forms on GitHub. It hides a form with a mistake in it without a word to the visitor."""

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
FORMS = sorted((ROOT / ".github" / "ISSUE_TEMPLATE").glob("*.yml"))
KINDS = {"markdown", "textarea", "input", "dropdown", "checkboxes"}


@pytest.mark.parametrize("path", [f for f in FORMS if f.name != "config.yml"], ids=lambda f: f.stem)
def test_a_form_follows_githubs_rules_and_warns_about_real_data(path: Path) -> None:
    form = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert form["name"] and form["description"] and form["labels"]
    asked = [item for item in form["body"] if item["type"] != "markdown"]
    assert asked and {item["type"] for item in form["body"]} <= KINDS
    ids = [item["id"] for item in asked]
    assert len(set(ids)) == len(ids) and all(re.fullmatch(r"[\w-]+", name) for name in ids)
    assert all(item["attributes"]["label"] for item in asked)
    first = form["body"][0]
    assert first["type"] == "markdown" and "public" in first["attributes"]["value"]


def test_the_pages_name_forms_that_exist() -> None:
    names = {form.name for form in FORMS}
    for page in (ROOT / "CONTRIBUTING.md", *(ROOT / "docs").glob("*.md")):
        for name in re.findall(r"[?&]template=([\w.-]+)", page.read_text(encoding="utf-8")):
            assert name in names, f"{page.name}: {name}"
