"""Build the website: `python scripts/build_site.py`, then open dist/pages/index.html.

The front page comes from site/, the documentation from docs/ with MkDocs. In the repository the
front page links to files. Here each link goes to the built page, or to GitHub for a file outside
docs/. A link that leads nowhere stops the build. The workflow "Publish the website" runs this.
"""

import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "dist/pages"
GITHUB = "https://github.com/actuary-dev/actuary-valuation-kit/blob/main/"
MKDOCS = "mkdocs@1.6.1"


def published(html: str) -> str:
    """The front page with the links that it has on the web."""

    def target(match: re.Match[str]) -> str:
        path, mark, anchor = match[1].partition("#")
        if path.startswith("docs/"):
            path = re.sub(r"\.md$", ".html", path)
        else:
            path = GITHUB + path
        return f'href="{path}{mark}{anchor}"'

    return re.sub(r'href="\.\./([^"]+)"', target, html)


def fonts(css: str) -> tuple[str, list[str]]:
    """The style sheet with its fonts beside it, and the files to copy, relative to site/."""
    files = re.findall(r'url\("(\.\./[^"]+)"\)', css)
    for file in files:
        css = css.replace(file, "fonts/" + Path(file).name)
    return css, files


def broken(page: Path) -> list[str]:
    """Links and files of a built page that are not there. Web addresses are not opened."""
    problems = []
    for link in re.findall(r'(?:href|src)="([^"]+)"', page.read_text(encoding="utf-8")):
        parts = urlsplit(link)
        if parts.scheme:
            continue
        file = page.parent / unquote(parts.path) if parts.path else page
        if not file.is_file():
            problems.append(f"{link} (no such file)")
        elif parts.fragment and f'id="{parts.fragment}"' not in file.read_text(encoding="utf-8"):
            problems.append(f"{link} (no such heading)")
    return problems


def main() -> None:
    shutil.rmtree(OUT, ignore_errors=True)
    (OUT / "fonts").mkdir(parents=True)
    site = ROOT / "site"
    html = (site / "index.html").read_text(encoding="utf-8")
    (OUT / "index.html").write_text(published(html), encoding="utf-8")
    css, files = fonts((site / "site.css").read_text(encoding="utf-8"))
    (OUT / "site.css").write_text(css, encoding="utf-8")
    for file in files:
        shutil.copy(site / file, OUT / "fonts")
    command = ["uvx", MKDOCS, "build", "--strict", "--quiet", "--site-dir", str(OUT / "docs")]
    subprocess.run(command, cwd=ROOT, check=True)
    if problems := broken(OUT / "index.html"):
        raise SystemExit("\n".join(["The front page has broken links:", *problems]))
    print(f"Website built: {OUT / 'index.html'}")


if __name__ == "__main__":
    main()
