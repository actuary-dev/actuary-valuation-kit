"""The `avk job` command group: submit, follow, cancel and read local jobs, and split one
run into shards computed by local worker processes and combined."""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from avk.api import (
    DriftMovement,
    JobError,
    JobShards,
    JobStatus,
    QueueReport,
    cancel_job,
    capacity_plan,
    combine_job,
    enqueue,
    job_governance,
    job_manifest,
    job_result,
    job_shards,
    job_status,
    list_jobs,
    queue_limits,
    queue_report,
    queue_status,
    replay_governed_job,
    replay_job,
    requeue,
    resume_job,
    schedule_drift,
    set_capacity_plan,
    set_queue_limits,
    split_job,
    submit_governed_job,
    submit_job,
    verify_job,
    wait_job,
    work_job,
    work_queue,
)

STORE_HELP = "job store folder (default: AVK_JOB_STORE, else ./avk-jobs)"
REGISTER_HELP = "approval register folder (default: AVK_APPROVALS, else ./avk-approvals)"


def add_job_arguments(commands: Any) -> None:
    job = commands.add_parser("job", help="Submit and follow local jobs with typed results")
    actions = job.add_subparsers(dest="action", required=True)

    def action(name: str, help: str) -> argparse.ArgumentParser:
        parser: argparse.ArgumentParser = actions.add_parser(name, help=help)
        parser.add_argument("--store", help=STORE_HELP)
        return parser

    submit = action("submit", help="Submit a run file as a job and run it")
    submit.add_argument("config")
    submit.add_argument("--root")
    submit.add_argument(
        "--snapshot", help="custodian folder for a private, relocatable copy of the inputs"
    )
    submit.add_argument(
        "--detach", action="store_true", help="run in a background process and return"
    )
    governance = submit.add_mutually_exclusive_group()
    governance.add_argument(
        "--governed",
        action="store_true",
        help="refuse the run unless its assumption set is approved for --basis",
    )
    governance.add_argument(
        "--research",
        action="store_true",
        help="run any assumption set and label the job as research",
    )
    submit.add_argument("--basis", help="the basis a governed run is valued for")
    submit.add_argument("--register", help=REGISTER_HELP)
    submit.add_argument(
        "--stale-after",
        type=float,
        help="seconds without a heartbeat before an attempt counts as abandoned (default 300)",
    )
    action("resume", help="Run the next attempt of an interrupted job").add_argument("job_id")
    status = action("status", help="Show a job's state and attempts (every job if none named)")
    status.add_argument("job_id", nargs="?")
    status.add_argument("--json", action="store_true")
    status.add_argument(
        "--wait",
        type=float,
        nargs="?",
        const=-1.0,
        metavar="SECONDS",
        help="wait for a terminal state (optionally at most SECONDS)",
    )
    cancel = action("cancel", help="Request cancellation of a job")
    cancel.add_argument("job_id")
    cancel.add_argument("--wait", type=float, default=0.0, metavar="SECONDS")
    action("result", help="Show a succeeded job's published results").add_argument("job_id")
    manifest = action("manifest", help="Print or export a finished job's shareable manifest")
    manifest.add_argument("job_id")
    manifest.add_argument("--output", type=Path, help="write the manifest to this file")
    action("verify", help="Check published results and the inputs read").add_argument("job_id")
    replay = action("replay", help="Run a custodian snapshot again and compare")
    replay.add_argument("snapshot")
    replay.add_argument(
        "--register", help="also show the original approval and the set's approval now"
    )
    split = action("split", help="Create a job split into shards (projects nothing)")
    split.add_argument("config")
    split.add_argument("--root")
    split.add_argument(
        "--blocks-per-shard",
        type=int,
        default=8,
        help="logical blocks of 1,024 policies per shard (default 8)",
    )
    split.add_argument(
        "--paths-per-shard", type=int, help="paths per shard (default: every path at once)"
    )
    split.add_argument(
        "--stale-after",
        type=float,
        help="seconds without a heartbeat before a shard attempt counts as abandoned",
    )
    split.add_argument(
        "--reuse",
        action="append",
        default=[],
        metavar="JOB_ID",
        help="earlier split job whose unchanged shard results may be taken; repeat for more",
    )
    work = action("work", help="Compute the shards of a split job that nobody is computing")
    work.add_argument("job_id")
    work.add_argument(
        "--processes", type=int, default=1, help="start this many local worker processes"
    )
    work.add_argument("--max-shards", type=int, help="stop each worker after this many shards")
    shards = action("shards", help="Show the state of a split job's shards")
    shards.add_argument("job_id")
    shards.add_argument("--json", action="store_true")
    combine = action("combine", help="Combine a split job's shards into its results")
    combine.add_argument("job_id")
    combine.add_argument(
        "--qualification", help="record accepting mixed worker environments for this combine"
    )

    queue = action("queue", help="Admit and run jobs from a local queue")
    queue_actions = queue.add_subparsers(dest="queue_action", required=True)

    def queue_action(name: str, help: str) -> argparse.ArgumentParser:
        parser: argparse.ArgumentParser = queue_actions.add_parser(name, help=help)
        parser.add_argument("--store", default=argparse.SUPPRESS, help=STORE_HELP)
        return parser

    add = queue_action("add", "Add a run file to the queue")
    add.add_argument("config")
    add.add_argument(
        "--lane", choices=("interactive", "batch"), help="default: the group's lane, or batch"
    )
    add.add_argument("--group", help="a group of the capacity plan")
    add.add_argument("--priority", type=int, default=0, help="0 to 9, higher first")
    add.add_argument("--memory", type=float, metavar="MIB")
    add.add_argument("--disk", type=float, metavar="MIB")
    add.add_argument("--start-by", metavar="ISO", help="latest start time")
    add.add_argument("--max-attempts", type=int, default=2)
    queue_status_parser = queue_action("status", "Show lane limits and queue entries")
    queue_status_parser.add_argument("--json", action="store_true")
    queue_status_parser.add_argument("--finished", action="store_true")
    worker = queue_action("work", "Run jobs as slots, memory and disk permit")
    worker.add_argument("--lane", choices=("interactive", "batch"))
    worker.add_argument("--group", help="take only the jobs of this group")
    worker.add_argument("--wait", action="store_true")
    limits = queue_action("limits", "Show or update the queue limits")
    for lane in ("interactive", "batch"):
        limits.add_argument(f"--{lane}-slots", type=int)
        limits.add_argument(f"--{lane}-memory", type=float, metavar="MIB")
    plan = queue_action("plan", "Show, set or clear the capacity plan")
    plan.add_argument("file", nargs="?", help="a JSON plan to put in force")
    plan.add_argument("--clear", action="store_true", help="return to the lanes alone")
    report = queue_action("report", "Show waiting, running, deadlines and slot use per group")
    report.add_argument("--since", metavar="ISO", required=True)
    report.add_argument("--until", metavar="ISO", help="default: now")
    report.add_argument("--json", action="store_true")
    retry = queue_action("requeue", "Allow another attempt for an exhausted job")
    retry.add_argument("job_id")
    retry.add_argument("--max-attempts", type=int)


