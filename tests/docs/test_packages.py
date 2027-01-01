"""What a person meets on PyPI and inside the packages: pages, links and licences."""

import re
import tomllib

import pytest

from avk import start
from scripts import build_site, check_links, third_party

ROOT = check_links.ROOT
PACKAGES = {"actuary-valuation-kit": ROOT, "avk-agents": ROOT / "agentic"}


@pytest.mark.parametrize("name", PACKAGES)
def test_the_page_on_pypi_works_outside_the_repository(name):
    project = tomllib.loads((PACKAGES[name] / "pyproject.toml").read_text("utf-8"))["project"]
    page = (PACKAGES[name] / project["readme"]).read_text(encoding="utf-8")
    links = re.findall(r"\]\(([^)]+)\)", page) + list(project["urls"].values())
    assert links and all(link.startswith("https://") for link in links)
    for link in links:
        if link.startswith(build_site.GITHUB):
            path, _, anchor = link.removeprefix(build_site.GITHUB).partition("#")
            text = (ROOT / path).read_text(encoding="utf-8")
            assert not anchor or anchor in check_links.anchors(text), link
    # The same start command as in the repository, from PyPI instead of GitHub.
    assistant = " --with avk-agents" if name == "avk-agents" else ""
    command = start.INSTALL.replace(f" @ {start.SOURCE}", "").replace(" avk start", "")
    assert f"\n{command}{assistant} avk start\n" in page


@pytest.mark.parametrize("name", PACKAGES)
def test_a_package_carries_its_licences(name):
    project = tomllib.loads((PACKAGES[name] / "pyproject.toml").read_text("utf-8"))["project"]
    assert project["license-files"] == ["LICENSE", "THIRD_PARTY_LICENSES.txt"]
    licence = (PACKAGES[name] / "LICENSE").read_text(encoding="utf-8")
    assert licence == (ROOT / "LICENSE").read_text(encoding="utf-8")


@pytest.mark.parametrize("screen", third_party.SCREENS)
def test_every_library_in_the_screens_is_listed_with_its_licence(screen):
    text = (ROOT / third_party.SCREENS[screen]).read_text(encoding="utf-8")
    inside = {third_party.title(*item) for item in third_party.libraries(screen).items()}
    assert third_party.listed(text) == inside, "Run python scripts/third_party.py"
