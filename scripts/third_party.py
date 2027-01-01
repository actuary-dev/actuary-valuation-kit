"""Write the licences of the fonts and libraries inside the built screens.

    npm ci --omit=dev --ignore-scripts      (in studio/ and in agentic/web/)
    python scripts/third_party.py           (writes THIRD_PARTY_LICENSES.txt of each package)

Run it again after a change of a package-lock.json: a test compares the lists.
"""

import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCREENS = {  # the front end, and the file that goes into the Python package holding its build
    "studio": "THIRD_PARTY_LICENSES.txt",
    "agentic/web": "agentic/THIRD_PARTY_LICENSES.txt",
}
OPENING = """Licences of the fonts and libraries in the browser screens

The built screens of this package contain the work of others, listed here with their licences.
Everything else in this package is under the Apache License 2.0: see LICENSE.
"""


def libraries(screen: str) -> dict[str, dict[str, Any]]:
    """The packages that can be in the build, by folder: everything that is not for development."""
    lock = json.loads((ROOT / screen / "package-lock.json").read_text(encoding="utf-8"))
    return {path: of for path, of in lock["packages"].items() if path and not of.get("dev")}


def title(path: str, package: dict[str, Any]) -> str:
    return f"{path.rpartition('node_modules/')[2]} {package['version']} ({package['license']})"


def listed(text: str) -> set[str]:
    return set(re.findall(r"^\* (.+)$", text, flags=re.M))


def notices(screen: str) -> str:
    """Each licence text once, under the packages that carry it."""
    texts: dict[str, list[str]] = {}
    for path, package in libraries(screen).items():
        found = sorted(
            file
            for file in (ROOT / screen / path).glob("*")
            if re.match(r"(licen[cs]e|copying|notice)", file.name, flags=re.I) and file.is_file()
        )
        if not found:
            about = json.loads((ROOT / screen / path / "package.json").read_text(encoding="utf-8"))
            author = about.get("author") or about.get("repository") or ""
            name = author.get("name") or author.get("url") if isinstance(author, dict) else author
            name = re.sub(r" *<[^>]*>", "", name)
            said = f"No licence file is in the package. Its author is {name}."
            texts.setdefault(said, []).append(title(path, package))
        for file in found:
            lines = file.read_text(encoding="utf-8").strip().splitlines()
            texts.setdefault("\n".join(line.rstrip() for line in lines), []).append(
                title(path, package)
            )
    parts = [OPENING]
    for text, names in sorted(texts.items(), key=lambda item: sorted(item[1])):
        parts.append("\n".join(f"* {name}" for name in sorted(set(names))) + f"\n\n{text}\n")
    return ("\n" + "-" * 80 + "\n").join(parts)


if __name__ == "__main__":
    for screen, file in SCREENS.items():
        (ROOT / file).write_text(notices(screen), encoding="utf-8", newline="\n")
        print(file)
