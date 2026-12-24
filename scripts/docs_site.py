"""MkDocs hooks: the menu from docs/index.md, and links that work both on GitHub and on the site."""

import re
from pathlib import Path
from typing import Any

DOCS = Path(__file__).resolve().parents[1] / "docs"
LINK = re.compile(r"(\]\()(?![a-z]+:)([^)#\s]+)((?:#[^)\s]*)?\))")
LISTED_CODE = re.compile(r"^( {2,4})```\w*\n(.*?)^\1```$", flags=re.S | re.M)
PAGE = re.compile(r"\]\((?!\.\./|[a-z]+:)([^)#\s]+\.md)\)")


def github_anchor(text: str, separator: str) -> str:
    return re.sub(r"[^\w\- ]", "", text.strip().lower()).replace(" ", separator)


def on_config(config: Any) -> Any:
    """Each section of docs/index.md is a menu; a page is listed once, under its own title."""
    config["mdx_configs"].setdefault("toc", {})["slugify"] = github_anchor
    seen = {"index.md"}
    menu: list[Any] = [{"Home": "index.md"}]
    for section in re.split(r"^## ", (DOCS / "index.md").read_text(encoding="utf-8"), flags=re.M):
        pages = [name for name in dict.fromkeys(PAGE.findall(section)) if name not in seen]
        seen.update(pages)
        if pages:
            title = section.split("\n", 1)[0]
            menu.append({title: pages} if not title.startswith("#") else pages[0])
    config["nav"] = menu
    return config


def on_page_markdown(markdown: str, *, page: Any, config: Any, **_: Any) -> str:
    """A link to a folder, or to a file outside docs/, opens it on GitHub. A code block in a list
    is indented instead of fenced, because MkDocs reads no fence there."""

    def on_github(match: re.Match[str]) -> str:
        target = (DOCS / page.file.src_uri).parent.joinpath(match[2]).resolve()
        if target.is_relative_to(DOCS) and not target.is_dir():
            return match[0]
        path = target.relative_to(DOCS.parent).as_posix()
        return f"{match[1]}{config['repo_url'].rstrip('/')}/blob/main/{path}{match[3]}"

    def indented(match: re.Match[str]) -> str:
        return "\n" + re.sub(f"^{match[1]}", " " * 8, match[2], flags=re.M)

    return LISTED_CODE.sub(indented, LINK.sub(on_github, markdown))
