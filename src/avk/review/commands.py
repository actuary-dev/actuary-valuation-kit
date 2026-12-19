"""The `avk pack` commands: write, verify and replay a review pack."""

import argparse
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from avk.review.findings import INFO
from avk.review.pack import verify_review_pack, write_review_pack
from avk.review.rebuild import replay_review_pack


def add_pack_arguments(commands: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    """Add the review pack commands to the main AVK parser."""
    actions = commands.add_parser(
        "pack", help="Write, verify or rebuild a review pack of a finished run"
    ).add_subparsers(dest="action", required=True)
    write = actions.add_parser("write", help="Write a pack for a run, or for a pair of runs")
    write.add_argument("run", type=Path, help="Output folder of the finished run")
    write.add_argument("--out", type=Path, required=True, help="New folder for the pack")
    write.add_argument("--reference", type=Path, help="Run to read the results against")
    write.add_argument(
        "--import", dest="record", type=Path, help="import.json of the policy import"
    )
    write.add_argument("--title", default="")
    write.add_argument("--prepared-by", default="", help="Shown as stated; not a sign-off")
    write.add_argument("--include-basis", action="store_true", help="Add the assumption tables")
    write.add_argument("--zip", action="store_true", help="Also write OUT.zip")
    verify = actions.add_parser("verify", help="Check that nothing in a pack changed")
    verify.add_argument("pack", type=Path)
    verify.add_argument("--digest", help="Pack digest you received another way")
    verify.add_argument("--json", action="store_true")
    replay = actions.add_parser("replay", help="Rebuild the run and compare its tables")
    replay.add_argument("pack", type=Path)
    replay.add_argument("--inputs", type=Path, required=True, help="Folder of original inputs")
    replay.add_argument("--out", type=Path, required=True, help="New folder for the rebuilt run")
    replay.add_argument("--json", action="store_true")


def _json(value: Any) -> None:
    print(json.dumps(value, indent=2, default=str))


def _write(args: argparse.Namespace) -> int:
    pack = write_review_pack(
        args.run,
        args.out,
        other=args.reference,
        import_record=args.record,
        title=args.title,
        prepared_by=args.prepared_by,
        include_basis=args.include_basis,
        archive=args.zip,
    )
    for finding in pack.findings:
        if finding.severity != INFO:
            print(f"{finding.severity}: {finding.message}")
    tied = sum(control.status == "ties" for control in pack.controls)
    print(f"{tied} of {len(pack.controls)} control totals tie.")
    print(f"{len(pack.decisions)} decisions are open. The pack records no approval.")
    print(f"Pack digest {pack.digest}")
    print(pack.archive or pack.folder)
    return 0


def _verify(args: argparse.Namespace) -> int:
    found = verify_review_pack(args.pack)
    problems = list(found.problems)
    if args.digest and args.digest.strip().lower() != found.digest:
        problems.append("The pack digest is not the one you received.")
    if args.json:
        _json(asdict(found) | {"ok": not problems, "problems": problems})
    else:
        for problem in problems:
            print(problem)
        if found.digest:
            print(f"Pack digest {found.digest}")
        state = "NOT as recorded" if problems else "all as recorded"
        print(f"{found.files} files checked: {state}")
    return 1 if problems else 0


def _replay(args: argparse.Namespace) -> int:
    result = replay_review_pack(args.pack, args.inputs, args.out)
    if args.json:
        _json(asdict(result))
    else:
        for table in result.tables:
            if table.identical:
                print(f"{table.table}: identical")
            elif table.largest_absolute is None:
                print(f"{table.table}: different. {table.where}")
            else:
                print(
                    f"{table.table}: largest difference {table.largest_absolute!r}, "
                    f"relative {table.largest_relative!r}, at {table.where}"
                )
        for note in result.notes:
            print(note)
        print("Rebuilt: identical" if result.identical else "Rebuilt: NOT identical")
        print(result.output)
    return 0 if result.identical else 1


def pack_command(args: argparse.Namespace) -> int:
    """Run the chosen pack step. Exit 1 means a problem or a difference was found."""
    return {"write": _write, "verify": _verify, "replay": _replay}[args.action](args)
