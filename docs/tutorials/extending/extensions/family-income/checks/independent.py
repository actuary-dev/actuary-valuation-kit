"""An independent calculation of the family income plan, in plain Python."""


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
    loading = {
        row["smoker"]: row["value"]
        for row in tables["mortality_loadings_term"]
        if row["lower"] == 0
    }
    smoker = loading[1 if policy["Smoking Status"] == "S" else 0]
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


INCOME = 0.01  # of the sum assured, each month


def growth(tables, run, prudent):
    """The growth over each projected month at the interest of the basis."""
    rows = [row for row in tables["interest_rates"] if row["field"] == ("roi", "vroi")[prudent]]
    annual = {int(row["year"]): row["value"] for row in rows}
    steps = range(1, int(run["Projection_Term"]) * 12)
    return [(1 + annual[min((step - 1) // 12 + 1, max(annual))]) ** (1 / 12) for step in steps]


def value(policy, tables, run, prudent):
    """By policy month, what the income of a death in it is worth at the end of that month."""
    rates = growth(tables, run, prudent)
    duration = months_run(policy["Policy Start Date"], run["Valuation_Date"])
    term = policy["Policy Term (Years)"] * 12
    income = INCOME * policy["Sum Assured"]
    found = {}
    for step in range(len(rates) + 1):
        month, worth, discount = duration + step, 0.0, 1.0
        if month >= 1:
            for later in range(month, int(term) + 1):
                worth += income * discount
                if later < term:
                    discount /= rates[step + later - month]
        found[month] = worth
    return found


def calculate(policies, tables, run):
    """The income paid, its value at a death, the death benefits and the gross reserve."""
    found = []
    for policy in policies:
        name, term = policy["Policy Number"], policy["Policy Term (Years)"] * 12
        worth = [value(policy, tables, run, prudent) for prudent in (0, 1)]
        best = project(policy, tables, run, 0, lambda month, by=worth[0]: by[month], 0.0)
        prudent = project(policy, tables, run, 1, lambda month, by=worth[1]: by[month], 0.0)
        started = months_run(policy["Policy Start Date"], run["Valuation_Date"])
        for basis, worth_then in zip(("BE", "RESERVING"), worth, strict=True):
            found.append((name, f"CASHFLOWS_INCOME_VALUE_PP_{basis}", 0, worth_then[started]))
        dead = 0.0
        for row in best:
            dead += row["deaths"]
            paid = INCOME * policy["Sum Assured"] * dead * (row["month"] <= term)
            step, month = row["step"], row["month"]
            found.append((name, "CASHFLOWS_FAMILY_INCOME_PAID_BE", step, paid))
            found.append((name, "CASHFLOWS_INCOME_VALUE_PP_BE", step, worth[0][month]))
            found.append((name, "CASHFLOWS_INCOME_VALUE_PP_RESERVING", step, worth[1][month]))
            claims = row["deaths"] * row["cover"]
            found.append((name, "CASHFLOWS_BE_DEATH_BENEFITS_BE", step, claims))
        for step, amount in reserves(prudent).items():
            found.append((name, "CASHFLOWS_GROSS_RESERVE_PP_RESERVING", step, amount))
    return [dict(zip(("Policy", "Column", "Step", "Value"), row, strict=True)) for row in found]
