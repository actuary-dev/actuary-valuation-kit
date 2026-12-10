"""Versioned assumption snapshots and engine approval decisions (plan sections 6.2 and 9.2)."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import avk.api
import polars as pl

from avk_agents.catalog.evidence_cache import database_lock
from avk_agents.catalog.run_store import file_sha256
from avk_agents.governance.redaction import denied_field
from avk_agents.schemas.provenance import Frozen
from avk_agents.schemas.tools import AssumptionDiff, AssumptionSetRef, AssumptionTable, TableDiff

_NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}")
_AXES = frozenset(
    {
        "age",
        "age_from",
        "age_to",
        "month",
        "year",
        "duration",
        "term",
        "step",
        "tenor",
        "policy_year",
        "projection_step",
        "attained_age",
        "entry_age",
    }
)


class RegisteredSet(Frozen):
    reference: AssumptionSetRef
    products: tuple[str, ...]
    parquet_digests: dict[str, str]


class AssumptionRegistry:
    """Use public AVK input and approval contracts, with immutable local snapshots for diffing."""

    def __init__(self, register: Path) -> None:
        self.register = register
        self.snapshots = register / "snapshots"

    def register_from_run_file(self, path: Path, name: str) -> AssumptionSetRef:
        """Capture an unapproved version of the declared assumptions, excluding policy data."""
        if not _NAME.fullmatch(name):
            raise ValueError("Invalid assumption set name")
        member_set = avk.api.assumption_set(path)
        description = avk.api.describe_run(path)
        sources = {source.name: source.path for source in description.inputs}
        tables = {member.name: member.sha256 for member in member_set.members}
        self.snapshots.mkdir(parents=True, exist_ok=True)
        with database_lock(self.register / "snapshots.lock"):
            existing = [
                entry
                for entry in self.entries()
                if entry.reference.assumption_set_id.startswith(f"{name}@")
            ]
            products = tuple(sorted(description.products))
            for entry in existing:
                if entry.reference.digest == member_set.digest and entry.products == products:
                    return self.reference(entry)
            version = (
                max(
                    (int(e.reference.assumption_set_id.rsplit("@", 1)[1]) for e in existing),
                    default=0,
                )
                + 1
            )
            reference = AssumptionSetRef(
                assumption_set_id=f"{name}@{version}",
                digest=member_set.digest,
                tables=tables,
                approval="pending",
            )
            parquet_digests = {}
            with TemporaryDirectory(prefix=".stage-", dir=self.snapshots) as stage:
                folder = Path(stage) / "snapshot"
                folder.mkdir()
                for i, (logical_name, digest) in enumerate(tables.items()):
                    source = sources.get(logical_name)
                    if source is None or file_sha256(Path(source)) != digest:
                        raise ValueError("An assumption table changed during registration")
                    frame = avk.api.read_input(path, logical_name)
                    if file_sha256(Path(source)) != digest:
                        raise ValueError("An assumption table changed during registration")
                    if any(
                        denied_field(c) and c.lower() not in {"gender", "sex", "smoker"}
                        for c in frame.columns
                    ):
                        raise ValueError("An assumption table contains a private field")
                    target = folder / f"{i}.parquet"
                    frame.write_parquet(target)
                    parquet_digests[logical_name] = file_sha256(target)
                entry = RegisteredSet(
                    reference=reference, products=products, parquet_digests=parquet_digests
                )
                (folder / "set.json").write_text(entry.model_dump_json(), encoding="utf-8")
                folder.rename(self.snapshots / reference.assumption_set_id)
            return self.reference(entry)

    def entries(self) -> list[RegisteredSet]:
        """Read only completed snapshots."""
        return [
            RegisteredSet.model_validate_json(path.read_bytes())
            for path in sorted(self.snapshots.glob("*/set.json"))
        ]

    def get(self, set_id: str) -> RegisteredSet:
        for entry in self.entries():
            if entry.reference.assumption_set_id == set_id:
                return entry
        raise KeyError("Unknown assumption set")

    def reference(self, entry: RegisteredSet) -> AssumptionSetRef:
        status = avk.api.approval_status(entry.reference.digest, register=self.register)
        if status.decision and status.decision.scope:
            if set(entry.products) <= set(status.decision.scope.products):
                return entry.reference.model_copy(
                    update={
                        "approval": {
                            "approved": "approved",
                            "revoked": "revoked",
                            "superseded": "revoked",
                        }.get(status.state, "pending"),
                        "approved_by": status.decision.by,
                        "effective_from": status.decision.scope.effective_from,
                    }
                )
        return entry.reference

    def approve_assumption_set(
        self,
        path: Path,
        name: str,
        *,
        by: str,
        products: Sequence[str],
        bases: Sequence[str],
        effective_from: date,
    ) -> avk.api.Decision:
        """Record an AVK approval for a captured version. This method is not an MCP tool."""
        entry = self.register_from_run_file(path, name)
        if avk.api.assumption_set(path).digest != entry.digest:
            raise ValueError("The assumption set changed before approval")
        return avk.api.approve_assumption_set(
            path,
            by=by,
            products=products,
            bases=bases,
            name=name,
            effective_from=effective_from,
            register=self.register,
        )

    def approval_history(self) -> list[avk.api.Decision]:
        return avk.api.approval_history(register=self.register)

    def _frame(self, entry: RegisteredSet, logical_name: str) -> pl.DataFrame:
        names = list(entry.reference.tables)
        if logical_name not in names:
            raise KeyError("Unknown assumption table")
        path = (
            self.snapshots
            / entry.reference.assumption_set_id
            / f"{names.index(logical_name)}.parquet"
        )
        if file_sha256(path) != entry.parquet_digests[logical_name]:
            raise ValueError("The assumption snapshot changed")
        return pl.read_parquet(path)

    def get_assumption_table(
        self,
        entry: RegisteredSet,
        logical_name: str,
        filters: Mapping[str, Any],
        max_rows: int,
    ) -> AssumptionTable:
        frame = self._frame(entry, logical_name)
        for axis, value in sorted(filters.items()):
            if axis not in frame.columns or isinstance(value, (dict, list)):
                raise ValueError("Assumption filters must name a column and a scalar value")
            criterion = (
                pl.col(axis).is_null()
                if value is None
                else pl.col(axis).cast(pl.String) == str(value)
            )
            frame = frame.filter(criterion)
        return AssumptionTable(
            assumption_set_id=entry.reference.assumption_set_id,
            logical_name=logical_name,
            sha256=entry.reference.tables[logical_name],
            columns=tuple(frame.columns),
            rows=tuple(frame.head(max_rows).iter_rows()),
            truncated=frame.height > max_rows,
        )

    def diff_assumptions(
        self,
        a: RegisteredSet,
        b: RegisteredSet,
        logical_names: Sequence[str] | None = None,
    ) -> AssumptionDiff:
        tables = []
        names = a.reference.tables.keys() | b.reference.tables.keys()
        if logical_names is not None and not set(logical_names) <= names:
            raise KeyError("Unknown assumption table")
        for name in sorted(names if logical_names is None else set(logical_names)):
            before, after = a.reference.tables.get(name), b.reference.tables.get(name)
            count = 0
            summary: dict[str, float] = {}
            if before != after:
                left = self._frame(a, name) if before else pl.DataFrame()
                right = self._frame(b, name) if after else pl.DataFrame()
                count, summary = _changes(left, right)
            tables.append(
                TableDiff(
                    logical_name=name,
                    identical=before == after,
                    sha256_a=before,
                    sha256_b=after,
                    changed_cells=count,
                    summary=summary,
                )
            )
        return AssumptionDiff(
            set_a=a.reference.assumption_set_id,
            set_b=b.reference.assumption_set_id,
            tables=tuple(tables),
        )


def _changes(a: pl.DataFrame, b: pl.DataFrame) -> tuple[int, dict[str, float]]:
    """Match rows by shared axes where unique and summarise changed numeric values."""
    shared = [name for name in a.columns if name in b.columns]
    axes = [
        c
        for c in shared
        if c.lower().replace(" ", "_") in _AXES
        or (not a.schema[c].is_numeric() and not b.schema[c].is_numeric())
    ]
    if not axes or any(frame.select(axes).unique().height != frame.height for frame in (a, b)):
        axes = []

    def index(frame: pl.DataFrame) -> dict[tuple[Any, ...], dict[str, Any]]:
        return {
            (tuple(row[k] for k in axes) if axes else (i,)): row
            for i, row in enumerate(frame.iter_rows(named=True))
        }

    before, after = index(a), index(b)
    changes: dict[str, list[float]] = {}
    count = 0
    absent = object()
    for key in before.keys() | after.keys():
        left, right = before.get(key, {}), after.get(key, {})
        for col in (left.keys() | right.keys()) - set(axes):
            old, new = left.get(col, absent), right.get(col, absent)
            if old == new:
                continue
            count += 1
            if type(old) in (int, float) and type(new) in (int, float):
                difference = float(new) - float(old)
                if not math.isfinite(difference):
                    continue
                changes.setdefault(col, []).append(difference)
                for axis, value in zip(axes, key, strict=False):
                    changes.setdefault(f"{axis}={value}/{col}", []).append(difference)
    all_changes = [v for col in shared for v in changes.get(col, ())]
    if all_changes:
        changes[""] = all_changes
    summary: dict[str, float] = {}
    for axis, values in sorted(changes.items()):
        prefix = f"{axis}/" if axis else ""
        summary[f"{prefix}mean_change"] = math.fsum(values) / len(values)
        summary[f"{prefix}max_abs_change"] = max(map(abs, values))
    return count, summary
