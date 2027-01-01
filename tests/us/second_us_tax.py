"""Independent monthly section 7702 minimum death benefit for one policy account.

This calculation leaves out guideline premium limits, the seven-pay test, changes
after issue, guarantee accounts, lapses and reserves. It cannot establish tax
qualification. Check the rate and mortality basis for the policy before use.
"""

import numpy as np

_CORRIDOR_AGES = (40, 45, 50, 55, 60, 65, 70, 75, 90, 95)
_CORRIDOR_PCT = (250, 215, 185, 150, 130, 120, 115, 105, 105, 100)
_SCOPE = (
    "One policy account. Excludes guideline premium limits, the seven-pay test, "
    "changes after issue, guarantee accounts, lapses and reserves. "
    "This calculation cannot establish tax qualification."
)


def second_tax(inputs: dict) -> dict:
    """Project from the opening balance A, with face amount F.

    Supply issue_age and a nonempty monthly vector net_cash_flow (premium less
    fees, added before insurance). Monthly insurance rate c and monthly crediting
    rate j are scalars or vectors of the same length. Credit interest after
    insurance and floor the closing balance at zero. first_month is one-based
    and defaults to 1. cover is level (default) or increasing. method defaults
    to none. For cash_value_test, supply annual effective i and a vector q for
    one risk class, with contiguous ages starting at q_start_age.

    x, f, A, B, D and R are monthly arrays. A, B, D and R use the closing
    balance. Y is the balance after net cash flow and before insurance, and
    R_charge uses max(Y, 0). P and w are returned for the cash value test.
    """
    method = inputs.get("method", "none")
    cover = inputs.get("cover", "level")
    if cover not in ("level", "increasing"):
        raise ValueError("cover must be level or increasing")

    net_cash_flow = np.asarray(inputs["net_cash_flow"], dtype=float)
    if net_cash_flow.ndim != 1 or not net_cash_flow.size:
        raise ValueError("net_cash_flow must be a nonempty monthly vector")
    c = np.broadcast_to(np.asarray(inputs["c"], dtype=float), net_cash_flow.shape)
    j = np.broadcast_to(np.asarray(inputs["j"], dtype=float), net_cash_flow.shape)
    first_month = inputs.get("first_month", 1)
    issue_age = inputs["issue_age"]
    if not isinstance(first_month, (int, np.integer)) or first_month < 1:
        raise ValueError("first_month must be a positive integer")
    if not isinstance(issue_age, (int, np.integer)) or issue_age < 0:
        raise ValueError("issue_age must be a nonnegative integer")
    x = issue_age + (first_month - 1 + np.arange(net_cash_flow.size)) // 12
    F = float(inputs["F"])
    opening = float(inputs["A"])
    if not np.isfinite([F, opening]).all() or min(F, opening) < 0:
        raise ValueError("F and opening A must be finite and nonnegative")
    if not np.isfinite([net_cash_flow, c, j]).all() or (c < 0).any() or (j <= -1).any():
        raise ValueError("Use finite monthly inputs, c at least zero and j above -1")

    result = {"x": x, "scope": _SCOPE}
    if method == "none":
        f = np.ones(x.size)
    elif method == "corridor":
        f = np.interp(x, _CORRIDOR_AGES, _CORRIDOR_PCT) / 100
    elif method == "cash_value_test":
        i = float(inputs["i"])
        q = np.asarray(inputs["q"], dtype=float)
        q_start_age = inputs["q_start_age"]
        if not np.isfinite(i) or i <= -1:
            raise ValueError("i must be finite and above -1")
        if q.ndim != 1 or not q.size or not np.isfinite(q).all() or ((q < 0) | (q > 1)).any():
            raise ValueError("q must be a nonempty vector of annual probabilities")
        if not isinstance(q_start_age, (int, np.integer)) or q_start_age < 0:
            raise ValueError("q_start_age must be a nonnegative integer")
        w = min(100, q_start_age + q.size)
        if w < 95:
            raise ValueError("The mortality table must reach age 94")
        if x[0] < w and x[0] < q_start_age:
            raise ValueError("q must start at or before the first projected age below w")
        P_by_age = np.ones(w + 1)
        for age in range(w - 1, min(x[0], w) - 1, -1):
            mortality = q[age - q_start_age]
            P_by_age[age] = (mortality + (1 - mortality) * P_by_age[age + 1]) / (1 + i)
        P = P_by_age[np.minimum(x, w)]
        f = 1 / P
        result.update(P=P, w=w)
    else:
        raise ValueError("method must be none, corridor or cash_value_test")

    A = np.empty(x.size)
    Y = np.empty(x.size)
    R_charge = np.empty(x.size)
    insurance_charge = np.empty(x.size)
    for month, factor in enumerate(f):
        Y[month] = opening + net_cash_flow[month]
        account = max(Y[month], 0)
        base = F + account if cover == "increasing" else max(F, account)
        R_charge[month] = max(base, factor * account) - account
        insurance_charge[month] = c[month] * R_charge[month]
        opening = max((Y[month] - insurance_charge[month]) * (1 + j[month]), 0)
        A[month] = opening

    B = F + A if cover == "increasing" else np.maximum(F, A)
    D = np.maximum(B, f * A)
    result.update(
        f=f,
        Y=Y,
        R_charge=R_charge,
        insurance_charge=insurance_charge,
        A=A,
        B=B,
        D=D,
        R=D - A,
        TAX_FACTOR=f,
        TAX_BENEFIT_RAISED=D > B,
    )
    return result
