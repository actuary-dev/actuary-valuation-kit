"""The snapshot commands: take, verify and acknowledge."""

from __future__ import annotations

import argparse
from pathlib import Path

from avk.snapshots.receipt import acknowledge, verify_snapshot
from avk.snapshots.take import take_snapshot


def add_snapshot_actions(parser: argparse.ArgumentParser) -> None:
    actions = parser.add_subparsers(dest="action", required=True)
    take = actions.add_parser("take", help="Read the tables of a request into a new folder")
    take.add_argument("request", type=Path)
    take.add_argument("--out", type=Path, required=True, help="New folder for the snapshot")
    verify = actions.add_parser("verify", help="Check every file against the receipt")
    receive = actions.add_parser("acknowledge", help="Verify and record the delivery, once")
    for parser_ in (verify, receive):
        parser_.add_argument("folder", type=Path)
        parser_.add_argument("--digest", help="Receipt digest you received another way")
    receive.add_argument("--by", required=True, help="Who takes delivery; shown as stated")


def add_snapshot_arguments(
    commands: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    """Add `avk snapshot` to the main AVK parser."""
    add_snapshot_actions(
        commands.add_parser("snapshot", help="Extract tables from a database, with a receipt")
    )


def _take(args: argparse.Namespace) -> int:
    taken = take_snapshot(args.request, args.out)
    for table in taken.receipt["tables"]:
        mark = table["watermark"]
        beyond = f", {mark['left_out']} above the watermark left out" if mark else ""
        print(f"{table['name']}: {table['rows']} row(s){beyond}")
        for control in table["controls"]:
            expected = "" if control["expected"] is None else f", expected {control['expected']}"
            print(f"  {control['name']}: {control['found']}{expected} ({control['result']})")
    for name in ("read_only", "one_view"):
        print(taken.receipt[name]["how"])
    print(f"Snapshot: {taken.folder}\nReceipt digest: {taken.receipt_sha256}")
    return 0


def _verify(args: argparse.Namespace) -> int:
    found = verify_snapshot(args.folder, digest=args.digest)
    print(f"Receipt digest: {found.receipt_sha256}")
    if found.ok:
        print(f"{found.files} file(s) are as the receipt says.")
        return 0
    for problem in found.problems:
        print(f"  {problem}")
    return 1


def _acknowledge(args: argparse.Namespace) -> int:
    found = acknowledge(args.folder, args.by, digest=args.digest)
    print(f"{'Acknowledged' if found.new else 'Already acknowledged'} by {found.by} at {found.at}.")
    return 0


def snapshot_command(args: argparse.Namespace) -> int:
    """Run the chosen step. Exit 1 means that a file is not as the receipt says."""
    return {"take": _take, "verify": _verify, "acknowledge": _acknowledge}[args.action](args)
