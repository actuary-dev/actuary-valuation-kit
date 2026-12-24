"""Registry of official run templates (plan section 6.1, `list_templates`).

A template is an official run file stored with its inputs: every agent-built run is
materialised from one (`spec_builder`), so a language model never writes a run file. Templates
are content-addressed and immutable. Registering a run file copies each input into
`templates/blobs/<sha256>/<file>` and stores the settings and input digests under
`templates/<slug>/<n>.json`; the id is `<slug>@<n>`. Registering identical content under the
same slug returns the existing id; different content gets the next version. Nothing is ever
rewritten.

A template holds Valuation run files whose only file references are `Inputs.Replace` entries
(CSV or Parquet paths with an optional format). Cases, stress sets, IFRS 17 blocks, table lists
and SQL sources are refused at registration; agent-built Sensitivities runs add their Cases at
materialisation.

`bootstrap_demo_templates` registers an opening and a closing template for each requested
product from an invented demo book (`avk.api.generate_demo`). The generator already gives two
valuation dates: its roll-forward run file names the opening date and opening policy tapes
(`IFRS17.Roll_Forward.Opening`) and the closing date and tapes. The opening template is the
demo valuation run file moved to the opening date and tapes; the closing template is the same
file at the closing date and tapes. So that a chained analysis of change has movements in its
assumption steps as well as its data step, the closing basis is changed deterministically, and
this is invented demonstration data like the rest of the book:

- economic: `interest_rates` shifted by -25 basis points with `derive_shocked_curve`'s
  arithmetic (`(value - 0.0025) x 1` on every field);
- demographic: the product's lapse table (`lapse_rates_term`, `lapse_rates_ul`) multiplied by
  1.1, each value written as its shortest round-trip decimal.

Every other input is the demo's own file.

**Lineage.** A template also names its lineage: the series of comparable official runs it
belongs to. Runs ingested from a template carry `RunRef.template_id` (the version) and
`RunRef.template_lineage`, which `actuarial-data` requires on both runs before it calls them
comparable (A8). It defaults to the slug; the demo pair of one book shares the lineage
`<product>-demo<policies>-s<seed>` (the slug without `-opening` or `-closing`), so an analysis of
change, its chain runs and both official runs are one lineage.
"""

from __future__ import annotations

import csv
import io
import json
import os
import shutil
import uuid
from collections.abc import Iterable, Mapping
from datetime import date
from pathlib import Path
from typing import Any

from avk.api import catalog as product_catalog
from avk.api import generate_demo

from avk_agents.catalog.artefacts import create_exclusive
from avk_agents.config import Settings
from avk_agents.schemas.provenance import Frozen, RunType, canonical_json, sha256_hex
from avk_agents.schemas.tools import TemplateRef
from avk_agents.transforms.derive_shocked_curve import shocked_curve

# Settings a template keeps verbatim (run-file version 1 keys). Output_path is replaced at
# materialisation; Inputs is stored as digests.
KEPT_SETTINGS = (
    "Valuation_Date",
    "fiscal_start_month",
    "Projection_Term",
    "Run_Type",
    "Products_to_run",
    "Output_seriatim_cf_flag",
    "Batch_Size",
    "Dynamic_Lapse",
    "Device",
    "Output_Request",
)
DROPPED_SETTINGS = ("Output_path",)
LOCATION_KEYS = {"Path", "Format", "Source"}
CLOSING_INTEREST_SHIFT = -0.0025
CLOSING_LAPSE_MULTIPLIER = 1.1
LAPSE_TABLES = {"TERM": "lapse_rates_term", "UNIT_LINKED": "lapse_rates_ul"}


class TemplateError(ValueError):
    pass


class TemplateInput(Frozen):
    logical_name: str
    file_name: str
    sha256: str
    format: str | None = None
    source: str | None = None  # "csv" or "parquet" when the run file names it
    blob: str  # relative to the templates folder, POSIX separators


