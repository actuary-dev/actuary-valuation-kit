"""The `avk extend` commands."""

import argparse
import json
from pathlib import Path

from avk.extend import label
from avk.extend.packages import (
    disable,
    enable,
    enabled_packages,
    find_packages,
    package_folder,
    read_package,
)
from avk.runtime.errors import ConfigError


def add_extend_arguments(parser: argparse.ArgumentParser) -> None:
    actions = parser.add_subparsers(dest="action", required=True)

    def action(name: str, about: str, *, slug: bool = True) -> argparse.ArgumentParser:
        made = actions.add_parser(name, help=about)
        if slug:
            made.add_argument("name", help="the package's folder name, for example term-plus")
        made.add_argument(
            "--workspace", type=Path, default=Path(), help="folder that holds extensions/"
        )
        return made

    new = action("new", "Make a product package from an existing product")
    new.add_argument("--from", dest="base", required=True, metavar="CODE", help="product to copy")
    new.add_argument("--label", help="the product's name in plain words")
    new.add_argument("--code", help="product code (default: the folder name in capitals)")
    new.add_argument("--columns", type=Path, help="a file that describes added policy columns")
    new.add_argument("--basis", type=Path, help="a file that describes an added reserving basis")
    for name, about in (
        ("check", "Check the code, build the product and run its example"),
        ("test", "Check, then compare with the hand figures and the second calculation"),
    ):
        made = action(name, about)
        made.add_argument("--json", action="store_true", help="print the report as JSON")
    action("list", "List the packages of a workspace and what is enabled", slug=False)
    action("enable", "Let your runs use a package that passed AVK's own checks")
    action("disable", "Stop using a package; its files stay")


def extend_command(args: argparse.Namespace) -> int:
    if args.action == "list":
        return _list(args.workspace)
    folder = package_folder(args.workspace, args.name)
    if args.action == "new":
        from avk.extend.bases import unsaid
        from avk.extend.column_file import read_columns
        from avk.extend.create import new_package

        columns = () if args.columns is None else read_columns(args.columns)
        basis = args.basis
        text = (
            basis.read_text(encoding="utf-8", errors="replace") if basis and basis.is_file() else ""
        )
        if fault := unsaid(text, args.base):
            raise ConfigError(fault)
        made = new_package(
            args.workspace,
            args.name,
            args.base,
            name=args.label,
            code=args.code,
            basis=args.basis,
            columns=columns,
        )
        print(f"Product package written: {made}")
        for column in columns:
            print(f"Policy column {column.name}: the formulas read self.policy.{column.field}")
        if args.basis is not None:
            from avk.extend.basis_checks import write_basis_checks

            try:
                write_basis_checks(made)
            except ConfigError as error:  # the package itself is good
                print(f"No figures to compare were written. {error}. Add them to checks/.")
            else:
                print("The hand figure and the second calculation of the basis are in checks/.")
                print(f"Next: run avk extend test {args.name}")
                return 0
        print(f"Next: change src/, then run avk extend check {args.name}")
        return 0
    if args.action in ("check", "test"):
        from avk.extend.checks import check_package

        report = check_package(folder, compare=args.action == "test")
        print(json.dumps(report.as_dict(), indent=2) if args.json else report.text(), end="")
        return 0 if report.ok else 1
    if args.action == "enable":
        from avk.extend.checks import passed

        package = read_package(folder)
        try:
            passed(package)
        except ConfigError as error:
            raise ConfigError(f"{error}. Run avk extend test {package.slug} first") from error
        enable(package)
        print(f"{package.code} is enabled for your runs. Its code is fixed as tested.")
        print("\n".join((label.of(package) or {}).get("lines", ())))
        return 0
    print(f"{args.name} is disabled." if disable(folder) else f"{args.name} was not enabled.")
    return 0


def _list(workspace: Path) -> int:
    enabled = {str(item.folder): item for item, _ in enabled_packages()}
    shown = set()
    for slug, package in find_packages(workspace):
        if isinstance(package, str):
            print(f"{slug}: cannot be read: {package}")
            continue
        held = enabled.get(str(package.folder))
        shown.add(str(package.folder))
        told = label.of(package)
        about = f". {told['headline']}" if told else ". Not checked as it is now"
        state = "not enabled" if held is None else "enabled" if not held.problem else held.problem
        print(f"{slug}: {package.name} ({package.code}, from {package.base}): {state}{about}")
    for folder, item in enabled.items():
        if folder not in shown:
            print(
                f"{item.code}: enabled from {folder}{f': {item.problem}' if item.problem else ''}"
            )
    if not shown and not enabled:
        print("No product packages. Make one with avk extend new NAME --from TERM")
    return 0
