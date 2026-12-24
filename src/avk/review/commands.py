"""The `avk pack` commands: write, verify and replay a review pack."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from avk.outputs.labels import product_label
from avk.review.figures import measure_label
from avk.review.findings import INFO
from avk.review.pack import verify_review_pack, write_review_pack
from avk.review.rebuild import replay_review_pack
from avk.review.recurring import (
    Correction,
    answer_correction,
    compare_review_packs,
    largest_changes,
    read_corrections,
    request_correction,
)


def add_pack_arguments(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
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
    write.add_argument(
        "--product-check", type=Path, metavar="FILE", help="JSON file of avk check-product"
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
    since = actions.add_parser("compare", help="Show what is new since an earlier pack")
    since.add_argument("prior", type=Path, help="The pack you read before")
    since.add_argument("pack", type=Path, help="The new pack")
    since.add_argument("--json", action="store_true")
    ask = actions.add_parser("request", help="Ask for a correction; the pack stays as it is")
    ask.add_argument("pack", type=Path)
    ask.add_argument("--log", type=Path, required=True, help="Review log beside the packs")
    ask.add_argument("--by", required=True, help="Name, as stated")
    ask.add_argument("--text", required=True)
    ask.add_argument("--decision", help="Decision in the pack, for example D02")
    reply = actions.add_parser("answer", help="Answer a request, with the corrected pack if any")
    reply.add_argument("request", help="Request in the log, for example C01")
    reply.add_argument("--log", type=Path, required=True)
    reply.add_argument("--by", required=True, help="Name, as stated")
    reply.add_argument("--text", required=True)
    reply.add_argument("--corrected", type=Path, help="The pack that replaces the first")
    log = actions.add_parser("log", help="List requests, those still waiting first")
    log.add_argument("log", type=Path)
    log.add_argument("--json", action="store_true")


def _json(value: Any) -> None:
    print(json.dumps(value, indent=2, default=str))


def _write(args: argparse.Namespace) -> int:
    pack = write_review_pack(
        args.run,
        args.out,
        other=args.reference,
        import_record=args.record,
        product_check=args.product_check,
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


def _compare(args: argparse.Namespace) -> int:
    changes = compare_review_packs(args.prior, args.pack)
    if args.json:
        _json(asdict(changes) | {"exceptions": changes.exceptions})
        return 0
    print(f"{changes.exceptions} point(s) and controls to look at since {changes.prior_title!r}.")
    for label, points in (
        ("new", changes.new_points),
        ("other figures than before", changes.changed_points),
    ):
        for point in points:
            print(f"{label}: {point.message}")
    for name in changes.failing_controls:
        print(f"control: {name} does not tie or could not be checked")
    print(f"As before: {len(changes.repeated_points)}. Resolved: {len(changes.resolved_points)}.")
    for item in changes.inputs:
        print(f"input {item.change}: {item.name} ({item.role})")
    print(f"{changes.unchanged_inputs} inputs are the same. {changes.column_matching}".rstrip())
    for row in largest_changes(changes):
        share = "" if row.relative is None else f" ({row.relative:+.2%})"
        print(
            f"{product_label(row.product)}, {row.case}, {measure_label(row.measure)}: "
            f"{row.change:+,.2f}{share}"
        )
    return 0


def _print_request(item: Correction) -> None:
    about = f" on {item.decision}" if item.decision else ""
    print(f"{item.id}{about}, {item.by}, {item.at}: {item.text}")
    if item.answer is not None:
        print(f"  answered by {item.answered_by}, {item.answered_at}: {item.answer}")
        if item.corrected_digest:
            print(f"  corrected pack {item.corrected_digest}")


def _request(args: argparse.Namespace) -> int:
    _print_request(
        request_correction(args.pack, args.log, by=args.by, text=args.text, decision=args.decision)
    )
    return 0


def _answer(args: argparse.Namespace) -> int:
    _print_request(
        answer_correction(
            args.log, args.request, by=args.by, text=args.text, corrected=args.corrected
        )
    )
    return 0


def _log(args: argparse.Namespace) -> int:
    requests = sorted(read_corrections(args.log), key=lambda item: not item.waiting)
    if args.json:
        _json([asdict(item) for item in requests])
        return 0
    waiting = sum(item.waiting for item in requests)
    print(f"{waiting} of {len(requests)} request(s) wait for an answer.")
    for item in requests:
        _print_request(item)
    return 0


def pack_command(args: argparse.Namespace) -> int:
    """Run the chosen pack step. Exit 1 means a problem or a difference was found."""
    actions = {
        "write": _write,
        "verify": _verify,
        "replay": _replay,
        "compare": _compare,
        "request": _request,
        "answer": _answer,
        "log": _log,
    }
    return actions[args.action](args)