def _minutes(spread: Any) -> str:
    if spread is None:
        return "none"
    figures = (spread.median, spread.percentile_95, spread.longest)
    return " / ".join(f"{seconds / 60:.1f}" for seconds in figures) + f" ({spread.count})"


def _report_text(report: QueueReport) -> str:
    lines = [
        f"{report.since:%Y-%m-%d %H:%M} to {report.until:%Y-%m-%d %H:%M} UTC. Minutes are "
        "median / 95th percentile / longest (cases)."
    ]
    for group in report.groups:
        states = ", ".join(f"{count} {state}" for state, count in group.states.items())
        lines += [
            f"{group.group or 'no group'} ({group.lane}): {group.jobs} job(s)"
            + (f", {states}" if states else ""),
            f"  waited {_minutes(group.waiting)}; ran {_minutes(group.running)}",
            f"  {group.not_started} not started, {group.missed_deadlines} missed deadline(s), "
            f"{group.retries} retry(s)",
            f"  slots: at most {group.busiest_slots} at once, {group.average_slots:.2f} on average"
            + (f", {group.plan.reserved_slots} reserved" if group.plan else ""),
        ]
        if group.plan is not None and group.over_target is not None:
            lines.append(
                f"  {group.over_target} waited longer than the target of "
                f"{group.plan.target_wait_minutes:g} minutes"
            )
    lines += [f"{retry.job_id} start {retry.start}: {retry.reason}" for retry in report.retries]
    if report.attempts_without_end:
        lines.append(
            f"{report.attempts_without_end} interrupted attempt(s) have no recorded end and are "
            "left out of the slot use"
        )
    if report.plan_changes:
        lines.append(
            f"the capacity plan changed {len(report.plan_changes)} time(s) in the period; "
            "the last one is shown"
        )
    return "\n".join(lines)


