"""Assumption sets: the assumption tables a run file declares, named and digested.

An assumption set is every logical table the run file declares (the `Tables` list and
`Inputs.Replace`) apart from policy data: each product's policy and companion tables and the
opening balances of an IFRS 17 roll-forward. Its digest is the SHA-256 of the sorted
(logical name, format, content digest) of its members, so a byte changed in any member, a
member added or removed, or a format changed makes a new digest. The digest names an
immutable version; approvals are decisions about a digest.
"""

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from avk.inputs.sources import Sources
from avk.products.registry import ProductRegistry
from avk.runs.config import RunConfig, load_run_config
from avk.runtime.errors import ConfigError, InputError

# Data tables named by run settings rather than by a product.
SETTING_DATA_TABLES = ("opening_balances",)


@dataclass(frozen=True)
class Member:
    name: str
    format: str | None
    sha256: str


@dataclass(frozen=True)
class AssumptionSet:
    """The assumption tables of one run file, by logical name. No locations."""

    digest: str
    members: tuple[Member, ...]
    excluded: tuple[str, ...]  # declared data tables left out

    def as_dict(self) -> dict[str, Any]:
        return {
            "digest": self.digest,
            "members": [
                {"name": m.name, "format": m.format, "sha256": m.sha256} for m in self.members
            ],
            "excluded": list(self.excluded),
        }


def data_tables(
    products: Iterable[str] = (),
    settings: Mapping[str, Any] | None = None,  # the run file's IFRS17 settings
    registry: ProductRegistry | None = None,
) -> frozenset[str]:
    """Policy data table names: every registered product's policy and companion tables
    (data, whichever products run) and the opening balances a roll-forward names."""
    registry = registry or ProductRegistry.default()
    names = set(SETTING_DATA_TABLES)
    for code in {*registry.codes(), *products}:
        try:
            factory = registry.for_code(code)
        except ConfigError:
            continue
        names.add(factory.policy_table)
        names.update(factory.companion_tables)
        names.update(factory.optional_companion_tables)
    rollforward = (settings or {}).get("Roll_Forward") or {}
    if isinstance(rollforward, Mapping) and isinstance(rollforward.get("Opening_Balances"), str):
        names.add(rollforward["Opening_Balances"])
    return frozenset(names)


def set_digest(members: Iterable[Member]) -> str:
    canonical = json.dumps(
        [[m.name, m.format, m.sha256] for m in sorted(members, key=lambda m: m.name)],
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def assumption_set(
    config: str | Path | RunConfig, *, root: str | Path | None = None
) -> AssumptionSet:
    """The assumption set a run file declares. Every member must be a readable file: a SQL
    table or a generator has no content digest before it runs, so it cannot be approved."""
    if isinstance(config, RunConfig):
        if root is None:
            raise ConfigError("An assumption set of a loaded run file needs `root`")
        cfg, base = config, Path(root)
    else:
        path = Path(config)
        cfg = load_run_config(path)
        base = Path(root) if root is not None else path.resolve().parent
    if cfg.inputs is None:
        raise ConfigError("The run file declares no inputs, so it has no assumption set")
    excluded = data_tables(cfg.products_to_run, cfg.ifrs17)
    resolved = Sources.resolve(cfg.inputs, base=base)
    members, left_out = [], []
    for name, location in sorted(resolved.locations.items()):
        if name in excluded:
            left_out.append(name)
            continue
        if location.source not in ("csv", "parquet") or not location.path:
            raise InputError(
                f"{name}: a {location.source} input has no content digest; an assumption set "
                "holds file inputs only"
            )
        path = Path(location.path)
        if not path.is_file():
            raise InputError(f"input {name} is missing")
        members.append(Member(name, location.format, _sha256(path)))
    if not members:
        raise ConfigError("The run file declares no assumption tables")
    return AssumptionSet(set_digest(members), tuple(members), tuple(left_out))


def read_digest(inputs: Mapping[str, Any], excluded: Iterable[str]) -> str:
    """A digest of the assumption tables a finished job read (from its manifest inputs):
    tables only, without policy data. It names what was read, not a declared set."""
    skip = set(excluded)
    members = [
        Member(name, None, str(entry["sha256"]))
        for name, entry in inputs.items()
        if entry.get("role") == "table" and name not in skip
    ]
    return set_digest(members)
