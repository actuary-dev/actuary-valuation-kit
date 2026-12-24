"""The second calculation of the limited-pay term: plain Python, written from the contract and
from docs/term-validation-scope.md. It shares no code with the product."""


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


def surrender_value(policy, tables, month):
    """Half of the premiums paid, for the part of the term that is still to come, after two
    full years."""
    if month < 24:
        return 0.0
    between = int(12 / policy["Premium Frequency"])
    due = range(1, int(policy["Premium Payment Term"]) * 12 + 1, between)
    modal = lookup(tables["premium_frequency_factors"], "value", "frequency", "field")
    instalment = policy["Premium Amount"] * modal[policy["Premium Frequency"], "term"]
    paid = instalment * sum(1 for one in due if one <= month)
    term = policy["Policy Term (Years)"] * 12
    return 0.5 * paid * max(term - month, 0) / term


def project(policy, tables, run, prudent):
    """One policy month by month, on the reserving basis or on best estimate."""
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
        # A policy is given up at the end of a premium period, also once all premiums are paid.
        if started and month % (12 / frequency) == 0:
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
        claims = deaths * policy["Sum Assured"] * (1 + renewal["claim_expenses"] / 100)
        value = surrender_value(policy, tables, month)
        field = "vroi" if prudent else "roi"
        annual = interest[min((step - 1) // 12 + 1, last_year), field]
        months.append(
            {
                "step": step,
                "deaths": deaths,
                "lapses": lapses,
                "value": value,
                "maturing": maturing,
                "alive": alive,
                "start": income - costs,
                "end": claims + lapses * value,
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


def calculate(policies, tables, run):
    """The surrender value, death and surrender benefits on best estimate, and the reserve."""
    found = []
    for policy in policies:
        name = policy["Policy Number"]
        run_so_far = months_run(policy["Policy Start Date"], run["Valuation_Date"])
        today = surrender_value(policy, tables, run_so_far)
        found.append((name, "CASHFLOWS_SURRENDER_VALUE_PP", 0, today))
        for row in project(policy, tables, run, 0):
            paid = row["lapses"] * row["value"]
            death = row["deaths"] * policy["Sum Assured"]
            found += [
                (name, "CASHFLOWS_SURRENDER_VALUE_PP", row["step"], row["value"]),
                (name, "CASHFLOWS_BE_DEATH_BENEFITS_BE", row["step"], death),
                (name, "CASHFLOWS_BE_SURRENDER_BENEFITS_BE", row["step"], paid),
            ]
        for step, value in reserves(project(policy, tables, run, 1)).items():
            found.append((name, "CASHFLOWS_GROSS_RESERVE_PP_RESERVING", step, value))
    return [dict(zip(("Policy", "Column", "Step", "Value"), row, strict=True)) for row in found]
