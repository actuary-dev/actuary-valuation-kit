"""The `avk check-product` command."""

import argparse
import sys
from pathlib import Path

from avk.conformance.checks import check_product
from avk.runtime.errors import InputError


def add_product_check_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("config", type=Path, help="Valuation run file")
    parser.add_argument("--figures", type=Path, help="CSV of figures calculated independently")
    parser.add_argument(
        "--policies", type=int, default=200, help="Policies to look at one by one (default: 200)"
    )
    parser.add_argument("--json", action="store_true", help="Write JSON instead of the report")
    parser.add_argument("--out", type=Path, help="Write to this new file instead of the screen")


def product_check_command(args: argparse.Namespace) -> int:
    """Exit 0 when no check failed."""
    found = check_product(args.config, figures=args.figures, policies=args.policies)
    text = found.json() if args.json else found.report()
    if args.out is None:
        encoding = sys.stdout.encoding or "utf-8"  # a console may not know every character
        print(text.encode(encoding, "backslashreplace").decode(encoding), end="")
    else:
        try:
            with args.out.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(text)
        except FileExistsError:
            raise InputError(f"{args.out.name} already exists. Choose a new name.") from None
        print(f"Product check: {args.out}")
    return 0 if found.ok else 1
