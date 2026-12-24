"""Operator commands: `avk outputs`, `avk compare`, `avk trace`, `avk report` and
`avk approvals`."""

import argparse
import json
import math
from datetime import date, datetime
from pathlib import Path
from typing import Any

from avk.api import (
    CHANGE_METRICS,
    CHANGE_OVER_ABSOLUTE_BASE,
    approval_history,
    approval_status,
    approve_assumption_set,
    assumption_set,
    column_label,
    compare_jobs,
    in_currency,
    job_governance,
    output_dictionary,
    revoke_approval,
    run_record,
    trace_amount,
)

STORE_HELP = "job store folder (default: AVK_JOB_STORE, else ./avk-jobs)"
REGISTER_HELP = "approval register folder (default: AVK_APPROVALS, else ./avk-approvals)"


def _date(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"expected a date YYYY-MM-DD: {text!r}") from error


def _time(text: str) -> datetime:
    try:
        return datetime.fromisoformat(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"expected an ISO date and time: {text!r}") from error


def add_operator_arguments(commands: Any) -> None:
    outputs = commands.add_parser("outputs", help="Describe output columns")
    output_actions = outputs.add_subparsers(dest="action", required=True)
    dictionary = output_actions.add_parser(
        "dictionary", help="Units, sign, basis, step and aggregation of every output column"
    )
    dictionary.add_argument("codes", nargs="*", metavar="CODE", help="products (default: all)")
    dictionary.add_argument("--csv", type=Path, help="write the dictionary to this CSV file")

    compare = commands.add_parser("compare", help="Compare a base with a shock at one step")
    compare.add_argument("base_job")
    compare.add_argument("shock_job", nargs="?", help="another job (default: a case of the base)")
    compare.add_argument("--base-case", default="Base", help="the base scenario (default Base)")
    compare.add_argument("--case", help="the shock scenario (default: the only other one)")
    compare.add_argument("--step", type=int, default=1, help="projection step (default 1)")
    compare.add_argument("--measure", action="append", help="a measure (repeatable)")
    compare.add_argument("--product", action="append", help="a product (repeatable)")
    compare.add_argument("--csv", type=Path, help="write every comparison row to this file")
    compare.add_argument(
        "--change-metric",
        choices=tuple(CHANGE_METRICS),
        default=CHANGE_OVER_ABSOLUTE_BASE,
        help="what the relative change divides by (default %(default)s)",
    )
    compare.add_argument("--store", help=STORE_HELP)

    trace = commands.add_parser("trace", help="Trace one amount to its formula and policies")
    trace.add_argument("job_id")
    trace.add_argument("--product", required=True)
    trace.add_argument("--measure", required=True)
    trace.add_argument("--step", type=int, default=1)
    trace.add_argument("--case", default="Base", help="scenario (default Base)")
    trace.add_argument("--policy", help="one policy number")
    trace.add_argument("--visibility", choices=("aggregate", "policy"), default="policy")
    trace.add_argument("--top", type=int, default=10)
    trace.add_argument("--json", action="store_true")
    trace.add_argument("--store", help=STORE_HELP)

    report = commands.add_parser("report", help="Write a finished job's redacted run record")
    report.add_argument("job_id")
    report.add_argument("--output", type=Path, required=True, help="JSON file to write")
    report.add_argument("--case", help="include the comparison of the base with this case")
    report.add_argument("--store", help=STORE_HELP)
    report.add_argument("--register", help=REGISTER_HELP)

    approvals = commands.add_parser("approvals", help="Approve and revoke assumption sets")
    actions = approvals.add_subparsers(dest="action", required=True)

    def action(name: str, help: str) -> argparse.ArgumentParser:
        parser: argparse.ArgumentParser = actions.add_parser(name, help=help)
        parser.add_argument("--register", help=REGISTER_HELP)
        return parser

    digest = action("digest", help="Show a run file's assumption set and its digest")
    digest.add_argument("config")
    digest.add_argument("--root")
    digest.add_argument("--json", action="store_true")
    approve = action("approve", help="Approve a run file's assumption set (or a digest)")
    approve.add_argument("target", help="a run file, or the digest of a registered set")
    approve.add_argument("--by", required=True, help="who approves")
    approve.add_argument("--product", action="append", required=True)
    approve.add_argument("--basis", action="append", required=True)
    approve.add_argument("--from", dest="effective_from", type=_date, required=True)
    approve.add_argument("--to", dest="effective_to", type=_date)
    approve.add_argument("--name", help="set name for a new version (versions are numbered)")
    approve.add_argument("--supersedes", help="an earlier approval this one replaces")
    approve.add_argument("--note", default="")
    approve.add_argument("--root")
    revoke = action("revoke", help="Revoke an approval")
    revoke.add_argument("decision_id")
    revoke.add_argument("--by", required=True)
    revoke.add_argument("--reason", required=True)
    revoke.add_argument("--effective", type=_time, help="when it takes effect (default now)")
    status = action("status", help="A set's approval now (or --at), for a scope if given")
    status.add_argument("target", help="a run file or a digest")
    status.add_argument("--product", action="append")
    status.add_argument("--basis")
    status.add_argument("--date", type=_date, help="valuation date")
    status.add_argument("--at", type=_time, help="as at this time (default now)")
    status.add_argument("--root")
    status.add_argument("--json", action="store_true")
    history = action("history", help="Every approval and revocation")
    history.add_argument("--json", action="store_true")
    job = action("job", help="A job's governance then and its set's approval now")
    job.add_argument("job_id")
    job.add_argument("--store", help=STORE_HELP)
    job.add_argument("--json", action="store_true")


