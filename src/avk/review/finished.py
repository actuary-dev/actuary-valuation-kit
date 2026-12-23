"""Read what a finished run recorded: its settings, inputs, tables and policies.

Reading never changes the run's folder. Local paths stay inside these objects; everything
that leaves goes through `FinishedRun.scrub`.
"""

import hashlib
import json
import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from functools import cached_property
from pathlib import Path, PureWindowsPath
from typing import Any

import polars as pl

from avk.products.registry import ProductRegistry
from avk.runs.config import RunConfig, load_run_config
from avk.runs.jobs.manifest import Scrubber, input_names, logical_inputs
from avk.runs.workbench import ProductInfo, catalog
from avk.runtime.errors import AvkError, InputError

RECORD = "run_record.json"
STEP = "Projection_Step"
PATH = "Scenario"
POLICY = "Policy_Number"
OPENING = "Opening"  # the case of a roll-forward that values the book at its start
_SUFFIXES = {
    "_aggregate_output": "aggregate",
    "_seriatim_output": "seriatim",
    "_IFRS17_group_output": "IFRS 17 groups",
    "_IFRS17_policy_output": "IFRS 17 policies",
    "_output": "policy months",  # last: the other names end with it too
}
# Tables that hold one row per policy never enter a pack.
POLICY_LEVEL = frozenset({"seriatim", "policy months", "IFRS 17 policies", "policy rows"})
_TEXT = {POLICY, PATH, "portfolio", "cohort", "profitability"}


def file_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@dataclass(frozen=True)
class Table:
    """One output table, written as CSV, Parquet or both."""

    name: str  # its path in the output folder, without the suffix
    kind: str
    product: str | None
    case: str | None
    files: tuple[Path, ...]

    @property
    def source(self) -> Path:
        """The file that is read: Parquet when the run wrote both, as it keeps the types."""
        return next((p for p in self.files if p.suffix == ".parquet"), self.files[0])

    def scan(self) -> pl.LazyFrame:
        path = self.source
        if path.suffix == ".parquet":
            return pl.scan_parquet(path, glob=False)
        header = pl.scan_csv(path, infer_schema=False, glob=False).collect_schema().names()
        return pl.scan_csv(
            path,
            glob=False,
            infer_schema_length=None,
            schema_overrides={name: pl.String for name in header if name in _TEXT},
        )

    @cached_property
    def columns(self) -> tuple[str, ...]:
        return tuple(self.scan().collect_schema().names())

    @cached_property
    def rows(self) -> int:
        return int(self.scan().select(pl.len()).collect().item())


@dataclass(frozen=True)
class Input:
    """One file the run read, under its logical name."""

    name: str
    role: str  # run file, policy data, assumption or other
    path: Path
    sha256: str

    @cached_property
    def state(self) -> str:
        """Whether the file is still the one the run read: same, changed or missing."""
        try:
            return "same" if file_digest(self.path) == self.sha256 else "changed"
        except OSError:
            return "missing"


def _record(folder: Path) -> tuple[Path, dict[str, Any]]:
    for candidate in (folder, folder / "output"):
        path = candidate / RECORD
        if path.is_file():
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
            except ValueError as error:
                raise InputError(f"The run record of {folder.name} cannot be read.") from error
            if isinstance(record, dict):
                return candidate, record
    raise InputError(f"{folder.name} holds no run record. Name the output folder of a run.")


def _classified(
    name: str, files: tuple[Path, ...], codes: Sequence[str], cases: Collection[str]
) -> Table:
    """What a table holds, from its name. A case of its own folder is named by the folder: the
    opening and prior-assumption tables of a roll-forward are called like the closing ones."""
    stem, folder = files[0].stem, name.rpartition("/")[0]
    inside = folder if folder in cases else None
    for code in sorted(codes, key=len, reverse=True):
        for suffix, kind in _SUFFIXES.items():
            if stem.startswith(code + "_") and stem.endswith(suffix):
                case = inside or stem[len(code) + 1 : -len(suffix)] or "Base"
                return Table(name, kind, code, case, files)
    if stem == "IFRS17_rollforward":
        return Table(name, "IFRS 17 roll-forward", None, inside or "Base", files)
    if stem == "cases_impact":
        return Table(name, "case impact", None, None, files)
    other = Table(name, "other", None, None, files)
    return replace(other, kind="policy rows") if POLICY in other.columns else other


def classified(folder: Path, codes: Sequence[str], cases: Collection[str]) -> tuple[Table, ...]:
    """Every output table below `folder`, in name order."""
    found: dict[str, list[Path]] = {}
    for path in sorted(folder.rglob("*")):
        if path.is_file() and path.suffix in (".csv", ".parquet"):
            name = path.relative_to(folder).with_suffix("").as_posix()
            found.setdefault(name, []).append(path)
    return tuple(_classified(name, tuple(files), codes, cases) for name, files in found.items())


