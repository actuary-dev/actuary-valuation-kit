"""Standard participating one-way sensitivities on a selected policy."""

from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import polars as pl

from avk.inputs.registry import Location
from avk.outputs.names import output_name
from avk.products.participating.bindings import (
    BONUS_RATES_TABLE,
    BONUS_SCALES_TABLE,
    CODE,
    FUND_CURVES_TABLE,
    FUND_MIX_TABLE,
    POLICY_TABLE,
)
from avk.products.participating.validation import expected_return, keyed_frame
from avk.runs.check import CheckReport, check
from avk.runs.config import RunConfig
from avk.runs.par_calibration import select_policy
from avk.runs.registry import run
from avk.runtime.errors import InputError, OutputError


@dataclass(frozen=True)
class ParSensitivityResult:
    table: pl.DataFrame
    first_target_step: int | None
    prudence_breaches: int


def _equity_mix(mix: pl.DataFrame, target: float) -> pl.DataFrame:
    equity = mix["is_equity"] == 1
    weights = mix["weight"].to_numpy().copy()
    for mask, allocation in ((equity, target), (~equity, 1 - target)):
        if not mask.any() and allocation:
            raise InputError("Equity-weight sensitivity requires both equity and other fund assets")
        base = weights[mask].sum()
        if base:
            weights[mask] *= allocation / base
        elif mask.any():
            weights[mask] = allocation / int(mask.sum())
    return mix.with_columns(pl.Series("weight", weights))


