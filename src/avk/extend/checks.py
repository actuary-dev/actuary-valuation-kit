"""Prove a product package before anybody uses it.

`check_package` reads the code against the rules, then lets a limited process build the
product and project the example that comes with it. With `compare` it also needs the figures:
those worked out by hand (`checks/hand.csv`) and a second calculation in plain Python
(`checks/independent.py`), and it lists what moved against the product it is built on.
"""

import json
import threading
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from avk.extend.child import FAILED, NOT_CHECKED, PASSED, check
from avk.extend.code_rules import breaches, package_breaches
from avk.extend.create import for_product
from avk.extend.guard import BUILD, run_limited
from avk.extend.packages import Package, read_package
from avk.runtime.errors import AvkError, ConfigError
from avk.runtime.progress import replace_file

SECONDS = 900.0
RULES = "The code keeps to the rules"
HAND = "The figures worked out by hand"
SECOND = "The second calculation agrees"
FIGURES = "The independent figures agree"
COLUMNS = "Its own policy columns are read"
OPINIONS = (HAND, SECOND, FIGURES, "What changed from ")  # they need figures of somebody else
Told = Callable[[dict[str, str]], None]


@dataclass
class Report:
    """The outcome of every check of one package, for the code it had then."""

    code: str
    digest: str
    compared: bool
    checks: list[dict[str, str]] = field(default_factory=list)
    added: list[str] = field(default_factory=list)
    changed: list[dict[str, Any]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.checks) and all(item["status"] != FAILED for item in self.checks)

    @property
    def proven(self) -> bool:
        """Every check ran with its figures, and none failed."""
        return self.compared and self.ok

    def as_dict(self) -> dict[str, Any]:
        return {**asdict(self), "ok": self.ok, "proven": self.proven}

    def text(self) -> str:
        words = {PASSED: "pass", FAILED: "FAIL", NOT_CHECKED: "open"}
        lines = [f"{self.code}: {'all checks pass' if self.ok else 'not ready'}"]
        lines += [
            f"  {words[item['status']]}  {item['name']}. {item['detail']}" for item in self.checks
        ]
        return "\n".join(lines) + "\n"


def check_package(
    folder: str | Path,
    *,
    compare: bool = False,
    seconds: float = SECONDS,
    told: Told | None = None,
    stop: threading.Event | None = None,
) -> Report:
    """Run the checks in order and keep the report beside the package. `told` hears of each
    check as it ends."""
    package = read_package(folder)
    report = Report(package.code, package.digest, compare)

    def add(item: dict[str, str]) -> None:
        report.checks.append(item)
        if told is not None:
            told(item)

    try:
        _work(package, report, add, compare, seconds, stop)
    except BaseException as error:  # the checks until here do not prove the package
        told_why = " ".join(str(error).split())[:800] or type(error).__name__
        report.checks.append(check("The checks ran to the end", FAILED, told_why))
        raise
    finally:
        path = package.folder / BUILD / "report.json"
        path.parent.mkdir(exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(report.as_dict(), indent=2) + "\n", encoding="utf-8")
        replace_file(temporary, path)
    return report


def last_report(package: Package) -> dict[str, Any] | None:
    """The latest report, if it is about the code the package has now."""
    try:
        text = (package.folder / BUILD / "report.json").read_text(encoding="utf-8")
        content = json.loads(text)
    except (OSError, ValueError):
        return None
    same = isinstance(content, dict) and content.get("digest") == package.digest
    return content if same else None


def own_faults(checks: Iterable[Mapping[str, str]]) -> list[Mapping[str, str]]:
    """What AVK's own checks found. A second calculation that differs is not among them."""
    return [
        item
        for item in checks
        if (item["status"] == FAILED and not item["name"].startswith(OPINIONS))
        or (item["name"] == COLUMNS and item["status"] != PASSED)
    ]


