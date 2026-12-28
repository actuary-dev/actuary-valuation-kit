from math import fsum, isclose, prod


def balance(assets, units, recoverables, dta, other_assets, G, RM, dtl, other_liabilities, debt):
    # G already includes the units. Recoverables already allow for default.
    total_assets = fsum(assets) + units + recoverables + dta + other_assets
    total_liabilities = fsum(G) + RM + dtl + other_liabilities + fsum(debt)
    return total_assets, total_liabilities, total_assets - total_liabilities


def basic_own_funds(excess, debt, own_shares, dividends):
    return excess + fsum(debt) - own_shares - dividends


def tiers(excess, own_shares, dividends, dta, debt, SCR, MCR):
    U = excess - own_shares - dividends - dta
    R, T2, T3 = debt
    T3 += dta
    tier_1 = U + min(R, 0.25 * max(U, 0))
    tier_2_scr = min(T2, 0.5 * SCR)
    tier_3_scr = min(T3, 0.15 * SCR, 0.5 * SCR - tier_2_scr)
    tier_2_mcr = min(T2, 0.2 * MCR)
    return dict(
        U=U,
        R=R,
        T2=T2,
        T3=T3,
        tier_1=tier_1,
        tier_2_scr=tier_2_scr,
        tier_3_scr=tier_3_scr,
        tier_2_mcr=tier_2_mcr,
        scr_ratio=(tier_1 + tier_2_scr + tier_3_scr) / SCR,
        mcr_ratio=(tier_1 + tier_2_mcr) / MCR,
    )


def joined_rates(i0, i1, s, months):
    return [0.0] + [i0[t] if t <= s else i1[t - s] for t in range(1, months + 1)]


def growth(i0, s):
    return prod((1 + i0[t] for t in range(1, s + 1)), start=1.0)


def best_estimate_steps(N0, N0s, N0s_changed, a, N1_new, N1_known):
    # All five steps exclude units and the default adjustment.
    return dict(
        interest=-N0 * (a - 1),
        cashflows=-(N0s - N0 * a),
        curve=-(N0s_changed - N0s),
        new=-N1_new,
        experience=-(N1_known - N0s_changed),
    )


def movement(opening, closing, steps):
    def change(item):
        return closing[item] - opening[item]

    # The five steps together already explain opening N minus closing N.
    changes = [
        ("expected interest", steps["interest"]),
        ("expected cashflows", steps["cashflows"]),
        ("change of the curve", steps["curve"]),
        ("new policies", steps["new"]),
        ("experience and basis", steps["experience"]),
        ("default adjustment", -change("default_adjustment")),
        ("risk margin", -change("RM")),
        ("assets of the company", change("assets") - change("units")),
        ("everything else", change("other")),
    ]
    explained = fsum(amount for _, amount in changes)
    if not isclose(explained, change("own_funds"), rel_tol=1e-6):
        raise ValueError("Steps do not add up to the change in basic own funds")
    return [("opening", opening["own_funds"]), *changes, ("closing", closing["own_funds"])]
