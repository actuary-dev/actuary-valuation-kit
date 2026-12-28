"""The Solvency II life underwriting risks: each sudden change, now and at each later year end.

Section 3 of docs/solvency-ii.md. A change that happens at the end of year y is projected as it
is: the product's own formulas run with the changed rates from month 12 y + 1, on the policies
that the best estimate expects to be there. The loss is the rise in the net best estimate.
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace

import numpy as np

from avk.inputs.policies import dates
from avk.model.emit.common import BLOCK
from avk.model.executor import KernelInputs
from avk.model.kernel import Kernel
from avk.model.measures.reductions import pv, quadratic
from avk.model.measures.stress import Array
from avk.products.registry import ProductFactory
from avk.runs.cases import Case, Shock, case_parameters
from avk.runs.check import CheckReport, check_decrements
from avk.runs.solvency_ii_cashflows import (
    CASHFLOWS,
    Value,
    on_curve,
    present_values,
    values_at,
)
from avk.runs.solvency_ii_formulas import ADDED
from avk.runs.stages import stage
from avk.runs.stress_capital import _blocks_per_call, _grids, _lower_batch
from avk.runs.valuation import kernel_label

RISKS = ("mortality", "longevity", "disability", "expense", "revision", "lapse", "catastrophe")
# Delegated Regulation 136(3), in the order of RISKS.
CORRELATION = np.array(
    [
        [1.00, -0.25, 0.25, 0.25, 0.00, 0.00, 0.25],
        [-0.25, 1.00, 0.00, 0.25, 0.25, 0.25, 0.00],
        [0.25, 0.00, 1.00, 0.50, 0.00, 0.00, 0.25],
        [0.25, 0.25, 0.50, 1.00, 0.50, 0.50, 0.25],
        [0.00, 0.25, 0.00, 0.50, 1.00, 0.00, 0.00],
        [0.00, 0.25, 0.00, 0.50, 0.00, 1.00, 0.25],
        [0.25, 0.00, 0.25, 0.25, 0.00, 0.25, 1.00],
    ]
)
LAPSES = ("lapse_up", "lapse_down", "lapse_mass")
LOSSES = ("mortality", "longevity", "disability", "expense", "revision", *LAPSES, "catastrophe")
# The article chooses the policies whose technical provisions rise; these three take them all.
EVERY_POLICY = frozenset({"disability", "expense", "revision"})
MORTALITY_UP, MORTALITY_DOWN = 1.15, 0.80  # 137(1), 138(1)
DISABILITY_FIRST_YEAR, DISABILITY_LATER = 1.35, 1.25  # 139(a) and (b)
EXPENSE_LEVEL, EXPENSE_INFLATION = 1.10, 0.01  # 140(a) and (b)
REVISION = 0.03  # 141
LAPSE_UP, LAPSE_DOWN, LARGEST_FALL = 1.5, 0.5, 0.20  # 142(2) and (3)
MASS_LAPSE, MASS_LAPSE_GROUP = 0.40, 0.70  # 142(6)(b) and (a)
CATASTROPHE = 0.0015  # 143(1)

# An accidental death rider pays on deaths, and its accident rate is the engine's morbidity.
DEATH_RATES = {"ACCIDENTAL_DEATH_RIDER": ("mortality", "morbidity")}
DISABILITY = ("CRITICAL_ILLNESS_RIDER", "DISABILITY_RIDER")


def life_cases(product: str, start: int, months: int) -> dict[str, Case]:
    """The changes that need a projection, each beginning in month `start`."""
    last, year = months - 1, min(start + 11, months - 1)

    def lasting(multiple: float, fall: float = 1.0) -> Shock:
        return _windows(Shock(0.0, multiple, start, last, fall))

    deaths = DEATH_RATES.get(product, ("mortality",))
    shocks: dict[str, dict[str, Shock]] = {
        "mortality": dict.fromkeys(deaths, lasting(MORTALITY_UP)),
        "longevity": dict.fromkeys(deaths, lasting(MORTALITY_DOWN)),
        "catastrophe": dict.fromkeys(deaths, _windows(Shock(CATASTROPHE, 1.0, start, year))),
    }
    if product in DISABILITY:
        first = Shock(0.0, DISABILITY_FIRST_YEAR, start, year)
        later = (Shock(0.0, DISABILITY_LATER, year + 1, last),) if year < last else ()
        shocks["disability"] = {"morbidity": _windows(first, *later)}
    if CASHFLOWS[product].expenses is None:
        shocks["expense"] = {
            "expense": lasting(EXPENSE_LEVEL),
            "inflation": Shock(EXPENSE_INFLATION, 1.0, start, last),
        }
    if CASHFLOWS[product].surrender:
        shocks["lapse_up"] = {"lapse": lasting(LAPSE_UP)}
        shocks["lapse_down"] = {"lapse": lasting(LAPSE_DOWN, LARGEST_FALL)}
    return {name: Case(name, changed) for name, changed in shocks.items()}


def _windows(*shocks: Shock) -> Shock:
    return Shock(0.0, 1.0, windows=shocks)


# What the other modules need of a product at each year end: the policies with a cashflow still to
# come, their best estimate and recoverable, premiums and unit-linked expenses of the year before
# (of the first year, at the valuation date), the value of future bonuses and the capital at risk.
EXPOSURES = (
    "policies",
    "best_estimate",
    "recoverable",
    "premiums",
    "linked_expenses",
    "bonuses",
    "at_risk",
)


@dataclass(frozen=True)
class RunOff:
    """One product at the end of years 0, 1, 2, ...: its loss for each change over the policies that
    count, after reinsurance and before it, and its exposures."""

    net: dict[str, Array]
    gross: dict[str, Array]
    exposures: dict[str, Array]

    @classmethod
    def nil(cls, years: int) -> "RunOff":
        net, gross, exposures = (
            {name: np.zeros(years) for name in names} for names in (LOSSES, LOSSES, EXPOSURES)
        )
        return cls(net, gross, exposures)

    def today(self) -> "RunOff":
        """The valuation date alone."""
        net, gross, exposures = (
            {name: values[:1] for name, values in part.items()}
            for part in (self.net, self.gross, self.exposures)
        )
        return RunOff(net, gross, exposures)

    def add(self, name: str, year: int, net: Array, gross: Array) -> None:
        self.net[name][year] = _add_blocks(self.net[name][year], net)
        self.gross[name][year] = _add_blocks(self.gross[name][year], gross)


def run_off(
    child: CheckReport,
    factory: ProductFactory,
    kernel: Kernel,
    spots: Array,
    parameters: Mapping[str, float | Array],
    *,
    years: int,
    mass_lapse: float = MASS_LAPSE,
    revision: bool = False,
) -> RunOff:
    """One product's losses and exposures at the end of each of the first `years` years."""
    assert child.points is not None
    report, rates = on_curve(child, spots)
    months, product = len(rates), factory.made_from
    flows, size = CASHFLOWS[product], child.config.batch_size
    names = {name: kernel_label(kernel, *key) for name, key in flows.sources().items()}
    extra = {name: kernel_label(kernel, *key) for name, key in flows.extra_sources().items()}
    if flows.ceded is not None:
        names |= {name: extra[name] for name in flows.treaty()}
    losses = RunOff.nil(years)

    def changed(case: Case) -> dict[str, float | Array]:
        lapse = child.config.dynamic_lapse
        return {**parameters, **case_parameters(case, months, dynamic_lapse=lapse)}

    for case in life_cases(product, 1, months).values():
        check_decrements(child, changed(case))
    policies, started = child.points.frame.height, _started(child)
    chunk = BLOCK * _blocks_per_call(2 * len(names) + len(extra) + 4, months)
    for lo in range(0, policies, chunk):
        inputs = _lower_batch(report, kernel, parameters, lo, min(lo + chunk, policies))
        grid = _grids(kernel, inputs, {**extra, **names}, batch_size=size)
        with stage("measurement"):
            base = present_values(factory, grid, rates)
            direct = {"lapse_mass": _mass_lapse(factory, grid, base, rates, mass_lapse)}
            if revision:
                direct["revision"] = (REVISION * _payments(child, grid, rates, lo),) * 2
            if flows.expenses is not None:
                inflation = report.contexts[flows.basis].params["expense_inflation"]
                direct["expense"] = (_expense_rise(flows.expenses, grid, rates, inflation),) * 2
            own = started[lo : lo + len(base.gross)]
            exposures = _exposures(factory, grid, base, rates, own)
        for year in range(years):
            month = 12 * year
            for name, values in exposures.items():
                total = losses.exposures[name]
                total[year] = _add_blocks(total[year], values[:, month])
            if month + 1 >= months or not exposures["policies"][:, month].any():
                continue
            for name, (net, gross) in direct.items():
                losses.add(name, year, net[:, month], gross[:, month])
            before = values_at(factory, grid, rates, month)
            for name, case in life_cases(product, month + 1, months).items():
                values = changed(case)
                if name == "catastrophe" and ADDED in kernel.layout.monthly_params:
                    values |= {ADDED: values["mortality_add"], "mortality_add": np.zeros(months)}
                run = _with_parameters(inputs, kernel, values)
                shocked = _grids(kernel, run, names, batch_size=size)
                with stage("measurement"):
                    after = values_at(
                        factory, _with_the_treaty(factory, grid, shocked), rates, month
                    )
                    counts = (after[0] > before[0]) | (name in EVERY_POLICY)
                    gross, net = (
                        np.where(counts, new - old, 0.0)
                        for new, old in zip(after, before, strict=True)
                    )
                    losses.add(name, year, net, gross)
    return losses