def _queue_command(args: argparse.Namespace) -> int:
    store = args.store
    if args.queue_action == "add":
        entry = enqueue(
            args.config,
            store=store,
            lane=args.lane,
            memory_mib=args.memory,
            disk_mib=args.disk,
            start_by=args.start_by,
            max_attempts=args.max_attempts,
            group=args.group,
            priority=args.priority,
        )
        print(f"job {entry.job_id} queued in {entry.lane}")
    elif args.queue_action == "work":

        def progress(event: dict[str, Any]) -> None:
            state = event.get("state", event["event"])
            print(f"job {event['job_id']} {state}", flush=True)

        return work_queue(
            store=store, lane=args.lane, group=args.group, wait=args.wait, progress=progress
        )
    elif args.queue_action == "status":
        status = queue_status(store=store, finished=args.finished)
        if args.json:
            print(json.dumps(status.as_dict(), indent=2))
        else:
            for name, lane in (("interactive", status.interactive), ("batch", status.batch)):
                print(
                    f"{name} with {lane.limits.slots} slot(s) and "
                    f"{lane.memory_reserved_mib:g}/{lane.limits.memory_mib:g} MiB reserved"
                )
                for queued in lane.entries:
                    print(f"  {queued.job_id} {queued.state}. {queued.reason}")
            for group in status.groups:
                most = group.plan.most_slots or "all"
                print(
                    f"group {group.name} ({group.plan.lane}) uses {group.slots_used} slot(s), "
                    f"{group.plan.reserved_slots} reserved, at most {most}; "
                    f"{group.waiting} not running"
                )
    elif args.queue_action == "limits":
        changes = {
            "interactive_slots": args.interactive_slots,
            "interactive_memory": args.interactive_memory,
            "batch_slots": args.batch_slots,
            "batch_memory": args.batch_memory,
        }
        limits = (
            set_queue_limits(store=store, **changes)
            if any(value is not None for value in changes.values())
            else queue_limits(store)
        )
        print(json.dumps(limits.as_dict(), indent=2))
    elif args.queue_action == "plan":
        if args.clear and args.file:
            raise JobError("Give a plan file or --clear, not both.")
        shown = capacity_plan(store)
        if args.clear or args.file:
            shown = set_capacity_plan(args.file, store=store)
        print(json.dumps(shown.as_dict(), indent=2) if shown else "No capacity plan is in force.")
    elif args.queue_action == "report":
        found = queue_report(args.since, args.until, store=store)
        print(json.dumps(found.as_dict(), indent=2) if args.json else _report_text(found))
    else:
        requeue(args.job_id, store=store, max_attempts=args.max_attempts)
        print(f"job {args.job_id} released")
    return 0


def _print_status(status: JobStatus) -> None:
    finished = next((a for a in status.attempts if a.state == status.state), None)
    by = f" (attempt {finished.attempt_id})" if finished and status.terminal else ""
    cancel = "; cancel requested" if status.cancel_requested and not status.terminal else ""
    print(f"job {status.job_id} {status.state}{by}{cancel}")
    for attempt in status.attempts:
        detail = f": {attempt.detail}" if attempt.detail else ""
        pid = f" (process {attempt.pid})" if attempt.pid is not None else ""
        print(f"  {attempt.attempt_id} {attempt.state}{pid}{detail}")
    if status.result is not None:
        print(f"  result: {status.result}")


