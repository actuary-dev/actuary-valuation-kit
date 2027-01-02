"""Independent one-group calculation from docs/us-gaap.md."""

import numpy as np


def second(inputs: dict) -> dict:
    """Return the closing row and, with Opening_Folder, the movement rows.

    Pass the group key, Date (ISO), Policies (policy rows), Actuals (dated rows),
    Projection_Term, Locked_Rates and Current_Curve. Scope every row to the one
    group. Opening_Table is one row. Opening_Folder supplies the earlier closing
    row and policy rows under their CSV names. Give Opening_Date if the group has
    no earlier row and more than one month has elapsed. The inputs are in memory.

    Rates by age or year are mappings indexed by that age or year, with rows
    indexed by risk class, sex, channel or level period as in the equations.
    Use the documented numeric sex and risk codes, a Boolean Smoking Status,
    Advance/Arrears and Alive/Beneficiary. Pass the renewal claim rate from
    the named expense table and the three issue rate bands in page order.
    """
    key = {name: inputs[name] for name in ("Product", "Issue_Year", "Group")}
    product = key["Product"]
    if product not in ("US_TERM", "US_WHOLE_LIFE", "US_INCOME_ANNUITY"):
        raise ValueError("Choose term, whole life or an income annuity.")
    income = product == "US_INCOME_ANNUITY"
    whole = product == "US_WHOLE_LIFE"
    issue_year = key["Issue_Year"]
    rates = inputs["Locked_Rates"]
    locked_rate = rates[str(issue_year)] if str(issue_year) in rates else rates[issue_year]
    if not np.isfinite(locked_rate) or locked_rate <= -1:
        raise ValueError("The locked rate must be finite and greater than -1.")
    g = (1 + locked_rate) ** (1 / 12)
    date = np.datetime64(inputs["Date"], "M")
    folder = inputs.get("Opening_Folder")
    opening = inputs.get("Opening_Table") if folder is None else folder.get("us_gaap_closing.csv")
    opening_date = (
        np.datetime64(opening["Date"], "M")
        if opening is not None
        else np.datetime64(inputs.get("Opening_Date", date - np.timedelta64(1, "M")), "M")
    )
    D = int((date - opening_date).astype(int))
    if D < 0:
        raise ValueError("Opening must be on or before the valuation date.")
    if opening is not None and opening.get("Locked_Rate", locked_rate) != locked_rate:
        raise ValueError("The opening and issue-year locked rates must agree.")
    if opening is not None:
        has_carried = "L0" in opening
        has_history = "AccB" in opening and "AccP" in opening
        mixed = has_carried and ("AccB" in opening or "AccP" in opening)
        if has_carried == has_history or mixed:
            raise ValueError("Give AccB and AccP, or give L0.")
    opening = opening or {}

    policies = inputs["Policies"]
    issue_months = [np.datetime64(row["Policy Start Date"], "M") for row in policies]
    cohort_year = np.datetime64(str(issue_year), "Y")
    if any(issue.astype("datetime64[Y]") != cohort_year for issue in issue_months):
        raise ValueError("Use one issue year for each group.")
    durations = [1 + int((date - issue).astype(int)) for issue in issue_months]
    existing = [row for row, duration in zip(policies, durations, strict=True) if duration > D]
    if existing and not opening:
        raise ValueError("Existing business needs an opening row.")
    if any(duration < 1 for duration in durations):
        raise ValueError("A closing policy cannot start after valuation.")
    previous = [] if folder is None else folder.get(f"{product}_us_gaap_policies.csv", [])
    if folder is not None and len(previous) != opening.get("Policies", 0):
        raise ValueError("Give the earlier saved policies for the movement.")
    limited_group = whole and (
        any(row["Premium Payment Term"] < 121 - row["Age at Policy Start"] for row in policies)
        or any(row["Premium_Payment_Term"] < row["Policy_Term"] for row in previous)
        or opening.get("AccLP", 0) != 0
        or opening.get("AccU", 0) != 0
        or any("Limited_Premiums" in row or "Limited_Units" in row for row in inputs["Actuals"])
    )
    if opening and limited_group and "L0" not in opening:
        if "AccLP" not in opening or "AccU" not in opening:
            raise ValueError("Give both opening accumulators for limited payments.")

    # Axes are New, elapsed month, and X, A, B, U, Y, V_start, V_end, Deferrable.
    actual = np.zeros((2, D, 8))
    seen = set()
    new_indices = [D - duration for duration in durations if duration <= D]
    for row in inputs["Actuals"]:
        month = np.datetime64(row["Date"], "M")
        i = int((month - opening_date).astype(int)) - 1
        flag = row.get("New", int(not opening))
        if flag not in (0, 1) or not 0 <= i < D or (flag, i) in seen:
            raise ValueError("Give one actual row per elapsed month and New flag.")
        new = int(flag)
        if new == 0 and not opening:
            raise ValueError("Existing business needs an opening row.")
        seen.add((new, i))
        X, A, B, U = (row[name] for name in ("Premiums", "Advance", "Benefits", "Units"))
        Y, V_start, V_end = 0, 0, 0
        if income:
            Y, V_start, V_end = X, A, B
        elif limited_group:
            Y, V_start = row["Limited_Premiums"], row["Limited_Units"]
        actual[new, i] = X, A, B, U, Y, V_start, V_end, row.get("Deferrable", 0)
    if opening and opening.get("Policies", 1) and any((0, i) not in seen for i in range(D)):
        raise ValueError("Give every existing-business month, including zero months.")
    new_indices.extend(i for new, i in seen if new)
    if new_indices and any((1, i) not in seen for i in range(min(new_indices), D)):
        raise ValueError("Give every new-business month from the first sale.")

    spots = np.asarray(inputs["Current_Curve"], dtype=float)
    months = np.arange(12 * inputs["Projection_Term"])
    if not len(months) or spots.shape != (inputs["Projection_Term"],):
        raise ValueError("Give one current annual spot per projection year.")
    if np.any(~np.isfinite(spots) | (spots <= -1)):
        raise ValueError("Current spot rates must be finite and greater than -1.")
    locked = g ** (-months)
    log_spots = -np.arange(1, len(spots) + 1) * np.log1p(spots)
    current = np.exp(np.interp(months, 12 * np.arange(len(spots) + 1), np.r_[0, log_spots]))

    acc_b = -opening["L0"] if "L0" in opening else opening.get("AccB", 0)
    acc_p = 0 if "L0" in opening else opening.get("AccP", 0)
    acc_lp = opening.get("AccLP", acc_p if income else 0)
    acc_u = opening.get("AccU", max(0, acc_b) if income else 0)
    opening_dac = opening.get("DAC", 0)

    stages = [(policies, actual.sum(axis=0), False, opening_dac)]
    if folder is not None or new_indices:
        stages.append((existing, actual[0], False, opening_dac))
    if new_indices:
        issued = [row for row, duration in zip(policies, durations, strict=True) if duration <= D]
        stages.append((issued, actual[1], False, 0))
    if folder is not None:
        stages.append((previous, actual[0, :0], True, opening_dac))
    values = []
    for rows, elapsed, earlier, initial_dac in stages:
        future = np.zeros((len(months), 7))
        for row in rows:
            if earlier:
                duration = row["Duration_in_Months"]
                entry_age = row["Age_at_Entry"]
                risk = row["Gender_Code"] if income else row["Risk_Class"]
            else:
                issue = np.datetime64(row["Policy Start Date"], "M")
                duration = 1 + int((date - issue).astype(int))
                entry_age = row["Age at Policy Start"]
                risk = row["Gender"] if income else row["Gender"] + 2 * row["Smoking Status"]

            N = 1.0
            if income:
                amount = row["Monthly_Income" if earlier else "Monthly Income"]
                G = row["Guarantee_Months" if earlier else "Guarantee Period (Months)"]
                advance = row["Payment_Advance"] if earlier else row["Payment Timing"] == "Advance"
                N = float(row["Annuitant_Alive"] if earlier else row["Annuitant Status"] == "Alive")
                C = 1 - N
                terminal = 12 * (inputs["annuity_terminal_age"] - entry_age)
                q = inputs["annuitant_mortality"]
                d = inputs["future_mortality_improvement"]
                for t in range(1, len(months)):
                    M = duration + t
                    age = entry_age + (M - 1) // 12
                    annual_q = min(1, q[min(age, max(q))][risk] * (1 - d) ** ((t - 1) // 12))
                    deaths = N * (1 - (1 - annual_q) ** (1 / 12))
                    exit_count = (N - deaths) * (M == terminal)
                    A = amount * (N + C * (M <= G)) if advance else 0
                    B = amount * (N - deaths + (C + deaths) * (M <= G)) if not advance else 0
                    future[t] += (0, A, B, A + B, 0, A, B)
                    C = (C + deaths + exit_count) * (M < G)
                    N = max(0, N - deaths - exit_count)
                if N or (C and duration + len(months) - 1 < G):
                    raise ValueError("Extend the projection to the last income payment.")
                continue

            S = row["Sum_Assured" if earlier else "Sum Assured"]
            H = row["Premium_Amount" if earlier else "Premium Amount"]
            f = row["Premium_Frequency" if earlier else "Premium Frequency"]
            channel = row["Distribution_Channel" if earlier else "Distribution Channel"]
            r = row.get("Mortality_Rating" if earlier else "Mortality Rating", 1)
            modal = inputs["premium_frequency_factors"][f]
            if whole:
                T = 121 - entry_age
                h = row["Premium_Payment_Term" if earlier else "Premium Payment Term"]
            else:
                T = row["Policy_Term" if earlier else "Policy Term (Years)"]
                h = T
            limited = whole and h < T
            if whole:
                Z = np.zeros(T + 1)
                mortality = inputs["us_valuation_mortality"]
                last_age = max(mortality)
                Q = np.array(
                    [
                        min(1, mortality[min(age, last_age)][risk] * r)
                        for age in range(entry_age, entry_age + T)
                    ]
                )
                if earlier:
                    j, J = row["Cash_Value_Interest"], row["Adjusted_Premium"]
                else:
                    band = int(T > 10) + int(T > 20)
                    statutory = inputs["us_valuation_rates"][issue_year][band]
                    quarter_point = 0.0025
                    j = max(
                        np.floor(statutory * (1.25 / quarter_point) + 0.5) * quarter_point,
                        inputs["cash_value_interest_floor"],
                    )
                    a = np.r_[1, np.cumprod((1 - Q) / (1 + j))]
                    W = S * (a[:-1] @ Q / (1 + j) + a[T])
                    b = a[:h].sum()
                    J = (W + 0.01 * S + 1.25 * min(W / b, 0.04 * S)) / b
                Z[T] = S
                for k in range(T, 0, -1):
                    Z[k - 1] = (S * Q[k - 1] + (1 - Q[k - 1]) * Z[k]) / (1 + j) - J * (k <= h)
                c = inputs["expenses_us_whole_life"]
                w = inputs["surrender_rates_us_whole_life"]
            else:
                n = row["Level_Period" if earlier else "Level Period (Years)"]
                fee = row.get("Policy_Fee" if earlier else "Policy Fee", 0)
                c = inputs["expenses_us_term"]
                w = inputs["lapse_rates_us_term"]
            q = inputs["us_mortality"]
            for t in range(1, min(len(months), 12 * T - duration + 1)):
                M = duration + t
                k = 1 + (M - 1) // 12
                age = entry_age + k - 1
                premium, F, E = H, 1, 0
                if not whole and k > n:
                    selection = inputs["level_end_mortality_us_term"]
                    renewal = inputs["renewal_premiums_us_term"]
                    F = selection[min(k - n, max(selection))][n]
                    premium = renewal[min(age, max(renewal))][risk] * S / 1000 + fee
                if not whole and k >= n and M % 12 == 0:
                    extra = inputs["level_end_lapses_us_term"]
                    E = extra[min(k - n + 1, max(extra))][n]
                X = N * modal * premium if M <= 12 * h and (M - 1) * f % 12 == 0 else 0
                U = S * N
                deaths = N * (1 - (1 - min(1, q[min(age, max(q))][risk] * r * F)) ** (1 / 12))
                lapse = w[min(k, max(w))][channel]
                if whole and M > 12 * h and not inputs["lapses_after_payment_term"]:
                    lapse = 0
                exits = 0
                if M * f % 12 == 0 and M < 12 * T:
                    exits = (N - deaths) * (1 - (1 - lapse) ** (1 / f) * (1 - E))
                maturities = (N - deaths - exits) * (M == 12 * T)
                CV = 0
                if whole:
                    fraction = (M - 12 * (k - 1)) / 12
                    CV = (1 - fraction) * max(0, Z[k - 1]) + fraction * max(0, Z[k])
                B = S * (deaths + maturities * whole) * (1 + c) + exits * CV
                future[t] += (X, 0, B, U, X * limited, U * limited, 0)
                N = max(0, N - deaths - exits - maturities)
            if N and duration + len(months) - 1 < 12 * T:
                raise ValueError("Extend the projection to the last month of life cover.")

        AccB, AccP, AccLP, AccU = acc_b, acc_p, acc_lp, acc_u
        for X, A, B, _, Y, V_start, V_end, _ in elapsed:
            AccB = (AccB + A) * g + B
            AccP = (AccP + X) * g
            AccLP = (AccLP + Y) * g
            AccU = (AccU + V_start) * g + V_end

        X, A, B, U, Y, V_start, V_end = future[1:].T
        PVP_Locked = X @ locked[:-1]
        PVB_Locked = A @ locked[:-1] + B @ locked[1:]
        PVP_Current = X @ current[:-1]
        PVB_Current = A @ current[:-1] + B @ current[1:]
        denominator = AccP + PVP_Locked
        p = min(1, (AccB + PVB_Locked) / denominator) if denominator else 1
        if p < 0:
            raise ValueError("Reconcile L0 with the premium and benefit history.")
        LFPB_Locked = max(0, PVB_Locked - p * PVP_Locked)
        LFPB_Current = max(0, PVB_Current - p * PVP_Current)
        PVLP = Y @ locked[:-1]
        PVU = V_start @ locked[:-1] + V_end @ locked[1:]
        denominator = AccU + PVU
        z = (1 - p) * (AccLP + PVLP) / denominator if denominator else 0
        DPL = max(0, (1 - p) * AccLP - z * AccU) if PVU else 0

        DAC = initial_dac
        R = U.sum()
        service = R + np.cumsum(elapsed[::-1, 3])[::-1]
        for row, remaining in zip(elapsed, service, strict=True):
            available = DAC + row[7]
            DAC = available - (available * row[3] / remaining if remaining > 0 else available)
        if not R and not earlier:
            DAC = 0
        if rows is existing:
            held = U[0]
        if earlier:
            projected = np.pad(U, (0, max(0, D + 1 - len(U))))

        values.append(
            {
                **key,
                "Date": inputs["Date"],
                "Policies": len(rows),
                "Locked_Rate": locked_rate,
                "AccB": AccB,
                "AccP": AccP,
                "AccLP": AccLP,
                "AccU": AccU,
                "PVB_Locked": PVB_Locked,
                "PVP_Locked": PVP_Locked,
                "PVB_Current": PVB_Current,
                "PVP_Current": PVP_Current,
                "Net_Premium_Ratio": p,
                "LFPB_Locked": LFPB_Locked,
                "LFPB_Current": LFPB_Current,
                "AOCI": LFPB_Current - LFPB_Locked,
                "PVLP": PVLP,
                "PVU": PVU,
                "Release_Rate": z,
                "DPL": DPL,
                "DAC": DAC,
                "Note": "One group before reinsurance. Use separate calculations for reinsurance "
                "recoverables, participating contracts, market risk benefits, deferred tax, "
                "premium deficiency and DAC impairment tests, "
                "universal life and fixed deferred annuities.",
            }
        )

    closing = values[0]
    if new_indices:
        closing["DAC"] = values[1]["DAC"] + values[2]["DAC"]
    if folder is None:
        return closing

    existing_closing, revised = values[1], values[-1]
    p, z = revised["Net_Premium_Ratio"], revised["Release_Rate"]
    movement = []
    for balance, name in (("LFPB", "LFPB_Locked"), ("DPL", "DPL"), ("DAC", "DAC")):
        net_premiums = benefits = release = interest = deferrable = 0.0
        rolled = revised[name]
        for i, (X, A, B, _, Y, V_start, V_end, cost) in enumerate(actual[0]):
            if balance == "DAC":
                remaining = projected[i:].sum()
                available = rolled + cost
                charge = available * projected[i] / remaining if remaining > 0 else available
                rolled = available - charge
                deferrable += cost
            else:
                additions, start, end = (
                    (p * X, A, B) if balance == "LFPB" else ((1 - p) * Y, z * V_start, z * V_end)
                )
                month_interest = (g - 1) * (rolled + additions - start)
                rolled += additions - start + month_interest - end
                net_premiums += additions
                interest += month_interest
                if balance == "LFPB":
                    benefits -= start + end
                else:
                    release -= start + end
        write_off = 0
        if balance == "DAC":
            if not projected[D:].sum():
                rolled = 0
            if held < projected[D]:
                retained = rolled * held / projected[D]
                write_off = round(100 * (retained - rolled))
                existing_closing["DAC"] = retained
                closing["DAC"] = retained + (values[2]["DAC"] if new_indices else 0)

        # Round balances and flows first. Experience absorbs the cent remainder.
        Opening, revised_cents, existing_cents, Closing_Locked, Closing_Current, rolled_cents = (
            round(100 * value)
            for value in (
                opening[name] if opening else 0,
                revised[name],
                existing_closing[name],
                closing[name],
                closing["LFPB_Current"] if balance == "LFPB" else closing[name],
                rolled,
            )
        )
        Net_Premiums, Benefits, Release, Interest, Deferrable = (
            round(100 * value) for value in (net_premiums, benefits, release, interest, deferrable)
        )
        Amortisation = rolled_cents - Opening - Deferrable if balance == "DAC" else 0
        Experience = (
            existing_cents
            - write_off
            - (
                revised_cents
                + Net_Premiums
                + Benefits
                + Release
                + Interest
                + Deferrable
                + Amortisation
            )
        )
        cents = {
            "Opening": Opening,
            "Assumptions": revised_cents - Opening,
            "Experience": Experience,
            "New_Business": Closing_Locked - existing_cents,
            "Interest": Interest,
            "Net_Premiums": Net_Premiums,
            "Benefits": Benefits,
            "Release": Release,
            "Deferrable": Deferrable,
            "Amortisation": Amortisation,
            "Exit_Write_Off": write_off,
            "Closing_Locked": Closing_Locked,
            "Discount_Rate": Closing_Current - Closing_Locked,
            "Closing_Current": Closing_Current,
        }
        movement.append({**key, "Balance": balance, **{k: v / 100 for k, v in cents.items()}})
    return {**closing, "us_gaap_movement.csv": movement}
