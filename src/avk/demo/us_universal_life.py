"""Invented US universal life policies and scenarios."""

from pathlib import Path

import numpy as np
import polars as pl

from avk.demo import universal_life as ul
from avk.demo import us_life as us
from avk.demo.common import (
    Locations,
    Put,
    Rows,
    channel_rows,
    issue_dates,
    own_tables,
    valuation_config,
)
from avk.products.universal_life.bindings import COI_RATES, SURRENDER_CHARGES
from avk.products.us_universal_life import bindings as b

CODE = b.CODE
HORIZON = us.WHOLE_LIFE_HORIZON
PARAMETERS = ul.PARAMETERS | {
    "maximum_premium_load": 0.10,
    "maximum_monthly_fee": 10.0,
    "guarantee_premium_load": 0.0,
    "guarantee_interest_rate": 0.0,
    "prudent_margin_guarantee_lapse": -0.2,
}


def basis(put: Put) -> None:
    us.shared_basis(put, last_issue_year=2026)

    def renamed(name: str, rows: Rows, fmt: str) -> None:
        if name not in (COI_RATES, SURRENDER_CHARGES):
            put(name.replace("_universal_life", "_us_universal_life"), rows, fmt)

    ul.universal_life_basis(renamed)
    for name, scale in ((b.COI, 1.25), (b.MAXIMUM, 2.0), (b.GUARANTEE, 0.55)):
        rate = us.class_rate(scale)
        # Nonsmokers qualify by a stated premium alone.
        put(
            name,
            [
                {
                    "age": age,
                    "field": field,
                    "value": 0.0
                    if name == b.GUARANTEE and field.endswith("nonsmoker")
                    else float(value),
                }
                for age in range(121)
                for (field, _), value in zip(us.CLASSES, rate(age), strict=True)
            ],
            "mortality",
        )
    # High in the first years, none from policy year 15.
    put(b.CHARGES, channel_rows(ul.YEARS, lambda y, c: max(0.0, 1 - y / 15)), "lapse")
    put(b.LAPSES, channel_rows(ul.YEARS, lambda y, c: 0.01 + 0.002 * c), "lapse")


def book(count: int, seed: int) -> pl.DataFrame:
    rows = ul.universal_life_book(count, seed)
    index = np.arange(count)
    elapsed = 1 + (index * 17 + 71) % 72
    _, starts = issue_dates(elapsed)
    premium = rows["Planned Premium"].to_numpy()
    whole = 121 - rows["Age at Policy Start"].to_numpy()
    balance = np.round(premium * (elapsed + 12) / 12)
    empty = index % 11 == 1
    return rows.with_columns(
        starts.alias("Policy Start Date"),
        us.CURRENCY,
        pl.Series("Smoking Status", np.where(index % 3 == 1, "S", "NS")),
        pl.Series("Policy Term (Years)", whole),
        pl.Series("Premium Payment Term", np.where(index % 5 == 0, 20, whole)),
        pl.Series("Guarantee Term (Years)", np.choose(index % 4, [6, 15, 30, whole])),
        pl.col("Face Amount") * 3,
        pl.Series("Guarantee Monthly Charge", premium / 24),
        pl.Series("Guarantee Account", np.where(index % 6 == 5, -balance, balance)),
        pl.Series("Account Value", np.where(empty, 0.0, np.round(0.3 * balance))),
        pl.Series("Premium Pattern", np.where(empty, 3, rows["Premium Pattern"].to_numpy())),
        pl.lit(0).alias("Grace Months Elapsed"),
    )


def generate(folder: Path, count: int, seed: int, locations: Locations, horizon: int) -> Path:
    tables = us.named_as_invented(own_tables(folder, locations, basis, CODE, PARAMETERS))
    book(count, seed).write_csv(folder / "policies.csv")
    config = valuation_config(folder, CODE, horizon, tables, **{b.POLICY_TABLE: "policies.csv"})
    # One year later so that some six-year guarantees have ended.
    config["Valuation_Date"] = "2026-12-31"
    return us.save_runs(folder, config, horizon)
