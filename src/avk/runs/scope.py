"""The immutable specification of a checked run, independent of input locations."""

import hashlib
import inspect
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from itertools import chain
from pathlib import Path
from types import MappingProxyType
from typing import Any

import polars as pl
import yaml  # type: ignore[import-untyped]

from avk.esg.deterministic import DeterministicCurveESG
from avk.esg.registry import GENERATORS
from avk.inputs.registry import BUILTIN_FORMATS
from avk.inputs.validation import row_finding
from avk.runs import build
from avk.runs.check import CheckReport, check, run_factory
from avk.runs.config import RunConfig, load_run_config
from avk.runs.ifrs17_rollforward_settings import OPENING, PRIOR
from avk.runs.operator.assumptions import data_tables
from avk.runs.run_file import path_sites, set_site
from avk.runtime.errors import ConfigError
from avk.runtime.progress import ACTIVE, InputCollector


def _copy(value: Any, *, frozen: bool = False) -> Any:
    """Copy the JSON tree, optionally making every container read-only."""
    if isinstance(value, Mapping):
        items = {k: _copy(v, frozen=frozen) for k, v in value.items()}
        return MappingProxyType(items) if frozen else items
    if isinstance(value, (list, tuple)):
        values = [_copy(v, frozen=frozen) for v in value]
        return tuple(values) if frozen else values
    return value


@dataclass(frozen=True)
class RunScope:
    """A checked run and its identity.

    Summaries, notes and `files`, the paths of every file the check read, are outside the
    digest and the record.
    """

    digest: str
    body: Mapping[str, Any]
    summaries: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    files: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "body", _copy(self.body, frozen=True))

    def as_dict(self) -> dict[str, Any]:
        """Return a detached JSON record without check messages."""
        return {"digest": self.digest, **_copy(self.body)}


