"""Command-line entry point; only this boundary maps errors to process exit codes."""

import argparse
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from avk.api import (
    capabilities,
    capability_manifest,
    check,
    compile,
    diagnose,
    estimate_run,
    guarantee_cost,
    migrate_run_file,
    par_calibrate,
    par_sensitivities,
    replicate,
    run,
    run_kernels,
    ul_compliance,
    ul_illustration,
    ul_residual_additions,
    version,
)
from avk.cli_analysis import add_analysis_arguments, analysis_command
from avk.cli_job import add_job_arguments, job_command
from avk.cli_operator import add_operator_arguments, operator_command
from avk.cli_text import AvkParser, counted, describe, shown_path
from avk.conformance.commands import add_product_check_arguments, product_check_command
from avk.demo.generate import add_generate_arguments, generate
from avk.extend.commands import add_extend_arguments, extend_command
from avk.journey.commands import add_journey_arguments, journey_command
from avk.modeldiff.__main__ import add_comparison_arguments, comparison_command
from avk.onboarding.commands import add_import_arguments, import_command
from avk.review.commands import add_pack_arguments, pack_command
from avk.runs.par_scenarios import generate_par_scenarios
from avk.runs.scenarios import generate_scenarios, scenario_library
from avk.runtime.errors import AvkError
from avk.snapshots.commands import add_snapshot_arguments, snapshot_command
from avk.start import (
    add_connect_arguments,
    add_start_arguments,
    connect_command,
    start_command,
)


def _numbers(kind: type[int] | type[float]) -> Callable[[str], list[Any]]:
    """An argparse type for a comma separated list of numbers."""

    def parse(text: str) -> list[Any]:
        try:
            return [kind(part) for part in text.split(",") if part.strip()]
        except ValueError as error:
            raise argparse.ArgumentTypeError(
                f"expected comma separated numbers: {text!r}"
            ) from error

    return parse


def _add_ul_arguments(commands: Any) -> None:
    """The unit-linked compliance commands."""
    unit_linked = commands.add_parser("ul", help="Unit-linked compliance: RIY and illustrations")
    actions = unit_linked.add_subparsers(dest="action", required=True)
    compliance = actions.add_parser(
        "compliance", help="Test every variant against the reduction-in-yield caps"
    )
    compliance.add_argument("config")
    compliance.add_argument("--root")
    compliance.add_argument("--rates", type=_numbers(float), default=[0.04, 0.08])
    compliance.add_argument("--terms", type=_numbers(int), default=[10, 20, 30])
    compliance.add_argument("--frequencies", type=_numbers(int), default=[1, 12])
    compliance.add_argument("--premiums", type=_numbers(float), default=None)
    compliance.add_argument("--fund", default=None)
    compliance.add_argument("--output", help="folder for the CSV files")
    compliance.add_argument(
        "--strict", action="store_true", help="exit 1 if any case fails at any gross return"
    )
    illustration = actions.add_parser(
        "illustration", help="Benefit illustration of one policy by policy year"
    )
    illustration.add_argument("config")
    illustration.add_argument("--policy", required=True, help="Policy Number")
    illustration.add_argument("--root")
    illustration.add_argument("--rates", type=_numbers(float), default=[0.04, 0.08])
    illustration.add_argument("--output", help="folder for the CSV file")
    additions = actions.add_parser(
        "additions", help="Residual additions per policy and policy year"
    )
    additions.add_argument("config")
    additions.add_argument("--policy", default=None, help="one Policy Number (default: all)")
    additions.add_argument("--root")
    additions.add_argument("--rates", type=_numbers(float), default=[0.04, 0.08])
    additions.add_argument("--output", help="folder for the CSV file")


def _ul_illustration(args: argparse.Namespace) -> int:
    result = ul_illustration(
        args.config, args.policy, root=args.root, rates=args.rates, output=args.output
    )
    table = result.table
    print(f"Benefit illustration for {args.policy} ({table['Product_Variant'][0]})")
    for rate in table["Gross_Return"].unique(maintain_order=True):
        print(f"  gross return {rate:.2%}: year, fund value, death benefit, surrender value, RIY")
        rows = table.filter(table["Gross_Return"] == rate)
        last = rows["Policy_Year"].max()
        for row in rows.iter_rows(named=True):
            if row["Policy_Year"] % 5 and row["Policy_Year"] != last:
                continue
            surrender = row["Surrender_Value"]
            riy_value = row["RIY"]
            print(
                f"    {row['Policy_Year']:>3}  {row['Fund_Value']:>14,.2f}"
                f"  {row['Death_Benefit']:>14,.2f}"
                f"  {'maturity' if surrender is None else format(surrender, ',.2f'):>14}"
                f"  {'' if riy_value is None else format(riy_value, '.4%'):>8}"
            )
    for path in result.files:
        print(f"  {path}")
    return 0


