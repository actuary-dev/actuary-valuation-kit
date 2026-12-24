"""The journey commands: start, time, note and compare."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from avk.journey.compare import compare_journey
from avk.journey.record import KINDS, STEPS, note_step, start_journey, time_step
from avk.runtime.errors import InputError


def add_journey_actions(parser: argparse.ArgumentParser) -> None:
    actions = parser.add_subparsers(dest="action", required=True)
    start = actions.add_parser("start", help="Begin a record on this computer")
    start.add_argument("record", type=Path)
    start.add_argument("--name", required=True)
    start.add_argument("--scope", required=True, help="What work the record covers")
    timed = actions.add_parser("time", help="Run a command and add how long it took")
    timed.add_argument("record", type=Path)
    timed.add_argument("step", choices=STEPS)
    timed.add_argument("run", nargs=argparse.REMAINDER, metavar="-- command ...")
    note = actions.add_parser("note", help="Add minutes that you measured yourself")
    note.add_argument("record", type=Path)
    note.add_argument("step", choices=STEPS)
    note.add_argument("--minutes", type=float, required=True)
    note.add_argument("--kind", choices=KINDS, required=True)
    compare = actions.add_parser("compare", help="Show the record beside your present process")
    compare.add_argument("record", type=Path)
    compare.add_argument("baseline", type=Path, help="JSON file with the figures you entered")
    compare.add_argument("--packs-accepted", type=int, help="Packs accepted from the record")
    compare.add_argument("--out", type=Path, help="Also write the report to this new file")


def add_journey_arguments(
    commands: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    """Add `avk journey` to the main AVK parser."""
    add_journey_actions(commands.add_parser("journey", help="Record how long each step takes"))


def _start(args: argparse.Namespace) -> int:
    start_journey(args.record, args.name, args.scope)
    print(f"Record started: {args.record}. It stays on this computer.")
    return 0


def _time(args: argparse.Namespace) -> int:
    command = args.run[1:] if args.run[:1] == ["--"] else args.run
    exit_code, problem = time_step(args.record, args.step, command)
    if problem:
        print(f"avk: {problem}", file=sys.stderr)
    return exit_code


def _note(args: argparse.Namespace) -> int:
    entry = note_step(args.record, args.step, args.minutes, args.kind)
    print(f"{entry.step}: {args.minutes:g} minutes {entry.kind}, entered.")
    return 0


def _compare(args: argparse.Namespace) -> int:
    text = compare_journey(
        args.record, args.baseline, packs_accepted=args.packs_accepted
    ).markdown()
    if args.out is not None:
        try:
            with args.out.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(text)
        except FileExistsError:
            raise InputError(f"{args.out.name} already exists. Choose a new name.") from None
    encoding = sys.stdout.encoding or "utf-8"  # a console may not know every character
    print(text.encode(encoding, "backslashreplace").decode(encoding), end="")
    return 0


def journey_command(args: argparse.Namespace) -> int:
    """Run the chosen step. `time` ends with the exit code of the command it ran."""
    actions = {"start": _start, "time": _time, "note": _note, "compare": _compare}
    return actions[args.action](args)
