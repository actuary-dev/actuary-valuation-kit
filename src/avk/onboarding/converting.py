"""Apply stated policy mapping rules and retain the source rows behind each decision."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date

import polars as pl

from avk.onboarding.contracts import PolicyContract, PolicyField, _registry
from avk.onboarding.mapping import FieldMapping, Mapping
from avk.onboarding.profiling import _number, parsed_dates, text_values
from avk.onboarding.source import Finding, SourceTable
from avk.runtime.errors import InputError

SCALE = {"1": 1.0, "thousand": 1000.0, "lakh": 100000.0, "million": 1000000.0, "crore": 10000000.0}


@dataclass(frozen=True)
class Exclusion:
    """Count the source rows selected by a stated exclusion."""

    field: str
    code: str
    reason: str
    rows: int


@dataclass(frozen=True)
class Rejection:
    """Count one failed rule and locate its first occurrence in the extract."""

    rule: str
    field: str
    rows: int
    first_row: int


@dataclass(frozen=True)
class Conversion:
    """A typed book and the source rows and checks that account for it."""

    frame: pl.DataFrame
    rejected: pl.DataFrame
    excluded: pl.DataFrame
    findings: tuple[Finding, ...]
    rejections: tuple[Rejection, ...]
    exclusions: tuple[Exclusion, ...]
    accepted_mask: pl.Series
    excluded_mask: pl.Series
    amounts: dict[str, Amount]


@dataclass(frozen=True)
class Amount:
    """Keep original amounts, values after stated fills, and the factor for each row."""

    source: pl.Series
    effective: pl.Series
    factor: pl.Series
    modal: pl.Series | None = None


def _raw(source: SourceTable, m: FieldMapping) -> pl.Series:
    if m.source is not None:
        return source.frame[m.source].rename("value")
    return pl.repeat(m.constant, source.frame.height, eager=True).rename("value")


def require_formula_values(source: SourceTable, mapping: Mapping, table: str) -> None:
    mapped = {field.source for field in mapping.fields.values()}
    for finding in source.findings:
        if finding.rule == "uncalculated-formula" and finding.field in mapped:
            raise InputError(f"Table {table}, {finding.message} {finding.remedy}")


def identifier_collision(original: pl.Series, trimmed: pl.Series) -> bool:
    pairs = pl.DataFrame({"original": original, "trimmed": trimmed}).drop_nulls("trimmed").unique()
    return pairs["trimmed"].is_duplicated().any()


def _number_values(
    raw: pl.Series, m: FieldMapping, numeric_cells: pl.Series | None = None
) -> pl.Series:
    if raw.dtype.is_numeric():
        numeric = raw.cast(pl.Float64)
        return numeric.set(~numeric.is_finite(), None)
    text = pl.col("value").cast(pl.String).str.strip_chars()
    if m.unit == "percent":
        text = text.str.replace(r"\s*%$", "")
    return (
        raw.to_frame().select(_number(text, m.number_format or "plain", numeric_cells)).to_series()
    )


def _audit(source: SourceTable, mask: pl.Series, messages: pl.Series) -> pl.DataFrame:
    labels = list(source.columns)
    added = []
    for label in ("Source row", "Reasons"):
        while label in labels:
            label += " (import)"
        labels.append(label)
        added.append(label)
    return pl.concat(
        [
            source.row_numbers.rename(added[0]).to_frame(),
            messages.rename(added[1]).to_frame(),
            source.frame,
        ],
        how="horizontal",
        strict=True,
    ).filter(mask)


def _messages(parts: list[pl.Series], size: int) -> pl.Series:
    if not parts:
        return pl.repeat("", size, eager=True)
    columns = [part.rename(str(i)) for i, part in enumerate(parts)]
    return (
        pl.DataFrame(columns)
        .select(pl.concat_str(pl.all(), separator="; ", ignore_nulls=True))
        .to_series()
    )


def _reason(mask: pl.Series, message: str) -> pl.Series:
    return (
        mask.rename("mask")
        .to_frame()
        .select(pl.when(pl.col("mask")).then(pl.lit(message)))
        .to_series()
    )


def _domain(product: str, field: PolicyField, value: pl.Series) -> pl.Series:
    if field.own:  # the check of the book says what the product allows
        return pl.repeat(False, len(value), dtype=pl.Boolean, eager=True)
    if field.name == "Guarantee Account":
        return pl.repeat(False, len(value), dtype=pl.Boolean, eager=True)
    positive = field.name in (
        "Policy Term (Years)",
        "Deferral Period (Years)",
        "Face Amount",
        "Loan Amount",
    )
    if field.name == "Monthly Income":
        positive = product == "IMMEDIATE_ANNUITY"
    if field.name == "Premium Payment Term":
        positive = product not in ("UNIVERSAL_LIFE", "DEFERRED_ANNUITY")
    if positive:
        return value <= 0
    if (
        field.kind in ("years", "months", "count", "amount", "quantity")
        or field.name == "Premium Pattern"
    ):
        return value < 0
    if field.name == "Distribution Channel" and product in (
        "UNIVERSAL_LIFE",
        "US_UNIVERSAL_LIFE",
        "DEFERRED_ANNUITY",
    ):
        return value < 0
    if field.kind == "code" and product == "CREDIT_LIFE":
        return value < 0
    if field.name == "Interest Rate":
        return value < 0
    if field.name == "Guaranteed Crediting Rate":
        return value <= -1
    if field.name == "Minimum Credited Rate":
        return value <= -0.5
    return pl.repeat(False, len(value), eager=True)


def withhold(
    source: SourceTable,
    conversion: Conversion,
    mask: pl.Series,
    field: str,
    reason: str,
    *,
    reject: bool,
) -> Conversion:
    """Take further accepted rows out of a conversion, because of a row in another table."""
    mask = mask & conversion.accepted_mask
    if not mask.any():
        return conversion
    count, first = int(mask.sum()), int(source.row_numbers[mask.arg_max() or 0])
    audit = _audit(source, mask, _reason(mask, f"{field}: {reason}"))
    held = conversion.rejected if reject else conversion.excluded
    rows = pl.concat([held, audit]).sort(audit.columns[0])
    accepted = conversion.accepted_mask & ~mask
    changed = replace(
        conversion,
        frame=conversion.frame.filter(~mask.filter(conversion.accepted_mask)),
        accepted_mask=accepted,
    )
    if reject:
        entry = Rejection(reason, field, count, first)
        return replace(changed, rejected=rows, rejections=(*conversion.rejections, entry))
    return replace(
        changed,
        excluded=rows,
        exclusions=(*conversion.exclusions, Exclusion(field, "", reason, count)),
        excluded_mask=conversion.excluded_mask | mask,
    )


def convert(
    source: SourceTable,
    mapping: Mapping,
    contract: PolicyContract,
    valuation_date: date,
    leave_out: tuple[pl.Series, str, str] | None = None,
    *,
    book_keys: pl.Series | None = None,
) -> Conversion:
    """Separate excluded and rejected rows, and convert the remainder in source order.
    `leave_out` marks rows to exclude before any check, with their field and reason."""
    require_formula_values(source, mapping, contract.policy_table)
    size = source.frame.height
    raw = {
        f.name: _raw(source, mapping.fields[f.name])
        for f in contract.fields
        if mapping.fields[f.name].source in source.columns
        or mapping.fields[f.name].constant is not None
    }
    text = {name: text_values(values) for name, values in raw.items()}
    excluded = pl.repeat(False, size, eager=True)
    rejected = excluded.clone()
    exclusions: list[Exclusion] = []
    rejections: list[Rejection] = []
    excluded_reasons: list[pl.Series] = []
    rejected_reasons: list[pl.Series] = []
    findings = [f for f in source.findings if f.rule != "uncalculated-formula"]

    def reject(rule: str, field: str, mask: pl.Series) -> None:
        nonlocal rejected
        mask = mask.fill_null(False) & ~excluded
        if mask.any():
            rejected |= mask
            rejections.append(
                Rejection(
                    rule, field, int(mask.sum()), int(source.row_numbers[mask.arg_max() or 0])
                )
            )
            rejected_reasons.append(_reason(mask, f"{field}: {rule}"))

    def note(rule: str, field: str, mask: pl.Series, message: str, *, review: bool) -> None:
        mask = mask.fill_null(False)
        if mask.any():
            count = int(mask.sum())
            first = int(source.row_numbers[mask.arg_max() or 0])
            findings.append(
                Finding(
                    rule,
                    "review" if review else "info",
                    f"{field}: {message} in {count} row(s), first at {first}.",
                    field=field,
                    rows=count,
                    first_row=first,
                )
            )

    if leave_out is not None and leave_out[0].any():
        mask, name, reason = leave_out
        excluded |= mask
        exclusions.append(Exclusion(name, "", reason, int(mask.sum())))
        excluded_reasons.append(_reason(mask, f"{name}: {reason}"))
    for name, cells in text.items():
        for code, reason in mapping.fields[name].exclude.items():
            mask = (cells == code).fill_null(False)
            if mask.any():
                excluded |= mask
                exclusions.append(Exclusion(name, code, reason, int(mask.sum())))
                excluded_reasons.append(_reason(mask, f"{name}: {reason}"))

    values: dict[str, pl.Series] = {}
    amounts: dict[str, Amount] = {}
    # Premiums depend on the converted frequency, regardless of the contract's output order.
    for f in sorted(contract.fields, key=lambda f: f.name != "Premium Frequency"):
        name = f.name
        m = mapping.fields[name]
        if name not in raw:
            if f.nullable and not f.own:  # a declared column that is absent stays out
                values[name] = pl.repeat(None, size, dtype=pl.Date, eager=True).rename(name)
            continue
        cells = text[name]
        missing = cells.is_null()
        if f.kind == "identifier":
            original = raw[name].cast(pl.String)
            if book_keys is not None and book_keys.name == name:
                value = book_keys
                note(
                    "identifier whitespace retained",
                    name,
                    (value != cells) & ~excluded,
                    f"retained outer whitespace to distinguish policy numbers in the book "
                    f"(table {contract.policy_table})",
                    review=False,
                )
            elif identifier_collision(original.filter(~excluded), cells.filter(~excluded)):
                value = original.set(missing, None)
            else:
                value = cells
            note(
                "identifier whitespace",
                name,
                (original != value) & ~excluded,
                "trimmed outer whitespace",
                review=False,
            )
            if not f.repeats:
                kept = value.filter(~excluded)
                duplicate = kept.filter(kept.is_not_null() & kept.is_duplicated()).unique()
                reject("identifier repeated", name, value.is_in(duplicate.implode()))
            reject("identifier missing", name, missing)
            values[name] = value.rename(name)
            continue

        if m.blank != "reject":
            cells = cells.fill_null(str(m.blank))
            note("stated fill", name, missing & ~excluded, "used the stated fill", review=True)
        if not f.nullable:
            reject("value missing", name, cells.is_null())

        if f.kind == "date":
            if raw[name].dtype in (pl.Date, pl.Datetime) and m.blank == "reject":
                value = raw[name].cast(pl.Date)
            elif m.date_formats or m.source is None or raw[name].dtype in (pl.Date, pl.Datetime):
                choices = parsed_dates(cells, m.date_formats or ("%Y-%m-%d",), m.century_pivot)
                reject(
                    "ambiguous date",
                    name,
                    choices.select(
                        pl.min_horizontal(pl.all()) != pl.max_horizontal(pl.all())
                    ).to_series(),
                )
                value = choices.select(pl.coalesce(pl.all())).to_series()
            else:
                value = pl.repeat(None, size, dtype=pl.Date, eager=True)
            reject("unreadable date", name, cells.is_not_null() & value.is_null())
        elif f.kind == "text":
            value = cells
            note(
                "text whitespace",
                name,
                (raw[name].cast(pl.String) != cells) & ~excluded,
                "trimmed outer whitespace",
                review=False,
            )
        elif f.kind in ("code", "label"):
            dtype = pl.Int64 if f.kind == "code" else pl.String
            if m.source is None:
                value = raw[name].cast(pl.String)
            else:
                codes = {key: str(v) for key, v in m.codes.items()}
                value = text[name].replace_strict(codes, default=None, return_dtype=pl.String)
                if m.blank != "reject":
                    value = value.set(missing, str(m.blank))
            if dtype == pl.Int64:
                numeric = value.cast(pl.Float64, strict=False)
                reject("not a whole number", name, numeric != numeric.floor())
                value = value.cast(pl.Int64, strict=False).fill_null(
                    numeric.set(numeric != numeric.floor(), None).cast(pl.Int64, strict=False)
                )
            reject("code has no mapping", name, cells.is_not_null() & value.is_null())
            if f.kind == "code":
                reject(
                    "negative or zero value",
                    name,
                    _domain(contract.made_from or contract.product, f, value),
                )
        else:
            original = _number_values(raw[name], m, source.numeric_mask(m.source))
            value = original
            if m.blank != "reject":
                fill = _number_values(pl.Series("value", [str(m.blank)]), m).item()
                value = value.set(missing, fill)
            reject("unreadable number", name, cells.is_not_null() & value.is_null())
            if f.kind in ("amount", "quantity"):
                scale = SCALE[m.scale or "1"]
                factor = pl.repeat(scale, size, eager=True)
                modal = None
                if m.unit == "instalment":
                    mode = values.get("Premium Frequency")
                    if mode is None:
                        raise InputError(f"{name} needs a mapped Premium Frequency.")
                    modal = mode.cast(pl.String).replace_strict(
                        m.modal_factors, default=None, return_dtype=pl.Float64
                    )
                    if (mode.is_not_null() & modal.is_null() & ~excluded).any():
                        raise InputError(f"{name} needs a stated modal factor for each frequency.")
                    factor = scale / modal
                amounts[name] = Amount(original, value, factor, modal)
                value = value * scale
                if modal is not None:
                    value = value / modal
                reject("unreadable converted amount", name, ~value.is_finite())
            if f.kind == "rate" and m.unit == "percent":
                value = value / 100.0
            if f.kind == "years" and m.unit == "months":
                reject("months do not make whole years", name, (value % 12) != 0)
                value = value / 12
            elif f.kind == "months" and m.unit == "years":
                value = value * 12
            elif m.unit == "next_birthday":
                value = value - 1
            elif m.unit == "nearest_birthday":
                note(
                    "nearest birthday",
                    name,
                    value.is_not_null() & ~excluded,
                    "kept age nearest birthday for review",
                    review=True,
                )
            reject(
                "negative or zero value",
                name,
                _domain(contract.made_from or contract.product, f, value),
            )
            if f.whole:
                whole = value == value.floor()
                reject("not a whole number", name, ~whole)
                integral = value.set(~whole, None).cast(pl.Int64, strict=False)
                reject("whole number outside supported range", name, whole & integral.is_null())
                value = integral
        values[name] = value.rename(name)

    frame = pl.DataFrame([values[f.name] for f in contract.fields if f.name in values])
    terms = (
        "Premium Payment Term",
        "Deferral Period (Years)"
        if (contract.made_from or contract.product) == "DEFERRED_ANNUITY"
        else "Policy Term (Years)",
    )
    if all(name in values for name in terms):
        reject("payment term exceeds policy term", terms[0], frame[terms[0]] > frame[terms[1]])
    validator = _registry().for_code(contract.product).validator()
    try:
        maturity = None if contract.companion else validator.maturity_rule
    except NotImplementedError:
        maturity = None
    if maturity and maturity.start_column in values and maturity.term_column in values:
        reject(
            "matured before valuation date",
            maturity.start_column,
            frame.select(maturity.expired(frame, valuation_date)).to_series(),
        )
    accepted = ~(excluded | rejected)
    return Conversion(
        frame.filter(accepted) if frame.width else frame,
        _audit(source, rejected, _messages(rejected_reasons, size)),
        _audit(source, excluded, _messages(excluded_reasons, size)),
        tuple(findings),
        tuple(rejections),
        tuple(exclusions),
        accepted,
        excluded,
        amounts,
    )
