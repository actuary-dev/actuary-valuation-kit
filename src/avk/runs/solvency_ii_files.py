"""Read published annual Solvency II spot curves."""

import csv
import posixpath
import re
import zlib
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

import numpy as np
import numpy.typing as npt

from avk.runs.solvency_ii_settings import RuleVersion
from avk.runtime.errors import InputError
from avk.runtime.progress import fingerprint

_ZIP_ERRORS = (OSError, BadZipFile, ET.ParseError, RuntimeError, EOFError, zlib.error)
_READ_ERRORS = _ZIP_ERRORS + (LookupError, ValueError, StopIteration, csv.Error, OverflowError)
_LIMIT = 100 * 1024**2
_CLASSIC = ("RFR_spot_no_VA", "RFR_spot_with_VA")
_SHOCKS = "Shocks"
type Row = dict[str, str]
type Rows = dict[int, Row]
type Rates = npt.NDArray[np.float64]


@dataclass(frozen=True)
class PublishedCurve:
    name: str
    rates: Rates
    adjusted: Rates | None = None
    adjustment: float | None = None
    liquid_forward: float | None = None
    liquid_forward_adjusted: float | None = None
    smoothing_point: int | None = None
    ultimate_forward: float | None = None
    as_of: date | None = None
    # The basic curve in the two interest scenarios of the standard formula, and the rule
    # version whose scenarios they are. A CSV holds those of the run.
    up: Rates | None = None
    down: Rates | None = None
    stressed_for: RuleVersion | None = None


def _rates(rows: list[Row], maturity: str, key: str) -> Rates:
    values = []
    for year, row in enumerate(rows, 1):
        if row.get(maturity, "").removesuffix(".0") != str(year):
            raise InputError(f"Expected maturity {year}. Supply consecutive years starting at 1.")
        try:
            rate = float(row.get(key, ""))
            if not -1 < rate < np.inf:
                raise ValueError
        except ValueError:
            raise InputError(f"Use a finite rate > -1 at maturity {year} ({key}).") from None
        values.append(rate)
    if not values:
        raise InputError("Supply at least one rate starting at maturity 1.")
    return np.array(values, dtype=np.float64)


def _csv(path: Path) -> PublishedCurve:
    fields = ["maturity", "rate"]
    adjusted, up, down = extra = ["rate_with_adjustment", "rate_up", "rate_down"]
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        header = next(reader, [])
        given = set(header[2:])
        if (
            header[:2] != fields
            or len(given) != len(header) - 2
            or not given <= set(extra)
            or (up in given) != (down in given)
        ):
            raise InputError(
                "Use maturity,rate and optionally rate_with_adjustment, and rate_up with "
                "rate_down, as headers."
            )
        rows = [dict(zip(header, row, strict=True)) for row in reader if row]
    curves = {name: _rates(rows, "maturity", name) for name in header[1:]}
    return PublishedCurve(
        "rate", curves["rate"], curves.get(adjusted), up=curves.get(up), down=curves.get(down)
    )


def _scenarios(basic: Rates, shocks: Rows) -> tuple[Rates, Rates]:
    """The two scenarios before 2027 (Delegated Regulation 166 and 167) from the shares that
    EIOPA's workbook lists by maturity, rounded as EIOPA rounds. Its own stressed sheets are
    formulas, and the file can hold stale results for them."""
    listed = {row["B"].removesuffix(".0"): row for row in shocks.values() if "B" in row}
    fall, rise = (
        np.array([float(listed[str(year)][column]) for year in range(1, len(basic) + 1)])
        for column in ("D", "E")
    )
    size = np.abs(basic)
    up = _five_places(basic + np.maximum(0.01, rise * size))
    return up, _five_places(np.where(basic < 0, basic, basic - fall * size))


def _five_places(rates: Rates) -> Rates:
    """Rounded as a spreadsheet rounds, a half away from zero."""
    rounded: Rates = np.sign(rates) * np.floor(np.abs(rates) * 1e5 + 0.5 + 1e-9) / 1e5
    return rounded