class TemplateRecord(Frozen):
    template_id: str
    slug: str
    version: int
    run_type: RunType
    products: tuple[str, ...]
    valuation_date: date
    projection_term: int
    settings: dict[str, Any]  # KEPT_SETTINGS present in the run file
    inputs: dict[str, TemplateInput]
    policies: dict[str, int]  # product -> rows of its policy table
    description: str = ""
    assumption_set_id: str | None = None
    # The series of comparable official runs this template belongs to (A8, interfaces.md 4.1):
    # the opening and closing templates of one book share it. None: the slug.
    lineage: str | None = None
    # A counterfactual variant of an official template (plan 9.3, row 8): the template it varies
    # and the candidate mechanism it switches off. Both None for an official template.
    counterfactual_of: str | None = None
    switches_off: str | None = None
    digest: str  # content address: settings, input digests, lineage and counterfactual role

    @property
    def template_lineage(self) -> str:
        return self.lineage or self.slug

    def ref(self, source_run_id: str | None = None) -> TemplateRef:
        return TemplateRef(
            template_id=self.template_id,
            run_type=self.run_type,
            products=self.products,
            valuation_date=self.valuation_date,
            assumption_set_id=self.assumption_set_id,
            run_file_sha256=self.digest,
            input_digests={name: item.sha256 for name, item in sorted(self.inputs.items())},
            source_run_id=source_run_id,
            description=self.description,
            counterfactual_of=self.counterfactual_of,
            switches_off=self.switches_off,
        )


def _slug_ok(slug: str) -> bool:
    return bool(slug) and all(c.isalnum() or c in "-_." for c in slug) and slug[0].isalnum()


def split_id(template_id: str) -> tuple[str, int]:
    slug, _, version = template_id.partition("@")
    if not _slug_ok(slug) or not version.isdigit():
        raise TemplateError(f"not a template id: {template_id!r}")
    return slug, int(version)