def _build_cases(
    report: CheckReport, policy: dict[str, Any], scratch: Path
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    cases: list[dict[str, Any]] = []
    entries: list[dict[str, Any]] = []
    rates = report.inputs.read(BONUS_RATES_TABLE)
    scales = report.inputs.read(BONUS_SCALES_TABLE)
    mix_raw = report.inputs.read(FUND_MIX_TABLE)
    mix = keyed_frame(report.tables[FUND_MIX_TABLE])
    fund_curves = report.inputs.read(FUND_CURVES_TABLE)
    params = report.contexts["be"].params
    variant = (
        keyed_frame(report.tables["par_variants"])
        .filter(pl.col("variant_id") == policy["Variant_Id"])["key"]
        .item()
    )

    def add(
        group: str,
        movement: float,
        *,
        step: int | None = None,
        tables: dict[str, pl.DataFrame] | None = None,
        parameters: dict[str, float] | None = None,
        shock: str | None = None,
        valid: bool = True,
    ) -> None:
        name = "Base" if step == 0 else f"point_{len(entries) + 1}"
        entries.append(
            {
                "case": name,
                "sensitivity": group,
                "movement": movement,
                "bonus_step_bp": step,
                "status": "projected" if valid else "rate_out_of_range",
            }
        )
        if name == "Base" or not valid:
            return
        overrides: dict[str, Any] = {}
        if tables:
            overrides["Tables"] = {}
            for table, values in tables.items():
                path = scratch / f"{name}_{table}.csv"
                values.write_csv(path)
                overrides["Tables"][table] = str(path)
        if parameters:
            overrides["Parameters"] = {CODE: parameters}
        shocks = {shock: {"Multiplicative": 1 + movement}} if shock else {}
        cases.append({"Name": name, "Overrides": overrides, "Shocks": shocks})

    be_field = "rate_be_derived" if policy["B_bonus_mode"] == 1 else "rate_be"
    rate_rows = (pl.col("key") == variant) & pl.col("field").is_in([be_field, "rate_reserving"])
    for step in range(-200, 201, 25):
        change = step / 10_000
        moved = rates.with_columns(
            pl.when(rate_rows)
            .then(pl.col("value") + change)
            .otherwise(pl.col("value"))
            .alias("value")
        )
        values = moved.filter(rate_rows)["value"]
        be_trial = policy[f"B_{be_field}"] + change
        within_rule = (
            not policy["B_dynamic_bonus"]
            or policy["B_rule_rate_floor"] <= be_trial <= policy["B_rule_rate_cap"]
        )
        add(
            "bonus_rate",
            change,
            step=step,
            tables={BONUS_RATES_TABLE: moved},
            valid=bool((values >= 0).all() and (values < 1).all() and within_rule),
        )

    for factor in (0.5, 1.5):
        changed = scales.with_columns(
            pl.when(pl.col("key").cast(pl.Int64) == policy["Variant_Id"])
            .then(pl.col("value") * factor)
            .otherwise(pl.col("value"))
            .alias("value")
        )
        add(
            "terminal_bonus_scale",
            factor,
            tables={BONUS_SCALES_TABLE: changed},
            valid=bool((changed["value"] <= 1).all()),
        )

    def fund_tables(shifted: pl.DataFrame, field: str) -> dict[str, pl.DataFrame]:
        lookup = shifted.select("key", pl.col(field).alias("_shifted"))
        changed_mix = (
            mix_raw.join(lookup, on="key", how="left", maintain_order="left")
            .with_columns(
                pl.when(pl.col("field") == field)
                .then(pl.col("_shifted"))
                .otherwise(pl.col("value"))
                .alias("value")
            )
            .drop("_shifted")
        )
        net = expected_return(shifted) - params["investment_expense"]
        changed_curves = fund_curves.with_columns(
            pl.when(pl.col("field") == "par_fund_return")
            .then(net)
            .otherwise(pl.col("value"))
            .alias("value")
        )
        return {FUND_MIX_TABLE: changed_mix, FUND_CURVES_TABLE: changed_curves}

    for change in (-0.02, 0.02):
        shifted = mix.with_columns(pl.col("expected_return") + change)
        add("investment_return", change, tables=fund_tables(shifted, "expected_return"))
    for weight in (0.0, 0.4):
        add("equity_weight", weight, tables=fund_tables(_equity_mix(mix, weight), "weight"))
    valuation_rate = report.contexts["reserving"].params["valuation_rate"]
    for change in (-0.01, 0.01):
        add("valuation_rate", change, parameters={"valuation_rate": valuation_rate + change})
    for group, shock, size in (("mortality", "mortality", 0.1), ("discontinuance", "lapse", 0.25)):
        for change in (-size, size):
            add(group, change, shock=shock)
    for change in (-0.1, 0.1):
        add(
            "maintenance_expense",
            change,
            parameters={"maintenance_expense_pa": params["maintenance_expense_pa"] * (1 + change)},
        )
    for margin in (-0.30, -0.15, 0, 0.15, 0.30):
        add(
            "reserving_discontinuance_margin", margin, parameters={"reserving_margin_lapse": margin}
        )
    return cases, entries


def par_sensitivities(
    config: str | Path | RunConfig, *, policy: str | None = None, output: Path | None = None
) -> ParSensitivityResult:
    """Run the bonus grid and one-way cases using the standard Sensitivities runner."""
    report = check(config)
    selected = select_policy(report, policy).row(0, named=True)
    if (
        report.scenarios is None
        or report.scenarios.ids != ("deterministic",)
        or report.config.cases is not None
    ):
        raise InputError("Participating sensitivities require a deterministic base without Cases")
    assert report.config.inputs is not None
    number = str(selected["Policy_Number"])
    if (
        selected["Policy_Term_Months"] - selected["Duration_in_Months"]
        >= report.config.projection_term * 12
    ):
        raise InputError(f"{number}: sensitivities require projection through maturity")
    with TemporaryDirectory(prefix="avk-par-sensitivities-") as folder:
        scratch = Path(folder)
        policy_path = scratch / "policy.csv"
        report.inputs.read(POLICY_TABLE).filter(
            pl.col("Policy Number").cast(pl.String) == number
        ).write_csv(policy_path)
        cases, entries = _build_cases(report, selected, scratch)
        inputs = report.config.inputs.model_copy(
            update={
                "replace": {
                    **report.config.inputs.replace,
                    POLICY_TABLE: Location.model_validate({"Path": str(policy_path)}),
                }
            }
        )
        case_run = report.config.model_copy(
            update={
                "inputs": inputs,
                "run_type": "Sensitivities",
                "cases": cases,
                "output_seriatim_cf_flag": 0,
                "scope_digest": None,  # the pin covers the run file, not cases derived from it
            }
        )
        result = run(case_run, output=scratch / "results")
        amounts = dict.fromkeys(("reserve", "bel", "payout_ratio"))
        values = {
            path.name.removeprefix(f"{CODE}_").removesuffix("_seriatim_output.csv"): pl.read_csv(
                path
            )
            .select(pl.col(output_name(name)).alias(name) for name in amounts)
            .row(0, named=True)
            for path in result.files
            if path.name.endswith("_seriatim_output.csv")
        }
    table = pl.DataFrame(
        [
            {
                "Policy_Number": number,
                **entry,
                **values.get(entry["case"], amounts),
                "payout_target": selected["B_payout_target"],
            }
            for entry in entries
        ]
    )
    target = table.filter(pl.col("payout_ratio") >= pl.col("payout_target"))[
        "bonus_step_bp"
    ].drop_nulls()
    breaches = table.filter(pl.col("reserve") < pl.col("bel")).height
    if output is not None:
        try:
            table.write_csv(output)
        except OSError as exc:
            raise OutputError(
                f"Cannot write participating sensitivities to {output}: {exc}"
            ) from exc
    return ParSensitivityResult(table, target[0] if len(target) else None, breaches)
