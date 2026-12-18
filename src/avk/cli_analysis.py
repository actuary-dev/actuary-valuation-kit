"""Analysis commands: `avk contributions`."""

import argparse
import math
from pathlib import Path
from typing import Any

from avk.api import largest_contributions, policy_contributions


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


def _amount(value: float | None) -> str:
    return "undefined" if value is None or math.isnan(value) else f"{value:,.2f}"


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
        line = (
            f"{row['Product']} {row['Scenario']} {row['Measure']} at step {row['Step']}: "
            f"{_amount(row['Headline'])}; {row['Policies']:,} policies {proof}"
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
            print(f"  {product} {measure}: largest policies by {what}")
            for row in largest_contributions(path, measure, args.top).iter_rows(named=True):
                who = row["Policy_Number"] or f"{row['Policies']:,} other policies"
                share = "" if row["Share"] is None else f" ({row['Share']:.1%})"
                print(f"    {who}: {_amount(row['Contribution'])}{share}")
    for path in result.files:
        print(path)
    return 0 if result.reconciled else 1


def analysis_command(args: argparse.Namespace) -> int:
    return _contributions(args)