def passed(package: Package) -> dict[str, Any]:
    """The report of exactly this code, if it passed AVK's own checks. A second calculation is
    the person's choice: the label tells about it, and it never keeps a product from use."""
    report = last_report(package)
    if report is None:
        raise ConfigError(f"{package.slug} has not been checked as it is now")
    checks = report.get("checks")
    if not report.get("proven") and (not checks or own_faults(checks)):
        raise ConfigError(f"{package.slug} did not pass AVK's own checks")
    return report


def _work(
    package: Package,
    report: Report,
    add: Told,
    compare: bool,
    seconds: float,
    stop: threading.Event | None,
) -> None:
    folder = package.folder
    found = package_breaches(package)
    second = folder / "checks" / "independent.py"
    if second.is_file():
        found += breaches("checks/independent.py", second.read_bytes(), "independent")
    shown = "; ".join(map(str, found[:10]))
    add(check(RULES, FAILED if found else PASSED, shown or "Nothing it may not use."))
    if found:
        return
    config = folder / "example" / "run.json"
    try:
        settings = json.loads(config.read_text(encoding="utf-8"))
        tables = _tables(folder, settings)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        add(check("The example is there", FAILED, f"Cannot use example/run.json: {error}"))
        return
    job: dict[str, Any] = {"compare": compare}
    if compare:
        if not (folder / "checks" / "hand.csv").is_file():
            add(check(HAND, FAILED, "Add checks/hand.csv and show the steps in checks/hand.md."))
        policies = tables.pop(_policy_table(package, tables))
        job["second"] = None
        if second.is_file():
            request = {
                "policies": policies,
                "tables": tables,
                "run": {
                    name: settings[name]
                    for name in ("Valuation_Date", "Projection_Term", "fiscal_start_month")
                    if name in settings
                },
            }
            try:
                answer = run_limited(folder, "independent", request, seconds=seconds, stop=stop)
            except ConfigError as error:
                answer = {"error": str(error)}
            job["second"] = answer.get("rows", answer.get("error"))
        job["base_output"] = None
        try:
            job["base_output"] = str(_base_run(package, settings))
        except AvkError as error:
            told = f"{package.base} cannot run this example: {' '.join(str(error).split())[:800]}"
            add(check(f"What changed from {package.base}", NOT_CHECKED, told))
    try:
        answer = run_limited(folder, "engine", job, seconds=seconds, stop=stop)
    except ConfigError as error:
        add(check("The product builds within its time", FAILED, str(error)))
        return
    for item in answer["checks"]:
        add(item)
    report.added, report.changed = answer["added"], answer["changed"]


def _tables(folder: Path, settings: Mapping[str, Any]) -> dict[str, str]:
    """The example's tables, each a CSV file inside the package."""
    found = {}
    for name, place in settings["Inputs"]["Replace"].items():
        path = place["Path"] if isinstance(place, dict) else place
        full = (folder / "example" / path).resolve()
        if not full.is_relative_to(folder) or full.suffix != ".csv":
            raise ValueError(f"{name} must be a CSV file inside the package")
        found[name] = full.relative_to(folder).as_posix()
    return found


def _policy_table(package: Package, tables: Mapping[str, str]) -> str:
    from avk.products.registry import ProductRegistry

    name = ProductRegistry.default(extensions=False).for_code(package.base).policy_table
    if name not in tables:
        raise ConfigError(f"example/run.json names no table {name}")
    return name


def _base_run(package: Package, settings: dict[str, Any]) -> Path:
    """The product it is built on, on the same example, with the engine's own kernel cache."""
    from avk import api

    folder = package.folder / BUILD / "base"
    config = package.folder / "example" / ".base-run.json"
    usual = for_product(settings, config.parent, package.base, package.folder / BUILD / "book")
    config.write_text(json.dumps(usual), encoding="utf-8")
    try:
        result = api.run(config, output=folder)
    finally:
        config.unlink(missing_ok=True)
    return Path(result.files[0]).parent / f"{package.base}_Base_output.csv"
