"""`avk run` and `avk check`, and the `avk` command's entry point.

These two commands need only the engine, and `avk start` not even that, so they load only
what they use. Every other command, and every usage error, goes to `avk.cli`.
"""

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from typing import NoReturn

from avk.cli_text import counted, shown_path
from avk.runtime.errors import AvkError


def add_run_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("config")
    parser.add_argument("--root")
    parser.add_argument("--output", help="output folder (replaces the run's Output_path)")
    parser.add_argument(
        "--write-policy-capital",
        action="store_true",
        help="export participating valuation-date policy capital from StressCapital",
    )
    parser.add_argument(
        "--diagnostics", help="folder for every column of every policy-month (small books)"
    )


def add_check_arguments(parser: argparse.ArgumentParser) -> None:
    parser.set_defaults(usage_error=parser.error)
    parser.add_argument("config")
    parser.add_argument("--root")
    parser.add_argument("--dump-inputs")
    parser.add_argument("--json", action="store_true", help="print the diagnosis as JSON")
    parser.add_argument(
        "--show-values",
        action="store_true",
        help="print policy numbers, values and full paths (requires --json)",
    )


def kernel_status(seconds: float, cache_hit: object) -> str:
    return f"{'cache hit, loaded' if cache_hit else 'compiled'} in {seconds:.2f} s"


def run_command(args: argparse.Namespace) -> int:
    from avk.runs.registry import run

    result = run(
        args.config,
        root=args.root,
        diagnostics=args.diagnostics,
        output=args.output,
        write_policy_capital=args.write_policy_capital,
    )
    seconds = result.timings.get("compile", 0.0)
    kernels = ", ".join(
        f"{code} {identity[:16]}; {kernel_status(seconds, result.cache_hits.get(code))}"
        for code, identity in result.kernels.items()
    )
    print(
        f"{result.run_type} complete: {counted(len(result.files), 'file')} written "
        f"(kernel {kernels})"
    )
    for note in result.notes:
        print(f"  {note}")
    for path in result.files:
        print(f"  {shown_path(path)}")
    return 0


def check_command(args: argparse.Namespace) -> int:
    from avk.runs.check import check, diagnose

    if args.show_values and not args.json:
        args.usage_error("--show-values requires --json")
    if args.json:
        diagnosis = diagnose(args.config, root=args.root, dump_inputs=args.dump_inputs)
        print(json.dumps(diagnosis.to_dict(reveal=args.show_values), indent=2))
        return 0 if diagnosis.ok else 1
    report = check(args.config, root=args.root, dump_inputs=args.dump_inputs)
    print("Input check passed")
    for text in report.product_summaries:
        print(f"  {text}")
    for finding in report.all_findings:
        label = "warning" if finding.severity == "warning" else "note"
        print(f"  {label}: {finding.message}")
    return 0


def _start_arguments(parser: argparse.ArgumentParser) -> None:
    from avk.start import add_start_arguments

    add_start_arguments(parser)


def _start_command(args: argparse.Namespace) -> int:
    from avk.start import start_command

    return start_command(args)


class _Incomplete(Exception):
    """The arguments need the whole command line: help, or a usage error to explain."""


class _QuickParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise _Incomplete(message)


QUICK: dict[
    str,
    tuple[Callable[[argparse.ArgumentParser], None], Callable[[argparse.Namespace], int]],
] = {
    "run": (add_run_arguments, run_command),
    "check": (add_check_arguments, check_command),
    "start": (_start_arguments, _start_command),
}


def main(argv: Sequence[str] | None = None) -> int:
    """Return 0 on success, 1 for AvkError; argparse exits 2 for usage errors."""
    given = list(sys.argv[1:] if argv is None else argv)
    if given and given[0] in QUICK:
        add_arguments, command = QUICK[given[0]]
        parser = _QuickParser(add_help=False)
        add_arguments(parser)
        try:
            return command(parser.parse_args(given[1:]))
        except _Incomplete:
            pass
        except AvkError as error:
            print(f"avk: {type(error).__name__}: {error}", file=sys.stderr)
            return 1
    from avk.cli import main as complete

    return complete(given)
