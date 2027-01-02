"""Independent account calculations for the corresponding subsection of docs/us-gaap.md."""

import numpy as np


def second_accounts(inputs: dict) -> dict:
    """Value one Product, Issue_Year, Group at Date using in-memory rows.

    Policies and Actuals are lists of rows with the page's column names and
    numeric amounts. Opening_Table is one row. Opening_Folder is a mapping with
    Closing and Policies, using the same policy columns as the current rows.
    Rows belong to the supplied group. Use explicit zeros for required amounts.
    This function does not read files or reconcile policies to sales records.

    Tables are indexed by field/class/channel first, then by integer age or
    policy year. A table for a single product is already selected where the
    product would be the only field. Scenarios['roi'] has shape (paths, steps)
    including step zero. Otherwise interest_rates['roi'] holds annual rates
    by projection year, with the last rate repeated as needed.
    Returns Closing and, with Opening_Folder, a list of Movement rows.
    """
    product = inputs["Product"]
    if product not in ("US_UNIVERSAL_LIFE", "US_FIXED_ANNUITY"):
        raise ValueError("Choose universal life or fixed deferred annuity.")
    life = product == "US_UNIVERSAL_LIFE"
    key = {
        "Product": product,
        "Issue_Year": inputs["Issue_Year"],
        "Group": inputs.get("Group", "All"),
    }
    date = inputs["Date"]
    valuation_month = np.datetime64(date, "M")
    folder = inputs.get("Opening_Folder")
    if folder is not None and "Opening_Table" in inputs:
        raise ValueError("Give either Opening_Table or Opening_Folder.")
    opening = folder["Closing"] if folder is not None else inputs.get("Opening_Table")
    policies = inputs["Policies"]
    actuals = inputs.get("Actuals", [])
    opening_date = opening["Date"] if opening is not None else inputs.get("Opening_Date")
    sale_dates = [row["First_Sale"] for row in actuals if row.get("First_Sale")]
    dates = [date, *(row["Date"] for row in actuals), *sale_dates]
    if opening_date is not None:
        dates.append(opening_date)
    days = np.asarray(dates, dtype="datetime64[D]")
    month_ends = (days.astype("datetime64[M]") + np.timedelta64(1, "M")).astype(
        "datetime64[D]"
    ) - np.timedelta64(1, "D")
    if np.any(days != month_ends):
        raise ValueError("Use month ends for valuation, opening, actuals and First_Sale.")
    opening_month = (
        valuation_month - 1 if opening_date is None else np.datetime64(opening_date, "M")
    )
    elapsed = int((valuation_month - opening_month).astype(int))
    if elapsed < 0:
        raise ValueError("Give an opening date on or before valuation.")

    existing = opening is not None and opening.get("Policies") != 0
    sale_months = np.asarray(sale_dates, dtype="datetime64[M]")
    first_sale = min(sale_months, default=None)
    if first_sale is not None and (
        any(month != first_sale for month in sale_months)
        or not opening_month < first_sale <= valuation_month
    ):
        raise ValueError("Give one first sale month between opening and valuation.")
    for policy in policies:
        issue = np.datetime64(policy["Policy Start Date"], "M")
        if issue > valuation_month or int(str(issue)[:4]) != key["Issue_Year"]:
            raise ValueError("Check the policy issue date and group year.")
        if issue <= opening_month and not existing:
            raise ValueError("Supply opening history for existing policies.")
        if issue > opening_month and (first_sale is None or first_sale > issue):
            raise ValueError("Supply First_Sale in the actuals.")

    fields = ("Units", "Deferrable", "Deposits", "Interest", "Account_Exits")
    if life:
        fields += ("Charges", "Surrender_Charges", "Interest_Margin", "Excess")
    flows = {field: np.zeros((2, elapsed)) for field in fields}
    credited_rates = np.zeros(elapsed)
    present = np.zeros((2, elapsed), dtype=bool)
    earned = inputs.get("Earned_Rate")
    if life and earned is not None and (not np.isfinite(earned) or earned <= -1):
        raise ValueError("Give an annual earned rate above -1.")
    for row in actuals:
        month = np.datetime64(row["Date"], "M")
        step = int((month - opening_month).astype(int)) - 1
        if "New" not in row and existing and first_sale is not None:
            raise ValueError("Flag existing and new actuals with New.")
        pool = int(row.get("New", not existing))
        if (
            pool not in (0, 1)
            or not 0 <= step < elapsed
            or present[pool, step]
            or (pool == 1 and (first_sale is None or month < first_sale))
            or (pool == 0 and not existing)
        ):
            raise ValueError("Check the month and sales flag on each actuals row.")
        if life:
            rate = row["Credited_Rate"]
            if not np.isfinite(rate) or rate <= -1:
                raise ValueError("Give an annual credited rate above -1.")
            if present[:, step].any() and credited_rates[step] != rate:
                raise ValueError(
                    "Split actuals with different credited rates into separate groups."
                )
            credited_rates[step] = rate
        present[pool, step] = True
        for field in fields:
            if field == "Interest_Margin" and earned is None:
                continue
            if field in ("Units", "Charges", "Surrender_Charges", "Interest_Margin", "Excess"):
                flows[field][pool, step] = row[field]
            else:
                flows[field][pool, step] = row.get(field, 0)
    if existing and not present[0].all():
        raise ValueError("Supply existing actuals for every month after opening.")
    if first_sale is not None:
        first_step = int((first_sale - opening_month).astype(int)) - 1
        if not present[1, first_step:].all():
            raise ValueError("Supply new actuals for every month from First_Sale.")
    if life:
        growth = (1 + credited_rates) ** (1 / 12)
        end_assessments = flows["Surrender_Charges"] + flows["Interest_Margin"]
        opening_assessments = opening["AccA"] if opening is not None else 0.0
        opening_excess = opening["AccE"] if opening is not None else 0.0

    tables = inputs["Tables"]
    params = tables["product_parameters"]
    term_field = "Policy Term (Years)" if life else "Contract Period (Years)"
    guarantee_field = "Guarantee Term (Years)" if life else "Guarantee Period (Years)"
    scenarios = inputs.get("Scenarios")
    if scenarios is not None:
        annual_returns = (1 + np.asarray(scenarios["roi"], dtype=float)[:, 1:]) ** 12 - 1
        if not len(annual_returns):
            raise ValueError("Supply at least one return path.")
        paths = len(annual_returns)
    else:
        annual_curve = np.asarray(tables["interest_rates"]["roi"], dtype=float)
        paths = 1

    # Project current and opening policy states using the same return steps.
    projections = [(policies, valuation_month)]
    if folder is not None:
        projections.append((folder["Policies"], opening_month))
    future_units = []
    future_values = []
    account_balances = np.zeros(2)
    for snapshot, (rows, month) in enumerate(projections):
        durations = [
            int((month - np.datetime64(row["Policy Start Date"], "M")).astype(int)) + 1
            for row in rows
        ]
        horizon = max(
            (12 * row[term_field] - d for row, d in zip(rows, durations, strict=True)), default=0
        )
        horizon = max(0, horizon)
        if scenarios is not None:
            if annual_returns.shape[1] < horizon:
                raise ValueError("Extend the return paths through the last month of cover.")
            returns = annual_returns
        else:
            year = np.minimum(np.arange(horizon) // 12, len(annual_curve) - 1)
            returns = annual_curve[year][None, :]
        units = np.zeros((2, max(horizon, elapsed)))
        values = np.zeros((2, 2, paths))
        for row, duration in zip(rows, durations, strict=True):
            riders = (
                "Guaranteed Living Benefit",
                "Guaranteed Minimum Death Benefit",
                "GMDB",
                "GMLB",
                "GMWB",
                "GMIB",
                "GMAB",
            )
            if any(row.get(field) == "Yes" for field in riders):
                raise ValueError("Remove contracts with extra living or minimum death benefits.")
            pool = int(snapshot == 0 and duration <= elapsed)
            if snapshot == 0:
                account_balances[pool] += row["Account Value"]
            lives = np.ones(paths)
            channel = row["Distribution Channel"]
            term = 12 * row[term_field]
            guarantee = 12 * row[guarantee_field]
            charges = tables[f"surrender_charges_{product.lower()}"][channel]
            sex = {"M": "male", "F": "female"}[row["Gender"]]
            if life:
                smoking = {"NS": "nonsmoker", "S": "smoker"}[row["Smoking Status"]]
                risk_class = f"{sex}_{smoking}"
                mortality = tables["us_mortality"][risk_class]
                rating = row.get("Mortality Rating", 1)
                face = row["Face Amount"]
                increasing = {"Increasing": True, "Level": False}[row["Death Benefit Option"]]
                balance = np.full(paths, row["Account Value"], dtype=float)
                shadow = np.full(paths, row["Guarantee Account"], dtype=float)
                grace = np.full(paths, row["Grace Months Elapsed"], dtype=int)
                discount = np.ones(paths)
                frequency = row["Premium Frequency"]
                payment_term = 12 * row["Premium Payment Term"]
                modal_premium = (
                    row["Planned Premium"] * tables["premium_frequency_factors"][frequency]
                )
                pattern = tables["premium_patterns_us_universal_life"][row["Premium Pattern"]]
                cost = tables["coi_rates_us_universal_life"][risk_class]
                guarantee_cost = tables["guarantee_coi_rates_us_universal_life"][risk_class]
                lapse = tables["surrender_rates_us_universal_life"][channel]
                guarantee_lapse = tables["guarantee_lapses_us_universal_life"][channel]
            else:
                face = 1
                mortality = tables["annuitant_mortality"][sex]
                improvement = params["future_mortality_improvement"]
                credited = np.full(paths, row["Credited Rate"], dtype=float)
                lapse = tables["surrender_rates_us_fixed_annuity"][channel]
                extra = tables["guarantee_end_surrenders_us_fixed_annuity"][row[guarantee_field]][1]

            for step, duration_month in enumerate(range(duration + 1, term + 1)):
                year = (duration_month - 1) // 12 + 1
                age = row["Age at Policy Start"] + year - 1
                roi = returns[:, step]
                q = mortality[min(age, max(mortality))]
                w = lapse[min(year, max(lapse))]
                s = charges[min(year, max(charges))]
                units[pool, step] += (lives * face).mean()
                if life:
                    premium = (
                        modal_premium
                        * pattern[min(year, max(pattern))]
                        * (
                            duration_month <= payment_term
                            and (duration_month - 1) % (12 // frequency) == 0
                        )
                    )
                    fee = params["premium_load"] * premium + params["monthly_policy_fee"]
                    risk = (
                        face
                        if increasing
                        else np.maximum(0, face - np.maximum(0, balance + premium - fee))
                    )
                    due = fee + risk * cost[min(age, max(cost))] / 12
                    charge = np.minimum(balance + premium, due)
                    post_charge = balance + premium - charge
                    credited = roi - params["crediting_spread"]
                    if params["crediting_floor_applies"]:
                        credited = np.maximum(credited, row["Minimum Credited Rate"])
                    g = (1 + np.maximum(-0.99, credited)) ** (1 / 12)
                    balance = post_charge * g

                    y = (
                        shadow
                        + premium * (1 - params["guarantee_premium_load"])
                        - row["Guarantee Monthly Charge"]
                    )
                    risk = face if increasing else np.maximum(0, face - np.maximum(0, y))
                    z = y - risk * guarantee_cost[min(age, max(guarantee_cost))] / 12
                    protected = (duration_month <= guarantee) & (z > -0.005)
                    shadow = np.where(
                        duration_month <= guarantee,
                        z * (1 + params["guarantee_interest_rate"]) ** (1 / 12),
                        0,
                    )
                    grace = np.where((charge < due) & ~protected, grace + 1, 0)
                    w = np.where(
                        protected & (balance * (1 - s) == 0),
                        guarantee_lapse[min(year, max(guarantee_lapse))],
                        w,
                    )
                    if duration_month > payment_term and not params["lapses_after_payment_term"]:
                        w = 0
                    q *= rating
                    voluntary = 1 - (1 - w) ** (1 / 12)
                    in_force = (grace < params["grace_period_months"]) & (duration_month < term)
                else:
                    if duration_month > guarantee and duration_month % 12 == 1:
                        credited = np.maximum(row["Minimum Rate"], roi - params["crediting_spread"])
                    if duration_month >= guarantee:
                        s = 0
                    gap = np.maximum(0, roi - credited - params["rate_threshold"])
                    w = np.minimum(
                        params["surrender_rate_maximum"],
                        w
                        + params["rate_response"]
                        * gap
                        * max(0, 1 - params["charge_deterrent"] * s),
                    )
                    q *= (1 - improvement) ** (step // 12)
                    voluntary = 1 - (1 - w) ** (1 / 12) * (
                        1 - extra * (duration_month == guarantee)
                    )
                    in_force = duration_month < term
                deaths = lives * (1 - (1 - min(1, q)) ** (1 / 12))
                surrenders = (lives - deaths) * voluntary * in_force
                if life:
                    end_discount = discount / g
                    end = surrenders * balance * s
                    if earned is not None:
                        end += lives * post_charge * ((1 + earned) ** (1 / 12) - g)
                    values[pool, 0] += deaths * face * (balance == 0) * protected * end_discount
                    values[pool, 1] += lives * charge * discount + end * end_discount
                    discount = end_discount
                lives = np.maximum(0, lives - deaths - surrenders) * in_force
        future_units.append(units)
        future_values.append(values.mean(axis=2))

    opening_dac = opening.get("DAC", 0.0) if opening is not None else 0.0
    # The third schedule is the DAC roll using the opening projection for service.
    dac = np.array([opening_dac, 0.0, opening_dac])
    service = flows["Units"]
    remaining = future_units[0].sum(axis=1)
    costs = flows["Deferrable"]
    if folder is not None:
        service = np.vstack((service, future_units[1][0, :elapsed]))
        remaining = np.append(remaining, future_units[1][0, elapsed:].sum())
        costs = np.vstack((costs, costs[0]))
    else:
        dac = dac[:2]
    total_service = remaining[:, None] + np.cumsum(service[:, ::-1], axis=1)[:, ::-1]
    for used, total, added in zip(service.T, total_service.T, costs.T, strict=True):
        fraction = np.divide(used, total, out=np.ones_like(used), where=total > 0)
        available = dac + added
        dac = available - available * fraction
    dac[remaining == 0] = 0
    write_off = 0.0
    if folder is not None and elapsed < future_units[1].shape[1]:
        expected = future_units[1][0, elapsed]
        actual = future_units[0][0, 0]
        if expected > actual:
            write_off = dac[2] * (1 - actual / expected)
            dac[0] = dac[2] - write_off

    note = (
        "Review account balances before surrender charges. "
        "Excludes participating contracts, market risk benefits, reinsurance recoverable, "
        "deferred tax, unearned revenue, premium deficiency, DAC impairment, individual DAC "
        "write-offs within a pool and transition rules."
    )
    if paths == 1:
        note += " Use more than one path to assess a range of outcomes."
    if life and earned is None:
        note += " Assessments exclude the interest margin. Supply Earned_Rate to include it."
    closing = {
        **key,
        "Date": date,
        "Policies": len(policies),
        "Paths": paths,
        "Account_Balance": float(account_balances.sum()),
        "DAC": float(dac[:2].sum()),
        "Note": note,
    }
    result = {"Closing": closing}
    if life:
        # Value the full group, existing business alone and the revised opening.
        closing["Margin_Included"] = int(earned is not None)
        variants = [(future_values[0].sum(axis=0), slice(None), True)]
        if folder is not None:
            variants.extend(
                [
                    (future_values[0][0], slice(0, 1), True),
                    (future_values[1][0], slice(0, 1), False),
                ]
            )
        guarantee_values = []
        for (pve, pva), pool, roll in variants:
            acc_e, acc_a = opening_excess, opening_assessments
            if roll:
                for g, excess, charges, end in zip(
                    growth,
                    flows["Excess"][pool].sum(axis=0),
                    flows["Charges"][pool].sum(axis=0),
                    end_assessments[pool].sum(axis=0),
                    strict=True,
                ):
                    acc_e = acc_e * g + excess
                    acc_a = (acc_a + charges) * g + end
            numerator, denominator = acc_e + pve, acc_a + pva
            if roll and not policies:
                numerator = 0
            elif denominator < 0 or (denominator == 0 and numerator != 0):
                raise ValueError(
                    "Check the charges and history. The benefit ratio denominator is zero."
                )
            ratio = numerator / denominator if denominator != 0 else 0.0
            liability = max(0.0, ratio * acc_a - acc_e) if pve != 0 or pva != 0 else 0.0
            guarantee_values.append((acc_e, acc_a, pve, pva, ratio, liability))
        names = ("AccE", "AccA", "PVE", "PVA", "Benefit_Ratio", "Additional_Liability")
        closing.update(zip(names, map(float, guarantee_values[0]), strict=True))

    if folder is not None:
        additions = flows["Deferrable"][0].sum()
        account_flows = {
            name: flows[name][0].sum() for name in ("Deposits", "Interest", "Account_Exits")
        }
        account_flows["Account_Exits"] *= -1
        if life:
            account_flows["Charges"] = -flows["Charges"][0].sum()
        starting_account = opening["Account_Balance"]
        movements = [
            (
                "Account_Balance",
                starting_account,
                starting_account,
                account_balances[0],
                account_flows,
            ),
            ("DAC", opening_dac, opening_dac, dac[0], {"Deferrable": additions}),
        ]
        if life:
            revised = guarantee_values[2][-1]
            p = guarantee_values[2][-2]
            carried = revised
            interest = 0.0
            for g, charges, end, excess in zip(
                growth, flows["Charges"][0], end_assessments[0], flows["Excess"][0], strict=True
            ):
                interest += (carried + p * charges) * (g - 1)
                carried = (carried + p * charges) * g + p * end - excess
            movements.append(
                (
                    "Additional_Liability",
                    opening["Additional_Liability"],
                    revised,
                    guarantee_values[1][-1],
                    {
                        "Assessments": p * (flows["Charges"][0] + end_assessments[0]).sum(),
                        "Benefits": -flows["Excess"][0].sum(),
                        "Interest": interest,
                    },
                )
            )

        movement_rows = []
        for balance, original, revised, existing_close, amounts in movements:
            start, remeasured, existing_end, end = map(
                int, np.rint(100 * np.array([original, revised, existing_close, closing[balance]]))
            )
            cents = dict.fromkeys(
                (
                    "Interest",
                    "Net_Premiums",
                    "Benefits",
                    "Release",
                    "Deferrable",
                    "Amortisation",
                    "Deposits",
                    "Charges",
                    "Account_Exits",
                    "Assessments",
                    "Exit_Write_Off",
                ),
                0,
            )
            cents.update((name, int(np.rint(100 * amount))) for name, amount in amounts.items())
            if balance == "DAC":
                cents["Exit_Write_Off"] = -int(np.rint(100 * write_off))
                cents["Amortisation"] = int(np.rint(100 * dac[2])) - start - cents["Deferrable"]
            movement_rows.append(
                {
                    **key,
                    "Balance": balance,
                    "Opening": start / 100,
                    "Assumptions": (remeasured - start) / 100,
                    "Experience": (existing_end - remeasured - sum(cents.values())) / 100,
                    "New_Business": (end - existing_end) / 100,
                    **{name: value / 100 for name, value in cents.items()},
                    "Closing_Locked": end / 100,
                    "Discount_Rate": 0.0,
                    "Closing_Current": end / 100,
                }
            )
        result["Movement"] = movement_rows
    return result
