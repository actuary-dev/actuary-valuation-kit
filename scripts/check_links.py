"""Check the links between the project's Markdown files: `python scripts/check_links.py`.

Every relative link must name a file in the repository and, after a "#", a heading in it. Web
addresses are not opened.
"""

import re
import subprocess
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r"\]\(<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\)|(?:src|href)=\"([^\"]+)\"")


def prose(text: str) -> str:
    return re.sub(r"^(```|~~~).*?^\1", "", text, flags=re.S | re.M)


def anchors(text: str) -> set[str]:
    """The addresses that GitHub gives to the headings of a page."""
    found: set[str] = set(re.findall(r"<a (?:id|name)=\"([^\"]+)\"", text))
    for heading in re.findall(r"^#{1,6} +(.+?) *#*$", prose(text), flags=re.M):
        plain = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading).replace("`", "").replace("*", "")
        slug = re.sub(r"[^\w\- ]", "", plain.strip().lower()).replace(" ", "-")
        number = 0
        while (name := f"{slug}-{number}" if number else slug) in found:
            number += 1
        found.add(name)
    return found


def broken(root: Path, pages: list[Path]) -> list[str]:
    problems = []
    for page in pages:
        text = re.sub(r"`[^`\n]*`", "", prose(page.read_text(encoding="utf-8")))
        for link in (first or second for first, second in LINK.findall(text)):
            if re.match(r"[a-zA-Z][a-zA-Z+.-]*:|//", link):
                continue
            name, _, anchor = link.partition("#")
            target = (page.parent / unquote(name)).resolve() if name else page
            where = page.relative_to(root).as_posix()
            if not target.exists():
                problems.append(f"{where}: {link} (no such file)")
            elif anchor and target.suffix == ".md":
                if anchor not in anchors(target.read_text(encoding="utf-8")):
                    problems.append(f"{where}: {link} (no such heading)")
    return problems


def main() -> int:
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "*.md"],
        cwd=ROOT, check=True, capture_output=True, text=True, encoding="utf-8",
    ).stdout  # fmt: skip
    pages = [ROOT / name for name in sorted(set(listed.split("\0"))) if (ROOT / name).is_file()]
    problems = broken(ROOT, pages)
    print("\n".join([*problems, f"{len(pages)} pages, {len(problems)} broken links"]))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