class TemplateRegistry:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.blobs = self.root / "blobs"

    # Reading -------------------------------------------------------------------------------

    def get(self, template_id: str) -> TemplateRecord:
        slug, version = split_id(template_id)
        path = self.root / slug / f"{version}.json"
        if not path.is_file():
            raise TemplateError(f"unknown template {template_id}")
        return TemplateRecord.model_validate_json(path.read_bytes())

    def records(self, product: str | None = None) -> list[TemplateRecord]:
        if not self.root.is_dir():
            return []
        found = []
        for folder in sorted(p for p in self.root.iterdir() if p.is_dir() and p.name != "blobs"):
            for path in sorted(folder.glob("*.json"), key=lambda p: int(p.stem)):
                record = TemplateRecord.model_validate_json(path.read_bytes())
                if product is None or product in record.products:
                    found.append(record)
        return found

    def input_path(self, record: TemplateRecord, logical_name: str) -> Path:
        """An input's stored file, after checking its digest."""
        item = record.inputs.get(logical_name)
        if item is None:
            raise TemplateError(f"template {record.template_id} has no input {logical_name!r}")
        path = self.root / item.blob
        if not path.is_file() or sha256_hex(path.read_bytes()) != item.sha256:
            raise TemplateError(f"template {record.template_id}: {logical_name} changed or missing")
        return path

    # Writing -------------------------------------------------------------------------------

    def _blob(self, source: Path, sha256: str) -> str:
        relative = f"blobs/{sha256}/{source.name}"
        target = self.root / relative
        if not target.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            partial = target.with_name(f".{uuid.uuid4().hex}.partial")
            shutil.copyfile(source, partial)
            if sha256_hex(partial.read_bytes()) != sha256:
                partial.unlink()
                raise TemplateError(f"{source.name} changed while it was registered")
            os.replace(partial, target)
        return relative

    def register_run_file(
        self,
        run_file: Path,
        slug: str,
        *,
        description: str = "",
        lineage: str | None = None,
        counterfactual_of: str | None = None,
        switches_off: str | None = None,
    ) -> TemplateRecord:
        """Register an official run file; idempotent for identical content under `slug`.

        `lineage` names the series of comparable templates (default: the slug). A
        counterfactual variant (plan 9.3, row 8) names the official template it varies and the
        mechanism it switches off; it shares that template's lineage, so its runs stay
        comparable (A8), and it never has an official run of its own."""
        if not _slug_ok(slug):
            raise TemplateError(f"invalid template slug {slug!r}")
        if lineage is not None and not _slug_ok(lineage):
            raise TemplateError(f"invalid template lineage {lineage!r}")
        if (counterfactual_of is None) != (switches_off is None):
            raise TemplateError("a counterfactual variant names its template and its mechanism")
        run_file = run_file.resolve()
        raw = json.loads(run_file.read_bytes())
        if not isinstance(raw, dict):
            raise TemplateError("a run file is a JSON object")
        if raw.get("Version", 1) != 1:
            raise TemplateError("templates are run-file version 1")
        unknown = set(raw) - set(KEPT_SETTINGS) - set(DROPPED_SETTINGS) - {"Inputs"}
        if unknown:
            raise TemplateError(
                f"a template is a Valuation run file without {sorted(unknown)} "
                "(cases are added when a run is materialised)"
            )
        if raw.get("Run_Type") != "Valuation":
            raise TemplateError("a template is a Valuation run file")
        inputs_raw = raw.get("Inputs") or {}
        if set(inputs_raw) - {"Replace"}:
            raise TemplateError("template inputs are Inputs.Replace locations only")
        inputs: dict[str, TemplateInput] = {}
        for name, location in sorted((inputs_raw.get("Replace") or {}).items()):
            if isinstance(location, str):
                location = {"Path": location}
            if not isinstance(location, dict) or set(location) - LOCATION_KEYS:
                raise TemplateError(f"input {name}: only Path, Format and Source are supported")
            if location.get("Source", "csv") not in ("csv", "parquet"):
                raise TemplateError(f"input {name}: only CSV and Parquet files are supported")
            path = Path(location["Path"])
            if not path.is_absolute():
                path = run_file.parent / path
            if not path.is_file():
                raise TemplateError(f"input {name}: {path.name} does not exist")
            sha = sha256_hex(path.read_bytes())
            inputs[name] = TemplateInput(
                logical_name=name,
                file_name=path.name,
                sha256=sha,
                format=location.get("Format"),
                source=location.get("Source"),
                blob=self._blob(path, sha),
            )
        settings = {key: raw[key] for key in KEPT_SETTINGS if key in raw}
        products = tuple(settings["Products_to_run"])
        policies = {}
        for info in product_catalog(products):
            item = inputs.get(info.policy_table)
            if item is None:
                raise TemplateError(f"{info.code}: the run file names no {info.policy_table}")
            policies[info.code] = _row_count(self.root / item.blob)
        content: dict[str, Any] = {
            "settings": settings,
            "inputs": {n: [i.sha256, i.format, i.source, i.file_name] for n, i in inputs.items()},
            "lineage": lineage,
        }
        if counterfactual_of is not None:  # an official template's digest is unchanged
            content["counterfactual"] = [counterfactual_of, switches_off]
        digest = sha256_hex(canonical_json(content))
        folder = self.root / slug
        while True:
            existing = sorted(folder.glob("*.json"), key=lambda p: int(p.stem))
            for path in existing:
                record = TemplateRecord.model_validate_json(path.read_bytes())
                if record.digest == digest:
                    return record
            version = int(existing[-1].stem) + 1 if existing else 1
            record = TemplateRecord(
                template_id=f"{slug}@{version}",
                slug=slug,
                version=version,
                run_type="Valuation",
                products=products,
                valuation_date=date.fromisoformat(settings["Valuation_Date"]),
                projection_term=int(settings["Projection_Term"]),
                settings=settings,
                inputs=inputs,
                policies=policies,
                description=description,
                lineage=lineage,
                counterfactual_of=counterfactual_of,
                switches_off=switches_off,
                digest=digest,
            )
            if create_exclusive(folder / f"{version}.json", record.model_dump_json(indent=2)):
                return record