def _format(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        if math.isnan(value):
            return "NaN"
        return f"{value:,.6g}" if abs(value) < 1e-3 and value != 0 else f"{value:,.2f}"
    return str(value)


def _relative(value: Any) -> str:
    return "-" if value is None else f"{value:+.4%}"


def _compare(args: argparse.Namespace) -> int:
    comparison = compare_jobs(
        args.base_job,
        args.shock_job,
        store=args.store,
        base_scenario=args.base_case,
        shock_scenario=args.case,
        step=args.step,
        measures=args.measure,
        products=args.product,
        change_metric=args.change_metric,
    )
    base, shock = comparison.base, comparison.shock
    print(f"base:  job {base.job_id} scenario {base.scenario} ({base.governance or 'ungoverned'})")
    print(
        f"shock: job {shock.job_id} scenario {shock.scenario} ({shock.governance or 'ungoverned'})"
    )
    print(f"step {comparison.step}; stale: {'yes' if comparison.stale else 'no'}")
    metric = CHANGE_METRICS[comparison.change_metric]
    print(f"relative change: {metric.formula} ({metric.id})")
    for warning in comparison.warnings:
        print(f"  warning: {warning}")
    for row in comparison.rows.iter_rows(named=True):
        path = f"[{row['Path']}] " if row["Path"] is not None else ""
        print(
            f"{row['Product']} {path}{column_label(row['Measure'])}, {row['Measure']} "
            f"({row['Kind'] or 'unknown'}): "
            f"{_format(row['Base'])} -> {_format(row['Shock'])}, change {_format(row['Change'])} "
            f"({_relative(row['Relative_Change'])}) [{row['Status']}]"
        )
    if args.csv is not None:
        comparison.rows.write_csv(args.csv)
        print(args.csv)
    return 0


def _trace(args: argparse.Namespace) -> int:
    trace = trace_amount(
        args.job_id,
        store=args.store,
        product=args.product,
        measure=args.measure,
        step=args.step,
        scenario=args.case,
        policy=args.policy,
        visibility=args.visibility,
        top=args.top,
    )
    if args.json:
        data = trace.as_dict()
        if trace.policies is not None:
            data["policies"] = trace.policies.to_dicts()
        print(json.dumps(data, indent=2, default=str))
        return 0
    info = trace.dictionary
    print(
        f"{trace.product} {column_label(trace.measure)}, {trace.measure}, at step {trace.step} "
        f"({trace.side.scenario}, job {trace.side.job_id}): {_format(trace.value)}"
    )
    units = in_currency(str(info.get("Units")), trace.currency)
    print(f"  kind {info.get('Kind')}, units {units}, sign {info.get('Sign')}")
    print(f"  aggregation: {info.get('Aggregation')}")
    print(f"  formula {info.get('Owner')}.{info.get('Source')}@{info.get('Basis')}:")
    print(f"    {trace.expression}")
    if trace.description:
        print(f"    {trace.description}")
    if trace.dependencies:
        print(f"  uses: {', '.join(trace.dependencies)}")
    for name, sha in sorted(trace.tables.items()):
        print(f"  looks up table {name} (sha256 {sha[:16]})")
    if trace.reproduced is not None:
        print(f"  sum of {trace.policy_count} policy values: {_format(trace.reproduced)}")
    if trace.policies is not None:
        print("  policy/month contributions:")
        for row in trace.policies.iter_rows(named=True):
            cells = ", ".join(f"{k} {_format(v)}" for k, v in row.items())
            print(f"    {cells}")
    for note in trace.notes:
        print(f"  note: {note}")
    return 0


def _report(args: argparse.Namespace) -> int:
    comparison = None
    if args.case is not None:
        comparison = compare_jobs(args.job_id, store=args.store, shock_scenario=args.case)
    record = run_record(
        args.job_id, store=args.store, register=args.register, comparison=comparison
    )
    args.output.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(args.output)
    return 0


def _approvals(args: argparse.Namespace) -> int:
    if args.action == "digest":
        found = assumption_set(args.config, root=args.root)
        if args.json:
            print(json.dumps(found.as_dict(), indent=2))
            return 0
        print(f"assumption set {found.digest}")
        for member in found.members:
            print(f"  {member.name} ({member.format or 'default format'}) {member.sha256[:16]}")
        if found.excluded:
            print(f"  policy data left out: {', '.join(found.excluded)}")
        return 0
    if args.action == "approve":
        decision = approve_assumption_set(
            args.target,
            by=args.by,
            products=args.product,
            bases=args.basis,
            effective_from=args.effective_from,
            effective_to=args.effective_to,
            name=args.name,
            supersedes=args.supersedes,
            note=args.note,
            register=args.register,
            root=args.root,
        )
        assert decision.scope is not None
        print(
            f"{decision.decision_id}: approved {decision.version} "
            f"({decision.assumption_set[:12]}) for {decision.scope.text()}"
        )
        return 0
    if args.action == "revoke":
        decision = revoke_approval(
            args.decision_id,
            by=args.by,
            reason=args.reason,
            effective=args.effective,
            register=args.register,
        )
        print(
            f"{decision.decision_id}: revoked {decision.revokes} ({decision.version}) from "
            f"{decision.effective_at:%Y-%m-%d %H:%M} UTC"
        )
        return 0
    if args.action == "status":
        found_status = approval_status(
            args.target,
            products=args.product,
            basis=args.basis,
            valuation_date=args.date,
            at=args.at,
            register=args.register,
            root=args.root,
        )
        if args.json:
            print(json.dumps(found_status.as_dict(), indent=2))
            return 0
        version = found_status.version or found_status.assumption_set[:12]
        print(f"{version}: {found_status.state}")
        print(f"  {found_status.reason}")
        return 0 if found_status.state == "approved" else 1
    if args.action == "history":
        decisions = approval_history(register=args.register)
        if args.json:
            dumped = [d.model_dump(mode="json", by_alias=True) for d in decisions]
            print(json.dumps(dumped, indent=2))
            return 0
        for d in decisions:
            what = (
                f"approve {d.version} for {d.scope.text()}"
                if d.scope is not None
                else f"revoke {d.revokes} ({d.version}) from {d.effective_at:%Y-%m-%d %H:%M}"
            )
            supersedes = f", superseding {d.supersedes}" if d.supersedes else ""
            print(f"{d.decision_id} {d.decided_at:%Y-%m-%d %H:%M} {d.by}: {what}{supersedes}")
        return 0
    governance = job_governance(args.job_id, store=args.store, register=args.register)
    if args.json:
        print(json.dumps(governance.as_dict(), indent=2))
        return 0
    print_governance(governance)
    return 0


def print_governance(governance: Any) -> None:
    label = governance.label
    if label is None:
        print(f"job {governance.job_id}: submitted without an assumption-set check")
        return
    version = label.version or label.assumption_set[:12]
    then = (
        f"approval {label.decision} by {label.approver} on {label.decided_at:%Y-%m-%d}"
        if label.decision
        else label.status
    )
    print(f"job {governance.job_id}: {label.mode} run on {version}, basis {label.basis}")
    print(f"  when submitted: {then}")
    if governance.current is not None:
        print(f"  now: {governance.current.state}: {governance.current.reason}")
    for problem in governance.problems:
        print(f"  problem: {problem}")


def operator_command(args: argparse.Namespace) -> int:
    if args.command == "outputs":
        frame = output_dictionary(args.codes)
        if args.csv is not None:
            frame.write_csv(args.csv)
            print(args.csv)
            return 0
        for row in frame.iter_rows(named=True):
            print(
                f"{row['Product']} {row['Name']}, {row['Output']}: {row['Kind']}, {row['Units']}, "
                f"basis {row['Basis'] or '-'}, step {row['Step']}; {row['Aggregation']}"
            )
        return 0
    if args.command == "compare":
        return _compare(args)
    if args.command == "trace":
        return _trace(args)
    if args.command == "report":
        return _report(args)
    return _approvals(args)
