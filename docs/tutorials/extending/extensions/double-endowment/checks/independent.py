"""The second calculation of the with-profits double endowment, in plain Python and written from
the contract. It shares no code with the product, and holds while bonus rates and lapses do not
follow the fund (`dynamic_bonus` and `dynamic_lapses` are 0). Step 0 is the valuation date."""


def lookup(rows, value, *keys):
    """A table as a dictionary from its key columns to its value column."""
    return {tuple(row[key] for key in keys): row[value] for row in rows}


def between(value, low, high):
    return max(low, min(value, high))


def whole_months(start, valuation):
    """Whole months from the policy start to the valuation date."""
    (y1, m1, d1), (y2, m2, d2) = ([int(p) for p in d.split("-")[:3]] for d in (start, valuation))
    return (y2 - y1) * 12 + m2 - m1 - (d2 < d1)


def monthly(annual):
    """The monthly probability that compounds to an annual one."""
    return 1 - (1 - annual) ** (1 / 12)


class Contract:
    """What one policy pays and earns, whatever the basis."""

    def __init__(self, policy, tables, run):
        self.rates = lookup(tables["product_parameters"], "value", "parameter")
        self.rates = {key[0]: value for key, value in self.rates.items()}
        name = policy["Product Variant"]
        self.v = {r["field"]: r["value"] for r in tables["par_variants"] if r["key"] == name}
        self.b = {r["field"]: r["value"] for r in tables["par_bonus_rates"] if r["key"] == name}
        regulation = {}
        for row in tables["par_regulation"]:
            regulation.setdefault(row["key"], {})[row["field"]] = row["value"]
        self.r = next(r for r in regulation.values() if r["regime_id"] == self.v["regime_id"])
        self.qx = lookup(tables["mortality"], "value", "age", "field")
        self.lapse = lookup(tables["lapse_rates_par"], "value", "year", "channel")
        self.commission = lookup(tables["commissions_par"], "value", "year", "channel")
        self.terminal = lookup(tables["par_bonus_scales"], "value", "year", "key", "field")
        self.kept = lookup(tables["par_gsv_scales"], "value", "year", "key")
        self.fund = lookup(tables["par_fund_curves"], "value", "year", "field")
        mix = lookup(tables["par_fund_mix"], "value", "key", "field")
        self.earned = sum(
            mix[k, "weight"] * mix[k, "expected_return"] for k, f in mix if f == "weight"
        )
        self.earned -= self.rates["investment_expense"]

        self.policy, self.amount = policy, policy["Sum Assured"]
        self.duration = whole_months(policy["Policy Start Date"], run["Valuation_Date"])
        self.years = int(policy["Policy Term (Years)"])
        self.paying = policy["Premium Payment Term (Years)"] * 12
        self.gap = 12 / policy["Premium Frequency"]
        mode = {1: "annual", 2: "half_yearly", 4: "quarterly", 12: "monthly"}
        factor = self.v["modal_factor_" + mode[policy["Premium Frequency"]]]
        self.instalment = policy["Annualised Premium"] * factor / policy["Premium Frequency"]
        self.payable = policy["Premium Frequency"] * policy["Premium Payment Term (Years)"]
        self.last = self.years * 12 - self.duration  # the step in which the policy matures
        age, r = policy["Age at Policy Start"], self.r
        self.multiple = r["death_multiple_1"]
        for part in "23":
            if age >= r["death_multiple_age_" + part]:
                self.multiple = r["death_multiple_" + part]
        self.paid_up = float(policy["Policy Status"] == 1)

    def scale(self, table, year, *key):
        """A table by year; the first and the last year hold beyond the ends."""
        years = [k[0] for k in table if k[1:] == key]
        return table[(between(year, min(years), max(years)), *key)]

    def year(self, t):
        month = self.duration + t
        return (month - 1) // 12 + 1 if month > 0 else 0

    def done(self, t):
        return (self.duration + t) // 12

    def due(self, t):
        month = self.duration + t
        return t > 0 and month <= self.paying and (month - 1) % self.gap == 0 and not self.paid_up

    def vests(self, t):
        return t > 0 and (self.duration + t) % 12 == 0 and t <= self.last and not self.paid_up

    def instalments(self, t):
        month = self.duration + t
        if self.paid_up:
            return self.policy["Premiums Paid To Date"] / self.instalment
        return min(self.payable, (month - 1) // self.gap + 1 if month > 0 else 0)

    def premiums(self, t):
        return self.instalments(t) * self.instalment

    def bonuses(self, rate):
        """Vested bonus at the opening and the close of each step, and what vests in it."""
        opening, vesting, closing = [], [], []
        held = self.policy["Vested Reversionary Bonus"]
        for t in range(self.last + 1):
            opening.append(held)
            vesting.append(rate * (self.amount + held) if self.vests(t) else 0.0)
            held += vesting[-1]
            closing.append(held)
        return opening, vesting, closing

    def terminal_rate(self, t, field):
        if self.done(t) < self.v["terminal_bonus_first_year"]:
            return 0.0
        return self.scale(self.terminal, self.done(t), self.v["variant_id"], field)

    def death(self, t, rate, opening):
        """The death benefit of a policy that still pays."""
        cover = max(
            self.amount,
            self.multiple * self.policy["Annualised Premium"],
            self.r["death_premium_floor"] * self.premiums(t),
        )
        part = (max(self.duration + t - 1, 0) % 12) / 12 * self.v["interim_bonus_on"]
        interim = rate * (self.amount + opening) * part if t > 0 and not self.paid_up else 0.0
        return cover + opening * (1 + self.terminal_rate(t, "terminal_in_force")) + interim

    def bonus_kept(self, t):
        """The part of the vested bonus that a surrender keeps."""
        first, done = self.v["bonus_sv_first_year"], self.done(t)
        low, high = self.v["bonus_sv_start_rate"], self.v["bonus_sv_maturity_rate"]
        if done < first:
            return 0.0
        return (
            high
            if done >= self.years
            else low + (high - low) * (done - first) / max(self.years - first, 1)
        )

    def premium_kept(self, t):
        """The part of the premiums that a surrender keeps."""
        year, given, final = self.year(t), self.r["gsv_prescribed_years"], self.r["gsv_final_years"]
        if year <= 1:
            return 0.0
        rate, top = (
            self.scale(self.kept, min(year, given), self.v["regime_id"]),
            self.r["gsv_final_rate"],
        )
        if year <= given:
            return rate
        if year > self.years - final:
            return top
        return rate + (top - rate) * (year - given) / max(self.years - given - final, 1)

    def lives(self, prudent):
        """Policies that pay (a) and paid-up policies (p), month by month."""
        rates, policy = self.rates, self.policy
        q_level = 1 + rates["reserving_margin_mortality"] * prudent
        exit_level = 1 + rates["reserving_margin_lapse"] * prudent
        a, p, rows = 1.0 - self.paid_up, self.paid_up, []
        empty = dict.fromkeys(("da", "dp", "sa", "sp", "conv", "lapse", "ma", "mp"), 0.0)
        rows.append({"a0": a, "p0": p, "a": a, "p": p, "q": 0.0, "stay": 0.0, **empty})
        for t in range(1, self.last + 1):
            month = self.duration + t
            age = policy["Age at Policy Start"] + (month - 1) // 12
            age = between(age - rates["female_setback_years"] * (policy["Gender"] == "F"), 1, 115)
            q = self.qx[age, "male"] * rates["mortality_experience_pct"] * policy["EMR"] * q_level
            q *= rates["smoker_loading"] if policy["Smoking Status"] == "S" else 1
            if self.done(t) < policy["Flat Extra Term (Years)"]:
                q += policy["Flat Extra"] / 1000
            q = monthly(min(q, 0.999))
            quit_rate = monthly(min(rates["paid_up_surrender_rate"] * exit_level, 0.99))
            annual = (
                self.scale(self.lapse, self.year(t), policy["Distribution Channel"]) * exit_level
            )
            stop = 1 - (1 - min(annual, 0.99)) ** (self.gap / 12) if self.due(t) else 0.0
            row = {
                "a0": a,
                "p0": p,
                "q": q,
                "stay": (1 - q) * (1 - quit_rate),
                "da": a * q,
                "dp": p * q,
            }
            left, early = a - row["da"], (month - 1) // 12 < self.r["paid_up_years"]
            row["lapse"] = left * stop if early else 0.0
            row["sa"] = 0.0 if early else left * stop * rates["cash_take_up"]
            row["conv"] = 0.0 if early else left * stop * (1 - rates["cash_take_up"])
            row["sa"] += left * quit_rate if month > self.paying else 0.0
            row["sp"] = (p - row["dp"]) * quit_rate
            a = left - row["sa"] - row["conv"] - row["lapse"]
            p = p - row["dp"] - row["sp"] + row["conv"]
            ends = t == self.last
            row["ma"], row["mp"] = a * ends, p * ends
            a, p = a - row["ma"], p - row["mp"]
            rows.append({**row, "a": a, "p": p})
        return rows

    def unit_values(self, lives, interest):
        """The value of 1 of vested bonus at the end of each step: paid on death and maturity,
        and in part on surrender."""
        value = [1.0] * (self.last + 1)
        for t in range(self.last - 1, -1, -1):
            row, held = lives[t + 1], lives[t]["a"] + lives[t]["p"]
            paid = row["da"] + row["dp"] + row["ma"] + row["mp"]
            paid += (row["sa"] + row["sp"]) * self.bonus_kept(t + 1)
            value[t] = (paid + (row["a"] + row["p"]) * value[t + 1]) / held / (1 + interest)
        return value

    def charges(self, t, prudent):
        """Commission rate, acquisition and maintenance expense of a month, and the price level."""
        rates, extra = self.rates, prudent
        level = (1 + rates["expense_inflation"] + rates["reserving_margin_inflation"] * extra) ** (
            t / 12
        )
        level *= 1 + rates["reserving_margin_expense"] * extra
        first = rates["acquisition_expense_fixed"]
        first += rates["acquisition_expense_pct_ap"] * self.policy["Annualised Premium"]
        channel = self.policy["Distribution Channel"]
        return (
            self.scale(self.commission, self.year(t), channel),
            first * level * (self.duration + t == 1),
            rates["maintenance_expense_pa"] / 12 * level,
            level,
        )

    def asset_shares(self, best, rate, interest):
        """The asset share per policy at the point where claims are paid, in each step."""
        opening, vesting, closing = self.bonuses(rate)
        unit, share = self.unit_values(best, interest), self.policy["Opening Asset Share"]
        at_claim, r, rates = [share], self.r, self.rates
        for t in range(1, self.last + 1):
            row = best[t]
            held = row["a0"] + row["p0"]
            commission, first, upkeep, level = self.charges(t, 0)
            premium = self.instalment * self.due(t) * row["a0"] / held
            claim = share + premium * (1 - commission) - first - upkeep
            at_claim.append(claim)
            if t == self.last:
                break
            died, quit_ = (row["da"] + row["dp"]) / held, (row["sa"] + row["sp"]) / held
            lapsed = row["lapse"] / held
            cost = died * (self.death(t, rate, opening[t]) - claim)
            cost += quit_ * (self.surrender(t, closing[t], claim) - claim) - lapsed * claim
            cost += (died + quit_) * rates["claim_expense"] * level
            cost += vesting[t] * unit[t] * row["a0"] / held * r["shareholder_fraction"]
            capital = r["solvency_factor_reserve"] * max(claim, 0)
            capital += r["solvency_factor_sum_at_risk"] * max(0, self.amount + closing[t] - claim)
            cost += rates["hurdle_rate"] / 12 * r["control_level"] * capital
            share = claim - cost / (1 - died - quit_ - lapsed)
            share *= 1 + ((1 + self.earned) ** (1 / 12) - 1) * (1 - rates["tax_rate"])
        return at_claim

    def surrender(self, t, vested, claim):
        """The cash value of a policy that still pays: the guaranteed one or the asset share."""
        guaranteed = self.premium_kept(t) * self.premiums(t) + self.bonus_kept(t) * vested
        return max(guaranteed, claim)


def flows(contract, lives, rate, prudent, interest, at_claim, static):
    """What each month pays and brings in per policy at the start, and cash values."""
    c, policy = contract, contract.policy
    opening, vesting, closing = c.bonuses(rate)
    unit, rows = c.unit_values(lives, interest), []
    cover = c.paid_up * policy["Paid Up Sum Assured"]
    bonus = c.paid_up * policy["Vested Reversionary Bonus"]
    for t in range(c.last + 1):
        row = lives[t]
        cash = c.surrender(t, static[t], at_claim[t])
        if t == 0:
            rows.append({"net": 0.0, "death": 0.0, "surrender": 0.0, "maturity": 0.0, "cash": cash})
            continue
        # Paid-up policies are followed as a stock; their benefit is the average one.
        per = 1 / row["p0"] if row["p0"] > 1e-9 else 0.0
        reduced, held = cover * per, bonus * per
        part = reduced / c.amount
        paid = part * c.payable * c.instalment
        extra = 1 + c.terminal_rate(t, "terminal_paid_up")
        on_death = max(reduced, c.r["death_premium_floor"] * paid) + held * extra
        kept = c.premium_kept(t) * paid + c.bonus_kept(t) * held
        death = row["da"] * c.death(t, rate, opening[t]) + row["dp"] * on_death * (reduced > 0)
        surrender = row["sa"] * cash + row["sp"] * max(kept, at_claim[t] * part)
        full = 2 * c.amount + closing[t] * (1 + c.terminal_rate(t, "terminal_in_force"))
        maturity = row["ma"] * full + row["mp"] * (2 * reduced + held * extra) * (t == c.last)
        commission, first, upkeep, level = c.charges(t, prudent)
        premium = c.instalment * c.due(t) * row["a0"]
        start = (
            premium * commission + first * row["a0"] + upkeep * (row["a0"] + row["p0"]) - premium
        )
        settled = sum(row[key] for key in ("da", "dp", "sa", "sp", "ma", "mp"))
        end = death + surrender + maturity + c.rates["claim_expense"] * level * settled
        end += vesting[t] * unit[t] * row["a"] * c.r["shareholder_fraction"]
        rows.append(
            {
                "net": start * (1 + interest) + end,
                "death": death,
                "surrender": surrender,
                "maturity": maturity,
                "cash": cash,
            }
        )
        joined = min(1, c.instalments(t) / c.payable) * c.amount
        cover = cover * row["stay"] + row["conv"] * joined
        bonus = bonus * row["stay"] + row["conv"] * closing[t]
    return rows


def calculate(policies, tables, run):
    """Benefits and the liability per policy on best estimate, and the reserve per policy."""
    found = []
    for policy in policies:
        c, name = Contract(policy, tables, run), policy["Policy Number"]
        interest = (1 + c.earned) ** (1 / 12) - 1
        valuation = (1 + c.rates["valuation_rate"]) ** (1 / 12) - 1
        best, prudent = c.lives(0), c.lives(1)
        at_claim = c.asset_shares(best, c.b["rate_be"], interest)
        static = c.bonuses(c.b["rate_be"])[2]
        cash = flows(c, best, c.b["rate_be"], 0, interest, at_claim, static)
        for t in range(1, c.last + 1):
            for key in ("death", "surrender", "maturity"):
                found.append((name, f"CASHFLOWS_{key.upper()}_OUTGO_BE", t, cash[t][key]))
        later = 0.0
        for t in range(c.last - 1, -1, -1):
            later = (later + cash[t + 1]["net"]) / (1 + interest)
            held = best[t]["a"] + best[t]["p"]
            found.append((name, "CASHFLOWS_LIABILITY_PP_BE", t, later / held))
        cash, later = flows(c, prudent, c.b["rate_reserving"], 1, valuation, at_claim, static), 0.0
        for t in range(c.last - 1, -1, -1):
            held = prudent[t]["a"] + prudent[t]["p"]
            alone = (later + cash[t + 1]["net"]) / (1 + valuation) / held
            reserve = max(alone, c.r["reserve_floor"], cash[t]["cash"])
            found.append((name, "CASHFLOWS_RESERVE_PP_RESERVING", t, reserve))
            later = reserve * held
    return [dict(zip(("Policy", "Column", "Step", "Value"), row, strict=True)) for row in found]
