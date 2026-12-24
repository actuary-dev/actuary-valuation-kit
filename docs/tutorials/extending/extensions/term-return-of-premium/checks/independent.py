"""The second calculation of the term with return of premium: plain Python, written from the
contract, basis.toml and docs/term-validation-scope.md. It shares no code with the product."""


def lookup(rows, value, *keys):
    """A table as a dictionary from its key columns to its value column."""
    return {tuple(row[key] for key in keys): row[value] for row in rows}


def months_run(start, valuation):
    """Policy months up to the valuation month, that month included."""
    year, month = (int(part) for part in start.split("-")[:2])
    last_year, last_month = (int(part) for part in valuation.split("-")[:2])
    return (last_year - year) * 12 + last_month - month + 1


def monthly(annual):
    """The monthly probability that compounds to an annual one."""
    return 1 - (1 - annual) ** (1 / 12)


def project(policy, tables, run, prudent, cover, at_maturity):
    """One policy month by month, on the reserving basis or on best estimate. `cover` gives
    the death benefit of a policy month and `at_maturity` the amount paid to survivors."""
    rates = {row["parameter"]: row["value"] for row in tables["product_parameters"]}
    qx = lookup(tables["mortality"], "value", "age", "field")
    lapse = lookup(tables["lapse_rates_term"], "value", "year", "channel")
    commission = lookup(tables["commissions_term"], "value", "year", "channel")
    interest = lookup(tables["interest_rates"], "value", "year", "field")
    modal = lookup(tables["premium_frequency_factors"], "value", "frequency", "field")
    renewal = {
        row["field"]: row["value"] for row in tables["expenses_term"] if row["section"] == "renewal"
    }
    initial = {
        row["field"]: row["value"]
        for row in tables["expenses_term"]
        if row["section"] == "initial" and row["index"] == 0
    }
    smoker = 1.3 if policy["Smoking Status"] == "S" else 1.0
    sex = {"M": "male", "F": "female"}[policy["Gender"]]
    death_margin = 1 + rates["prudent_margin_mortality"] * prudent
    lapse_margin = 1 + rates["prudent_margin_lapse"] * prudent
    expense_margin = 1 + rates["prudent_margin_expense"] * prudent
    premium, frequency = policy["Premium Amount"], policy["Premium Frequency"]
    paying, term = policy["Premium Payment Term"] * 12, policy["Policy Term (Years)"] * 12
    instalment = premium * modal[frequency, "term"]
    channel = policy["Distribution Channel"]
    duration = months_run(policy["Policy Start Date"], run["Valuation_Date"])
    last_year = max(row["year"] for row in tables["interest_rates"])
    last_table_year = max(row["year"] for row in tables["lapse_rates_term"])

    alive, months = 1.0, []
    for step in range(1, int(run["Projection_Term"]) * 12):
        month = duration + step
        year = (month - 1) // 12 + 1
        row_year = min(max(year, 1), last_table_year)
        started = month >= 1
        q = w = 0.0
        if started:
            age = policy["Age at Policy Start"] + year - 1
            q = monthly(min(qx[min(age, 120), sex] * smoker * death_margin, 1.0))
        # Policies lapse at the end of a premium period, while premiums are payable.
        if started and month % (12 / frequency) == 0 and month <= paying:
            w = 1 - (1 - lapse[row_year, channel] * lapse_margin) ** (1 / frequency)
        opening = alive
        deaths = opening * q
        lapses = (opening - deaths) * w
        maturing = opening - deaths - lapses if month == term else 0.0
        alive = opening - deaths - lapses - maturing
        due = started and month <= paying and (month - 1) % (12 / frequency) == 0
        income = opening * instalment * due
        costs = income * commission[row_year, channel]
        if month == 1:
            costs += opening * (
                initial["fixed"]
                + initial["of_prem"] * premium
                + initial["of_sa"] * policy["Sum Assured"]
            )
        if year > 1:
            share = renewal["of_prem"] * premium if month <= paying else 0.0
            inflation = (1 + rates["Inflation"]) ** ((step - 1) / 12)
            costs += opening * (renewal["fixed_expenses"] + share) / 12 * inflation * expense_margin
        benefit = cover(month) if started else 0.0
        claims = deaths * benefit * (1 + renewal["claim_expenses"] / 100)
        field = "vroi" if prudent else "roi"
        annual = interest[min((step - 1) // 12 + 1, last_year), field]
        months.append(
            {
                "step": step,
                "month": month,
                "opening": opening,
                "deaths": deaths,
                "maturing": maturing,
                "alive": alive,
                "cover": benefit,
                "start": income - costs,
                "end": claims + maturing * at_maturity,
                "growth": (1 + annual) ** (1 / 12),
            }
        )
    return months


def reserves(months):
    """The reserve per policy at the end of each step: what the later months cost, less what
    they bring in, never below zero."""
    found, later = {}, 0.0
    for row in reversed(months):
        lives = max(row["alive"] + row["maturing"], 1e-6)
        found[row["step"]] = max(later / lives, 0.0)
        later = (later + row["end"]) / row["growth"] - row["start"]
    return found


def net_premium(policy, tables, run):
    """The net premium for a year, and the reserve per policy at the end of each step.

    The basis: 3 % interest, the mortality table plus 10 %, no lapses and no expenses. The
    net premium is worked out once, for a new policy."""
    qx = lookup(tables["mortality"], "value", "age", "field")
    modal = lookup(tables["premium_frequency_factors"], "value", "frequency", "field")
    smoker = 1.3 if policy["Smoking Status"] == "S" else 1.0
    sex = {"M": "male", "F": "female"}[policy["Gender"]]
    frequency = policy["Premium Frequency"]
    term, paying = policy["Policy Term (Years)"] * 12, policy["Premium Payment Term"] * 12
    refund = policy["Premium Amount"] * policy["Premium Payment Term"]
    v = 1.03 ** (-1 / 12)

    # Values at the start of each policy month for one life then insured.
    benefits, instalments = {term + 1: 0.0}, {term + 1: 0.0}
    for month in range(int(term), 0, -1):
        age = policy["Age at Policy Start"] + (month - 1) // 12
        q = monthly(min(qx[age, sex] * smoker * 1.10, 1.0))
        survivor = refund if month == term else benefits[month + 1]
        benefits[month] = v * (q * policy["Sum Assured"] + (1 - q) * survivor)
        due = month <= paying and (month - 1) % (12 / frequency) == 0
        instalments[month] = modal[frequency, "term"] * due + v * (1 - q) * instalments[month + 1]
    premium = benefits[1] / instalments[1]

    duration = months_run(policy["Policy Start Date"], run["Valuation_Date"])
    found = {}
    for step in range(int(run["Projection_Term"]) * 12):
        month = duration + step + 1
        if month > term:
            found[step] = 0.0
            continue
        # Before the start date the policy waits, with certainty, for month 1.
        wait = v ** max(1 - month, 0)
        month = max(month, 1)
        found[step] = max(wait * (benefits[month] - premium * instalments[month]), 0.0)
    return premium, found


def calculate(policies, tables, run):
    """The premiums paid back, the gross reserve and every figure of the net premium basis."""
    found = []
    for policy in policies:
        name, amount = policy["Policy Number"], policy["Sum Assured"]
        refund = policy["Premium Amount"] * policy["Premium Payment Term"]
        best = project(policy, tables, run, 0, lambda month, amount=amount: amount, refund)
        prudent = project(policy, tables, run, 1, lambda month, amount=amount: amount, refund)
        for basis, months in (("BE", best), ("RESERVING", prudent)):
            for row in months:
                column = f"CASHFLOWS_RETURNED_PREMIUMS_{basis}"
                found.append((name, column, row["step"], row["maturing"] * refund))
        for step, value in reserves(prudent).items():
            found.append((name, "CASHFLOWS_GROSS_RESERVE_PP_RESERVING", step, value))
        premium, reserve = net_premium(policy, tables, run)
        lives = {0: 1.0} | {row["step"]: row["alive"] + row["maturing"] for row in best}
        for step, value in reserve.items():
            found += [
                (name, "CASHFLOWS_NET_PREMIUM_PP_NPR", step, premium),
                (name, "CASHFLOWS_RESERVE_PP_NPR", step, value),
                (name, "CASHFLOWS_RESERVE_NPR", step, value * lives[step]),
            ]
    return [dict(zip(("Policy", "Column", "Step", "Value"), row, strict=True)) for row in found]