def _xml(book: ZipFile, part: str) -> ET.Element:
    if book.getinfo(part).file_size > _LIMIT:
        raise InputError(f"{part} exceeds 100 MB. Supply a smaller workbook.")
    with book.open(part) as stream:
        return ET.parse(stream).getroot()


def _strings(node: ET.Element) -> str:
    return "".join(t.text or "" for t in node.findall(".//{*}t")).strip()


def _rows(book: ZipFile, part: str, strings: list[str], dates: set[str] | None = None) -> Rows:
    rows: Rows = {}
    for cell in _xml(book, part).iterfind(".//{*}sheetData/{*}row/{*}c"):
        ref = cell.attrib["r"]
        col = ref.rstrip("0123456789")
        kind = cell.get("t")
        value = (cell.findtext("{*}v") or "").strip()
        if kind == "s":
            value = strings[int(value)]
        elif kind == "inlineStr":
            value = _strings(cell)
        elif dates and cell.get("s", "") in dates and re.fullmatch(r"\d{5}(?:\.\d+)?", value):
            value = (date(1899, 12, 30) + timedelta(days=float(value))).isoformat()
        if value:
            rows.setdefault(int(ref[len(col) :]), {})[col] = value
    return rows


def _column(header: Row, wanted: str, codes: Row | None = None) -> str:
    wanted = wanted.casefold()
    for key, name in header.items():
        code = codes.get(key, "").split("_")[0] if codes else None
        if name.casefold() == wanted or (code and code.casefold() == wanted):
            return key
    choices = ", ".join(list(header.values())[:10])
    raise InputError(f"Unknown column {wanted!r}. Choose from {choices}.")


def _block(rows: Rows, label: str, wanted: str) -> tuple[int, str, str]:
    for number, row in rows.items():
        for key, value in row.items():
            if value == label:
                names = {k: v for k, v in row.items() if (len(k), k) > (len(key), key)}
                return number, key, _column(names, wanted)
    raise InputError(f"Restore the {label} header and currency codes.")


def _sheet(rows: Rows, classic: bool, wanted: str) -> PublishedCurve:
    if classic:
        names = {k: v for k, v in rows[2].items() if k not in ("A", "B")}
        key = _column(names, wanted, rows[3])
        top, field, currency = 3, "B", key
        start, label = 3, "B"
    else:
        top, field, currency = _block(rows, "Parameter", wanted)
        start, label, key = _block(rows, "Maturity", wanted)
    params = {}
    data = []
    for i, row in rows.items():
        if i > top and (classic or i < start) and field in row and currency in row:
            params[row[field]] = row[currency]
        if i > start and re.fullmatch(r"[+-]?\d+(?:\.\d+)?", row.get(label, "")):
            data.append(row)
    rates = _rates(data, label, key)
    va = params.get("VA" if classic else "VA*")
    adjustment = float(va) / (10000 if classic else 1) if va else None
    if not classic:
        return PublishedCurve(
            rows[start][key], rates, adjustment=adjustment, liquid_forward=float(params["LLFR"])
        )
    _, day, month, year, *_ = rows[3][key].split("_")
    point, ufr = int(float(params["LLP"])), float(params["UFR"]) / 100
    stamp = date(int(year), int(month), int(day))
    return PublishedCurve(
        names[key],
        rates,
        adjustment=adjustment,
        smoothing_point=point,
        ultimate_forward=ufr,
        as_of=stamp,
    )


