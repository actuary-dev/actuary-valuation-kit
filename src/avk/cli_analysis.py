"""Analysis commands: `avk contributions`, `movement`, `shock-scope`, `convergence` and
`experience`."""

import argparse
import math
from pathlib import Path
from typing import Any

from avk.api import (
    column_label,
    convergence,
    experience_study,
    explain_movement,
    largest_contributions,
    policy_contributions,
    propose_table,
    shadow_run,
    shock_scope,
)
from avk.runtime.errors import ConfigError


def add_analysis_arguments(commands: Any) -> None:
    contributions = commands.add_parser(
        "contributions", help="Write what each policy adds to the headline figures"
    )
    contributions.add_argument("config", help="a single-path Valuation run file")
    contributions.add_argument("--case", help="also project this case and show the change")
    contributions.add_argument("--step", type=int, help="projection step (default: the headline's)")
    contributions.add_argument("--measure", action="append", help="an output column (repeatable)")
    contributions.add_argument(
        "--published", type=Path, help="folder of a finished run whose figures must be equal"
    )
    contributions.add_argument("--top", type=int, default=5, help="policies to list (default 5)")
    contributions.add_argument("--output", type=Path, help="folder for the files")
    contributions.add_argument("--root", help="root folder of relative paths")

    movement = commands.add_parser(
        "movement", help="Explain the change in the headline figures between two valuations"
    )
    movement.add_argument("opening", help="the opening Valuation run file")
    movement.add_argument("closing", help="the closing Valuation run file")
    movement.add_argument("--product", help="the product, when the run files hold several")
    movement.add_argument("--measure", action="append", help="an output column (repeatable)")
    movement.add_argument(
        "--interactions", action="store_true", help="also value each changed input alone"
    )
    movement.add_argument("--group-by", help="policy effects by this policy file column")
    movement.add_argument(
        "--minimum-group", type=int, default=1, help="pool groups of fewer policies (default 1)"
    )
    for side in ("opening", "closing"):
        movement.add_argument(
            f"--{side}-published", type=Path, help=f"folder of the {side} run as reported"
        )
    movement.add_argument("--output", type=Path, help="folder for the files")
    movement.add_argument("--root", help="root folder of relative paths")

    scope = commands.add_parser("shock-scope", help="Show how much of the book each shock reaches")
    scope.add_argument("config", metavar="RUN_FILE", help="a single-path run file with cases")
    scope.add_argument("--case", help="report only this case")
    scope.add_argument("--output", type=Path, help="folder for the CSV and JSON reports")
    scope.add_argument("--root", help="root folder of relative paths")

    precision = commands.add_parser(
        "convergence", help="Report sampling precision in a finished run"
    )
    precision.add_argument("config", metavar="RUN_FILE", help="a multi-path Valuation run file")
    precision.add_argument("results", type=Path, help="folder of the finished valuation")
    precision.add_argument("--measure", action="append", required=True, help="an aggregate column")
    precision.add_argument("--step", type=int, help="projection step (default: the headline's)")
    precision.add_argument("--percentile", type=float, action="append", help="quantile probability")
    precision.add_argument("--cte", type=float, action="append", help="tail exclusion probability")
    precision.add_argument("--tail", choices=("upper", "lower"), default="upper")
    precision.add_argument("--confidence", type=float, default=0.95)
    precision.add_argument("--output", type=Path, help="folder for the CSV and JSON reports")
    precision.add_argument("--root", help="root folder of relative paths")

    study = commands.add_parser(
        "experience", help="Compare actual events with the current table, and propose a new table"
    )
    study.add_argument("config", metavar="RUN_FILE", help="the run file with the current table")
    study.add_argument("experience", metavar="EXPERIENCE", help="CSV or Parquet file of exposure")
    study.add_argument("--table", required=True, help="lapse_rates_term or mortality")
    study.add_argument("--product", help="the product whose table is studied (default TERM)")
    study.add_argument(
        "--group-by", nargs="+", default=[], metavar="AXIS", help="key columns with own factors"
    )
    study.add_argument("--weight", choices=("events", "amounts"), default="events")
    study.add_argument("--full-credibility", type=float, help="events for full credibility")
    study.add_argument("--minimum-events", type=float, default=0, help="fewer keep a factor of 1")
    study.add_argument("--output", type=Path, help="folder for the files")
    study.add_argument(
        "--propose", action="store_true", help="write a proposed table and a run file to test it"
    )
    study.add_argument("--root", help="root folder of relative paths")


