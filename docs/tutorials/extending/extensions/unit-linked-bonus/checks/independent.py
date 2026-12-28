"""The second calculation of the unit-linked plan with maturity bonus: plain Python, written from
the contract and from docs/products/unit-linked.md. It shares no code with the product. It covers
policies past their lock-in whose premiums are all paid, as in the example. Step 0 is the
valuation date."""


def lookup(rows, value, *keys):
    """A table as a dictionary from its key columns to its value column."""
    return {tuple(row[key] for key in keys): row[value] for row in rows}


def months_run(start, valuation):
    """Policy months up to the valuation month. The month the policy started in counts as one."""
    (y1, m1), (y2, m2) = ([int(p) for p in d.split("-")[:2]] for d in (start, valuation))
    return (y2 - y1) * 12 + m2 - m1 + 1


def monthly(annual):
    """The monthly rate that compounds to an annual decrement or charge."""
    return 1 - (1 - annual) ** (1 / 12)


def by_year(table, year, key):
    """A yearly rate; the last year of the table holds beyond its end."""
    last = max(row[0] for row in table if row[1] == key)
    return table[min(year, last), key]


def project(policy, tables, run):
    """One policy month by month on best estimate, until it matures."""
    rates = {row["parameter"]: row["value"] for row in tables["product_parameters"]}
    name = policy["Policy Number"]
    variant = {r["field"]: r["value"] for r in tables["ul_variants"]
               if r["key"] == policy["Product Variant"]}  # fmt: skip
    details = lookup(tables["ul_funds"], "value", "key", "field")
    returns = lookup(tables["ul_asset_returns"], "value", "year", "field")
    assets = sorted({field for _, field in returns})
    qx = lookup(tables["mortality"], "value", "age", "field")
    cost = lookup(tables["mortality_charges_ul"], "value", "age", "field")
    quits = lookup(tables["lapse_rates_ul"], "value", "year", "channel")
    withdrawals = lookup(tables["partial_withdrawals_ul"], "value", "year", "channel")
    scale = {(r["year"], r["key"]): r["value"] for r in tables["ul_charge_scales"]
             if r["field"] == "admin_charge_monthly"}  # fmt: skip
    held = [row for row in tables["policy_funds_ul"] if row["Policy Number"] == name]
    funds = {r["Fund Code"]: r["Units"] * details[r["Fund Code"], "unit_price"] for r in held}
    shares = {r["Fund Code"]: r["Premium Allocation"] for r in held}

    sex = {"M": "male", "F": "female"}[policy["Gender"]]
    smoker = policy["Smoking Status"] == "S"
    column = f"{sex}_{'smoker' if smoker else 'non_smoker'}"
    channel, term = policy["Distribution Channel"], int(policy["Policy Term (Years)"]) * 12
    duration = months_run(policy["Policy Start Date"], run["Valuation_Date"])
    premiums = policy["Premiums Paid To Date"]
    cover = max(policy["Sum Assured"], variant["min_db_premium_multiple"] * premiums)
    # The allocation and administration charges are paid back at the end of the term.
    refund = policy["Premium Allocation Charges To Date"]
    refund += policy["Policy Administration Charges To Date"]

    lives, found = 1.0, []
    for step in range(1, term - duration + 1):
        month = duration + step
        year, age = (month - 1) // 12 + 1, policy["Age at Policy Start"] + (month - 1) // 12
        if month % 12 == 1:  # back to the agreed shares at the start of a policy year
            total = sum(funds.values())
            funds = {code: total * share / sum(shares.values()) for code, share in shares.items()}
        opening = sum(funds.values())
        taken = opening * monthly(by_year(withdrawals, year, channel))
        taken *= year >= variant["pw_start_year"]
        admin = by_year(scale, year, variant["variant_id"])
        admin *= (1 + variant["admin_escalation"]) ** (year - 1)
        at_risk = max(cover - (opening - taken - admin), 0)
        charge = at_risk * cost[age, column] * policy["EMR"] / 12000
        kept = 1 - (taken + admin + charge) / opening
        projected = (step - 1) // 12 + 1
        for code in funds:
            growth = (1 + details[code, "alpha"]) ** (1 / 12) - 1
            for asset in assets:
                annual = returns[min(projected, max(y for y, _ in returns)), asset]
                growth += details[code, f"w_{asset}"] * ((1 + annual) ** (1 / 12) - 1)
            funds[code] *= kept * (1 + growth) * (1 - monthly(details[code, "fmc"]))
        fund = sum(funds.values())
        refund += admin

        q = qx[age, sex] * rates["experience_mortality_pct"] * policy["EMR"]
        q = monthly(min(q * (rates["smoker_mortality_loading"] if smoker else 1), 1))
        ends = month == term
        deaths = lives * q
        left = (lives - deaths) * (1 if ends else 1 - monthly(by_year(quits, year, channel)))
        maturing = left * ends
        bonus = maturing * fund * 0.03
        found.append(
            {
                "MATURITY_BONUS": bonus,
                "ACTIVE_DEATH": deaths * max(cover - fund, 0),
                "RETURN_OF_CHARGES": maturing * refund,
                "TOTAL": bonus + maturing * refund + deaths * max(cover - fund, 0),
                "units": maturing * fund,
                "charge": lives * charge,
                "fund": (left - maturing) * fund,
            }
        )
        lives = left - maturing
    return found


def calculate(policies, tables, run):
    """The bonus, the other benefits above the units, mortality charges and unit values."""
    names = {
        "units": "CASHFLOWS_BENEFITS_UNIT_ACTIVE_MATURITY_BE",
        "charge": "CASHFLOWS_CHARGES_MORTALITY_BE",
        "fund": "CASHFLOWS_FUNDS_ACTIVE_BE",
    }
    return [
        {
            "Policy": policy["Policy Number"],
            "Column": names.get(key, f"CASHFLOWS_BENEFITS_NON_UNIT_{key}_BE"),
            "Step": step,
            "Value": value,
        }
        for policy in policies
        for step, row in enumerate(project(policy, tables, run), 1)
        for key, value in row.items()
    ]
