"""Read what a finished run recorded: its settings, inputs, tables and policies.

Reading never changes the run's folder. Local paths stay inside these objects; everything
that leaves goes through `FinishedRun.scrub`.
"""

import hashlib
import json
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import cached_property
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

import polars as pl

from avk.outputs.names import with_column_names
from avk.products.registry import ProductRegistry
from avk.runs.config import RunConfig, load_run_config
from avk.runs.jobs.manifest import Scrubber, input_names, logical_inputs
from avk.runs.pairing import currency_of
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
_WORD = re.compile(r"[^\s,;:|\"'()\[\]{}<>]+")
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
            return with_column_names(pl.scan_parquet(path, glob=False))
        header = pl.scan_csv(path, infer_schema=False, glob=False).collect_schema().names()
        return with_column_names(
            pl.scan_csv(
                path,
                glob=False,
                infer_schema_length=None,
                schema_overrides={name: pl.String for name in header if name in _TEXT},
            )
        )

    @cached_property
    def columns(self) -> tuple[str, ...]:
        return tuple(self.scan().collect_schema().names())

    @cached_property
    def rows(self) -> int:
        return int(self.scan().select(pl.len()).collect().item())


def policy_column(names: Sequence[str]) -> str | None:
    """The column of policy numbers, however its name is written."""
    return next((n for n in names if "policynumber" in re.sub(r"[\W_]", "", n).lower()), None)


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

    def scan(self) -> pl.LazyFrame | None:
        """The rows as they are now, a CSV file as text; None for any other kind of file."""
        if self.path.suffix.lower() == ".parquet":
            return pl.scan_parquet(self.path, glob=False)
        if self.path.suffix.lower() == ".csv":
            return pl.scan_csv(self.path, infer_schema=False, glob=False)
        return None

    @cached_property
    def policy_column(self) -> str | None:
        """The column of policy numbers, when the file is still here and has one."""
        try:
            frame = self.scan()
            return None if frame is None else policy_column(frame.collect_schema().names())
        except (OSError, pl.exceptions.PolarsError):
            return None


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
    for code in codes if inside else ():  # a case can itself be called "High_aggregate"
        for suffix, kind in _SUFFIXES.items():
            if stem == f"{code}_{inside}{suffix}":
                return Table(name, kind, code, inside, files)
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
        tables = [
            replace(table, files=self._recorded(table.files) or table.files)
            for table in classified(self.folder, self.codes, self.cases)
        ]
        # A table of an earlier run in the same folder, or one saved there by hand, is not a result.
        self.added = tuple(t.name for t in tables if self._outputs and not self._recorded(t.files))
        self.tables = tuple(table for table in tables if table.name not in self.added)
        if not any(table.kind not in POLICY_LEVEL for table in self.tables):
            raise InputError(f"The run in {self.folder.name} has no book-level results.")

    @cached_property
    def _outputs(self) -> Mapping[str, Any]:
        """The files the run says it wrote, by their place; empty in an older record.

        A job types some tables after the run has closed its record. Its manifest lists them. One
        left by an earlier job in the same folder holds other digests and says nothing here."""
        found = self.record.get("outputs")
        if not isinstance(found, Mapping):
            return {}
        try:
            manifest = json.loads((self.folder / "manifest.json").read_text(encoding="utf-8"))
            later = {
                table["parquet"]["file"]: {
                    key: table["parquet"][key] for key in ("bytes", "sha256")
                }
                for table in manifest["results"]
                if (found.get(table["csv"]["file"]) or {}).get("sha256") == table["csv"]["sha256"]
            }
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            later = {}
        return {**later, **found}

    def _place(self, path: Path) -> str:
        return path.relative_to(self.folder).as_posix()

    def _recorded(self, files: tuple[Path, ...]) -> tuple[Path, ...]:
        """The files that the record lists, so that a later change to them can be noticed."""
        return tuple(path for path in files if self._place(path) in self._outputs)

    def altered(self, table: Table) -> bool:
        """Whether a file of the table is no longer the one the run wrote."""
        for path in table.files:
            wrote = self._outputs.get(self._place(path))
            if wrote is None:
                continue
            if path.stat().st_size != wrote["bytes"]:
                return True
            if wrote["sha256"] is not None and file_digest(path) != wrote["sha256"]:
                return True
        return False

    @cached_property
    def outputs_kept(self) -> Mapping[str, tuple[str, ...]]:
        """Tables that were changed, removed or added since the run wrote its folder; empty when
        the record does not list what the run wrote."""
        if not self._outputs:
            return {}
        return {
            "changed": tuple(table.name for table in self.tables if self.altered(table)),
            "missing": tuple(name for name in self._outputs if not (self.folder / name).is_file()),
            "added": self.added,
        }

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
        books = {
            source.get("sha256")
            for own in self._case_inputs.values()
            for name, source in own["inputs"].items()
            if name in policy or name in companions
        }
        found = []
        for name, source in logical_inputs(recorded, names, self.base).items():
            role = "assumption" if source.role == "table" else "other"
            if source.role == "run_file":
                name, role = "run file", "run file"
            elif name in policy or name in companions or name == "opening_balances":
                role = "policy data"
            item = Input(name, role, Path(source.path), source.sha256)
            # The book of a case has no table name of its own, so its record or content tells.
            if role != "policy data" and (source.sha256 in books or item.policy_column):
                item = replace(item, role="policy data")
            found.append(item)
        order = ("run file", "policy data", "assumption", "other")
        return tuple(sorted(found, key=lambda item: (order.index(item.role), item.name)))

    @cached_property
    def _case_inputs(self) -> Mapping[str, Any]:
        """What each case, or the opening of a roll-forward, valued instead of the run's inputs."""
        found = (self.record.get("scope") or {}).get("case_inputs")
        return found if isinstance(found, Mapping) else {}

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

    def valued(self, product: str, case: str) -> int | None:
        """Policies the run counted in a case, which can have a book of its own."""
        own = (self._case_inputs.get(case) or {}).get("policies") or {}
        if product in own:
            return int(own[product])
        # An older record counts the policies at the end of the period only.
        unknown = case == OPENING and not self.record.get("scope")
        return None if unknown else self.policies.get(product)

    def currency(self, product: str, case: str) -> str | None:
        return currency_of(self.record, product, case)

    @property
    def _books(self) -> list[Input]:
        return [item for item in self.inputs if item.role == "policy data"]

    @cached_property
    def identifiers(self) -> frozenset[str]:
        """The policy numbers of the run; used only to keep them out of a pack."""
        columns = [
            (table.scan(), POLICY)
            for table in self.tables
            if table.kind in POLICY_LEVEL and POLICY in table.columns
        ]
        for item in self._books:
            frame = item.scan() if item.policy_column and item.state == "same" else None
            if frame is not None and item.policy_column:
                columns.append((frame, item.policy_column))
        found: set[str] = set()
        for frame, name in columns:
            values = frame.select(pl.col(name).cast(pl.String).unique()).collect()[name]
            found.update(value.strip() for value in values if value and value.strip())
        # A short number is as likely to be a count or a year as a policy.
        return frozenset(name for name in found if not (name.isdigit() and len(name) < 5))

    @cached_property
    def identifiers_known(self) -> bool:
        """Whether `identifiers` can hold the policies of every product in every case."""
        shown = {(t.product, t.case) for t in self.tables if t.kind in POLICY_LEVEL}
        if all((code, case) in shown for code in self.codes for case in self.cases):
            return True
        tables = {info.policy_table for info in self.products.values()}
        read = [item for item in self._books if item.policy_column]
        digests = {item.sha256 for item in read}
        return (
            len(self.products) == len(self.codes)
            and tables <= {item.name for item in read}
            and all(item.state == "same" and item.scan() is not None for item in self._books)
            and all(
                source.get("sha256") in digests
                for own in self._case_inputs.values()
                for name, source in own["inputs"].items()
                if name in tables
            )
        )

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


def _forms(word: str) -> set[str]:
    """A word as a policy number could be in it: also as the name of a folder or a file."""
    parts = [word, *re.split(r"[\\/]", word)]
    return {form for part in parts for form in (part, part.strip(".-"), PurePosixPath(part).stem)}


def names_policy(text: str, identifiers: frozenset[str]) -> bool:
    return text in identifiers or any(
        not identifiers.isdisjoint(_forms(word)) for word in _WORD.findall(text)
    )


def file_name(path: Path) -> str:
    return PureWindowsPath(path).name