def _print_shards(shards: JobShards) -> None:
    counts = ", ".join(f"{count} {state}" for state, count in shards.counts().items())
    print(f"job {shards.job_id} {shards.state}; {len(shards.shards)} shard(s): {counts}")
    for shard in shards.shards:
        (p0, p1), (b0, b1) = shard.paths, shard.blocks
        detail = f": {shard.detail}" if shard.detail else ""
        if shard.reused_from:
            detail += f"; reused from {shard.reused_from}"
        elif shard.changed:
            detail += f"; not reused: {', '.join(shard.changed)}"
        print(
            f"  {shard.shard_id} {shard.product} paths {p0}-{p1 - 1} blocks {b0}-{b1 - 1} "
            f"{shard.state}{detail}"
        )


def drift_command(args: argparse.Namespace) -> int:
    drift = schedule_drift(
        args.file, args.limits, store=args.store, first=args.first, last=args.last
    )
    if args.json:
        print(json.dumps(drift.as_dict(), indent=2))
        return 0 if drift.ok else 1
    print(f"schedule {drift.name}: {drift.months[0].period} to {drift.months[-1].period}")
    for month in drift.months:
        if month.problem:
            print(f"{month.period}  not compared: {month.problem}")
            continue
        restated = f", restated: {month.restated}" if month.restated else ""
        print(f"{month.period}  {month.version}{restated}")
        changes = drift.changes.get(month.period)
        if changes is not None:
            for label, names in (("inputs", changes.inputs), ("formulas", changes.formulas)):
                if names:
                    print(f"  changed {label}: {', '.join(names)}")
            if changes.engine:
                print(f"  changed engine: {changes.engine[0]} to {changes.engine[1]}")
            elif changes.source:
                print("  changed engine: same version, different source")
        for item in drift.movements:
            if item.span == "month" and item.period == month.period:
                print(f"  {_moved(item)}")
    for item in drift.movements:
        if item.span == "total":
            print(f"since {item.since}  {_moved(item)}")
    return 0 if drift.ok else 1


def _moved(item: DriftMovement) -> str:
    if item.change is None or item.before is None or item.after is None:
        return f"{item.verdict}  {item.figure}: {item.note}"
    share = "" if item.relative is None else f", {item.relative:+.2%}"
    limits = [
        *([f"{item.absolute_limit:,.2f}"] if item.absolute_limit is not None else []),
        *([f"{item.relative_limit:.2%}"] if item.relative_limit is not None else []),
    ]
    note = f" ({item.note})" if item.note else ""
    return (
        f"{item.verdict}  {item.figure}: {item.before:,.2f} to {item.after:,.2f} "
        f"({item.change:+,.2f}{share}; limit {' and '.join(limits)}){note}"
    )


def _ended(status: JobStatus) -> int:
    _print_status(status)
    if status.state == "succeeded":
        return 0
    if status.error:
        print(f"avk: job {status.job_id} {status.state}: {status.error}", file=sys.stderr)
    return 1


