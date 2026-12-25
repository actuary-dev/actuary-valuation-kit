"""Summarise columns without inferring an identifier, a locale or a century."""

import re
from dataclasses import dataclass
from datetime import date
from typing import cast

import polars as pl

from avk.onboarding.source import SourceTable

NUMBER_PATTERNS = {
    "plain": r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?",
    "comma_thousands": r"[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?",
    "indian": r"[+-]?(?:\d+|\d{1,2}(?:,\d{2})*,\d{3})(?:\.\d+)?",
    "decimal_comma": r"[+-]?(?:\d+|\d{1,3}(?:\.\d{3})+)(?:,\d+)?",
}
DATE_FORMATS = (
    "%d/%m/%Y",
    "%m/%d/%Y",
    "%d-%m-%Y",
    "%m-%d-%Y",
    "%Y-%m-%d",
    "%d.%m.%Y",
    "%d-%b-%Y",
    "%d %b %Y",
    "%d/%b/%Y",
    "%Y%m%d",
    "%d%m%Y",
    "%Y/%m/%d",
    "%d/%m/%y",
    "%m/%d/%y",
    "%d-%b-%y",
    "%d-%m-%y",
    "%d.%m.%y",
    "%d %b %y",
    "%d %B %Y",
    "%d-%B-%Y",
    "%B %d, %Y",
    "%b %d, %Y",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "excel_serial",
)


@dataclass(frozen=True)
class ColumnProfile:
    non_blank: int
    blank: int
    distinct: int
    values: dict[str, int]
    number_formats: tuple[str, ...]
    compatible_numbers: tuple[str, ...]
    date_formats: tuple[str, ...]
    leading_zeroes: int
    percent_signs: int
    currency_symbols: int
    all_distinct: bool
    number_min: float | None
    number_max: float | None
    date_min: date | None
    date_max: date | None
    numeric: bool
    temporal: bool
    bad_numbers: int
    first_bad_number: int | None
    bad_dates: int
    first_bad_date: int | None
    mixed_formats: tuple[str, ...]
    ambiguous_dates: int
    days_above_12: int
    zero_collisions: int
    duplicate_rows: int


def text_values(series: pl.Series) -> pl.Series:
    text = series.cast(pl.String).str.strip_chars()
    return text.set(text == "", None)


def _number(text: pl.Expr, fmt: str, numeric_cells: pl.Series | None = None) -> pl.Expr:
    stored = text
    valid = text.str.contains("^" + NUMBER_PATTERNS[fmt] + "$")
    if fmt == "decimal_comma":
        text = text.str.replace_all(".", "", literal=True).str.replace(",", ".", literal=True)
    elif fmt != "plain":
        text = text.str.replace_all(",", "", literal=True)
    value: pl.Expr = pl.when(valid).then(text.cast(pl.Float64, strict=False))
    if numeric_cells is not None:
        value = pl.when(numeric_cells).then(stored.cast(pl.Float64, strict=False)).otherwise(value)
    return pl.when(value.is_finite()).then(value)


def _date(text: pl.Expr, fmt: str, pivot: int | None) -> pl.Expr:
    if fmt == "excel_serial":
        serial = text.cast(pl.Int32, strict=False)
        # Excel counts a fictitious leap day in 1900.
        days = serial - (serial >= 60).cast(pl.Int32)
        return pl.when(serial.is_between(1, 109574)).then(
            pl.lit(date(1899, 12, 31)) + pl.duration(days=days)
        )
    # Chrono accepts short years even for %Y. Keep the two year widths separate.
    pattern = (
        re.escape(fmt)
        .replace("%Y", r"\d{4}")
        .replace("%y", r"\d{2}")
        .replace("%b", "[a-zA-Z]{3}")
        .replace("%B", "[a-zA-Z]{4,9}")
    )
    digits = r"\d{2}" if fmt in ("%Y%m%d", "%d%m%Y") else r"\d{1,2}"
    pattern = re.sub("%[dmHMS]", lambda _: digits, pattern)
    text = pl.when(text.str.contains("^" + pattern + "$")).then(text)
    if "%y" in fmt:
        # A provisional leap century tests the shape only. No default pivot is saved.
        year = text.str.slice(-2).cast(pl.Int32, strict=False)
        start = 2000 if pivot is None else pivot
        full = start + (year - start) % 100
        text = text.str.replace(r"\d{2}$", "") + full.cast(pl.String)
        fmt = fmt.replace("%y", "%Y")
    if "%H" in fmt:
        return text.str.to_datetime(fmt, strict=False).cast(pl.Date)
    return text.str.to_date(fmt, strict=False)