def _ul_additions(args: argparse.Namespace) -> int:
    result = ul_residual_additions(
        args.config, root=args.root, rates=args.rates, policy=args.policy, output=args.output
    )
    table = result.table
    needed = table.filter(table["Residual_Addition"] > 0)
    policies = table["Policy_Number"].n_unique()
    print(
        f"{policies} policies tested; {needed['Policy_Number'].n_unique()} need a residual "
        f"addition in {needed.height} policy-year results"
    )
    if result.skipped:
        print(f"  {len(result.skipped)} policies are not premium-paying and were skipped")
    for path in result.files:
        print(f"  {path}")
    return 0


def _ul_command(args: argparse.Namespace) -> int:
    if args.action == "illustration":
        return _ul_illustration(args)
    if args.action == "additions":
        return _ul_additions(args)
    report = ul_compliance(
        args.config,
        root=args.root,
        rates=args.rates,
        terms=args.terms,
        frequencies=args.frequencies,
        premiums=args.premiums,
        fund=args.fund,
        output=args.output,
    )
    columns = [name for name in report.variants.columns if name.startswith("Status_")]
    print("Reduction in yield against the caps, worst status over each variant's cases")
    for row in report.variants.iter_rows(named=True):
        statuses = "  ".join(f"{name[7:]}: {row[name]}" for name in columns)
        print(f"  {row['Variant']:<26} {row['Regime']:<12} {row['Cases']:>3} cases  {statuses}")
    failed = report.summary.filter(~report.summary["Status"].is_in(["pass", "pass_with_additions"]))
    print(f"{failed.height} of {report.summary.height} case results fail")
    for path in report.files:
        print(f"  {path}")
    return 1 if args.strict and failed.height else 0


def _add_config_arguments(commands: Any) -> None:
    """The run-file commands."""
    config = commands.add_parser("config", help="Work with run files")
    actions = config.add_subparsers(dest="action", required=True)
    migrate = actions.add_parser(
        "migrate",
        help="Write a run file as another run-file version, keeping every setting",
        description=(
            "Write SOURCE as a version 2 (or 1) run file at --out. The source is never "
            "changed; paths relative to the run file are rewritten when --out is in another "
            "folder; JSON stays JSON and YAML stays YAML."
        ),
    )
    migrate.add_argument("source", type=Path)
    migrate.add_argument("--out", type=Path, required=True, help="destination run file")
    migrate.add_argument("--to-version", type=int, choices=(1, 2), default=2)
    migrate.add_argument(
        "--dry-run", action="store_true", help="print the changes and write nothing"
    )
    migrate.add_argument("--force", action="store_true", help="replace an existing --out file")