def _with_parameters(
    inputs: KernelInputs, kernel: Kernel, parameters: Mapping[str, float | Array]
) -> KernelInputs:
    """The same policies and tables with another set of run parameters."""
    layout = kernel.layout
    return replace(
        inputs,
        run_params={name: float(parameters[name]) for name in layout.run_params},
        curves={
            **inputs.curves,
            **{name: np.asarray(parameters[name]) for name in layout.monthly_params},
        },
    )


def _add_blocks(total: float, values: Array) -> float:
    """`total` plus the policies' values in fixed blocks, whatever the batch."""
    for lo in range(0, len(values), BLOCK):
        total += float(values[lo : lo + BLOCK].sum())
    return total


def _with_the_treaty(
    factory: ProductFactory, grid: Mapping[str, Array], shocked: Mapping[str, Array]
) -> Mapping[str, Array]:
    """The changed cashflows with the premium and the ceded amount that the treaty fixes for each
    policy in force. The engine would move the reinsurer's rate with the insurer's own, and the
    ceded amount with the reserve."""
    flows = CASHFLOWS[factory.made_from]
    if flows.ceded is None:
        return shocked
    lives, events = flows.treaty()
    before, after = grid[lives], shocked[lives]
    staying = np.divide(after, before, out=np.zeros_like(after), where=before > 0)
    premiums, recoveries = flows.ceded
    return {
        **shocked,
        premiums: grid[premiums] * staying,
        recoveries: grid["reins_sum_assured"] * shocked[events],
    }