def _digest(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(text.encode()).hexdigest()


def scope_digest(body: Mapping[str, Any]) -> str:
    """Hash the canonical body, ignoring a previously recorded digest."""
    return _digest({k: _copy(v) for k, v in body.items() if k != "digest"})


# Parts of a scope whose changes are named one by one.
NOUNS = {"settings": "Setting", "inputs": "Input", "case_inputs": "Inputs of case"}


def scope_differences(a: Mapping[str, Any], b: Mapping[str, Any]) -> tuple[str, ...]:
    """Name changed parts of two scopes without disclosing their values."""
    left, right = _copy(a), _copy(b)
    changes = []
    for key in sorted((left.keys() | right.keys()) - {"digest"}):
        if left.get(key) == right.get(key):
            continue
        if key in NOUNS:
            first, second = left.get(key, {}), right.get(key, {})
            for name in sorted(first.keys() | second.keys()):
                if first.get(name) != second.get(name):
                    changes.append(f"{NOUNS[key]} {name} changed.")
        else:
            changes.append(f"{key.replace('_', ' ').capitalize()} changed.")
    return tuple(changes)


def book_currency(report: CheckReport) -> str | None:
    """Reconcile declarations with the single currency of the prepared policies."""
    cfg = report.config
    declared = cfg.currency
    technical = (cfg.technical_provisions or {}).get("Currency")
    if technical is not None:
        if declared and declared != technical:
            raise ConfigError(
                f"Currency {declared} conflicts with Technical_Provisions.Currency {technical}. "
                "Correct Currency to match the technical provisions."
            )
        declared = technical
    assert report.points is not None
    frame = report.points.frame
    if "Currency" not in frame.columns:
        return declared
    written = frame["Currency"].cast(pl.String).str.strip_chars()
    blank = written.is_null() | (written == "")
    values = written.filter(~blank).unique().sort().to_list()
    if blank.any():
        others = f"The others are in {' and '.join(values)}. " if values else ""
        finding = row_finding(
            "error",
            "policy.currency_missing",
            f"No Currency for {{count}} of {{total}} policies: {{ids}}. {others}"
            "Write the Currency of every policy",
            frame,
            blank,
            column="Currency",
            action="Write the Currency of every policy",
            identifier="Policy_Number",
        )
        raise ConfigError(f"{finding.message}.", findings=[finding])
    if len(values) != 1:
        raise ConfigError(
            f"Policy data must have one Currency per product, but has {' and '.join(values)}. "
            "Split the book by Currency."
        )
    actual: str = values[0]
    if declared and actual != declared:
        key = "Technical_Provisions.Currency" if technical else "Currency"
        raise ConfigError(
            f"Policy data has Currency {actual}, but {key} is {declared}. "
            f"Correct {key} to match the policy data."
        )
    return actual


def require_one_currency(report: CheckReport) -> None:
    """Refuse a run that would add or subtract amounts in two currencies.

    The products and cases of a valuation stand side by side, so each can have its own. Capital
    over several products, a revaluation under stress and an IFRS 17 roll-forward combine them.
    """
    if report.config.run_type not in ("IFRS17", "StressCapital", "TechnicalProvisions"):
        return

    def same(what: str, books: Iterable[tuple[str, CheckReport]]) -> None:
        # Case names are the user's own, so two books can share one: keep a list, not a mapping.
        known = [(name, held) for name, book in books if (held := book_currency(book))]
        if len({held for _, held in known}) > 1:
            listed = ", ".join(dict.fromkeys(f"{name} is in {held}" for name, held in known))
            raise ConfigError(
                f"{what} combines amounts, but {listed}. AVK does not convert currencies: use "
                "policy data in one currency, or separate runs."
            )

    def stressed(book: CheckReport, code: str) -> list[tuple[str, CheckReport]]:
        """A book and those that the stresses of its IFRS 17 risk adjustment value."""
        capital = book._ifrs_capital
        cases = {} if capital is None else capital.case_reports
        return [(code, book), *((f"{code} in stress {name}", c) for name, c in cases.items())]

    base = _products(report)
    for state in (report, *report.case_reports.values()):
        books = {code: stressed(child, code) for code, child in _products(state).items()}
        pooled = [child._ifrs_capital for child in _products(state).values()]
        if any(
            item is not None
            and item.capital_settings is not None
            and item.capital_settings.aggregation == "portfolio"
            for item in pooled
        ):
            same("The IFRS 17 risk adjustment over the products", chain(*books.values()))
        for code, held in books.items():
            same(f"{code}: the IFRS 17 risk adjustment", held)
    states = [("the base", base)]
    if report.stresses:
        states += [(f"stress {name}", _products(c)) for name, c in report.case_reports.items()]
        if report.capital_settings is not None:
            every = [(f"{code} in {name}", held[code]) for name, held in states for code in held]
            same(f"{report.config.run_type} over the products", every)
    elif report.rollforward_balances is not None:
        states += [(name, _products(report.case_reports[name])) for name in (OPENING, PRIOR)]
    for code in base:
        what = "stress capital" if report.stresses else "the roll-forward"
        same(f"{code}: {what}", [(name, held[code]) for name, held in states])


def _products(report: CheckReport) -> dict[str, CheckReport]:
    return report.products or {report.config.products_to_run[0]: report}


def _heights(products: Mapping[str, CheckReport]) -> dict[str, int]:
    return {
        code: child.points.frame.height
        for code, child in products.items()
        if child.points is not None
    }


def _case_inputs(
    cfg: RunConfig, report: CheckReport, base: Mapping[str, Any]
) -> dict[str, dict[str, Any]]:
    """What each case values instead of the base: its own tables, policy counts and currency.

    A case that uses every base input is left out. The entry binds a case to the content it
    reads, which a list of the files read could not do.
    """
    result = {}
    for name, case in report.case_reports.items():
        tables = {k: v for k, v in _inputs(cfg, case).items() if base.get(k) != v}
        if tables:
            products = _products(case)
            result[name] = {
                "inputs": tables,
                "policies": _heights(products),
                "currencies": {code: book_currency(child) for code, child in products.items()},
            }
    return result


def _stress_set(path: Path, files: Mapping[Path, str]) -> Any:
    """The content of a stress file, so that the files it names are identified in turn."""
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != files.get(path.resolve()):
        raise ConfigError(f"Stress_Set {path.name} changed while it was checked. Check it again.")
    raw = yaml.safe_load(content.decode("utf-8-sig"))
    return json.loads(json.dumps(raw, default=str))


def _settings(
    cfg: RunConfig, folder: Path, files: Mapping[Path, str]
) -> tuple[dict[str, Any], set[Path]]:
    """Use validated defaults and identify file references by checked content.

    Also return the files identified this way.
    """
    # The logical inputs already identify the effective table formats and contents.
    settings = cfg.model_dump(
        mode="json",
        by_alias=True,
        exclude={"output_path", "root_folder", "scope_digest", "inputs"},
    )
    scenarios = cfg.inputs.scenarios if cfg.inputs else None
    source = None
    if scenarios and scenarios.source == "parquet":
        source = scenarios.model_dump(
            by_alias=True, mode="json", include={"source", "path", "settings"}
        )
    elif scenarios and GENERATORS.get(scenarios.generator or "") is not DeterministicCurveESG:
        source = scenarios.model_dump(
            by_alias=True, mode="json", include={"source", "generator", "settings"}
        )
    settings["Inputs"] = {"Scenarios": source}
    if cfg.output_request and not cfg.output_request.model_dump(exclude_defaults=True):
        settings["Output_Request"] = None
    for where, value, kind in list(path_sites(settings)):
        if kind == "stress_file":
            set_site(settings, where, _stress_set(folder / value, files))
    bound = set()
    for where, value, kind in path_sites(settings):
        path = (folder / value).resolve()
        bound.add(path)
        digest = files.get(path)
        if kind == "opaque":
            digest = digest or _digest(value)
        if where[-1] in ("Path", "path") and where[0] != "Inputs":
            _strip_location(settings, where)
        set_site(settings, where, digest or "")
    return settings, bound


def _strip_location(settings: dict[str, Any], where: tuple[str | int, ...]) -> None:
    """An override of a file may carry unused SQL and generator fields."""
    location: Any = settings
    for key in where[:-1]:
        location = location[key]
    for field in list(location):
        if field.lower() not in ("path", "source", "format"):
            del location[field]


def _inputs(cfg: RunConfig, report: CheckReport) -> dict[str, Any]:
    policies = data_tables(cfg.products_to_run, cfg.ifrs17)
    result = {}
    for name, digest in report.inputs.fingerprints.items():
        location = report.inputs.location(name)
        result[name] = {
            "sha256": digest,
            "format": location.format or BUILTIN_FORMATS.get(name),
            "role": "policies" if name in policies else "assumptions",
        }
    return result


def _paths(child: CheckReport) -> dict[str, Any]:
    scenarios = child.scenarios
    assert scenarios is not None
    return {
        "count": len(scenarios.ids),
        "measure": scenarios.measure,
        "sha256": _digest({"ids": scenarios.ids, "weights": scenarios.weights.tolist()}),
    }


def _external(cls: type) -> str | None:
    """The digest of a module outside the package, which the build does not identify."""
    if cls.__module__.split(".")[0] == "avk":
        return None
    return hashlib.sha256(Path(inspect.getfile(cls)).read_bytes()).hexdigest()


def _build(
    cfg: RunConfig, identity: Mapping[str, str], products: Mapping[str, CheckReport]
) -> dict[str, Any]:
    result: dict[str, Any] = {k: identity[k] for k in ("build_id", "version", "source_sha256")}
    for code, child in products.items():
        if digest := _external(type(run_factory(child.config))):
            result.setdefault("factories", {})[code] = digest
    scenarios = cfg.inputs.scenarios if cfg.inputs else None
    generator = GENERATORS.get(scenarios.generator or "") if scenarios else None
    if generator is not None and (digest := _external(generator)):
        result["generator"] = digest
    return result


def _scope(
    cfg: RunConfig,
    root: Path,
    report: CheckReport,
    recorded: Mapping[str, Any],
    identity: Mapping[str, str],
) -> RunScope:
    """Use only the files already fingerprinted by the configured check."""
    products = _products(report)
    currencies = {code: book_currency(child) for code, child in products.items()}
    folder = cfg._path.parent if cfg._path else root
    files = {Path(path): entry["sha256"] for path, entry in recorded.items()}
    locations = {cfg._path}
    if cfg.inputs and cfg.inputs.tables:
        locations.add((folder / cfg.inputs.tables).resolve())
    inputs = _inputs(cfg, report)
    case_inputs = _case_inputs(cfg, report, inputs)
    unique = {*currencies.values()}.union(*(c["currencies"].values() for c in case_inputs.values()))
    for checked in (report, *report.case_reports.values()):
        for name in checked.inputs.fingerprints:
            if path := checked.inputs.location(name).path:
                locations.add(Path(path).resolve())
    settings, bound = _settings(cfg, folder, files)
    locations |= bound
    body = {
        "schema": 1,
        "run_type": cfg.run_type,
        "products": list(cfg.products_to_run),
        "valuation_date": cfg.valuation_date.isoformat(),
        "projection_term": cfg.projection_term,
        "currency": unique.pop() if len(unique) == 1 else None,
        "currencies": currencies,
        "bases": {code: list(child.contexts) for code, child in products.items()},
        "policies": _heights(products),
        "paths": {code: _paths(child) for code, child in products.items()},
        "cases": ["Base", *(case.name for case in report.cases)],
        "stresses": [stress.risk for stress in report.stresses],
        "inputs": inputs,
        "case_inputs": case_inputs,
        # Files read that no input or setting above identifies.
        "files": sorted({sha for path, sha in files.items() if path not in locations}),
        "settings": settings,
        "outputs": {
            "per_policy_month": bool(cfg.output_seriatim_cf_flag),
            "aggregate_only": bool(cfg.output_request and cfg.output_request.aggregate_only),
            "scenario_summary": cfg.scenario_summary is not None,
        },
        "build": _build(cfg, identity, products),
    }
    return RunScope(
        scope_digest(body),
        body,
        report.product_summaries,
        tuple(report.notes),
        tuple(sorted(recorded)),
    )


def resolve_scope(config: str | Path | RunConfig, *, root: str | Path | None = None) -> RunScope:
    """Check the current specification without projecting, writing outputs or enforcing a pin."""
    cfg = config if isinstance(config, RunConfig) else load_run_config(config)
    base = Path(root or cfg.root_folder or Path.cwd()).resolve()
    collector = InputCollector()
    token = ACTIVE.set(collector)
    try:
        report = check(cfg, root=base)
        return _scope(cfg, base, report, collector.record["inputs"], build.build_identity())
    finally:
        ACTIVE.reset(token)


def record_scope(
    cfg: RunConfig,
    root: Path,
    report: CheckReport,
    record: dict[str, Any],
    expected: str | None,
) -> None:
    """Keep the actual scope in failure evidence even when a pin stops projection."""
    scope = _scope(cfg, root, report, record["inputs"], record["build"])
    record.update(scope=scope.as_dict(), scope_digest=scope.digest, currency=scope.body["currency"])
    if cfg._path is not None:
        record["run_file"] = str(cfg._path.resolve())
    pin = expected if expected is not None else cfg.scope_digest
    if pin is not None and not re.fullmatch("[a-f0-9]{64}", pin):
        raise ConfigError("expected_scope must be 64 lower-case hex characters")
    if pin is not None and pin != scope.digest:
        raise ConfigError(
            f"The run was frozen as {pin[:12]} but now resolves to {scope.digest[:12]}. "
            "Inputs, settings or the engine changed. Check and approve it again."
        )
