"""The tabular results of a Solvency II valuation."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import polars as pl

from avk.model.measures.stress import Array
from avk.products.registry import made_from
from avk.runs.config import RunConfig
from avk.runs.solvency_ii_curve import Curve, discount_factors, yearly_forwards
from avk.runs.solvency_ii_paths import ON_PATHS, PathValues, standard_error
from avk.runs.solvency_ii_settings import RuleVersion

ALL = "All"

# What a figure of these products leaves out or counts elsewhere, written beside it.
TIME_VALUE = "without the time value of options and guarantees"
AS_LIFE = "health cover, counted with the life risks"
AS_HEALTH = "health business, in the health module"
REMARKS = {
    "UNIT_LINKED": TIME_VALUE,
    "UNIVERSAL_LIFE": TIME_VALUE,
    "PARTICIPATING": TIME_VALUE,
    "ACCIDENTAL_DEATH_RIDER": AS_LIFE,
    "CRITICAL_ILLNESS_RIDER": AS_LIFE,
    "DISABILITY_RIDER": AS_LIFE,
}


@dataclass
class Provision:
    """One product's amounts at the valuation date."""

    policies: int = 0
    gross: float = 0.0
    recoverable: float = 0.0  # before the reinsurer's default
    duration: float = 0.0
    adjustment: float = 0.0
    effect: float = 0.0  # of the volatility adjustment, on the net best estimate
    units: float = 0.0  # held for unit-linked policies, within the gross amount
    time_value: float = 0.0  # of guarantees, within the gross amount
    net_time_value: float = 0.0  # the same after reinsurance

    @property
    def net(self) -> float:
        return self.gross - self.recoverable + self.adjustment

    def items(self) -> dict[str, float]:
        return {
            "gross_best_estimate": self.gross,
            "recoverables_before_default": self.recoverable,
            "default_adjustment": -self.adjustment,
            "reinsurance_recoverables": self.recoverable - self.adjustment,
            "net_best_estimate": self.net,
            "effect_of_volatility_adjustment": self.effect,
        }

    def add(self, other: "Provision") -> None:
        for name, value in vars(other).items():
            setattr(self, name, getattr(self, name) + value)


def provision_table(
    config: RunConfig,
    version: RuleVersion,
    currency: str,
    provisions: Mapping[str, Provision],
    margin: float | None,
    shares: Mapping[str, float],
    samples: Mapping[str, PathValues] | None = None,
) -> pl.DataFrame:
    """One amount per product and item. Capital that the user supplies for the whole run gives one
    margin, in `All`, without `shares`."""
    total = Provision()
    for provision in provisions.values():
        total.add(provision)

    def items(provision: Provision, margin: float | None) -> dict[str, float]:
        if margin is None:
            return provision.items()
        return {
            **provision.items(),
            "risk_margin": margin,
            "technical_provisions": provision.gross + margin,
            "net_technical_provisions": provision.net + margin,
        }

    parts = {code: items(part, shares.get(code)) for code, part in provisions.items()}
    parts[ALL] = items(total, margin)
    if samples:
        paths = next(iter(samples.values())).factors
        totals = {code: s.gross for code, s in samples.items()}
        totals[ALL] = np.sum(list(totals.values()), axis=0)
        for code, amounts in parts.items():
            gross = totals.get(code, np.zeros(0))
            part = total if code == ALL else provisions[code]
            amounts["time_value_of_guarantees"] = part.time_value
            amounts["paths"] = float(len(gross))
            amounts["standard_error_of_time_value"] = paths.error(gross) if len(gross) else 0.0
    table = item_table(config, version, currency, parts)
    policies = {**{code: item.policies for code, item in provisions.items()}, ALL: total.policies}
    return table.insert_column(
        table.columns.index("Item"),
        table["Product"].replace_strict(policies, return_dtype=pl.Int64).alias("Policies"),
    )


def item_table(
    config: RunConfig,
    version: RuleVersion,
    currency: str,
    items: Mapping[str, Mapping[str, float]],
    *,
    sheet: bool = False,
) -> pl.DataFrame:
    """One amount for each product and item, with what it leaves out."""
    codes = sorted(config.products_to_run) if sheet else items
    remarks = {code: REMARKS.get(made_from(code), "") for code in codes}
    if config.solvency_ii and config.solvency_ii.guarantees:
        for code in codes:
            if made_from(code) in ON_PATHS:
                remarks[code] = ""
    asked = config.solvency_ii.capital if config.solvency_ii else None
    for code in asked.health.products if asked and asked.health else ():
        remarks[code] = AS_HEALTH
    named = {
        text: [c for c, own in remarks.items() if own == text]
        for text in (TIME_VALUE, AS_LIFE, AS_HEALTH)
    }
    remarks[ALL] = "; ".join(
        f"{', '.join(codes)}: {text}" for text, codes in named.items() if codes
    )
    rows: list[dict[str, Any]] = [
        {
            "Rule_Version": version,
            "Currency": currency,
            "As_Of": config.valuation_date.isoformat(),
            "Product": code,
            "Item": item,
            "Amount": amount,
            "Remark": remarks[code],
        }
        for code, amounts in items.items()
        for item, amount in amounts.items()
    ]
    return pl.DataFrame(rows)


def paths_table(
    config: RunConfig,
    version: RuleVersion,
    samples: Mapping[str, PathValues],
) -> pl.DataFrame:
    """The test of the paths, and the error of each capital change: for all products together from
    their sum on each path, because they share the paths."""
    assert config.solvency_ii
    currency = config.solvency_ii.currency
    rows: list[dict[str, Any]] = []

    paths = next(iter(samples.values())).factors

    def add(code: str, name: str, values: Array, year: int | None = None) -> None:
        rows.append(
            {
                "Rule_Version": version,
                "Currency": currency,
                "As_Of": config.valuation_date.isoformat(),
                "Product": code,
                "Item": name,
                "Maturity": year,
                "Paths": len(values),
                "Mean": float(values.mean() if year else paths.weights(len(values)) @ values),
                "Standard_Error": standard_error(values) if year else paths.error(values),
            }
        )

    for (name, year), ratios in paths.tests.items():
        add(ALL, name, ratios, year)
    for name in dict.fromkeys(n for sample in samples.values() for n in sample.losses):
        losses = {code: s.losses[name] for code, s in samples.items() if name in s.losses}
        for code, loss in losses.items():
            add(code, name, loss)
        add(ALL, name, np.sum(list(losses.values()), axis=0))
    return pl.DataFrame(rows)


def curve_table(config: RunConfig, curve: Curve) -> pl.DataFrame:
    """The rates the run used, one row for each year of the projection."""
    years = config.projection_term
    used = curve.best_estimate
    return pl.DataFrame(
        {
            "Curve": [curve.name] * years,
            "Maturity": np.arange(1, years + 1),
            "Basic_Rate": curve.basic[:years],
            "Volatility_Adjustment": [curve.adjustment] * years,
            "Best_Estimate_Rate": used[:years],
            "Forward_Rate": yearly_forwards(used)[:years],
            "Discount_Factor": discount_factors(used)[:years],
        }
    )
