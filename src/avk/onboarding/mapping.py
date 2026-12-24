"""Editable mapping decisions and their immutable file versions."""

import hashlib
import json
import os
import re
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, PositiveFloat, ValidationError, model_validator

from avk.onboarding.contracts import PolicyField, Value
from avk.onboarding.profiling import DATE_FORMATS
from avk.onboarding.source import SourceOptions
from avk.onboarding.tables import contract_for
from avk.products.term.validation import FREQUENCIES
from avk.runtime.errors import ConfigError, InputError

type Match = Literal["exact", "normalised", "alias", "likely", "values", "person"]
SCHEMA: Final = "avk.import-mapping/1"


class _FileModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        allow_inf_nan=False,
        serialize_by_alias=True,
        hide_input_in_errors=True,
    )


class FieldMapping(_FileModel):
    """Store the source selection and conversion rules for one policy field."""

    source: str | None = None
    constant: Value | None = None
    absent: bool = False
    match: Match = "person"
    reason: str = ""
    confirmed: bool = False
    unit: str | None = None
    scale: Literal["1", "thousand", "lakh", "million", "crore"] | None = None
    modal_factors: dict[str, PositiveFloat] = Field(default_factory=dict)
    number_format: Literal["plain", "comma_thousands", "indian", "decimal_comma"] | None = None
    date_formats: tuple[str, ...] = ()
    century_pivot: int | None = Field(default=None, ge=1, le=9900)
    codes: dict[str, Value] = Field(default_factory=dict)
    exclude: dict[str, str] = Field(default_factory=dict)
    blank: Value = "reject"

    @model_validator(mode="after")
    def check_choices(self) -> Self:
        if sum((self.source is not None, self.constant is not None, self.absent)) > 1:
            raise ValueError("Choose one column, one constant or absence.")
        if self.codes.keys() & self.exclude.keys():
            raise ValueError("A code cannot be both mapped and excluded.")
        if any(not reason.strip() for reason in self.exclude.values()):
            raise ValueError("Give a reason for each exclusion.")
        if any(key not in {str(n) for n in FREQUENCIES} for key in self.modal_factors):
            raise ValueError("Use instalments per year as modal factor keys.")
        if len(self.date_formats) != len(set(self.date_formats)):
            raise ValueError("List each date format only once.")
        if set(self.date_formats) - set(DATE_FORMATS):
            raise ValueError("Choose a supported date format.")
        return self


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _check_field(f: PolicyField, m: FieldMapping) -> None:
    # Every row is valued as in force, so leaving the status out must be a stated value.
    if m.absent and (f.required or f.name in ("Currency", "Policy Status")):
        raise ValueError(f"{f.name} needs a column or a constant.")
    if m.unit is not None and m.unit not in {u.value for u in f.units}:
        raise ValueError(f"{f.name} has an invalid unit.")
    if m.scale and f.kind != "amount":
        raise ValueError(f"{f.name} cannot take an amount scale.")
    if m.modal_factors and m.unit != "instalment":
        raise ValueError(f"{f.name} needs instalment units for modal factors.")
    if (m.date_formats or m.century_pivot is not None) and f.kind != "date":
        raise ValueError(f"{f.name} cannot take a date format.")
    if f.kind == "identifier" and (
        m.number_format or m.constant is not None or m.blank != "reject"
    ):
        raise ValueError(f"{f.name} needs the original identifier column.")
    if f.kind not in ("code", "label"):
        if m.codes or m.exclude:
            raise ValueError(f"{f.name} cannot take a code table.")
        return
    targets = list(m.codes.values())
    if m.constant is not None:
        targets.append(m.constant)
    if m.blank != "reject":
        targets.append(m.blank)
    for value in targets:
        if f.name == "Currency" and not re.fullmatch("[A-Z]{3}", str(value)):
            raise ValueError("Currency must be a three-letter uppercase code.")
        if f.kind == "code":
            try:
                number = float(value)
            except ValueError:
                raise ValueError(f"{f.name} needs whole-number codes.") from None
            if not number.is_integer():
                raise ValueError(f"{f.name} needs whole-number codes.")
            value = int(number)
        if f.values and value not in f.values:
            raise ValueError(f"{f.name} needs an allowed contract value.")


class Mapping(_FileModel):
    """Store versioned decisions and the review record for one product's policy extract."""

    schema_name: Literal["avk.import-mapping/1"] = Field(default=SCHEMA, alias="schema")
    name: str
    product: str
    table: str | None = None
    version: int = Field(default=1, ge=1)
    previous: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")
    fields: dict[str, FieldMapping]
    unused: tuple[str, ...] = ()
    reader: SourceOptions = SourceOptions()
    source_columns: tuple[str, ...] = ()
    created: str = Field(default_factory=_now)
    confirmed_by: str | None = None
    confirmed_at: str | None = None
    note: str = ""

    @property
    def schema(self) -> str:  # type: ignore[override]  # Replaces BaseModel.schema().
        return self.schema_name

    @model_validator(mode="after")
    def check_contract(self) -> Self:
        contract = contract_for(self.product, self.table)
        allowed = {f.name: f for f in contract.fields}
        for name, m in self.fields.items():
            if name not in allowed:
                raise ValueError(f"Unknown policy field {name}. Check the product.")
            _check_field(allowed[name], m)
        missing = allowed.keys() - self.fields.keys()
        if missing:
            raise ValueError(f"Missing mapping for {sorted(missing)[0]}.")
        if self.reader.header_row < 1:
            raise ValueError("reader.header_row must be positive.")
        return self