def _row_count(path: Path) -> int:
    if path.suffix == ".parquet":
        import polars as pl

        return int(pl.scan_parquet(path).select(pl.len()).collect().item())
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        return max(sum(1 for row in csv.reader(stream) if row) - 1, 0)


# Demo bootstrap --------------------------------------------------------------------------------


def _scaled_values(source: bytes, multiplier: float) -> bytes:
    """A `...,value` table with every value multiplied, written as shortest round-trip floats."""
    rows = list(csv.reader(io.StringIO(source.decode("utf-8-sig"), newline="")))
    column = rows[0].index("value")
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(rows[0])
    for row in rows[1:]:
        if row:
            writer.writerow(
                [repr(float(c) * multiplier) if i == column else c for i, c in enumerate(row)]
            )
    return out.getvalue().encode("utf-8")


def _path(value: Any, folder: Path) -> Path:
    raw = value["Path"] if isinstance(value, dict) else value
    path = Path(raw)
    return path if path.is_absolute() else folder / path


def demo_book(settings: Settings, product: str, policies: int, seed: int) -> Path:
    """An invented demo book in the workspace, generated once per (product, size, seed)."""
    folder = settings.home / "demo-books" / f"{product}-{policies}-{seed}"
    marker = folder / ".complete"
    if not marker.is_file():
        shutil.rmtree(folder, ignore_errors=True)
        generate_demo(folder, product, policies, seed)
        marker.write_text("generated by avk.api.generate_demo\n", encoding="utf-8")
    return folder


def _location(path: Path, original: Any) -> dict[str, Any]:
    location = dict(original) if isinstance(original, dict) else {}
    location["Path"] = str(path)
    return location


