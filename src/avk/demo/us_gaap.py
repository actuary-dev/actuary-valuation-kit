"""Invented opening histories and interest rates for US GAAP."""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import polars as pl

from avk.demo.common import save
from avk.inputs.policies import dates
from avk.products.us_annuity.bindings import FIXED, INCOME
from avk.products.us_life.bindings import WHOLE_LIFE
from avk.products.us_universal_life.bindings import CODE as UL


def save_gaap(folder: Path, config: Mapping[str, Any]) -> None:
    code = config["Products_to_run"][0]
    frame = pl.read_csv(folder / "policies.csv")
    start = "Policy Start Date"
    year = dates(start, frame.schema[start]).dt.year().alias("Issue_Year")
    name = "invented_gaap_history.csv"
    if code in (FIXED, UL):
        account_settings: dict[str, Any] = {"Opening_Table": name}
        history = frame.group_by(year).agg((pl.len() * 75.0).alias("DAC")).sort("Issue_Year")
        if code == UL:
            account_settings["No_Lapse_Only"] = True
            history = history.with_columns(
                AccE=pl.lit(0.0), AccA=pl.col("DAC") * 10, Margin_Included=pl.lit(0)
            )
        history.with_columns(
            Product=pl.lit(code), Group=pl.lit("All"), Date=pl.lit(config["Valuation_Date"])
        ).write_csv(folder / name)
        save(folder, "us_gaap", config, Run_Type="USGAAP", US_GAAP=account_settings)
        return
    if code == INCOME:
        premium = pl.col("Single Premium")
        limited = pl.lit(True)
        units = pl.col("Monthly Income") * 24
    else:
        premium = pl.col("Premium Amount") * 2
        limited = (
            (pl.col("Premium Payment Term") < pl.col("Policy Term (Years)"))
            if code == WHOLE_LIFE
            else pl.lit(False)
        )
        units = pl.col("Sum Assured") * 24
    cents = (premium * 100).round().cast(pl.Int64)
    history = (
        frame.group_by(year)
        .agg(
            (cents.sum() / 100).alias("AccP"),
            (pl.when(limited).then(cents).otherwise(0).sum() / 100).alias("AccLP"),
            pl.when(limited).then(units).otherwise(0).sum().alias("AccU"),
            (pl.len() * 75.0).alias("DAC"),
        )
        .sort("Issue_Year")
        .with_columns(
            pl.lit(code).alias("Product"),
            pl.lit("All").alias("Group"),
            pl.lit(config["Valuation_Date"]).alias("Date"),
            (pl.col("AccP") * 0.1).alias("AccB"),
        )
    )
    history.write_csv(folder / name)
    settings = {
        "Opening_Table": name,
        "Locked_Rates": {str(y): 0.03 + 0.001 * (y % 5) for y in history["Issue_Year"]},
        "Current_Curve": [0.04 + 0.0001 * min(t, 20) for t in range(config["Projection_Term"])],
    }
    save(folder, "us_gaap", config, Run_Type="USGAAP", US_GAAP=settings)