def _validated(data: dict[str, Any], where: str) -> Mapping:
    try:
        return Mapping.model_validate(data)
    except ConfigError:
        raise InputError(f"{where} has an unsupported product. Check the mapping.") from None
    except ValidationError as exc:
        error = exc.errors(include_input=False)[0]
        if error["type"] == "value_error":  # the rules of this module, written for a person
            raise InputError(f"{where}: {error['msg'].removeprefix('Value error, ')}") from None
        location = ".".join(map(str, error["loc"][:3]))
        raise InputError(
            f"{where} {location} has {exc.error_count()} error(s). "
            f"{error['msg']} Check the mapping."
        ) from None


def _unused(columns: tuple[str, ...], fields: dict[str, FieldMapping]) -> tuple[str, ...]:
    used = {m.source for m in fields.values()}
    return tuple(c for c in columns if c not in used)


def answer(mapping: Mapping, field: str, **changes: Any) -> Mapping:
    """Change one decision and withdraw any earlier sign-off on the mapping."""
    if field not in mapping.fields:
        raise InputError(f"Unknown field {field}. Choose a field from the product.")
    old = mapping.fields[field]
    data = mapping.model_dump()
    values = data["fields"][field]
    if (
        changes.get("source", old.source) != old.source
        or changes.get("constant", old.constant) != old.constant
        or changes.get("absent")
    ):
        values = FieldMapping(
            match="person", reason="Chosen by the person mapping the book."
        ).model_dump()
    if changes.get("unit", old.unit) != "instalment":
        values["modal_factors"] = {}
    values.update(changes)
    data["fields"][field] = values
    data.update(confirmed_by=None, confirmed_at=None)
    updated = _validated(data, field)
    return updated.model_copy(update={"unused": _unused(updated.source_columns, updated.fields)})


def confirm(mapping: Mapping, by: str, questions: Sequence[object]) -> Mapping:
    """Confirm the mapping only. This does not approve the data, basis or results."""
    if questions:
        raise InputError(f"Answer the {len(questions)} open mapping question(s) first.")
    if not by.strip():
        raise InputError("Enter the name of the person confirming the mapping.")
    fields = {k: v.model_copy(update={"confirmed": True}) for k, v in mapping.fields.items()}
    return mapping.model_copy(
        update={"fields": fields, "confirmed_by": by.strip(), "confirmed_at": _now()}
    )


def mapping_digest(mapping: Mapping) -> str:
    """Hash conversion and selection rules, ignoring the wording of exclusions."""
    fields = {}
    for key, value in mapping.fields.items():
        rules = value.model_dump(exclude={"match", "reason", "confirmed", "exclude"})
        rules["exclude"] = sorted(value.exclude)
        fields[key] = rules
    data = {"product": mapping.product, "reader": mapping.model_dump()["reader"], "fields": fields}
    if mapping.table is not None:
        data["table"] = mapping.table
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def load_mapping(path: Path) -> Mapping:
    """Load an editable or confirmed mapping after checking its schema and field rules."""
    try:
        data = json.loads(path.read_bytes())
    except (OSError, ValueError) as exc:
        raise InputError(
            f"Cannot read {path}. Check the file and its JSON syntax "
            f"at line {getattr(exc, 'lineno', 1)}."
        ) from None
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise InputError(f"{path} needs schema {SCHEMA}. Check the file version.")
    return _validated(data, str(path))


def _folder(folder: Path, name: str) -> Path:
    slug = re.sub(r"[\W_]+", "-", name.casefold()).strip("-")
    if not slug:
        raise InputError("Give the mapping a name with letters or numbers before saving.")
    return folder / slug


def mapping_versions(folder: Path, name: str) -> tuple[Path, ...]:
    """List completed files in version order."""
    directory = _folder(folder, name)
    paths = (p for p in directory.glob("v*.json") if re.fullmatch(r"v[1-9]\d*\.json", p.name))
    return tuple(sorted(paths, key=lambda p: int(p.stem[1:])))


def _publish(path: Path, content: bytes) -> None:
    # replace_file can overwrite a concurrent writer. Publish only to a new name.
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(content)
            stream.close()
            if os.name == "nt":
                temporary.rename(path)
            else:
                os.link(temporary, path)
        finally:
            stream.close()
            temporary.unlink(missing_ok=True)


def save_mapping(mapping: Mapping, folder: Path) -> Path:
    """Append a version atomically unless the latest conversion rules already match."""
    directory = _folder(folder, mapping.name)
    digest = mapping_digest(mapping)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        while True:
            versions = mapping_versions(folder, mapping.name)
            previous = None
            version = 1
            if versions:
                latest = versions[-1]
                previous = mapping_digest(load_mapping(latest))
                if previous == digest:
                    return latest
                version = int(latest.stem[1:]) + 1
            updated = mapping.model_copy(update={"version": version, "previous": previous})
            path = directory / f"v{version}.json"
            content = (
                json.dumps(updated.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n"
            )
            try:
                _publish(path, content.encode())
                return path
            except FileExistsError:
                continue
    except OSError as exc:
        raise InputError(f"Cannot save a mapping in {directory}. Check folder access.") from exc
