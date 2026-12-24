"""Build and store the asymmetry books, and record their digests (plan section 14, dataset 3).

    uv run python scripts/build_asymmetry_books.py --home PATH            # build and check
    uv run python scripts/build_asymmetry_books.py --home PATH --record   # build and record

Each book is generated once into `<home>/asymmetry-books/<name>` with its official run(s); the
engine runs one run at a time under the engine lock (`AVK_AGENTS_ENGINE_LOCK`). Without
`--record`, a book that does not match the digests in `evals/datasets/asymmetry_books.yaml`
stops the build (gap G12: store, don't regenerate). With `--record`, the digests are written
into the dataset, keeping its leading comment block.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import yaml

from avk_agents.config import Settings
from avk_agents.evals.asymmetry import build_book
from avk_agents.evals.datasets import ASYMMETRY_BOOKS, asymmetry_books


class _Dumper(yaml.SafeDumper):
    """Lists of scalars (the labels) in flow style, as the dataset is written by hand."""


def _sequence(dumper: yaml.SafeDumper, data: list[Any]) -> yaml.Node:
    flow = all(isinstance(item, (str, int, float)) for item in data)
    return dumper.represent_sequence("tag:yaml.org,2002:seq", data, flow_style=flow)


_Dumper.add_representer(list, _sequence)


def record_digests(path: Path, digests: dict[str, dict[str, Any]]) -> None:
    """Write `digests` into each named book of the dataset, keeping the leading comments."""
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    header = []
    for line in lines:
        if not line.startswith("#"):
            break
        header.append(line)
    data = yaml.safe_load(text)
    for book in data["books"]:
        if book["name"] in digests:
            book["digests"] = digests[book["name"]]
    body = yaml.dump(data, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=100)
    path.write_text("".join(header) + body, encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--home", type=Path, default=None, help="the evaluation home")
    parser.add_argument("--dataset", type=Path, default=ASYMMETRY_BOOKS)
    parser.add_argument("--only", action="append", default=[], help="a book name")
    parser.add_argument("--record", action="store_true", help="record the books' digests")
    args = parser.parse_args(argv)
    books = asymmetry_books(args.dataset)
    settings = Settings.from_env(home=args.home).ensure()
    found: dict[str, dict[str, Any]] = {}
    for book in books.books:
        if args.only and book.name not in args.only:
            continue
        _, digests = build_book(settings, books, book, print, record=args.record)
        found[book.name] = digests.model_dump(mode="json")
    if args.record:
        record_digests(args.dataset, found)
        print(f"recorded the digests of {len(found)} books in {args.dataset}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