def _mass_lapse(
    factory: ProductFactory, grid: Mapping[str, Array], base: Value, rates: Array, share: float
) -> tuple[Array, Array]:
    """The strain at each month end if `share` of the policies surrendered on the spot, after
    and before reinsurance."""
    flows = CASHFLOWS[factory.made_from]
    paid, count = np.zeros(base.gross.shape), np.zeros(base.gross.shape)
    for lives, amount in flows.surrender:
        if amount is not None:
            paid += np.nan_to_num(grid[lives] * grid[amount])  # no amount once nobody is left
            if amount == "sv":
                paid[:, 0] = grid[lives][:, 0] * _credit_life_today(grid)
        count += grid[lives]
    if flows.units is not None:
        paid += grid[flows.units]
    if "claim_stock" in grid:
        paid += _claims_in_payment(grid, rates)  # claimants stay, so nothing changes for them
    counts = (count > 0) & (paid > base.gross)
    net, gross = (np.where(counts, share * (paid - value), 0.0) for value in (base.net, base.gross))
    return net, gross


def _credit_life_today(grid: Mapping[str, Array]) -> Array:
    """CREDIT_LIFE's surrender value at the valuation date. The product's own column pays on the
    cover of the month, which begins a month later, so it falls back from the next month's value."""
    left = grid["term_months"][:, 0] - grid["policy_month"][:, 0]
    month_later = grid["sv"][:, 1] / np.maximum(left - 1, 1)
    return np.where(grid["policy_month"][:, 0] > 0, left * month_later, 0.0)


def _started(child: CheckReport) -> Array:
    """Whether each policy has begun by the valuation date."""
    assert child.points is not None
    frame = child.points.frame
    column = next(c for c in ("Policy_start_date", "Policy Start Date") if c in frame.columns)
    start = dates(column, frame.schema[column])
    started: Array = frame.select(start <= child.config.valuation_date).to_series().to_numpy()
    return started


