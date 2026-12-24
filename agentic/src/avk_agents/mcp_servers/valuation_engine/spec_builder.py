"""Materialise a RunSpec as a run file, deterministically (plan section 6.1, P6).

The language model never writes a run file. It fills in a `RunSpec`; this module resolves it
against a registered template (`catalog.templates`) into a `ResolvedRun`: the template's
settings, every input as a stored file with its SHA-256 (template blobs, or derived artefacts
from `transforms/` for `replacements`, `policy_filter` and `parameter_overrides`), and any
cases with their shocks and overrides. The run's identity is the canonical JSON of what the
engine computes, without file locations:

    run_id = "run_" + sha256(canonical spec, input digests, engine build)[:16]

so the same computation always has the same id, wherever its files live, and is deduplicated.
`materialise` writes `run.json` with sorted keys under `<home>/run-specs/<run_id>/`; the same
resolved run always gives the same bytes in one workspace.

Supported: Valuation and Sensitivities runs from Valuation templates, deterministic scenarios.
Other run types, stress sets, stochastic scenarios, assumption sets other than the template's
and diagnostics output are refused as capability violations (see `refusals`).
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Literal

from avk.api import ProductInfo
from avk.api import catalog as product_catalog

from avk_agents.catalog.artefacts import ArtefactError, ArtefactStore
from avk_agents.catalog.templates import TemplateError, TemplateRecord, TemplateRegistry
from avk_agents.schemas.engine import (
    ArtefactRef,
    CapabilityMatrix,
    CaseSpec,
    PolicyFilter,
    RunSpec,
    ShockSpec,
)
from avk_agents.schemas.provenance import Frozen, canonical_json, run_id_for, sha256_hex
from avk_agents.schemas.tools import Principal
from avk_agents.transforms.filter_policies import PolicyFilterError, filter_policies
from avk_agents.transforms.swap_assumption_group import SwapError, override_parameters

LEGAL_ENTITY = "Legal Entity"
SUPPORTED_RUN_TYPES = ("Valuation", "Sensitivities")


class ResolvedInput(Frozen):
    logical_name: str
    sha256: str
    path: str  # absolute; never part of the identity
    format: str | None = None
    source: str | None = None
    origin: str  # "template:<id>" or "artefact:<id>"

    def location(self) -> dict[str, Any]:
        location: dict[str, Any] = {"Path": self.path}
        if self.format is not None:
            location["Format"] = self.format
        if self.source is not None:
            location["Source"] = self.source
        return location

    def identity(self) -> list[Any]:
        return [self.sha256, self.format, self.source]


class ResolvedCase(Frozen):
    name: str
    shocks: tuple[ShockSpec, ...] = ()
    mass_lapse: float = 0.0
    valuation_date: date | None = None
    inputs: dict[str, ResolvedInput] = {}  # Overrides.Tables and Overrides.Policy_Data

    def identity(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "shocks": [s.model_dump(mode="json") for s in self.shocks],
            "mass_lapse": self.mass_lapse,
            "valuation_date": self.valuation_date.isoformat() if self.valuation_date else None,
            "inputs": {n: i.identity() for n, i in sorted(self.inputs.items())},
        }


class ResolvedRun(Frozen):
    template_id: str
    run_type: Literal["Valuation", "Sensitivities"]
    product: str
    valuation_date: date
    settings: dict[str, Any]  # template settings that are not inputs or locations
    inputs: dict[str, ResolvedInput]
    cases: tuple[ResolvedCase, ...] = ()
    output_detail: Literal["aggregate", "seriatim", "policy_month"] = "seriatim"
    policies: int
    months: int
    policy_tables: tuple[str, ...]
    derived: bool = False  # any artefact input (needs approval: not "light")
    artefacts: tuple[str, ...] = ()  # artefact ids read by this run
    needs_reviewer: bool = False  # parameter overrides (plan 8.5, approve_override)

    def identity(self, engine_build: str) -> dict[str, Any]:
        """What the engine computes, by which build; no paths, no template lineage."""
        return {
            "run_type": self.run_type,
            "product": self.product,
            "valuation_date": self.valuation_date.isoformat(),
            "settings": self.settings,
            "inputs": {n: i.identity() for n, i in sorted(self.inputs.items())},
            "cases": [c.identity() for c in self.cases],
            "output_detail": self.output_detail,
            "engine_build": engine_build,
        }

    def spec_sha256(self, engine_build: str) -> str:
        return sha256_hex(canonical_json(self.identity(engine_build)))

    def run_id(self, engine_build: str) -> str:
        return run_id_for(self.spec_sha256(engine_build))

    def run_file(self, output: Path) -> dict[str, Any]:
        content: dict[str, Any] = dict(self.settings)
        content["Valuation_Date"] = self.valuation_date.isoformat()
        content["Run_Type"] = self.run_type
        content["Products_to_run"] = [self.product]
        content["Output_path"] = str(output)
        if self.output_detail == "policy_month":
            content["Output_seriatim_cf_flag"] = 1
        elif self.output_detail == "aggregate" and self.run_type == "Valuation" and not self.cases:
            content["Output_Request"] = {
                **content.get("Output_Request", {}),
                "Aggregate_Only": True,
            }
        content["Inputs"] = {"Replace": {n: i.location() for n, i in sorted(self.inputs.items())}}
        if self.cases:
            content["Cases"] = [_case_json(c, self.policy_tables) for c in self.cases]
        return content


def _shock_json(shock: ShockSpec) -> dict[str, Any]:
    if shock.risk == "equity":
        return {"Additive": shock.additive}
    body: dict[str, Any] = {"Additive": shock.additive, "Multiplicative": shock.multiplicative}
    if shock.start_month is not None:
        body["Start_Month"] = shock.start_month
        body["End_Month"] = shock.end_month
    if shock.maximum_decrease is not None:
        body["Maximum_Decrease"] = shock.maximum_decrease
    return body


def _case_json(case: ResolvedCase, policy_tables: Sequence[str]) -> dict[str, Any]:
    body: dict[str, Any] = {
        "Name": case.name,
        "Shocks": {s.risk: _shock_json(s) for s in case.shocks},
    }
    if case.mass_lapse:
        body["Mass_Lapse"] = case.mass_lapse
    overrides: dict[str, Any] = {}
    if case.valuation_date is not None:
        overrides["Valuation_Date"] = case.valuation_date.isoformat()
    tables = {n: i.location() for n, i in sorted(case.inputs.items()) if n not in policy_tables}
    policies = {n: i.location() for n, i in sorted(case.inputs.items()) if n in policy_tables}
    if tables:
        overrides["Tables"] = tables
    if policies:
        overrides["Policy_Data"] = policies
    if overrides:
        body["Overrides"] = overrides
    return body


@dataclass(frozen=True)
class Materialised:
    run_id: str
    spec_sha256: str
    path: Path
    config_sha256: str


def materialise(run: ResolvedRun, root: Path, engine_build: str) -> Materialised:
    """Write `<root>/<run_id>/run.json` once; the first run file written for a run id stands.

    The run id hashes what the engine computes, so a run file already written for it computes
    the same thing, even when its inputs sit at other paths (a template blob or an artefact with
    the same digest; both stores are immutable). Rewriting it would invalidate a queued job,
    which checks the digest of the run file it was validated with."""
    spec_sha = run.spec_sha256(engine_build)
    run_id = run_id_for(spec_sha)
    folder = root / run_id
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "run.json"
    if not path.is_file():
        content = json.dumps(run.run_file(folder / "output"), indent=2, sort_keys=True) + "\n"
        pending = folder / f".{uuid.uuid4().hex}.partial"
        pending.write_bytes(content.encode("utf-8"))
        try:
            os.link(pending, path)  # exclusive: a concurrent first writer wins
        except FileExistsError:
            pass
        except OSError:
            if not path.exists():
                os.replace(pending, path)
        finally:
            pending.unlink(missing_ok=True)
    return Materialised(run_id, spec_sha, path, sha256_hex(path.read_bytes()))


# Resolution ------------------------------------------------------------------------------------


@dataclass
class Resolution:
    """A resolved run with the agent-rule violations found on the way (empty when valid)."""

    run: ResolvedRun | None
    violations: list[str] = field(default_factory=list)
    unapproved_artefacts: list[str] = field(default_factory=list)


class SpecBuilder:
    def __init__(
        self,
        templates: TemplateRegistry,
        artefacts: ArtefactStore,
        capabilities: CapabilityMatrix,
    ) -> None:
        self.templates = templates
        self.artefacts = artefacts
        self.capabilities = capabilities
        self._products: dict[str, ProductInfo] = {}

    def product_info(self, code: str) -> ProductInfo:
        if code not in self._products:
            self._products[code] = product_catalog((code,))[0]
        return self._products[code]

    def readable(self, product: str) -> set[str]:
        """Logical inputs the product reads: its tables, parameters, policy table, companions."""
        info = self.product_info(product)
        return {
            *(t.name for t in info.tables),
            "product_parameters",
            info.policy_table,
            *info.companion_tables,
            *info.optional_companion_tables,
        }

    def policy_tables(self, product: str) -> tuple[str, ...]:
        info = self.product_info(product)
        return (info.policy_table, *info.companion_tables, *info.optional_companion_tables)

    def template_inputs(self, record: TemplateRecord) -> dict[str, ResolvedInput]:
        return {
            name: ResolvedInput(
                logical_name=name,
                sha256=item.sha256,
                path=str(self.templates.input_path(record, name)),
                format=item.format,
                source=item.source,
                origin=f"template:{record.template_id}",
            )
            for name, item in sorted(record.inputs.items())
        }

    def artefact_input(
        self, artefact: ArtefactRef, template_input: ResolvedInput | None
    ) -> ResolvedInput:
        return ResolvedInput(
            logical_name=artefact.logical_name,
            sha256=artefact.sha256,
            path=str(self.artefacts.path(artefact.artefact_id)),
            # A derived table keeps the template's declared format and source.
            format=template_input.format if template_input else None,
            source=template_input.source if template_input else None,
            origin=f"artefact:{artefact.artefact_id}",
        )

    def _replacements(
        self,
        product: str,
        replacements: Mapping[str, str],
        base: Mapping[str, ResolvedInput],
        resolution: Resolution,
        where: str,
    ) -> dict[str, ResolvedInput]:
        readable = self.readable(product)
        out: dict[str, ResolvedInput] = {}
        for logical, artefact_id in sorted(replacements.items()):
            try:
                artefact = self.artefacts.get(artefact_id)
            except ArtefactError:
                resolution.violations.append(f"G-5: {where}{logical}: unknown artefact")
                continue
            if artefact.logical_name != logical or artefact.product != product:
                resolution.violations.append(
                    f"G-5: {where}{logical}: artefact {artefact_id} replaces "
                    f"{artefact.logical_name} of {artefact.product}"
                )
                continue
            if logical not in readable:
                resolution.violations.append(f"{where}{logical}: {product} does not read it")
                continue
            if artefact.approval != "approved":
                resolution.unapproved_artefacts.append(artefact_id)
            out[logical] = self.artefact_input(artefact, base.get(logical))
        return out

    def resolve(self, spec: RunSpec, principal: Principal | None = None) -> Resolution:
        resolution = Resolution(run=None)
        violations = resolution.violations
        try:
            record = self.templates.get(spec.template_id)
        except TemplateError as error:
            violations.append(f"template: {error}")
            return resolution
        if spec.product not in record.products:
            violations.append(f"template {record.template_id} does not run {spec.product}")
            return resolution
        violations.extend(refusals(spec))
        try:
            capabilities = self.capabilities.product(spec.product)
        except KeyError:
            violations.append(f"capability: no capabilities recorded for {spec.product}")
            return resolution
        if spec.run_type not in capabilities.run_types:
            violations.append(f"capability: {spec.product} does not accept {spec.run_type}")
        if not capabilities.native_cases and (spec.cases or spec.run_type == "Sensitivities"):
            violations.append(
                f"capability (G2): {spec.product} cannot run Cases or Sensitivities; "
                "use separate Valuation runs with replaced inputs (submit_shock_ladder)"
            )
        if spec.run_type == "Sensitivities" and not spec.cases:
            violations.append("a Sensitivities run needs at least one case")
        supported = set(capabilities.supported_shocks)
        for case in spec.cases:
            for shock in case.shocks:
                if shock.risk not in supported:
                    violations.append(
                        f"capability: case {case.name}: {spec.product} has no {shock.risk} shock"
                    )
        if len({c.name.casefold() for c in spec.cases}) != len(spec.cases) or any(
            c.name.casefold() == "base" for c in spec.cases
        ):
            violations.append("case names must be unique and not 'Base'")
        inputs = self.template_inputs(record)
        derived = False
        replaced = self._replacements(spec.product, spec.replacements, inputs, resolution, "")
        derived |= bool(replaced)
        inputs.update(replaced)
        policies = record.policies.get(spec.product, 0)
        tables = self.policy_tables(spec.product)
        if spec.policy_filter is not None:
            cohort = self.cohort(spec.product, inputs, spec.policy_filter, resolution)
            if cohort is not None:
                policies = cohort[0]
                inputs.update(cohort[1])
                derived = True
        needs_reviewer = False
        if spec.parameter_overrides:
            try:
                artefact = override_parameters(
                    self.artefacts,
                    Path(inputs["product_parameters"].path),
                    product=spec.product,
                    parameter_column=self.product_info(spec.product).parameter_column,
                    overrides=spec.parameter_overrides,
                )
            except (SwapError, KeyError) as error:
                violations.append(f"parameter_overrides: {error}")
            else:
                if artefact.approval != "approved":
                    resolution.unapproved_artefacts.append(artefact.artefact_id)
                inputs["product_parameters"] = self.artefact_input(
                    artefact, inputs.get("product_parameters")
                )
                derived = True
                needs_reviewer = True
        if principal is not None and principal.legal_entities is not None:
            violations.extend(self.entity_violations(inputs, tables[0], principal.legal_entities))
        cases = []
        for case in spec.cases:
            cases.append(self.case(spec.product, case, inputs, resolution))
            derived |= bool(case.replacements)
        if violations:
            return resolution
        resolution.run = ResolvedRun(
            template_id=record.template_id,
            run_type=spec.run_type,
            product=spec.product,
            valuation_date=spec.valuation_date or record.valuation_date,
            settings=template_settings(record),
            inputs=inputs,
            cases=tuple(cases),
            output_detail=spec.output_detail,
            policies=policies,
            months=record.projection_term * 12,
            policy_tables=tables,
            derived=derived,
            artefacts=tuple(
                sorted(
                    {
                        i.origin.removeprefix("artefact:")
                        for i in [*inputs.values(), *(x for c in cases for x in c.inputs.values())]
                        if i.origin.startswith("artefact:")
                    }
                )
            ),
            needs_reviewer=needs_reviewer,
        )
        return resolution

    def case(
        self,
        product: str,
        case: CaseSpec,
        base: Mapping[str, ResolvedInput],
        resolution: Resolution,
    ) -> ResolvedCase:
        inputs = self._replacements(
            product, case.replacements, base, resolution, f"case {case.name}: "
        )
        return ResolvedCase(
            name=case.name, shocks=case.shocks, mass_lapse=case.mass_lapse, inputs=inputs
        )

    def cohort(
        self,
        product: str,
        inputs: Mapping[str, ResolvedInput],
        policy_filter: PolicyFilter,
        resolution: Resolution,
    ) -> tuple[int, dict[str, ResolvedInput]] | None:
        info = self.product_info(product)
        tape = inputs.get(info.policy_table)
        if tape is None:
            resolution.violations.append(f"the template names no {info.policy_table}")
            return None
        companions = {
            name: Path(inputs[name].path)
            for name in (*info.companion_tables, *info.optional_companion_tables)
            if name in inputs
        }
        try:
            refs = filter_policies(
                self.artefacts,
                product=product,
                policy_table=info.policy_table,
                tape=Path(tape.path),
                companions=companions,
                policy_filter=policy_filter,
            )
        except PolicyFilterError as error:
            resolution.violations.append(f"policy_filter: {error}")
            return None
        out = {}
        for name, ref in refs.items():
            if ref.approval != "approved":
                resolution.unapproved_artefacts.append(ref.artefact_id)
            out[name] = self.artefact_input(ref, inputs.get(name))
        return refs[info.policy_table].rows, out

    def entity_violations(
        self, inputs: Mapping[str, ResolvedInput], policy_table: str, entities: Sequence[str]
    ) -> list[str]:
        """G-11: every policy of the tape belongs to a permitted legal entity."""
        import polars as pl

        tape = inputs.get(policy_table)
        if tape is None:
            return []
        frame = pl.read_csv(tape.path, infer_schema=False)
        if LEGAL_ENTITY not in frame.columns:
            return [f"G-11: the policy table has no {LEGAL_ENTITY!r}; entitlements cannot apply"]
        present = set(frame[LEGAL_ENTITY].drop_nulls().unique().to_list())
        outside = sorted(present - set(entities))
        if outside:
            return [
                f"G-11: the policies include {len(outside)} legal entit"
                f"{'y' if len(outside) == 1 else 'ies'} outside the caller's entitlement; "
                "add a policy_filter on Legal Entity"
            ]
        return []


def template_settings(record: TemplateRecord) -> dict[str, Any]:
    """Settings carried into every materialised run (dates and run type are set per run)."""
    return {
        k: v
        for k, v in sorted(record.settings.items())
        if k not in ("Valuation_Date", "Run_Type", "Products_to_run")
    }


def refusals(spec: RunSpec) -> list[str]:
    """Spec features this server does not materialise (capability violations)."""
    found = []
    if spec.run_type not in SUPPORTED_RUN_TYPES:
        found.append(
            f"capability: this server materialises {' and '.join(SUPPORTED_RUN_TYPES)} runs "
            f"from Valuation templates, not {spec.run_type}"
        )
    if spec.stress_set_id is not None:
        found.append("capability: stress sets are not materialised by this server")
    if spec.scenarios.source != "deterministic":
        found.append("capability: only deterministic scenarios are materialised")
    if spec.assumption_set_id is not None:
        found.append(
            "capability: assumption sets other than the template's are resolved by the "
            "assumption registry, which this server does not read; omit assumption_set_id"
        )
    if spec.diagnostics:
        found.append("capability: diagnostics output is not available through engine jobs")
    return found
