"""The second calculation of the endowment with guaranteed additions: plain Python, written from the
contract and from docs/products/savings.md. It shares no code with the product."""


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


def project(policy, tables, run, prudent):
    """One policy month by month, on the reserving basis or on best estimate."""
    rates = {row["parameter"]: row["value"] for row in tables["product_parameters"]}
    qx = lookup(tables["mortality"], "value", "age", "field")
    surrender = lookup(tables["surrender_rates_nonpar_savings"], "value", "year", "channel")
    commission = lookup(tables["commissions_nonpar_savings"], "value", "year", "channel")
    scale = lookup(tables["surrender_values_nonpar_savings"], "value", "year", "key")
    interest = lookup(tables["interest_rates"], "value", "year", "field")
    modal = lookup(tables["premium_frequency_factors"], "value", "frequency", "field")
    renewal = {
        row["field"]: row["value"]
        for row in tables["expenses_nonpar_savings"]
        if row["section"] == "renewal"
    }
    sex = {"M": "male", "F": "female"}[policy["Gender"]]
    death_margin = 1 + rates["prudent_margin_mortality"] * prudent
    surrender_margin = 1 + rates["prudent_margin_lapse"] * prudent
    expense_margin = 1 + rates["prudent_margin_expense"] * prudent
    premium, frequency = policy["Premium Amount"], policy["Premium Frequency"]
    payment_years = policy["Premium Payment Term"]
    paying, term = payment_years * 12, policy["Policy Term (Years)"] * 12
    amount, channel = policy["Death Sum Assured"], policy["Distribution Channel"]
    instalment = premium * modal[frequency, "nonpar_savings"]
    duration = months_run(policy["Policy Start Date"], run["Valuation_Date"])
    last_year = max(row["year"] for row in tables["surrender_rates_nonpar_savings"])

    alive, paid, months = 1.0, policy["Premiums Paid to Date"], []
    for step in range(1, int(run["Projection_Term"]) * 12):
        month = duration + step
        year = (month - 1) // 12 + 1
        row_year = min(year, last_year)
        due = month <= paying and (month - 1) % (12 / frequency) == 0
        paid += instalment * due
        age = min(policy["Age at Policy Start"] + year - 1, 120)
        q = monthly(min(qx[age, sex] * death_margin, 1.0))
        w = 0.0
        if month < term:
            w = monthly(surrender[row_year, channel] * surrender_margin)
        surrender_value = scale[row_year, payment_years] * paid
        # 6 % of a year's premium is added at the end of each year in which premiums are paid.
        additions = 0.06 * premium * max(0, min(year - 1, payment_years))
        on_death = max(amount + additions, 1.05 * paid, surrender_value)
        opening = alive
        deaths = opening * q
        surrenders = (opening - deaths) * w
        maturing = opening - deaths - surrenders if month == term else 0.0
        alive = opening - deaths - surrenders - maturing
        income = opening * instalment * due
        share = renewal["of_prem"] * premium if month <= paying else 0.0
        inflation = (1 + rates["Inflation"]) ** ((step - 1) / 12)
        costs = income * commission[row_year, channel]
        if year > 1:
            costs += opening * (renewal["fixed_expenses"] + share) / 12 * inflation * expense_margin
        at_end = policy["Maturity Sum Assured"] + 0.06 * premium * payment_years
        claims = deaths * on_death + maturing * at_end
        annual = interest[(step - 1) // 12 + 1, "vroi" if prudent else "roi"]
        months.append(
            {
                "step": step,
                "additions": opening * additions,
                "deaths": deaths * on_death,
                "maturities": maturing * at_end,
                "lives": alive + maturing,
                "start": income - costs,
                "end": claims * (1 + renewal["claim_expenses"]) + surrenders * surrender_value,
                "growth": (1 + annual) ** (1 / 12),
            }
        )
    return months


def calculate(policies, tables, run):
    """Additions, death and maturity benefits on best estimate, and the gross reserve."""
    found = []
    for policy in policies:
        name = policy["Policy Number"]
        for row in project(policy, tables, run, 0):
            found += [
                (name, "CASHFLOWS_ADDITIONS_IN_FORCE_BE", row["step"], row["additions"]),
                (name, "CASHFLOWS_BE_DEATH_BENEFITS_BE", row["step"], row["deaths"]),
                (name, "CASHFLOWS_BE_MATURITY_BENEFITS_BE", row["step"], row["maturities"]),
            ]
        later = 0.0
        for row in reversed(project(policy, tables, run, 1)):
            value = max(later / max(row["lives"], 1e-6), 0.0)
            found.append((name, "CASHFLOWS_GROSS_RESERVE_PP_RESERVING", row["step"], value))
            later = (later + row["end"]) / row["growth"] - row["start"]
    return [dict(zip(("Policy", "Column", "Step", "Value"), row, strict=True)) for row in found]