def _demo_run_files(
    folder: Path,
    product: str,
    *,
    interest_shift: float = CLOSING_INTEREST_SHIFT,
    lapse_multiplier: float = CLOSING_LAPSE_MULTIPLIER,
    roll_forward: bool = True,
    name: str = "",
) -> dict[str, Path]:
    """Write opening.json and closing.json beside the demo book; return their paths.

    The closing valuation is at the closing date, with the policy data rolled forward to it,
    and applies the closing basis (an interest shift and a lapse multiplier). A planted-driver
    book (plan 14) keeps one of these changes: without `roll_forward` both valuations are at the
    opening date on the opening policy data (a same-date restatement under a changed basis).
    `name` keeps its files apart.
    """
    valuation = json.loads((folder / "valuation.json").read_bytes())
    rollforward = json.loads((folder / "rollforward.json").read_bytes())
    opening = rollforward["IFRS17"]["Roll_Forward"]["Opening"]
    closing_replace = rollforward["Inputs"]["Replace"]
    info = product_catalog((product,))[0]
    policy_tables = (info.policy_table, *info.companion_tables)
    replace = valuation["Inputs"]["Replace"]
    suffix = f"_{name}" if name else ""
    basis = folder / f"closing_basis{suffix}"
    basis.mkdir(exist_ok=True)
    lapse_name = LAPSE_TABLES[product]
    if interest_shift:
        interest = _path(replace["interest_rates"], folder)
        shocked, _ = shocked_curve(interest.read_bytes(), interest_shift, 1.0)
        (basis / "interest_rates.csv").write_bytes(shocked)
    if lapse_multiplier != 1.0:
        lapse = _path(replace[lapse_name], folder)
        (basis / f"{lapse_name}.csv").write_bytes(
            _scaled_values(lapse.read_bytes(), lapse_multiplier)
        )
    files = {}
    for kind in ("opening", "closing"):
        content = json.loads(json.dumps(valuation))
        content["Output_path"] = str(folder / f"output{suffix}" / kind)
        target = content["Inputs"]["Replace"]
        for table, value in list(target.items()):
            target[table] = _location(_path(value, folder), value)
        # The engine requires the policy data's valuation date to be the run's: a book that
        # does not roll its data forward values both runs at the opening date.
        rolled = kind == "closing" and roll_forward
        content["Valuation_Date"] = (rollforward if rolled else opening)["Valuation_Date"]
        if kind == "opening" or not roll_forward:
            for table in policy_tables:
                target[table] = _location(
                    _path(opening["Policy_Data"][table], folder), replace.get(table)
                )
        else:
            for table in policy_tables:
                target[table] = _location(_path(closing_replace[table], folder), replace.get(table))
        if kind == "closing" and interest_shift:
            target["interest_rates"] = _location(
                basis / "interest_rates.csv", replace["interest_rates"]
            )
        if kind == "closing" and lapse_multiplier != 1.0:
            target[lapse_name] = _location(basis / f"{lapse_name}.csv", replace[lapse_name])
        path = folder / f"{kind}{suffix}.json"
        path.write_text(json.dumps(content, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        files[kind] = path
    return files


def planted_templates(
    settings: Settings,
    product: str,
    change: str,
    *,
    policies: int,
    seed: int,
    interest_shift: float = 0.0,
    lapse_multiplier: float = 1.0,
    roll_forward: bool = False,
) -> dict[str, TemplateRef]:
    """Opening and closing templates of a planted-driver book (plan 14): the demo book with
    exactly one controlled change between its opening and closing valuations."""
    if product not in LAPSE_TABLES:
        raise TemplateError(f"no demo closing basis is defined for {product}")
    folder = demo_book(settings, product, policies, seed)
    files = _demo_run_files(
        folder,
        product,
        interest_shift=interest_shift,
        lapse_multiplier=lapse_multiplier,
        roll_forward=roll_forward,
        name=change,
    )
    registry = TemplateRegistry(settings.templates)
    lineage = f"{template_lineage(product, policies, seed)}-planted-{change}"
    return {
        kind: registry.register_run_file(
            path,
            f"{lineage}-{kind}",
            lineage=lineage,
            description=f"Planted-driver {product} book ({change}), {kind} valuation",
        ).ref()
        for kind, path in files.items()
    }


def template_lineage(product: str, policies: int, seed: int) -> str:
    """The demo book's series: its opening and closing templates are comparable (A8)."""
    return f"{product.lower().replace('_', '-')}-demo{policies}-s{seed}"


def template_slug(product: str, policies: int, seed: int, kind: str) -> str:
    return f"{template_lineage(product, policies, seed)}-{kind}"


def bootstrap_demo_templates(
    settings: Settings,
    *,
    policies: int = 200,
    seed: int = 209,
    products: Iterable[str] = ("TERM", "UNIT_LINKED"),
) -> dict[str, dict[str, TemplateRef]]:
    """Register opening and closing templates per product: {product: {kind: TemplateRef}}."""
    registry = TemplateRegistry(settings.templates)
    out: dict[str, dict[str, TemplateRef]] = {}
    for product in products:
        if product not in LAPSE_TABLES:
            raise TemplateError(f"no demo closing basis is defined for {product}")
        folder = demo_book(settings, product, policies, seed)
        files = _demo_run_files(folder, product)
        out[product] = {
            kind: registry.register_run_file(
                path,
                template_slug(product, policies, seed, kind),
                lineage=template_lineage(product, policies, seed),
                description=(
                    f"Invented {product} demo book ({policies} policies, seed {seed}), {kind} "
                    "valuation" + (" with the demo closing basis" if kind == "closing" else "")
                ),
            ).ref()
            for kind, path in files.items()
        }
    return out


def official_pairs(
    templates: Mapping[str, Mapping[str, TemplateRef]],
) -> dict[str, tuple[str, str]]:
    """product -> (opening template id, closing template id)."""
    return {
        product: (refs["opening"].template_id, refs["closing"].template_id)
        for product, refs in templates.items()
    }