def parsed_dates(
    text: pl.Series, formats: tuple[str, ...], pivot: int | None = None
) -> pl.DataFrame:
    """Parse the alternatives independently so a first success cannot hide a conflict."""
    return (
        text.rename("value")
        .to_frame()
        .select(_date(pl.col("value"), fmt, pivot).alias(fmt) for fmt in formats)
    )


def date_conflicts(parsed: pl.DataFrame) -> int:
    return int(
        parsed.select((pl.min_horizontal(pl.all()) != pl.max_horizontal(pl.all())).sum()).item()
    )


def _invalid(text: pl.Series, parsed: pl.DataFrame, rows: pl.Series) -> tuple[int, int | None]:
    bad = text.is_not_null() & parsed.select(pl.all_horizontal(pl.all().is_null())).to_series()
    return int(bad.sum()), int(rows[bad.arg_max() or 0]) if bad.any() else None


def _profile(
    series: pl.Series, rows: pl.Series, numeric_cells: pl.Series | None = None
) -> ColumnProfile:
    text = text_values(series)
    present = text.drop_nulls()
    n = len(present)
    distinct = present.n_unique()
    values = {}
    if 0 < distinct <= 50:
        counts = present.rename("value").value_counts().sort("value")
        values = dict(zip(counts["value"].to_list(), counts["count"].to_list(), strict=True))
    numeric = series.dtype.is_numeric()
    temporal = series.dtype in (pl.Date, pl.Datetime)
    clean = text.str.replace(r"^\p{Sc}\s*", "").str.replace(r"\s*%$", "")
    if numeric:
        raw = series.cast(pl.Float64)
        numbers = raw.set(~raw.is_finite(), None).rename("plain").to_frame()
    else:
        numbers = (
            clean.rename("value")
            .to_frame()
            .select(
                _number(pl.col("value"), fmt, numeric_cells).alias(fmt) for fmt in NUMBER_PATTERNS
            )
        )
    bad_numbers, first_number = _invalid(text, numbers, rows)
    fits = [fmt for fmt in numbers.columns if n and numbers[fmt].count() == n]
    compatible = tuple(fits)
    if "plain" in fits:
        fits = [
            x
            for x in fits
            if x == "plain" or (x == "decimal_comma" and (numbers[x] != numbers["plain"]).any())
        ]
    elif "comma_thousands" in fits and "indian" in fits:
        fits.remove("indian")
    low = high = None
    if len(fits) == 1:
        low, high = numbers[fits[0]].min(), numbers[fits[0]].max()
    formats: tuple[str, ...] = ()
    mixed: tuple[str, ...] = ()
    conflicts = days = bad_dates = 0
    first_date = None
    earliest = latest = None
    if temporal:
        dates = series.cast(pl.Date)
        earliest, latest = dates.min(), dates.max()
    elif n:
        parsed = parsed_dates(text, DATE_FORMATS)
        bad_dates, first_date = _invalid(text, parsed, rows)
        formats = tuple(c for c in parsed.columns if parsed[c].count() == n)
        candidates = formats or tuple(c for c in parsed.columns if parsed[c].count())
        if candidates:
            choices = parsed.select(candidates)
            # Prefer a format required by some row over a redundant partial alternative.
            if not formats and not bad_dates:
                for c in candidates:
                    covered = choices[c].is_not_null()
                    if any(
                        choices[d].count() > choices[c].count()
                        and not (covered & choices[d].is_null()).any()
                        for d in choices.columns
                    ):
                        choices = choices.drop(c)
            conflicts = date_conflicts(choices)
            if not formats and not bad_dates and not conflicts:
                mixed = tuple(choices.columns)
            if not conflicts and not bad_dates and not any("%y" in f for f in choices.columns):
                dates = choices.select(pl.coalesce(pl.all())).to_series()
                earliest, latest = dates.min(), dates.max()
                days = int((dates.dt.day() > 12).sum())
    keys = present.unique()
    stripped = keys.str.replace(r"^0+([0-9]+)$", "$1")
    return ColumnProfile(
        n,
        len(text) - n,
        distinct,
        values,
        tuple(fits),
        compatible,
        formats,
        int(present.str.contains(r"^0[0-9]").sum()),
        int(present.str.contains("%").sum()),
        int(present.str.contains(r"\p{Sc}").sum()),
        n == distinct,
        cast(float | None, low),
        cast(float | None, high),
        cast(date | None, earliest),
        cast(date | None, latest),
        numeric,
        temporal,
        bad_numbers,
        first_number,
        bad_dates,
        first_date,
        mixed,
        conflicts,
        days,
        int(stripped.is_duplicated().sum()),
        int(present.is_duplicated().sum()),
    )


def profile(source: SourceTable) -> dict[str, ColumnProfile]:
    """Profile nonblank cells by label, retaining counts for small vocabularies only."""
    return {
        c: _profile(source.frame[c], source.row_numbers, source.numeric_mask(c))
        for c in source.columns
    }
