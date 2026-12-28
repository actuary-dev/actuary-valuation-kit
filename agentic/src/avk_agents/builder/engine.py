"""Everything the builder takes from the engine, in one place: product packages and their checks."""

from __future__ import annotations

import csv
import inspect
import json
import re
import shutil
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from avk.extend.bases import Basis, fitted, formulas, parse_basis, read_basis
from avk.extend.basis_checks import write_basis_checks
from avk.extend.checks import HAND, Report, check_package, last_report
from avk.extend.create import base_factory, for_product, new_package, run_types
from avk.extend.held import moves_in_other_runs, results_that_move
from avk.extend.own_columns import PolicyColumn
from avk.extend.packages import (
    Package,
    disable,
    enable,
    enabled_packages,
    find_packages,
    module_name,
    package_folder,
    read_package,
)
from avk.runtime.errors import AvkError, ConfigError

# The names of checks. The first four need figures of somebody else; the rest are AVK's own.
SECOND = "The second calculation agrees"
FIGURES = "The independent figures agree"
OPINIONS = (HAND, FIGURES, SECOND, "What changed from ")
COLUMNS = "Its own policy columns are read"

__all__ = [
    "SECOND",
    "AvkError",
    "Basis",
    "PolicyColumn",
    "Report",
    "check_package",
    "disable",
    "enable",
    "enabled_packages",
    "find_packages",
    "fitted",
    "formulas",
    "last_report",
    "module_name",
    "moves_in_other_runs",
    "new_package",
    "package_folder",
    "parse_basis",
    "read_basis",
    "read_package",
    "results_that_move",
    "run_types",
    "write_basis_checks",
]


def base_source(base: str) -> str:
    """The formulas of a starting product and of the shared parts it is composed of."""
    definition = base_factory(base).definition()
    names = dict.fromkeys(
        cls.__module__ for cls in definition.__mro__ if cls.__module__.startswith("avk.products.")
    )
    return "\n\n".join(f"# {name}\n{inspect.getsource(sys.modules[name])}" for name in names)


def editable(folder: Path) -> list[str]:
    """The package's own code, example and checks, by path."""
    parts = [*folder.glob("src/*/*.py"), *folder.glob("example/**/*"), *folder.glob("checks/*")]
    return sorted(p.relative_to(folder).as_posix() for p in parts if p.is_file())


def write_files(folder: Path, files: dict[str, str]) -> None:
    """Write a model's files; it may change its formulas, factory and example, nothing else."""
    code = re.compile(rf"src/{module_name(folder.name)}/[a-z_][a-z0-9_]*\.py|example/policies\.csv")
    tables = {p.name for p in (folder / "example" / "basis").glob("*.csv")}
    for path in files:
        table = path.removeprefix("example/basis/")
        if not code.fullmatch(path) and not (path != table and table in tables):
            raise ValueError(
                f"{path} may not be written. Use src/{module_name(folder.name)}/*.py, "
                "example/policies.csv and the tables already in example/basis"
            )
    for path, text in files.items():
        target = folder / path
        if target.is_symlink() or not target.resolve().is_relative_to(folder.resolve()):
            raise ValueError(f"{path} leads outside the package")
        target.write_text(text, encoding="utf-8", newline="\n")


def set_projection(folder: Path, years: int) -> None:
    path = folder / "example" / "run.json"
    settings = json.loads(path.read_text(encoding="utf-8"))
    settings["Projection_Term"] = max(2, min(years, 100))
    path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8", newline="\n")


def example_tables(folder: Path) -> dict[str, list[dict[str, str]]]:
    found = {"policies": _rows(folder / "example" / "policies.csv")}
    for path in sorted((folder / "example" / "basis").glob("*.csv")):
        found[path.stem] = _rows(path)
    return found


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def put_aside(folder: Path, target: Path) -> None:
    """Take a package out of the book without deleting it."""
    disable(folder)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(folder), str(target))


def write_book(folder: Path, books: Path) -> Path:
    """Copy a checked package's example to a book of its own. A second run file values the
    starting product on the same policies, when it can, so that the two can be compared."""
    package = read_package(folder)
    report = passed(package)
    settings = json.loads((folder / "example" / "run.json").read_text(encoding="utf-8"))
    settings["Output_path"] = "output"
    example = folder / "example"
    run = json.dumps(settings, indent=2) + "\n"
    number = 1
    while True:
        book = books / (folder.name if number == 1 else f"{folder.name}-{number}")
        if not book.exists():
            break
        if _same_book(example, book, run):
            return book
        number += 1
    shutil.copytree(example, book, ignore=shutil.ignore_patterns("run.json"))
    (book / "valuation.json").write_text(run, encoding="utf-8", newline="\n")
    if report["changed"] or not report["compared"]:  # without figures nobody looked
        usual = json.dumps(for_product(settings, book, package.base, book), indent=2) + "\n"
        # The app offers the first run file by name: this one has to sort after valuation.json.
        path = book / f"valuation_{package.base.lower()}.json"
        path.write_text(usual, encoding="utf-8", newline="\n")
    return book


def _same_book(example: Path, book: Path, run: str) -> bool:
    """Whether a book made earlier still is the example as it is now."""
    files = {p.relative_to(example) for p in example.rglob("*.csv")}
    held = book / "valuation.json"
    return (
        held.is_file()
        and held.read_text(encoding="utf-8") == run
        and all(
            (book / p).is_file() and (book / p).read_bytes() == (example / p).read_bytes()
            for p in files
        )
    )


def is_enabled(folder: Path) -> bool:
    return any(item.folder == folder and found for item, found in enabled_packages())


def own_faults(checks: Iterable[Mapping[str, str]]) -> list[Mapping[str, str]]:
    """What AVK's own checks found. A second calculation that differs is not among them."""
    return [
        item
        for item in checks
        if (item["status"] == "failed" and not item["name"].startswith(OPINIONS))
        or (item["name"] == COLUMNS and item["status"] != "passed")
    ]


def unchecked(checks: Iterable[Mapping[str, str]]) -> tuple[str, ...]:
    """AVK's own checks that said nothing either way, for the label."""
    return tuple(
        f"{item['name']}: {item['detail']}"
        for item in checks
        if item["status"] not in ("passed", "failed") and not item["name"].startswith(OPINIONS)
    )


def passed(package: Package) -> dict[str, Any]:
    """The report of exactly this code, if it passed AVK's own checks."""
    report = last_report(package)
    if report is None:
        raise ConfigError(f"{package.name} was changed after its checks. Ask for a change")
    if not report["checks"] or own_faults(report["checks"]):
        raise ConfigError(f"{package.name} did not pass AVK's own checks")
    return report


def approve(folder: Path) -> None:
    """Enable a package for the user's runs; only the exact code that passed AVK's own checks."""
    package = read_package(folder)  # read once: what was checked is what is enabled
    passed(package)
    enable(package)


def added_basis(code: str) -> tuple[Basis, str, str] | None:
    """The basis that an enabled product adds, the product it is added to and its description."""
    for _, package in enabled_packages():
        if package is not None and package.code == code:
            path = package.folder / "basis.toml"
            if not path.is_file():
                return None
            return read_basis(path, package.base), package.base, path.read_text(encoding="utf-8")
    return None
