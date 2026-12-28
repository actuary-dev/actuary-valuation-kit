"""Adapters from the projected books and upstream figures to the page calculations."""

from math import fsum

import polars as pl
import second_balance as second
import second_calculation
from projected import Projection
from test_best_estimate import _second_totals

PRODUCTS = ("TERM", "UNIT_LINKED", "PARTICIPATING")
KINDS = dict(zip(PRODUCTS, ("other", "unit_linked", "participating"), strict=True))
STEP_NAMES = (
    "expected_interest",
    "expected_cashflows",
    "change_of_curve",
    "new_policies",
    "experience_and_basis",
)
DEFAULT = 0.004


def items(path, table):
    return {
        (p, i): a
        for p, i, a in pl.read_csv(path.parent / path.stem / f"{table}.csv")
        .select("Product", "Item", "AMOUNT")
        .iter_rows()
    }


def reference_sheet(path, books, curve, assets, capital, other):
    kinds = dict.fromkeys(KINDS.values(), 0.0)
    units = recoverables = duration = 0.0
    for product, book_path in books.items():
        book = Projection(book_path, curve)
        gross, recoverable, weighted = _second_totals(
            {name: book.base[name] for name in book.flows.sources()}, book.rates
        )
        kinds[KINDS[product]] += gross
        units += float(book.base["unit_reserve"][:, 0].sum()) if product == "UNIT_LINKED" else 0
        recoverables += recoverable
        duration += weighted
    loss = second_calculation.default_adjustment(duration, DEFAULT)
    assert loss > 0
    asset_frame = pl.read_csv(assets)
    owned = {
        f"assets_{kind}": fsum(asset_frame.filter(pl.col("class") == kind)["market_value"])
        for kind in ("cash", "government_bond", "bond", "equity_type_1", "equity_type_2")
    }
    risk = items(path, "solvency_ii_capital")
    scr, mcr = (risk["All", f"{name}_capital_requirement"] for name in ("solvency", "minimum"))
    rm, dtl = capital
    dta, extras, owed, debt, shares, dividends = other
    total, liability, excess = second.balance(
        owned.values(), units, recoverables - loss, dta, extras, kinds.values(), rm, dtl, owed, debt
    )
    tier = second.tiers(excess, shares, dividends, dta, debt, scr, mcr)
    return {
        **owned,
        "assets_for_unit_linked": units,
        "reinsurance_recoverables": recoverables - loss,
        "net_deferred_tax_asset": dta,
        "other_assets": extras,
        "total_assets": total,
        **{f"best_estimate_{kind}": value for kind, value in kinds.items()},
        "risk_margin": rm,
        "net_deferred_tax_liability": dtl,
        "subordinated_debt": fsum(debt),
        "other_liabilities": owed,
        "total_liabilities": liability,
        "excess_of_assets": excess,
        "own_shares": -shares,
        "foreseeable_dividends": -dividends,
        "basic_own_funds": second.basic_own_funds(excess, debt, shares, dividends),
        **{name: tier[name] for name in ("tier_1", "scr_ratio", "mcr_ratio")},
        "tier_2_for_scr": tier["tier_2_scr"],
        "tier_3_for_scr": tier["tier_3_scr"],
        "tier_2_for_mcr": tier["tier_2_mcr"],
        "eligible_for_scr": tier["tier_1"] + tier["tier_2_scr"] + tier["tier_3_scr"],
        "eligible_for_mcr": tier["tier_1"] + tier["tier_2_mcr"],
        "solvency_capital_requirement": scr,
        "minimum_capital_requirement": mcr,
    }


def reference_movement(old, new, spots, changed, actual, sheets, compare, scale):
    all_steps = []
    for product in PRODUCTS:
        a, b = (
            Projection(books[product], spots) for books, spots in ((old, spots), (new, changed))
        )
        n0, n1 = a.net_without_units(a.base), b.net_without_units(b.base)
        i0 = a.rates
        expected = a.net_without_units(a.base, 12)
        joined = second.joined_rates(i0, b.rates, 12, a.months - 1)
        recurved = a.net_without_units(a.on_monthly_rates(joined), 12)
        steps = second.best_estimate_steps(
            fsum(n0.values()),
            fsum(expected.values()),
            fsum(recurved.values()),
            second.growth(i0, 12),
            fsum(n1[n] for n in n1.keys() - n0.keys()),
            fsum(n1[n] for n in n1.keys() & n0.keys()),
        )
        all_steps.append(steps)
        compare(
            {i: v for (p, i), v in actual.items() if p == product},
            dict(zip(STEP_NAMES, steps.values(), strict=True)),
            scale,
        )

    def amounts(s):
        return dict(
            own_funds=s["basic_own_funds"],
            units=s["assets_for_unit_linked"],
            assets=fsum(s[k] for k in s if k.startswith("assets_")),
            default_adjustment=-s["default_adjustment"],
            RM=s["risk_margin"],
            other=s["other_assets"],
        )

    return second.movement(
        *map(amounts, sheets), {k: fsum(s[k] for s in all_steps) for k in all_steps[0]}
    )