def _exposures(
    factory: ProductFactory, grid: Mapping[str, Array], base: Value, rates: Array, started: Array
) -> dict[str, Array]:
    """The exposures of each policy at each month end."""
    flows, shape = CASHFLOWS[factory.made_from], base.gross.shape
    amount, insured = np.zeros(shape), np.zeros(shape, dtype=bool)
    for lives, benefit, sign in flows.at_risk:
        part = np.nan_to_num(grid[lives][:, :-1] * grid[benefit][:, 1:])
        amount[:, :-1] += sign * part
        insured[:, :-1] |= part > 0
    if flows.units is not None:
        amount += grid[flows.units]
    premiums = np.zeros(shape) if flows.premiums is None else grid[flows.premiums]
    expenses = sum((grid[name] for name in flows.linked_expenses), np.zeros(shape))
    # A policy may be worth nothing and still have a benefit to insure.
    left = np.maximum.accumulate(((base.gross != 0) | insured)[:, ::-1], axis=1)[:, ::-1]
    amount[:, 0] *= started  # nothing is payable today on a policy that starts later
    return {
        "policies": left.astype(np.float64),
        "best_estimate": base.gross,
        "recoverable": base.recoverable,
        "premiums": _last_year(premiums),
        "linked_expenses": _last_year(expenses),
        "bonuses": _future_bonuses(grid, rates) if "rb_vested" in grid else np.zeros(shape),
        "at_risk": np.where(amount > 0, np.maximum(amount - base.net, 0.0), 0.0),
    }


def _last_year(flows: Array) -> Array:
    """The sum of the last 12 months at each month end; at the start, of the 12 to come."""
    running = np.cumsum(flows, axis=1)
    total = running.copy()
    total[:, 12:] -= running[:, :-12]
    total[:, 0] = running[:, min(12, running.shape[1] - 1)] - flows[:, 0]
    return total


def _future_bonuses(grid: Mapping[str, Array], rates: Array) -> Array:
    """The value at each month end of the bonuses not declared by then."""
    terminal = grid["pup_rb_open"] * grid["pup_tb_rate"]
    paid = (
        grid["deaths_active"] * (grid["death_benefit"] - grid["sa_on_death"])
        + grid["maturities_active"]
        * (grid["maturity_benefit"] - grid["guaranteed_benefit"] + grid["rb_vested"])
        + (grid["deaths_paid_up"] + grid["maturities_paid_up"]) * terminal
    )
    claims = pv(grid["deaths_active"] + grid["maturities_active"], rates)
    result: Array = pv(paid, rates) - grid["rb_vested"] * claims
    return result


def _claims_in_payment(grid: Mapping[str, Array], rates: Array) -> Array:
    """The value of the premiums waived for claimants, who cannot surrender."""
    waived, q, stock = grid["base_premium_due"], grid["q"], grid["claim_stock"]
    value = np.zeros(stock.shape)
    for t in range(stock.shape[1] - 1, 0, -1):
        value[:, t - 1] = (waived[:, t] + (1 - q[:, t]) * value[:, t]) / (1 + rates[t])
    return stock * value


def _payments(child: CheckReport, grid: Mapping[str, Array], rates: Array, first: int) -> Array:
    """The value at each month end of the annuity payments still to come."""
    assert child.points is not None
    outgo = grid["payment_outgo"]
    advance = child.points.frame["Payment_Advance"].cast(float).to_numpy()
    at_start = outgo * advance[first : first + len(outgo), None]
    return pv(at_start, rates, start=True) + pv(outgo - at_start, rates)


def _expense_rise(
    parts: tuple[tuple[str, ...], tuple[str, ...]],
    grid: Mapping[str, Array],
    rates: Array,
    inflation: float,
) -> Array:
    """The rise in the value of expenses whose level and inflation both change at each month end.

    Expenses that grow by a factor more each month are worth what the unchanged ones are worth
    at a discount rate that is lower by that factor."""
    at_start, at_end = (sum((grid[name] for name in names), np.zeros(1)) for names in parts)
    growth = ((1 + inflation + EXPENSE_INFLATION) / (1 + inflation)) ** (1 / 12)
    faster = (1 + rates) / growth - 1
    after = pv(at_end, faster) + growth * pv(at_start, faster, start=True)
    rise: Array = EXPENSE_LEVEL * after - pv(at_end, rates) - pv(at_start, rates, start=True)
    return rise


def life_capital(
    losses: Mapping[str, Array], decisive: Mapping[str, Array] | None = None
) -> dict[str, Array]:
    """The capital of each risk and of all life risks together, year by year. `decisive` are the
    losses that choose among the three lapse changes, when they are others (DR 142)."""
    capital = {name: np.maximum(losses[name], 0.0) for name in RISKS if name != "lapse"}
    capital |= {name: np.maximum(losses[name], 0.0) for name in LAPSES}
    chosen = np.argmax([(decisive or losses)[name] for name in LAPSES], axis=0)
    capital["lapse"] = np.choose(chosen, [capital[name] for name in LAPSES])
    stack = np.stack([capital[name] for name in RISKS], axis=-1)
    capital["life"] = np.sqrt(np.maximum(quadratic(stack, CORRELATION), 0.0))
    return capital
