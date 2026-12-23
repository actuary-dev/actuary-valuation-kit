"""One small demo book valued twice: by the engine and by the independent calculators."""

import json
from calendar import monthrange
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl

from avk.demo.generate import generate
from avk.testing.parity import compare

from . import gmm, others, term

CODES = (
    "TERM",
    "CREDIT_LIFE",
    "ACCIDENTAL_DEATH_RIDER",
    "CRITICAL_ILLNESS_RIDER",
    "DISABILITY_RIDER",
)
CLOSING, OPENING = date(2026, 6, 30), date(2025, 12, 31)
YEARS = 31
MONTHS = 12 * YEARS
# Every premium frequency the demo tables know.
FREQUENCIES = (1, 12, 4, 2)


def month_number(when: date) -> int:
    return 12 * when.year + when.month - 1


def month_end(number: int) -> date:
    year, month = divmod(number, 12)
    return date(year, month + 1, monthrange(year, month + 1)[1])


@dataclass
class Valued:
    """One policy, projected from one date on one set of tables."""

    start: date
    values: gmm.Columns


class Book:
    def __init__(self, folder: Path, code: str, count: int = 12) -> None:
        self.folder, self.code = folder, code
        generate(folder, code, count, 209)
        self.basis = folder / "basis"
        rates = term.Tables(self.basis).rows("locked")
        self.locked = {
            (r["cohort"], 12 * int(r["month"][:4]) + int(r["month"][5:]) - 1): float(r["value"])
            for r in rates
        }
        if code != "CREDIT_LIFE":  # its premium is paid once
            for name in ("policies.csv", "opening_policies.csv", "closing_policies.csv"):
                self.vary_frequency(folder / name)
            # Its own test covers the premium share of the renewal expense.
            self.premium_share(lambda year: 0.0)

    def premium_share(self, rate: Callable[[int], float]) -> None:
        """The share of each premium spent on renewal, by policy year."""
        kind = "term" if self.code == "TERM" else "rider"
        path = self.basis / f"ifrs17_renewal_expenses_{kind}.csv"
        rows = pl.read_csv(path).to_dicts()
        for row in rows:
            if row["field"] == "of_prem":
                row["value"] = rate(int(row["index"]))
        pl.DataFrame(rows).write_csv(path)

    def vary_frequency(self, path: Path) -> None:
        number = pl.col("Policy Number").str.extract(r"(\d+)$").cast(pl.Int64)
        frequency = pl.lit(pl.Series(FREQUENCIES)).gather(number % len(FREQUENCIES))
        pl.read_csv(path).with_columns(frequency.alias("Premium Frequency")).write_csv(path)

    def config(self, name: str) -> dict[str, Any]:
        config: dict[str, Any] = json.loads((self.folder / f"{name}.json").read_text())
        return config

    def write(self, name: str, config: Mapping[str, Any]) -> Path:
        path = self.folder / f"{name}.json"
        path.write_text(json.dumps({**config, "Output_path": str(self.folder / "output" / name)}))
        return path

    def project(
        self,
        when: date,
        book: str = "policies.csv",
        basis: Path | None = None,
        shocks: term.Shocks | None = None,
        months: int = MONTHS,
    ) -> dict[str, Valued]:
        basis, path = basis or self.basis, self.folder / book
        if self.code == "TERM":
            tables = term.Tables(basis)
            return {
                p.number: Valued(p.start, term.project(p, tables, months, shocks))
                for p in term.Policy.read_all(path, when)
            }
        assert shocks is None, "write the shock into the tables"
        make: Any = others.loan if self.code == "CREDIT_LIFE" else others.rider
        return {
            number: Valued(start, make(policy, basis, self.code, months))
            for number, (start, policy) in others.read_book(self.code, path, when).items()
        }

    def locked_rates(self, cohort: str, first: int, months: int) -> list[float]:
        """The cohort's rates from calendar month `first`; the first one is not used."""
        return [self.locked[(cohort, first + t)] for t in range(months)]

    def forward(self, basis: Path | None = None) -> list[float]:
        tables = term.Tables(basis or self.basis)
        return term.curve(tables, "interest_rates", "reference_forward_rates", MONTHS)

    def newly_issued(self, when: date, months: int, book: str, basis: Path) -> dict[str, "Issued"]:
        """The policies of the period, each measured from the end of the month before it starts."""
        rows = self.project(when, book, basis)
        first = month_number(when) - months
        out = {}
        for issue in sorted({month_number(v.start) for v in rows.values()}):
            if not first < issue <= month_number(when):
                continue
            for number, v in self.project(month_end(issue - 1), book, basis).items():
                if month_number(v.start) == issue:
                    held = month_number(when) - issue + 1
                    out[number] = Issued(self, v, issue, held)
        return out


class Issued:
    """First recognition of one policy, carried with interest to the reporting date."""

    def __init__(self, book: Book, policy: Valued, issue: int, months: int) -> None:
        cohort = str(policy.start.year)
        rates = book.locked_rates(cohort, issue - 1, MONTHS)
        measured = gmm.measure(policy.values, rates, RA, RI_RA)
        later = gmm.measure(policy.values, rates, RA, RI_RA, months)
        self.fcf, self.bel, self.ra = measured.fcf, measured.bel, measured.ra
        self.balances = gmm.recognise(measured)
        self.interest = self.balances.times(gmm.grown(book.locked_rates(cohort, issue, months)) - 1)
        self.cover = gmm.cover_provided(policy.values, rates, months, left=False)
        self.released = gmm.outflows_released(policy.values, rates, months, (measured.ra, later.ra))
        self.profitability = "onerous" if self.fcf > 0 else "other"


RA, RI_RA = 0.08, -0.05  # the ratios of the demo run files


def agree(
    folder: Path, actual: pl.DataFrame, expected: pl.DataFrame, keys: Sequence[str], text: str = ""
) -> None:
    """The one tolerance policy of the project, applied to every column of `expected`."""
    order = [*keys]
    paths = []
    for name, frame in (("actual", actual), ("expected", expected)):
        paths.append(folder / f"{name}{text}.parquet")
        frame.select(expected.columns).sort(order).write_parquet(paths[-1])
    classes: Any = {
        name: "identifier"
        if name in keys
        else "decrement"
        if name.startswith("DECREMENTS_")
        else "value"
        for name in expected.columns
    }
    compare(paths[0], paths[1], classes=classes).assert_ok()