def _amount(value: float | None) -> str:
    return "undefined" if value is None or math.isnan(value) else f"{value:,.2f}"


def _named(measure: str) -> str:
    """A measure in print: its plain name, then the variable to cite."""
    return f"{column_label(measure)}, {measure}"


def _contributions(args: argparse.Namespace) -> int:
    result = policy_contributions(
        args.config,
        output=args.output,
        case=args.case,
        measures=args.measure,
        step=args.step,
        published=args.published,
        root=args.root,
    )
    for row in result.reconciliation.iter_rows(named=True):
        proof = "equal bit for bit" if row["Exact"] else "DO NOT REPRODUCE IT"
        amount = "not available" if row["Headline"] is None else _amount(row["Headline"])
        line = (
            f"{row['Product']} {row['Scenario']} {_named(row['Measure'])}, at step {row['Step']}: "
            f"{amount}; {row['Policies']:,} policies {proof}"
        )
        if row["Reason"]:
            line += f"; {row['Reason']}"
        if row["Undefined_Policies"]:
            line += (
                f"; {row['Undefined_Policies']:,} policies with undefined values counted as zero"
            )
        if row["Matches_Published"] is not None:
            line += (
                "; equals the published figure"
                if row["Matches_Published"]
                else f"; PUBLISHED FIGURE IS {_amount(row['Published'])}"
            )
        print(line)
    what = "change" if args.case else "amount"
    by_product = result.reconciliation.partition_by("Product", maintain_order=True)
    for path, rows in zip(result.files, by_product, strict=False):  # then the reconciliation
        product = rows["Product"][0]
        for measure in rows["Measure"].unique(maintain_order=True):
            print(f"  {product} {_named(measure)}: largest policies by {what}")
            for row in largest_contributions(path, measure, args.top).iter_rows(named=True):
                if row.get("Reason"):
                    print(f"    Not available. {row['Reason']}")
                    continue
                who = row["Policy_Number"] or f"{row['Policies']:,} other policies"
                share = "" if row["Share"] is None else f" ({row['Share']:.1%})"
                print(f"    {who}: {_amount(row['Contribution'])}{share}")
    for path in result.files:
        print(path)
    return 0 if result.reconciled else 1


def _movement(args: argparse.Namespace) -> int:
    result = explain_movement(
        args.opening,
        args.closing,
        product=args.product,
        measures=args.measure,
        interactions=args.interactions,
        opening_published=args.opening_published,
        closing_published=args.closing_published,
        group_by=args.group_by,
        minimum_group=args.minimum_group,
        output=args.output,
        root=args.root,
    )
    for rows in result.walk.partition_by("Measure", maintain_order=True):
        print(f"{result.product} {_named(rows['Measure'][0])}, over {result.months} months")
        for row in rows.iter_rows(named=True):
            effect = "" if row["Effect"] is None else _amount(row["Effect"])
            value = "not available" if row["Value_After"] is None else _amount(row["Value_After"])
            line = f"  {row['Step']:<54}{effect:>18}{value:>18}"
            if row["Interaction"] is not None:
                line += f"  (alone {_amount(row['Alone'])})"
            if row["Policies"] is not None:
                line += f"  {row['Policies']:,} policies"
            if row["Note"]:
                line += f"  {row['Note']}"
            print(line)
    for column, count in result.data_changes.items():
        print(f"  {column} differs for {count:,} continuing policies")
    for note in result.notes:
        print(note)
    for path in result.files:
        print(path)
    if not result.reconciled:
        print("A RESIDUAL IS LARGER THAN ROUNDING")
    return 0 if result.reconciled else 1