def _config_command(args: argparse.Namespace) -> int:
    result = migrate_run_file(
        args.source, args.out, to_version=args.to_version, dry_run=args.dry_run, force=args.force
    )
    for line in result.lines():
        print(line)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Return 0 on success, 1 for AvkError; argparse exits 2 for usage errors."""
    try:
        parser = AvkParser(
            prog="avk",
            description="Actuary Valuation Kit: check, run, explain and audit a valuation.",
        )
        parser.add_argument("--version", action="version", version=version())
        commands = parser.add_subparsers(
            dest="command", prog="avk", parser_class=argparse.ArgumentParser
        )
        runner = commands.add_parser("run", help="Validate, project and write one run")
        runner.add_argument("config")
        runner.add_argument("--root")
        runner.add_argument("--output", help="output folder (replaces the run's Output_path)")
        runner.add_argument(
            "--write-policy-capital",
            action="store_true",
            help="export participating valuation-date policy capital from StressCapital",
        )
        runner.add_argument(
            "--diagnostics", help="folder for every column of every policy-month (small books)"
        )
        checker = commands.add_parser("check", help="Validate the run and its input tables")
        checker.add_argument("config")
        checker.add_argument("--root")
        checker.add_argument("--dump-inputs")
        checker.add_argument("--json", action="store_true", help="print the diagnosis as JSON")
        checker.add_argument(
            "--show-values",
            action="store_true",
            help="print policy numbers, values and full paths (requires --json)",
        )
        compiler = commands.add_parser(
            "compile",
            help="Build product kernels into the cache (every product if none named)",
        )
        compiler.add_argument(
            "codes", nargs="*", metavar="CODE", help="a product code or a product source file"
        )
        compiler.add_argument(
            "--device", default="cpu", help="execution device (cpu only in this release)"
        )
        compiler.add_argument(
            "--run",
            metavar="FILE",
            help="the kernels this run file uses, instead of named products",
        )
        depth = compiler.add_mutually_exclusive_group()
        depth.add_argument(
            "--explain", action="store_true", help="print passes, columns and manifests"
        )
        depth.add_argument(
            "--list",
            action="store_true",
            help="print code, composition, bases and identity (compiles nothing)",
        )
        manifest = commands.add_parser(
            "capability-manifest", help="Print each product's run support as JSON"
        )
        manifest.add_argument("codes", nargs="*", metavar="CODE", help="products (default: all)")
        matrix = commands.add_parser(
            "capabilities", help="List the run modes and bases each product supports"
        )
        matrix.add_argument("codes", nargs="*", metavar="CODE", help="products (default: all)")
        add_start_arguments(
            commands.add_parser("start", help="Open Valuation Studio on a ready demonstration")
        )
        add_connect_arguments(
            commands.add_parser(
                "connect", help="Use AVK from Claude, Cursor, VS Code, OpenCode or Gemini CLI"
            )
        )
        demo = commands.add_parser("demo", help="Work with invented demonstration books")
        demo_actions = demo.add_subparsers(dest="action", required=True)
        add_generate_arguments(demo_actions.add_parser("generate", help="Generate a demo book"))
        _add_ul_arguments(commands)
        _add_config_arguments(commands)
        add_job_arguments(commands)
        _add_schedule_arguments(commands)
        _add_estimate_arguments(commands)
        add_operator_arguments(commands)
        add_analysis_arguments(commands)
        add_import_arguments(commands)
        add_pack_arguments(commands)
        add_snapshot_arguments(commands)
        add_journey_arguments(commands)
        add_extend_arguments(
            commands.add_parser("extend", help="Add your own products beside a book, and test them")
        )
        add_product_check_arguments(
            commands.add_parser(
                "check-product",
                help="Check how a product behaves on a run file, and compare independent figures",
            )
        )
        add_comparison_arguments(
            commands.add_parser(
                "compare-models", help="Show what an extension model changed against its template"
            )
        )
        par = commands.add_parser("par", help="Investigate participating bonus supportability")
        par_actions = par.add_subparsers(dest="action", required=True)
        calibrate = par_actions.add_parser("calibrate", help="Solve the three bonus rates")
        calibrate.add_argument("config")
        calibrate.add_argument("--policy")
        calibrate.add_argument("--bonus-rates-output", type=Path)
        sensitivities = par_actions.add_parser(
            "sensitivities", help="Run the bonus and one-way grids"
        )
        sensitivities.add_argument("config")
        sensitivities.add_argument("--policy")
        sensitivities.add_argument("--output", type=Path)
        guarantee = commands.add_parser(
            "guarantee-cost",
            help="Value a crediting floor: the run with the floor on and off on the same paths",
        )
        guarantee.add_argument("config")
        guarantee.add_argument("--root")
        guarantee.add_argument("--output", type=Path, help="folder for the two runs and reports")
        guarantee.add_argument(
            "--top", type=int, default=10, help="driving scenarios to list (default 10)"
        )
        scenarios = commands.add_parser("scenarios", help="Write supplied scenario files")
        scenario_actions = scenarios.add_subparsers(dest="action", required=True)
        scenario_generate = scenario_actions.add_parser(
            "generate", help="Run the scenario generator"
        )
        scenario_generate.add_argument("run_file", type=Path)
        scenario_generate.add_argument("output", type=Path)
        par_scenarios = scenario_actions.add_parser(
            "participating", help="Write the participating fund scenario library"
        )
        par_scenarios.add_argument("run_file", type=Path)
        par_scenarios.add_argument("output", type=Path)
        library = scenario_actions.add_parser(
            "library", help="Apply deterministic scenario overlays"
        )
        library.add_argument("run_file", type=Path)
        library.add_argument("library_file", type=Path)
        library.add_argument("folder", type=Path)
        replica = commands.add_parser(
            "replicate",
            help="Write an Excel workbook that recalculates the projection of a policy testbed",
        )
        replica.add_argument("config")
        chosen = replica.add_mutually_exclusive_group()
        chosen.add_argument(
            "--policies", nargs="+", metavar="POLICY", help="testbed Policy Numbers (at most 50)"
        )
        chosen.add_argument(
            "--first", type=int, metavar="N", help="the book's first N policies (default 50)"
        )
        replica.add_argument("--scenario", help="scenario id (default: the run's first)")
        replica.add_argument("--product", help="product code, when the run has several")
        replica.add_argument("--basis", help="limit the workbook to one basis")
        replica.add_argument("--case", help="a Sensitivities case (default: the base)")
        replica.add_argument("--root")
        replica.add_argument("--output", type=Path, help="the .xlsx file to write")
        replica.add_argument(
            "--run-output",
            type=Path,
            help="a completed run's output folder (or seriatim file) to reconcile with",
        )
        replica.add_argument(
            "--reference",
            choices=("auto", "all", "outputs", "none"),
            default="auto",
            help="AVK values stored for the checks (auto: every column when it fits)",
        )
        replica.add_argument(
            "--verify",
            choices=("none", "offline", "excel"),
            default="none",
            help="recalculate the workbook for every testbed policy and compare with AVK",
        )
        describe(parser)
        args = parser.parse_args(argv)
        if args.command == "replicate":
            done = replicate(
                args.config,
                policies=args.policies,
                first=args.first,
                scenario=args.scenario,
                product=args.product,
                basis=args.basis,
                case=args.case,
                root=args.root,
                output=args.output,
                reference=args.reference,
                verify=args.verify,
                run_output=args.run_output,
            )
            book = done.workbook
            print(f"Replica written: {book.path}")
            print(
                f"  {book.policies} policies, {book.columns} columns x {book.months} months, "
                f"{book.formulas:,} formulas; AVK reference values: {book.reference_mode}"
            )
            if done.verification is not None:
                print(done.verification.to_markdown())
                return 0 if done.verification.ok else 1
            return 0
        if args.command == "start":
            return start_command(args)
        if args.command == "connect":
            return connect_command(args)
        if args.command == "ul":
            return _ul_command(args)
        if args.command == "config":
            return _config_command(args)
        if args.command == "estimate":
            return _estimate_command(args)
        if args.command == "schedule":
            return _schedule_command(args)
        if args.command == "job":
            return job_command(args)
        if args.command == "import":
            return import_command(args)
        if args.command == "pack":
            return pack_command(args)
        if args.command == "snapshot":
            return snapshot_command(args)
        if args.command == "journey":
            return journey_command(args)
        if args.command == "extend":
            return extend_command(args)
        if args.command == "check-product":
            return product_check_command(args)
        if args.command == "compare-models":
            return comparison_command(args)
        if args.command in ("outputs", "compare", "trace", "report", "approvals"):
            return operator_command(args)
        if args.command in (
            "contributions",
            "movement",
            "shock-scope",
            "convergence",
            "experience",
        ):
            return analysis_command(args)
        if args.command == "demo":
            print(
                generate(args.folder, args.product, args.count, args.seed, features=args.features)
            )
        elif args.command == "par":
            if args.action == "calibrate":
                rates = par_calibrate(
                    args.config, policy=args.policy, bonus_rates_output=args.bonus_rates_output
                )
                print(rates.write_csv(), end="")
            else:
                sensitivity = par_sensitivities(args.config, policy=args.policy, output=args.output)
                if args.output is None:
                    print(sensitivity.table.write_csv(), end="")
                else:
                    print(args.output)
                print(f"First bonus step reaching target (bp) = {sensitivity.first_target_step}")
                print(
                    "Points with reserve below best-estimate liability = "
                    f"{sensitivity.prudence_breaches}"
                )
        elif args.command == "guarantee-cost":
            cost = guarantee_cost(args.config, root=args.root, output=args.output, top=args.top)
            if cost.standard_error is None:
                precision = f"no standard error: {cost.standard_error_reason}"
            else:
                match cost.paths_per_unit:
                    case 1:
                        units = "paths"
                    case 2:
                        units = "pairs"
                    case size:
                        units = f"units of {size} paths"
                precision = (
                    f"standard error {cost.standard_error:,.2f} "
                    f"from {cost.independent_units} independent {units}"
                )
            print(
                f"{cost.product} guarantee cost over {cost.scenarios} {cost.measure} paths: "
                f"{cost.cost:,.2f} ({precision})"
            )
            print(
                f"  liability with the floor {cost.liability_with_floor:,.2f}, "
                f"without {cost.liability_without_floor:,.2f}"
            )
            print("  driving scenarios (largest contributions):")
            for row in cost.drivers.iter_rows(named=True):
                print(
                    f"    {row['Scenario']}: cost {row['Guarantee_Cost']:,.2f}, "
                    f"share {row['Share_Of_Cost']:.1%}, floor binds "
                    f"{row['Floor_Binding_Months']} months"
                )
            for note in cost.notes:
                print(f"  {note}")
            for path in cost.files:
                print(f"  {path}")
        elif args.command == "scenarios":
            if args.action == "generate":
                print(generate_scenarios(args.run_file, args.output))
            elif args.action == "participating":
                print(generate_par_scenarios(args.run_file, args.output))
            else:
                for path in scenario_library(args.run_file, args.library_file, args.folder):
                    print(path)
        elif args.command == "run":
            result = run(
                args.config,
                root=args.root,
                diagnostics=args.diagnostics,
                output=args.output,
                write_policy_capital=args.write_policy_capital,
            )
            seconds = result.timings.get("compile", 0.0)
            kernels = ", ".join(
                f"{code} {identity[:16]}; "
                + (
                    f"cache hit, loaded in {seconds:.2f} s"
                    if result.cache_hits.get(code)
                    else f"compiled in {seconds:.2f} s"
                )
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
        elif args.command == "capability-manifest":
            import json

            print(json.dumps(capability_manifest(args.codes), indent=2))
        elif args.command == "capabilities":
            table = capabilities()
            if args.codes:
                table = table.filter(table["Product"].is_in(args.codes))
            for code in table["Product"].unique(maintain_order=True):
                rows = table.filter(table["Product"] == code)
                if rows["Supported"].is_null().all():
                    print(f"{code}: no declared capabilities (the product checks its run types)")
                    continue
                print(code)
                for mode in rows["Run_Mode"].unique(maintain_order=True):
                    cells = rows.filter(rows["Run_Mode"] == mode)
                    summary = ", ".join(
                        f"{basis} {'yes' if supported else 'no'}"
                        for basis, supported in zip(cells["Basis"], cells["Supported"], strict=True)
                    )
                    print(f"  {mode:<20} {summary}")
        elif args.command == "check":
            import json

            if args.show_values and not args.json:
                checker.error("--show-values requires --json")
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
        elif args.command == "compile":
            if args.run is not None:
                if args.codes or args.explain:
                    raise AvkError("--run takes no product codes and no --explain.")
                infos = run_kernels(args.run, build=not args.list)
            else:
                infos = compile(
                    args.codes, device=args.device, explain=args.explain, listing=args.list
                )
            for number, info in enumerate(infos):
                if info.explanation is not None:
                    print(("\n" if number else "") + info.explanation, end="")
                elif args.list:
                    name, *bases = info.composition
                    print(
                        f"{info.code}  {name}={'+'.join(bases)}  {','.join(info.bases)}  "
                        f"{info.identity}"
                    )
                else:
                    columns = f"{len(info.columns)} column{'s' if len(info.columns) != 1 else ''}"
                    passes = f"{len(info.passes)} pass{'es' if len(info.passes) != 1 else ''}"
                    seconds = info.compile_seconds or 0.0
                    built = (
                        f"cache hit, loaded in {seconds:.2f} s"
                        if info.cache_hit
                        else f"compiled in {seconds:.2f} s"
                    )
                    identity = (info.identity or "")[:16]
                    print(
                        f"{info.code}: {columns} in {passes} on bases {', '.join(info.bases)}; "
                        f"identity {identity}; {built}"
                    )
        else:
            parser.print_help()
        return 0
    except AvkError as error:
        print(f"avk: {type(error).__name__}: {error}", file=sys.stderr)
        return 1


def _add_estimate_arguments(commands: Any) -> None:
    parser = commands.add_parser("estimate", help="Estimate a run's time from recorded runs")
    parser.add_argument("config")
    parser.add_argument(
        "--history", nargs="+", required=True, help="folders that hold earlier run outputs"
    )
    parser.add_argument("--root")
    parser.add_argument("--json", action="store_true")


def _duration(seconds: float) -> str:
    if seconds < 90:
        return f"{seconds:.0f} s" if seconds >= 10 else f"{seconds:.1f} s"
    return f"{seconds / 60:.0f} min" if seconds < 5400 else f"{seconds / 3600:.1f} h"


def _estimate_command(args: argparse.Namespace) -> int:
    import json
    from dataclasses import asdict

    found = estimate_run(args.config, history=args.history, root=args.root)
    if args.json:
        print(json.dumps(asdict(found), indent=2))
        return 0
    if found.seconds is not None and found.low is not None and found.high is not None:
        print(
            f"Run: about {_duration(found.seconds)}, "
            f"between {_duration(found.low)} and {_duration(found.high)}"
        )
    if found.compiled:
        print("Formulas: already compiled")
    elif found.compile_seconds is not None:
        print(f"Formulas: about {_duration(found.compile_seconds)} to compile first")
    else:
        print("Formulas: not compiled yet")
    print(found.note)
    return 0


def _add_schedule_arguments(commands: Any) -> None:
    group = commands.add_parser("schedule", help="Inspect and advance monthly jobs")
    actions = group.add_subparsers(dest="action", required=True)
    for action, about in (
        ("status", "Show where each month stands"),
        ("advance", "Run the next step of every month that is ready"),
        ("restate", "Run a finished month again, with a reason"),
        ("retry", "Try a failed month again"),
    ):
        parser = actions.add_parser(action, help=about)
        parser.add_argument("file")
        parser.add_argument("--store", required=True)
        parser.add_argument("--period", required=action in ("restate", "retry"))
        parser.add_argument("--at", help="ISO observation time")
        parser.add_argument("--json", action="store_true")
        if action == "restate":
            parser.add_argument("--reason", required=True)
    drift = actions.add_parser("drift", help="Compare published months with limits you state")
    drift.add_argument("file")
    drift.add_argument("--store", required=True)
    drift.add_argument("--limits", required=True, help="Figures to watch and their limits")
    drift.add_argument("--from", dest="first", metavar="YYYY-MM", help="First month")
    drift.add_argument("--to", dest="last", metavar="YYYY-MM", help="Last month")
    drift.add_argument("--json", action="store_true")


def _schedule_command(args: argparse.Namespace) -> int:
    import json
    from datetime import datetime

    if args.action == "drift":
        from avk.cli_job import drift_command

        return drift_command(args)

    from avk.runs.jobs import (
        ScheduleStatus,
        advance_schedule,
        restate_period,
        retry_period,
        schedule_status,
    )

    try:
        at = datetime.fromisoformat(args.at) if args.at else None
    except ValueError:
        raise AvkError("Expected an ISO time for --at.") from None
    report: ScheduleStatus
    if args.action in ("status", "advance"):
        command = schedule_status if args.action == "status" else advance_schedule
        report = command(args.file, store=args.store, period=args.period, at=at)
    else:
        if args.action == "restate":
            item = restate_period(
                args.file, args.period, store=args.store, reason=args.reason, at=at
            )
        else:
            item = retry_period(args.file, args.period, store=args.store, at=at)
        report = ScheduleStatus(
            schedule_status(args.file, store=args.store, period=args.period, at=at).name, (item,)
        )
    if args.json:
        print(json.dumps(report.as_dict(), indent=2))
    else:
        for row in report.periods:
            print(
                " ".join(
                    x
                    for x in (
                        report.name,
                        row.period,
                        row.state,
                        row.version,
                        row.job_id,
                        row.message,
                    )
                    if x
                )
            )
            for feed in row.feeds:
                print(f"  {feed.state}  {feed.message}")
    return int(
        any(p.state in {"late", "blocked", "invalid", "failed", "restated"} for p in report.periods)
    )