def job_command(args: argparse.Namespace) -> int:
    from avk.cli_operator import print_governance

    store = args.store
    if args.action == "queue":
        return _queue_command(args)
    if args.action == "submit" and (args.governed or args.research):
        governed = submit_governed_job(
            args.config,
            basis=args.basis,
            mode="governed" if args.governed else "research",
            register=args.register,
            store=store,
            root=args.root,
            snapshot=args.snapshot,
            detach=args.detach,
            stale_after=args.stale_after,
        )
        job_id = governed.status.job_id
        print_governance(job_governance(job_id, store=store, register=args.register))
        for problem in governed.problems:
            print(f"avk: job {governed.status.job_id}: {problem}", file=sys.stderr)
        if args.detach:
            print(f"job {governed.status.job_id} submitted; follow it with: avk job status --wait")
            return 0
        return _ended(governed.status) or (1 if governed.problems else 0)
    if args.action == "submit":
        status = submit_job(
            args.config,
            store=store,
            root=args.root,
            snapshot=args.snapshot,
            detach=args.detach,
            stale_after=args.stale_after,
        )
        if args.detach:
            print(f"job {status.job_id} submitted; follow it with: avk job status --wait")
            return 0
        return _ended(status)
    if args.action == "resume":
        return _ended(resume_job(args.job_id, store=store))
    if args.action == "status":
        if args.job_id is None:
            jobs = list_jobs(store=store)
            if args.json:
                print(json.dumps([job.as_dict() for job in jobs], indent=2))
            else:
                for job in jobs:
                    print(f"{job.job_id} {job.state}")
            return 0
        if args.wait is not None:
            status = wait_job(
                args.job_id, store=store, timeout=None if args.wait < 0 else args.wait
            )
        else:
            status = job_status(args.job_id, store=store)
        if args.json:
            print(json.dumps(status.as_dict(), indent=2))
            return 0
        _print_status(status)
        return 0
    if args.action == "cancel":
        status = cancel_job(args.job_id, store=store, wait=args.wait)
        _print_status(status)
        return 0
    if args.action == "result":
        result = job_result(args.job_id, store=store)
        print(f"job {result.job_id} results in {result.folder}")
        for entry in result.manifest.results:
            print(f"  {entry.name}: {entry.rows} rows ({entry.csv.file}, {entry.parquet.file})")
        return 0
    if args.action == "manifest":
        text = json.dumps(job_manifest(args.job_id, store=store), indent=2, sort_keys=True)
        if args.output is None:
            print(text)
        else:
            args.output.write_text(text + "\n", encoding="utf-8")
            print(args.output)
        return 0
    if args.action == "verify":
        verification = verify_job(args.job_id, store=store)
        if verification.ok:
            print(f"job {verification.job_id}: results and inputs verified")
            return 0
        print(f"job {verification.job_id}: {len(verification.problems)} problem(s)")
        for problem in verification.problems:
            print(f"  {problem}")
        return 1
    if args.action == "split":
        split = split_job(
            args.config,
            store=store,
            root=args.root,
            blocks_per_shard=args.blocks_per_shard,
            paths_per_shard=args.paths_per_shard,
            stale_after=args.stale_after,
            reuse=args.reuse,
        )
        _print_shards(split)
        print(f"compute them with: avk job work {split.job_id}; then: avk job combine")
        return 0
    if args.action == "work":
        worked = work_job(
            args.job_id, store=store, processes=args.processes, max_shards=args.max_shards
        )
        _print_shards(worked)
        failed = any(shard.state in ("failed", "conflict") for shard in worked.shards)
        return 1 if failed or worked.state in ("failed", "cancelled") else 0
    if args.action == "shards":
        current = job_shards(args.job_id, store=store)
        if args.json:
            print(json.dumps(current.as_dict(), indent=2))
        else:
            _print_shards(current)
        return 0
    if args.action == "combine":
        return _ended(combine_job(args.job_id, store=store, qualification=args.qualification))
    if args.register is not None:
        traced = replay_governed_job(args.snapshot, store=store, register=args.register)
        replay = traced.replay
        original = traced.original
        if original is not None:
            then = (
                f"approval {original.decision} by {original.approver} on "
                f"{original.decided_at:%Y-%m-%d}"
                if original.decision and original.decided_at
                else original.status
            )
            print(f"original job: {original.mode} run on {original.version}; then {then}")
        if traced.current is not None:
            print(f"now: {traced.current.state}: {traced.current.reason}")
    else:
        replay = replay_job(args.snapshot, store=store)
    _print_status(replay.status)
    if replay.identical:
        print(f"replay of job {replay.original_job_id}: inputs and results identical")
        return 0
    print(f"replay of job {replay.original_job_id}: {len(replay.differences)} difference(s)")
    for difference in replay.differences:
        print(f"  {difference}")
    return 1