def _shock_scope(args: argparse.Namespace) -> int:
    result = shock_scope(args.config, case=args.case, output=args.output, root=args.root)
    print("Product  Case  Shock  Side  Source  Affected / Policies  Exposure share  Effect change")
    for row in result.rows.iter_rows(named=True):
        share = row["Affected_Share"]
        shown = "-" if share is None else f"{share:.1%}"
        effect = (
            "-"
            if row["Effect_Measure"] is None
            else f"{column_label(row['Effect_Measure'])} {_amount(row['Effect_Change'])}"
        )
        print(
            f"{row['Product']}  {row['Case']}  {row['Shock']}  {row['Side']}  {row['Rate_Source']}"
            f"  {row['Affected_Policies']:,} / {row['Policies']:,}  {shown}  {effect}"
        )
    for warning in result.warnings:
        print(warning)
    for path in result.files:
        print(path)
    return 0


def analysis_command(args: argparse.Namespace) -> int:
    if args.command == "movement":
        return _movement(args)
    if args.command == "experience":
        return _experience(args)
    if args.command == "convergence":
        return _convergence(args)
    return _shock_scope(args) if args.command == "shock-scope" else _contributions(args)


def _experience(args: argparse.Namespace) -> int:
    if args.propose and args.output is None:
        raise ConfigError("--propose needs --output, the folder for the proposal")
    standard = {} if args.full_credibility is None else {"full_credibility": args.full_credibility}
    study = experience_study(
        args.config,
        args.experience,
        table=args.table,
        product=args.product,
        weight=args.weight,
        group_by=args.group_by,
        minimum_events=args.minimum_events,
        output=args.output,
        root=args.root,
        **standard,
    )
    names = " ".join(study.group_by) or "all cells"
    print(f"{names}  Events  Expected  A/E (95% interval)  A/E by amount  Credibility  Factor")
    for row in study.by_group.iter_rows(named=True):
        ratios = {
            name: "-" if row[name] is None else f"{row[name]:.1%}"
            for name in ("AE_Events", "AE_Lower", "AE_Upper", "AE_Amount")
        }
        print(
            f"{' '.join(str(row[key]) for key in study.group_by) or 'all'}"
            f"  {row['Events']:,.0f}  {row['Expected_Events']:,.1f}  {ratios['AE_Events']}"
            f" ({ratios['AE_Lower']} to {ratios['AE_Upper']})  {ratios['AE_Amount']}"
            f"  {row['Credibility']:.1%}  {row['Factor']:.4f}"
            + (f"  {row['Reason']}" if row["Reason"] else "")
        )
    for line in (*study.warnings, *study.notes):
        print(line)
    for path in study.files:
        print(path)
    if args.propose:
        proposal = propose_table(study, args.output)
        shadow = shadow_run(args.config, proposal, args.output, root=args.root)
        print(f"{proposal.path}\n{proposal.record}\n{shadow}")
        if proposal.capped:
            print(f"{len(proposal.capped)} cells are held at 1; the record lists them.")
        print("The table is proposed, not approved. The current basis is unchanged.")
        print(f'To see its effect: avk run "{shadow}"')
        print(
            f"To adopt it, name {proposal.path.name} under Inputs.Replace.{proposal.table} in a new"
            " run file, then: avk approvals digest NEW_RUN_FILE"
        )
    return 0


def _convergence(args: argparse.Namespace) -> int:
    levels = {}
    if args.percentile is not None:
        levels["percentiles"] = args.percentile
    if args.cte is not None:
        levels["cte_levels"] = args.cte
    result = convergence(
        args.config,
        args.results,
        measures=args.measure,
        step=args.step,
        tail=args.tail,
        confidence=args.confidence,
        output=args.output,
        root=args.root,
        **levels,
    )
    full = result.panel["Paths"].max()
    for row in result.panel.iter_rows(named=True):
        if row["Paths"] != full:
            continue
        shown = {
            name: "-" if row[name] is None else _amount(row[name])
            for name in ("Estimate", "Standard_Error", "Lower", "Upper")
        }
        print(
            f"{_named(row['Measure'])}  {row['Statistic']}  {shown['Estimate']}"
            f"  error {shown['Standard_Error']}  interval {shown['Lower']} to {shown['Upper']}"
        )
        if row["Reason"]:
            print(f"  {row['Reason']}")
    for path in result.files:
        print(path)
    return 0
