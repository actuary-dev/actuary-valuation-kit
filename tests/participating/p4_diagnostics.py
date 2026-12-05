"""Oracle-backed IFRS 17 comparisons and supporting inputs."""

import numpy as np

from .parity_map import IFRS17_MAP

RA_COLUMNS = {"nf_requirement", "ra_charge", "risk_adjustment", "ra_unwind", "ra_release"}
RA_DEPENDENT = {
    "recognition_margin",
    "profitability_code",
    "opening_csm",
    "variable_fee_change",
    "csm_before_release",
    "csm_release",
    "csm",
    "opening_loss",
    "loss_component",
    "lrc",
    "insurance_revenue",
    "service_result",
    "finance_expense",
}


def ifrs17_comparisons(result, policy, basis, parameters, *, ratio):
    monthly = result.monthly["ifrs17"]
    capital = result.risk_capital["nonfinancial"]
    values = {name: np.asarray(monthly[column], dtype=float) for name, column in IFRS17_MAP.items()}
    values["i17_rf"] = np.asarray(result.monthly["cashflows_mc"]["monthly_rate"])
    values["ra_monthly_rate"] = np.full(
        len(values["i17_rf"]), (1 + basis.risk_unwind_rate) ** (1 / 12) - 1
    )
    discounted = values["i17_outgo"] * monthly["discount_factor"]
    values["i17_pv_outgo_from"] = np.cumsum(discounted[::-1])[::-1]
    values["i17_reinsurance"] = np.zeros_like(discounted)
    if ratio:
        driver = result.monthly["mcev"]["risk_driver"][1]
        values["nf_capital_t1"] = np.full(
            len(discounted),
            parameters.get("nf_capital_flat", 0.0)
            + parameters.get("nf_capital_ratio", 0.05) * driver,
        )
        for name in RA_DEPENDENT:
            values.pop(name, None)
        for name in RA_COLUMNS:
            values[name] = (
                values[name] / capital if capital > 0 else np.full(len(discounted), np.nan)
            )
    else:
        margin = -(values["i17_fcf"] + values["risk_adjustment"])
        values["nf_capital_t1"] = np.full(len(discounted), capital)
        values["recognition_margin"] = margin
        values["profitability_code"] = np.where(
            margin < 0, 0, np.where(margin >= 0.01 * policy.sum_assured, 1, 2)
        )
        values["profitability_code"][0] = {"onerous": 0, "low_risk": 1, "remainder": 2}[
            result.ifrs17["bucket"]
        ]
    classes = {
        "i17_rf": "rate",
        "ra_monthly_rate": "rate",
        "release_fraction": "rate",
        "profitability_code": "identifier",
    }
    return {(name, None): (value, classes.get(name, "value")) for name, value in values.items()}
