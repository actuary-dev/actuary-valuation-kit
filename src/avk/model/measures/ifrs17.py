"""Float64 IFRS measurement and recognition; policy/month arrays only, no definition layer."""

import numpy as np

from avk.model.measures.reductions import Array, pv


def measurement(
    grid: dict[str, Array], current: Array, locked: Array, ratio: float, ri_ratio: float
) -> dict[str, Array]:
    premium, claim = grid["premiums"], grid["claims"]
    acquisition, maintenance = grid["acquisition"], grid["maintenance"]
    ri_premium, recovery = grid["ri_premiums"], grid["ri_recoveries"]
    expenses = acquisition + maintenance
    result = {
        "premiums": premium,
        "claims": claim,
        "acquisition": acquisition,
        "maintenance": maintenance,
        "claim_expense": grid["claim_expense"],
        "coverage_units": grid["coverage"],
        "ri_premiums": ri_premium,
        "ri_recoveries": recovery,
        "fulfilment_cashflow": claim + expenses + grid["claim_expense"] - premium,
        "ri_cashflow": ri_premium - recovery,
    }
    for basis, rates in (("current", current), ("locked", locked)):
        claims = pv(grid.get("risk_outflows", claim), rates)
        recoveries = pv(recovery, rates)
        result[f"bel_{basis}"] = pv(claim + grid["claim_expense"], rates) + pv(
            expenses - premium, rates, start=True
        )
        result[f"ra_{basis}"] = ratio * claims
        result[f"ri_bel_{basis}"] = pv(ri_premium - recovery, rates)
        result[f"ri_ra_{basis}"] = ri_ratio * recoveries
    result.update(
        {
            # The loop above ended on the locked rates.
            "pv_claims": pv(claim, locked) if "risk_outflows" in grid else claims,
            "pv_premiums": pv(premium, locked, start=True),
            "pv_acquisition": pv(acquisition, locked, start=True),
            "pv_maintenance": pv(maintenance, locked, start=True),
            "pv_recoveries": recoveries,
            "pv_coverage_units": pv(grid["coverage"], locked),
        }
    )
    if "claims_start" in grid:
        claims_start = grid["claims_start"]
        result["claims_start"] = claims_start
        result["fulfilment_cashflow"] = result["fulfilment_cashflow"] + claims_start
        result["bel_current"] = result["bel_current"] + pv(claims_start, current, start=True)
        locked_start = pv(claims_start, locked, start=True)
        result["bel_locked"] = result["bel_locked"] + locked_start
        result["pv_claims"] = result["pv_claims"] + locked_start
    if "fcf_end" in grid:
        result["fulfilment_cashflow"] = grid["fcf_end"]
        result["bel_current"] = pv(grid["fcf_end"], current)
        result["bel_locked"] = pv(grid["fcf_end"], locked)
    if "risk_adjustment" in grid:
        result["ra_current"] = grid["risk_adjustment"]
        result["ra_locked"] = grid["risk_adjustment"]
    if "csm_accretion_rate" in grid:
        result["csm_accretion_rate"] = grid["csm_accretion_rate"]
    if "underlying_items" in grid:
        result["underlying_items"] = grid["underlying_items"]
        result["entity_share"] = pv(grid["charges_start"], current, start=True) + pv(
            grid["charges_end"], current
        )
        result["variable_fee"] = (
            grid["underlying_items"] - result["bel_current"] - result["ra_current"]
        )
    return result


def recognition(
    bel: Array,
    ra: Array,
    ri_bel: Array,
    ri_ra: Array,
    claims: Array,
    recoveries: Array,
    growth: Array,
) -> dict[str, Array]:
    fcf = bel + ra
    loss = np.maximum(fcf, 0.0)
    # No claims means no loss recovery; the proportion is bounded to actual expected cover.
    fraction = np.divide(recoveries, claims, out=np.zeros_like(claims), where=claims > 0)
    recovery = loss * np.clip(fraction, 0.0, 1.0)
    csm = np.maximum(-fcf, 0.0)
    # IFRS 17 65(d)/66A: loss-recovery income adjusts signed-cost held CSM.
    ri_csm = ri_bel + ri_ra + recovery
    return {
        "recognition_bel": bel,
        "recognition_ra": ra,
        "recognition_fcf": fcf,
        "csm_at_recognition": csm,
        "loss_component": loss,
        "csm_interest": csm * (growth - 1.0),
        "ri_csm_at_recognition": ri_csm,
        "loss_recovery_component": recovery,
        "ri_csm_interest": ri_csm * (growth - 1.0),
    }