class FinishedRun:
    """A completed run as its output folder describes it."""

    def __init__(self, folder: str | Path) -> None:
        self.folder, self.record = _record(Path(folder).resolve())
        if self.record.get("status") != "completed":
            raise InputError(
                f"The run in {self.folder.name} did not complete "
                f"({self.record.get('status', 'no status')}). Choose a completed run."
            )
        self.settings: dict[str, Any] = self.record.get("settings") or {}
        self.codes = tuple(self.settings.get("Products_to_run") or ())
        self.cases = tuple(self.record.get("cases") or ("Base",))
        self.tables = classified(self.folder, self.codes, self.cases)
        if not any(table.kind not in POLICY_LEVEL for table in self.tables):
            raise InputError(f"The run in {self.folder.name} has no book-level results.")

    @cached_property
    def products(self) -> dict[str, ProductInfo]:
        known = set(ProductRegistry.default().codes())
        return {info.code: info for info in catalog(tuple(c for c in self.codes if c in known))}

    def named(self, kind: str) -> list[Table]:
        order = {name: i for i, name in enumerate(self.cases)}
        chosen = [table for table in self.tables if table.kind == kind]
        return sorted(chosen, key=lambda t: (t.product or "", order.get(t.case or "", 99), t.name))

    # Inputs -------------------------------------------------------------------------------

    @cached_property
    def _run_file(self) -> tuple[Path | None, RunConfig | None]:
        """The run file among the recorded inputs, when it can still be read."""
        for path in sorted(Path(str(key)) for key in self.record.get("inputs") or {}):
            if path.suffix.lower() in (".json", ".yaml", ".yml"):
                try:
                    config = load_run_config(path)
                except (AvkError, OSError, ValueError):
                    continue
                if list(config.products_to_run) == list(self.codes):
                    return path, config
        return None, None

    @cached_property
    def config(self) -> RunConfig | None:
        """The settings the run recorded, which an edited run file no longer shows."""
        try:
            return RunConfig.model_validate(self.settings)
        except ValueError:
            return None

    @property
    def base(self) -> Path:
        """The folder that relative locations in the settings start from."""
        path = self._run_file[0]
        return path.parent if path is not None else Path.cwd()

    @cached_property
    def inputs(self) -> tuple[Input, ...]:
        recorded = self.record.get("inputs") or {}
        run_file = self._run_file[0]
        names = input_names(self.config, run_file or self.base / "-", self.base)
        policy = {info.policy_table for info in self.products.values()}
        companions = {
            name
            for info in self.products.values()
            for name in (*info.companion_tables, *info.optional_companion_tables)
        }
        found = []
        for name, source in logical_inputs(recorded, names, self.base).items():
            role = "assumption" if source.role == "table" else "other"
            if source.role == "run_file":
                name, role = "run file", "run file"
            elif name in policy or name in companions or name == "opening_balances":
                role = "policy data"
            found.append(Input(name, role, Path(source.path), source.sha256))
        order = ("run file", "policy data", "assumption", "other")
        return tuple(sorted(found, key=lambda item: (order.index(item.role), item.name)))

    @cached_property
    def scrub(self) -> Scrubber:
        known = {str(item.path): f"<{item.name}>" for item in self.inputs}
        known[str(self.folder)] = "<output>"
        return Scrubber(known)

    # Facts --------------------------------------------------------------------------------

    @cached_property
    def policies(self) -> dict[str, int]:
        """Policies valued by product, as the run counted them."""
        counts = {}
        for text in self.record.get("product_summaries") or ():
            found = re.match(r"([A-Z0-9_]+): ([0-9]+) policies\b", str(text))
            if found:
                counts[found[1]] = int(found[2])
        return counts

    @cached_property
    def identifiers(self) -> frozenset[str]:
        """Every policy number of the run; used only to keep them out of a pack."""
        found: set[str] = set()
        for table in self.tables:
            if table.kind in POLICY_LEVEL and POLICY in table.columns:
                column = table.scan().select(pl.col(POLICY).cast(pl.String).unique()).collect()
                found.update(value for value in column[POLICY] if value)
        return frozenset(found)

    def paths(self, product: str) -> dict[str, Any] | None:
        sets = self.record.get("scenario_sets")
        found = sets.get(product) if isinstance(sets, dict) else None
        return found if isinstance(found, dict) else None

    def scope(self) -> dict[str, Any]:
        """What was valued, when, with what: no path, no policy."""
        return {
            "run_type": self.settings.get("Run_Type"),
            "valuation_date": self.settings.get("Valuation_Date"),
            "projection_term_years": self.settings.get("Projection_Term"),
            "products": [
                {
                    "product": code,
                    "policies": self.policies.get(code),
                    "kernel_identity": (self.record.get("kernel_identities") or {}).get(code),
                    "economic_paths": self._path_summary(code),
                }
                for code in self.codes
            ],
            "cases": list(self.cases),
            "stresses": list(self.record.get("stresses") or ()),
            "engine_version": self.record.get("engine_version"),
            "started": self.record.get("started_at"),
            "finished": self.record.get("finished_at"),
            "policy_level_tables": [
                {
                    "table": table.name,
                    "kind": table.kind,
                    "rows": table.rows,
                    "files": [
                        {
                            "name": path.name,
                            "size": path.stat().st_size,
                            "sha256": file_digest(path),
                        }
                        for path in table.files
                    ],
                }
                for table in self.tables
                if table.kind in POLICY_LEVEL
            ],
        }

    def _path_summary(self, code: str) -> dict[str, Any]:
        found = self.paths(code)
        if found is None:
            return {"count": 1, "measure": "deterministic"}
        return {"count": len(found.get("ids") or ()), "measure": found.get("measure")}


def file_name(path: Path) -> str:
    return PureWindowsPath(path).name