def _overview(book: ZipFile, part: str, strings: list[str]) -> date | None:
    formats = {"14", "15", "16", "17", "22"}
    styles: set[str] = set()
    if "xl/styles.xml" in book.namelist():
        root = _xml(book, "xl/styles.xml")
        for fmt in root.findall("{*}numFmts/{*}numFmt"):
            if re.search("y.*d|d.*y", fmt.attrib["formatCode"], re.I):
                formats.add(fmt.attrib["numFmtId"])
        for idx, xf in enumerate(root.findall("{*}cellXfs/{*}xf")):
            if xf.get("numFmtId") in formats:
                styles.add(str(idx))
    for i, row in _rows(book, part, strings, styles).items():
        for value in row.values():
            if i <= 10 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                try:
                    return date.fromisoformat(value)
                except ValueError:
                    continue
    return None


def read_curve(
    path: Path, column: str | None = None, *, currency: str = "EUR", phasing_in: bool = False
) -> PublishedCurve:
    sheet = "workbook"
    try:
        fingerprint(path)
        if path.suffix.lower() == ".csv":
            sheet = "CSV"
            if column is not None or phasing_in:
                raise InputError("Omit column and phasing_in for CSV files.")
            return _csv(path)
        if path.suffix.lower() != ".xlsx":
            raise InputError("Supply an .xlsx or .csv file.")
        with ZipFile(path) as book:
            rels = _xml(book, "xl/_rels/workbook.xml.rels")
            targets = {}
            for rel in rels:
                target = posixpath.join("/xl", rel.attrib["Target"])
                targets[rel.attrib["Id"]] = posixpath.normpath(target).lstrip("/")
            workbook = _xml(book, "xl/workbook.xml")
            sheets = {
                s.attrib["name"]: targets[next(v for k, v in s.items() if k.endswith("}id"))]
                for s in workbook.findall(".//{*}sheet")
            }
            strings: list[str] = []
            if "xl/sharedStrings.xml" in book.namelist():
                strings = [_strings(s) for s in _xml(book, "xl/sharedStrings.xml")]
            classic = any(s in sheets for s in _CLASSIC)
            if classic and phasing_in:
                raise InputError("Omit phasing_in for RFR_spot_no_VA workbooks.")
            prefix = "Phasing-In_" if phasing_in else "No Phasing-In_"
            pair = _CLASSIC if classic else (prefix + "Basic RFR", prefix + "RFR with VA")
            if column is None:
                if classic and currency != "EUR":
                    raise InputError("Give the Column: this workbook has one for each country.")
                column = "Euro" if classic else currency
            curves = []
            for sheet in pair:
                if sheet not in sheets:
                    raise InputError("Missing sheet. Supply the complete monthly workbook.")
                rows = _rows(book, sheets[sheet], strings)
                curves.append(_sheet(rows, classic, column))
            basic, adjusted = curves
            up = down = None
            if classic and _SHOCKS in sheets:
                sheet = _SHOCKS
                up, down = _scenarios(basic.rates, _rows(book, sheets[sheet], strings))
            elif not classic:
                stressed = []
                for sheet in (prefix + "IRR Up", prefix + "IRR Down"):
                    if sheet in sheets:
                        rows = _rows(book, sheets[sheet], strings)
                        stressed.append(_sheet(rows, classic, column).rates)
                up, down = stressed if len(stressed) == 2 else (None, None)
            if adjusted.adjustment is None:
                raise InputError("Supply the published VA on the adjusted sheet.")
            if basic.rates.size != adjusted.rates.size:
                raise InputError("Supply the same maturities on both sheets.")
            as_of = basic.as_of
            if not classic and "Overview" in sheets:
                sheet = "Overview"
                as_of = _overview(book, sheets[sheet], strings)
            return replace(
                basic,
                adjusted=adjusted.rates,
                adjustment=adjusted.adjustment,
                liquid_forward_adjusted=adjusted.liquid_forward,
                as_of=as_of,
                up=up,
                down=down,
                stressed_for="before_2027" if classic else "from_2027",
            )
    except InputError as exc:
        raise InputError(f"{path.name}, {sheet}: {exc}") from exc
    except _READ_ERRORS as exc:
        raise InputError(f"{path.name}, {sheet}: cannot read file. Supply a fresh copy.") from exc
