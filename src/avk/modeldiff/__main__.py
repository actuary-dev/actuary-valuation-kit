"""Show what an extension model changed against its template."""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from avk.modeldiff.compare import compare_models
from avk.runtime.errors import AvkError, InputError


def add_comparison_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("template", help="Product code of the template, for example TERM")
    parser.add_argument("extension", help="Product code of the extension")
    parser.add_argument("--json", action="store_true", help="Write JSON instead of the report")
    parser.add_argument("--out", type=Path, help="Write to this new file instead of the screen")


def comparison_command(args: argparse.Namespace) -> int:
    """Exit 0 when the models were compared, whatever the differences."""
    found = compare_models(args.template, args.extension)
    text = found.json() if args.json else found.report()
    if args.out is None:
        encoding = sys.stdout.encoding or "utf-8"  # a console may not know every character
        print(text.encode(encoding, "backslashreplace").decode(encoding), end="")
        return 0
    try:
        with args.out.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
    except FileExistsError:
        raise InputError(f"{args.out.name} already exists. Choose a new name.") from None
    print(f"Comparison: {args.out}")
    return 0


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m avk.modeldiff", description=__doc__)
    add_comparison_arguments(parser)
    try:
        return comparison_command(parser.parse_args(arguments))
    except AvkError as error:
        print(f"avk: {type(error).__name__}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
