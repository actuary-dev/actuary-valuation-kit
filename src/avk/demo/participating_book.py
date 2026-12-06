"""Invented participating demo book: fixed archetypes for every mechanism of design 5.18,
random policies within the eligibility limits, and one invalid record per rule.

History is derived, not drawn: instalments paid follow the duration and status, vested
bonus compounds the declared rate of each anniversary's calendar year, and the opening
asset share accumulates instalments net of costs at the historic fund return. Pricing
and history use bounded NumPy batches, with the history rolled forward by policy month.
"""

import json
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from avk.demo.mortality import base_mortality
from avk.demo.participating import (
    CHANNEL_COMMISSION,
    FIRST_DECLARATION,
    IFRS17_SETTINGS,
    LAST_DECLARATION,
    PARAMETERS,
    PRICING_DISPERSION,
    PRICING_INTEREST,
    PRICING_REVERSIONARY,
    REGIMES,
    VARIANTS,
    YEARS,
    commission_rate,
    declared_rate,
    stress_set,
    terminal_rates,
)
from avk.products.participating.bindings import BONUS_RATES_TABLE, CODE, MODES, POLICY_TABLE
from avk.runs.par_scenarios import generate_par_scenarios

VALUATION = date(2025, 12, 31)
VARIANT_NAMES = tuple(VARIANTS)
DEATH_PREMIUM_FLOOR = REGIMES["IRDAI_2024"]["death_premium_floor"]
BATCH_SIZE = 2048  # bound the working size of the month-by-policy arrays

# Archetypes (design 5.18): purpose, variant index, start, age, gender, smoker, term,
# ppt, frequency, AP, SA, status, instalments paid when paid-up, scaling, extras.
Archetype = tuple[str, int, str, int, str, str, int, int, int, float, float, int, int, float]
ARCHETYPES: tuple[Archetype, ...] = (
    ("new business", 0, "2025-12-31", 35, "M", "NS", 20, 20, 1, 90000, 1000000, 0, 0, 1.0),
    (
        "105% of premiums floor",
        0,
        "2024-12-31",
        40,
        "M",
        "NS",
        15,
        15,
        1,
        200000,
        1400000,
        0,
        0,
        1.0,
    ),
    ("7x AP floor", 0, "2023-12-31", 45, "M", "NS", 12, 12, 1, 100000, 600000, 0, 0, 1.0),
    ("completed years 9", 0, "2016-12-31", 30, "F", "NS", 20, 20, 1, 106000, 1200000, 0, 0, 1.0),
    ("completed years 11", 0, "2014-12-31", 38, "F", "NS", 20, 20, 1, 142000, 1600000, 0, 0, 1.0),
    (
        "limited pay after its term",
        0,
        "2013-12-31",
        36,
        "M",
        "NS",
        20,
        10,
        1,
        196000,
        1500000,
        0,
        0,
        1.0,
    ),
    ("paid-up early", 0, "2016-12-31", 34, "M", "NS", 20, 20, 1, 86000, 960000, 1, 4, 1.0),
    ("paid-up late", 0, "2007-06-30", 40, "F", "NS", 20, 20, 1, 117000, 1300000, 1, 12, 1.0),
    ("duration 18 months", 0, "2024-06-30", 33, "M", "NS", 20, 20, 1, 81000, 900000, 0, 0, 1.0),
    ("SSV crossover", 0, "2021-12-31", 37, "M", "NS", 20, 20, 1, 125000, 1400000, 0, 0, 1.0),
    ("maximum entry age", 0, "2020-12-31", 60, "M", "NS", 15, 15, 1, 166000, 1500000, 0, 0, 1.0),
    (
        "minimum age, maximum term",
        0,
        "2025-12-31",
        18,
        "F",
        "NS",
        30,
        30,
        1,
        57000,
        750000,
        0,
        0,
        1.0,
    ),
    ("monthly mode", 0, "2019-12-31", 31, "M", "NS", 20, 20, 12, 64000, 720000, 0, 0, 1.0),
    (
        "asset share below guarantee",
        0,
        "2012-12-31",
        44,
        "M",
        "NS",
        20,
        20,
        1,
        138000,
        1500000,
        0,
        0,
        0.62,
    ),
    (
        "asset share above guarantee",
        0,
        "2011-12-31",
        29,
        "F",
        "NS",
        20,
        20,
        1,
        113000,
        1275000,
        0,
        0,
        1.28,
    ),
    ("revived", 0, "2017-12-31", 39, "M", "NS", 20, 20, 1, 100000, 1100000, 2, 0, 1.0),
    (
        "second variant, half-yearly, smoker",
        1,
        "2018-12-31",
        32,
        "M",
        "S",
        20,
        20,
        2,
        134000,
        1500000,
        0,
        0,
        1.0,
    ),
    (
        "second variant, quarterly, limited 5",
        1,
        "2022-12-31",
        40,
        "F",
        "NS",
        15,
        5,
        4,
        300000,
        1290000,
        0,
        0,
        1.0,
    ),
    (
        "quarterly, long duration",
        0,
        "2010-12-31",
        42,
        "M",
        "NS",
        25,
        25,
        4,
        150000,
        1800000,
        0,
        0,
        1.0,
    ),
    (
        "second variant, limited 10 after its term",
        1,
        "2014-06-30",
        50,
        "M",
        "NS",
        20,
        10,
        1,
        180000,
        1600000,
        0,
        0,
        1.0,
    ),
)
# Archetype extras: (index, column, value).
EXTRAS = (
    (10, "EMR", 1.5),
    (10, "Underwriting Class", 1),
    (13, "Flat Extra", 1.5),
    (13, "Flat Extra Term (Years)", 5),
    (13, "Underwriting Class", 1),
    (19, "Distribution Channel", 1),
)
REVIVED_STATUS_MONTHS, REVIVED_REVIVAL_MONTHS = 30, 6  # months before the valuation date


def _months_back(months: np.ndarray) -> pl.Series:
    """Valuation date less whole months (month ends clip): whole months elapsed = months."""
    frame = pl.DataFrame({"months": months.astype(np.int64)})
    return frame.select(
        pl.lit(VALUATION)
        .dt.offset_by(pl.lit("-") + pl.col("months").cast(pl.String) + "mo")
        .alias("start")
    ).to_series()


def _instalment(book: pl.DataFrame) -> np.ndarray:
    frequency = book["frequency"].to_numpy()
    variant = book["variant"].to_numpy()
    modal = np.select(
        [frequency == f for f in MODES],
        [
            np.array([VARIANTS[v][f"modal_factor_{m}"] for v in VARIANT_NAMES])[variant]
            for m in MODES.values()
        ],
    )
    return np.asarray(book["premium"].to_numpy() * modal / frequency)


def _monthly_mortality(book: pl.DataFrame, month: np.ndarray) -> np.ndarray:
    """Apply the demo BE mortality basis to issue ages and policy months."""
    age = book["age"].to_numpy() + (month - 1) // 12
    age -= int(PARAMETERS["female_setback_years"]) * (book["gender"].to_numpy() == "F")
    scale = np.array([base_mortality(age) for age in range(116)])
    q = scale[np.clip(age, 1, 115)] * PARAMETERS["mortality_experience_pct"]
    q *= np.where(book["smoker"].to_numpy() == "S", PARAMETERS["smoker_loading"], 1.0)
    q *= book["EMR"].to_numpy()
    extra_applies = month // 12 < book["Flat Extra Term (Years)"].to_numpy()
    q += extra_applies * book["Flat Extra"].to_numpy() / 1000
    return np.asarray(1 - (1 - np.minimum(q, 0.999)) ** (1 / 12))


def _minimum_death_cover(book: pl.DataFrame) -> np.ndarray:
    regime = REGIMES["IRDAI_2024"]
    age = book["age"].to_numpy()
    multiple = np.select(
        [age >= regime["death_multiple_age_3"], age >= regime["death_multiple_age_2"]],
        [regime["death_multiple_3"], regime["death_multiple_2"]],
        regime["death_multiple_1"],
    )
    return np.asarray(multiple * book["premium"].to_numpy())


def _terminal_scales() -> np.ndarray:
    return np.array(
        [[terminal_rates(name, year) for name in VARIANT_NAMES] for year in range(YEARS + 1)]
    )


def _price_sum_assured(book: pl.DataFrame) -> np.ndarray:
    """Solve issue EPV of benefits = issue EPV of loaded premiums for a batch."""
    term = book["term"].to_numpy() * 12
    month = np.arange(1, int(term.max()) + 1)[:, None]
    elapsed = (month - 1) // 12
    variant = book["variant"].to_numpy()
    within_term = month <= term
    gap = 12 // book["frequency"].to_numpy()
    due = (month <= book["ppt"].to_numpy() * 12) & ((month - 1) % gap == 0)
    premiums = _instalment(book) * due
    commissions = np.array([commission_rate(y) for y in range(1, YEARS + 1)])[elapsed]
    commissions = commissions * np.array(CHANNEL_COMMISSION)[book["Distribution Channel"]]

    q = _monthly_mortality(book, month)
    survival = np.cumprod(1 - q, axis=0)
    opening_survival = np.vstack((np.ones(book.height), survival[:-1]))
    opening_pv = opening_survival * (1 + PRICING_INTEREST) ** (-(month - 1) / 12)
    closing_pv = opening_survival * (1 + PRICING_INTEREST) ** (-month / 12)
    death_weight = closing_pv * q * within_term
    maintenance = (
        PARAMETERS["maintenance_expense_pa"]
        / 12
        * (1 + PARAMETERS["expense_inflation"]) ** (month / 12)
    )
    acquisition = (
        PARAMETERS["acquisition_expense_fixed"]
        + PARAMETERS["acquisition_expense_pct_ap"] * book["premium"].to_numpy()
    )
    budget = (
        (opening_pv * premiums * (1 - commissions)).sum(axis=0)
        - (closing_pv * within_term * (maintenance + q * PARAMETERS["claim_expense"])).sum(axis=0)
        - acquisition
    )
    scales = _terminal_scales()
    scale = scales[month // 12, variant, 0]
    vested = (1 + PRICING_REVERSIONARY) ** elapsed - 1
    interim_on = np.array([v["interim_bonus_on"] for v in VARIANTS.values()])[variant]
    interim = PRICING_REVERSIONARY * interim_on * (1 + vested) * ((month - 1) % 12) / 12
    maturity = 1 + (1 + scales[term // 12, variant, 0]) * (
        (1 + PRICING_REVERSIONARY) ** (term / 12) - 1
    )
    index = (term - 1, np.arange(book.height))
    bonus_and_maturity_pv = (death_weight * (vested * (1 + scale) + interim)).sum(
        axis=0
    ) + maturity * closing_pv[index] * (1 - q[index])
    floor = np.maximum(_minimum_death_cover(book), DEATH_PREMIUM_FLOOR * premiums.cumsum(axis=0))
    # With no floors the price is an upper bound. Each piecewise linear solve
    # can only lower it, so retain previously binding floors at segment boundaries.
    price = budget / (bonus_and_maturity_pv + death_weight.sum(axis=0))
    binding = np.zeros(floor.shape, dtype=bool)
    previous_count = np.zeros(book.height, dtype=np.int64)
    while True:
        binding |= (floor > price) & within_term
        count = binding.sum(axis=0)
        if np.array_equal(count, previous_count):
            return np.asarray(price)
        price = (budget - (death_weight * binding * floor).sum(axis=0)) / (
            bonus_and_maturity_pv + (death_weight * ~binding).sum(axis=0)
        )
        previous_count = count


def _random_part(count: int, seed: int) -> pl.DataFrame:
    rng = np.random.default_rng(np.random.SeedSequence([seed, 6]))
    variant = (rng.random(count) < 0.2).astype(np.int64)  # 20% the second variant
    limits = {
        k: np.array([VARIANTS[v][k] for v in VARIANT_NAMES])[variant]
        for k in VARIANTS[VARIANT_NAMES[0]]
    }
    age = rng.integers(limits["min_entry_age"], limits["max_entry_age"] + 1)
    longest = np.minimum(limits["max_term"], limits["max_maturity_age"] - age)
    term = rng.integers(limits["min_term"], longest + 1)
    limited = np.stack([limits[f"limited_ppt_{k}"] for k in range(1, 5)], axis=1)
    usable = (limited > 0) & (limited < term[:, None])
    pick = rng.integers(0, 4, count)
    chosen = limited[np.arange(count), pick]
    ppt = np.where((rng.random(count) < 0.3) & usable[np.arange(count), pick], chosen, term)
    frequency = rng.choice(np.array([1, 2, 4, 12]), count, p=[0.5, 0.15, 0.15, 0.2])
    minimum = np.select(
        [frequency == f for f in MODES],
        [limits[f"min_premium_{m}"] for m in MODES.values()],
    )
    premium = np.maximum(np.round(rng.uniform(20000, 400000, count), -3), minimum)
    dispersion = rng.uniform(1 - PRICING_DISPERSION, 1 + PRICING_DISPERSION, count)
    available = np.minimum(term * 12 - 1, (VALUATION.year - FIRST_DECLARATION) * 12 + 11)
    duration = np.floor(rng.random(count) * (available + 1)).astype(np.int64)
    gap = 12 // frequency
    due = np.minimum(np.ceil(duration / gap).astype(np.int64), frequency * ppt)
    draw = rng.random(count)
    can_pay_up = due > 2 * frequency
    status = np.where(
        can_pay_up & (draw < 0.04), 1, np.where((duration >= 36) & (draw > 0.98), 2, 0)
    )
    paid_up = np.floor(2 * frequency + rng.random(count) * np.maximum(due - 2 * frequency, 0))
    scaling = np.select([draw < 0.06, draw > 0.94], [0.7, 1.25], 1.0)
    extra = rng.random(count)
    emr = np.select([extra < 0.03, extra < 0.05], [1.5, 1.25], 1.0)
    book = pl.DataFrame(
        {
            "variant": variant,
            "duration": duration,
            "age": age,
            "gender": np.where(rng.random(count) < 0.5, "M", "F"),
            "smoker": np.where(rng.random(count) < 0.15, "S", "NS"),
            "term": term,
            "ppt": ppt,
            "frequency": frequency,
            "premium": premium.astype(np.float64),
            "status": status,
            "paid_up_after": np.where(status == 1, paid_up, 0).astype(np.int64),
            "scaling": scaling,
            "EMR": emr,
            "Underwriting Class": (emr > 1).astype(np.int64),
            "Flat Extra": np.where(extra > 0.97, 2.0, 0.0),
            "Flat Extra Term (Years)": np.where(extra > 0.97, 5, 0),
            "Distribution Channel": (rng.random(count) < 0.3).astype(np.int64),
            "Profitability Group": rng.integers(0, 3, count),
        }
    )
    priced = np.concatenate([_price_sum_assured(batch) for batch in book.iter_slices(BATCH_SIZE)])
    sum_assured = np.maximum(np.round(priced * dispersion, -4), limits["min_sum_assured"])
    return book.with_columns(pl.Series("sum_assured", sum_assured))


def _archetype_part() -> pl.DataFrame:
    columns: dict[str, list[Any]] = {
        name: []
        for name in (
            "variant",
            "duration",
            "age",
            "gender",
            "smoker",
            "term",
            "ppt",
            "frequency",
            "premium",
            "sum_assured",
            "status",
            "paid_up_after",
            "scaling",
        )
    }
    for (
        _,
        variant,
        start,
        age,
        gender,
        smoker,
        term,
        ppt,
        freq,
        ap,
        sa,
        status,
        k,
        scale,
    ) in ARCHETYPES:
        begin = date.fromisoformat(start)
        months = (
            (VALUATION.year - begin.year) * 12
            + VALUATION.month
            - begin.month
            - (begin.day > VALUATION.day)
        )
        for name, value in zip(
            columns,
            (
                variant,
                months,
                age,
                gender,
                smoker,
                term,
                ppt,
                freq,
                float(ap),
                float(sa),
                status,
                k,
                scale,
            ),
            strict=True,
        ):
            columns[name].append(value)
    frame = pl.DataFrame(columns).with_columns(
        pl.lit(1.0).alias("EMR"),
        pl.lit(0, dtype=pl.Int64).alias("Underwriting Class"),
        pl.lit(0.0).alias("Flat Extra"),
        pl.lit(0, dtype=pl.Int64).alias("Flat Extra Term (Years)"),
        pl.lit(0, dtype=pl.Int64).alias("Distribution Channel"),
        pl.lit(1, dtype=pl.Int64).alias("Profitability Group"),
    )
    for index, column, value in EXTRAS:
        values = frame[column].to_list()
        values[index] = value
        frame = frame.with_columns(pl.Series(column, values, dtype=frame.schema[column]))
    return frame


def _history(book: pl.DataFrame) -> pl.DataFrame:
    """Derived instalments, premiums, vested bonus and asset share (vectorised)."""
    variant = book["variant"].to_numpy()
    duration = book["duration"].to_numpy()
    frequency = book["frequency"].to_numpy()
    gap = 12 // frequency
    payable = frequency * book["ppt"].to_numpy()
    premium = book["premium"].to_numpy()
    sum_assured = book["sum_assured"].to_numpy()
    paid_up = book["status"].to_numpy() == 1
    instalment = _instalment(book)
    due = np.minimum(np.ceil(duration / gap).astype(np.int64), payable)
    paid = np.where(paid_up, book["paid_up_after"].to_numpy(), due)
    paid_up_sa = np.where(paid_up, sum_assured * paid / payable, 0.0)
    start_year = book["start"].dt.year().to_numpy()
    rates = np.array(
        [
            [declared_rate(v, y) for y in range(FIRST_DECLARATION, LAST_DECLARATION + 1)]
            for v in VARIANT_NAMES
        ]
    )
    months = int(duration.max(initial=0))
    mortality = _monthly_mortality(book, np.arange(1, months + 1)[:, None])
    scales = _terminal_scales()
    channel_factor = np.array(CHANNEL_COMMISSION)[book["Distribution Channel"]]
    interim_on = np.array([v["interim_bonus_on"] for v in VARIANTS.values()])[variant]
    minimum_cover = _minimum_death_cover(book)
    growth = (1 + PARAMETERS["historic_fund_return"]) ** (1 / 12)
    acquisition = (
        PARAMETERS["acquisition_expense_fixed"] + PARAMETERS["acquisition_expense_pct_ap"] * premium
    )
    asset = np.where(duration > 0, -acquisition, 0.0)
    premiums_paid = np.zeros(book.height)
    vested = np.zeros(book.height)
    for month in range(1, months + 1):
        elapsed, months_into_year = divmod(month - 1, 12)
        in_history = month <= duration
        reduced = paid_up & (month > paid * gap)
        payment = instalment * ((month - 1) % gap == 0) * ((month - 1) // gap < paid)
        premiums_paid += np.where(in_history, payment, 0.0)
        asset += np.where(
            in_history, payment * (1 - commission_rate(elapsed + 1) * channel_factor), 0.0
        )
        year = (
            np.clip(start_year + elapsed + 1, FIRST_DECLARATION, LAST_DECLARATION)
            - FIRST_DECLARATION
        )
        rate = rates[variant, year]
        interim = rate * (sum_assured + vested) * months_into_year / 12 * interim_on
        death = (
            np.maximum(
                np.where(reduced, paid_up_sa, np.maximum(sum_assured, minimum_cover)),
                DEATH_PREMIUM_FLOOR * premiums_paid,
            )
            + vested * (1 + scales[month // 12, variant, reduced.astype(np.int64)])
            + np.where(reduced, 0.0, interim)
        )
        maintenance = (
            PARAMETERS["maintenance_expense_pa"]
            / 12
            * (1 + PARAMETERS["expense_inflation"]) ** (month / 12)
        )
        # Allocate the death payment and expense net of the exiting lives'
        # asset shares over the lives surviving the month.
        q = mortality[month - 1]
        surviving_assets = (asset - maintenance - q * (death + PARAMETERS["claim_expense"])) / (
            1 - q
        )
        asset = np.where(in_history, surviving_assets * growth, asset)
        if month % 12 == 0:
            vested += np.where(in_history & ~reduced, rate * (sum_assured + vested), 0.0)
    asset = np.round(np.maximum(asset, 0.0) * book["scaling"].to_numpy(), 2)
    return book.with_columns(
        pl.Series("Instalments Paid", paid.astype(np.int64)),
        pl.Series("Premiums Paid To Date", paid * instalment),
        pl.Series("Vested Reversionary Bonus", np.round(vested, 2)),
        pl.Series("Opening Asset Share", asset),
        pl.Series("Paid Up Sum Assured", paid_up_sa),
        pl.Series("_cessation_months", paid * gap),
    )


def _columns(book: pl.DataFrame, prefix: str) -> pl.DataFrame:
    """The `policies_par` columns, in contract order."""
    start = pl.col("start")
    birth = start.dt.offset_by(pl.lit("-") + pl.col("age").cast(pl.String) + "y").dt.offset_by(
        "-100d"
    )
    status = pl.col("status")
    revived_status = pl.lit(VALUATION).dt.offset_by(f"-{REVIVED_STATUS_MONTHS}mo")
    revival = pl.lit(VALUATION).dt.offset_by(f"-{REVIVED_REVIVAL_MONTHS}mo")
    cessation = start.dt.offset_by(pl.col("_cessation_months").cast(pl.String) + "mo")
    return book.with_row_index("_n", offset=1).select(
        (pl.lit(prefix) + pl.col("_n").cast(pl.String).str.zfill(7)).alias("Policy Number"),
        pl.lit(CODE).alias("Product Code"),
        pl.col("variant").replace_strict(dict(enumerate(VARIANT_NAMES))).alias("Product Variant"),
        pl.lit(VALUATION.isoformat()).alias("Valuation Date"),
        start.dt.to_string("%Y-%m-%d").alias("Policy Start Date"),
        pl.col("term").alias("Policy Term (Years)"),
        pl.col("ppt").alias("Premium Payment Term (Years)"),
        pl.col("frequency").alias("Premium Frequency"),
        pl.col("premium").alias("Annualised Premium"),
        pl.col("sum_assured").alias("Sum Assured"),
        pl.col("Distribution Channel"),
        pl.lit("INR").alias("Currency"),
        birth.dt.to_string("%Y-%m-%d").alias("Date of Birth"),
        pl.col("age").alias("Age at Policy Start"),
        pl.col("gender").alias("Gender"),
        pl.col("smoker").alias("Smoking Status"),
        pl.col("Underwriting Class"),
        pl.col("EMR"),
        pl.col("Flat Extra"),
        pl.col("Flat Extra Term (Years)"),
        status.alias("Policy Status"),
        pl.when(status == 1)
        .then(cessation)
        .when(status == 2)
        .then(revived_status)
        .otherwise(start)
        .dt.to_string("%Y-%m-%d")
        .alias("Status Date"),
        pl.when(status == 2).then(revival.dt.to_string("%Y-%m-%d")).alias("Revival Date"),
        pl.col("Paid Up Sum Assured"),
        pl.col("Premiums Paid To Date"),
        pl.col("Instalments Paid"),
        pl.col("Vested Reversionary Bonus"),
        pl.col("Opening Asset Share"),
        pl.col("scaling").alias("Asset Share Scaling"),
        pl.lit("PAR").alias("Portfolio"),
        start.dt.year().cast(pl.Int64).alias("Issue Cohort"),
        pl.col("Profitability Group"),
        pl.when(start.dt.year() < 2023).then(2).otherwise(0).alias("Transition Approach"),
        pl.lit("VFA").alias("Measurement Model"),
        pl.lit("AVK Life").alias("Legal Entity"),
    )


def _with_start(book: pl.DataFrame) -> pl.DataFrame:
    return book.with_columns(_months_back(book["duration"].to_numpy()).alias("start"))


def par_book(count: int, seed: int) -> pl.DataFrame:
    """`count` valid policies: the archetypes first (as many as fit), then random ones."""
    fixed = _archetype_part().head(count)
    parts = [fixed]
    if count > fixed.height:
        parts.append(_random_part(count - fixed.height, seed))
    book = pl.concat(parts, how="diagonal_relaxed")
    history = pl.concat([_history(batch) for batch in _with_start(book).iter_slices(BATCH_SIZE)])
    return _columns(history, "PAR")


# Invalid records: (rule fragment, archetype index, overrides). Each breaks one rule only.
INVALID: tuple[tuple[str, int, dict[str, Any]], ...] = (
    (
        "Age at Policy Start must lie within the variant's entry ages",
        10,
        {"age": 61, "term": 10, "ppt": 10},
    ),
    ("must not exceed the variant's max_maturity_age", 10, {"term": 16, "ppt": 16}),
    (
        "Policy Term (Years) must lie within the variant's terms",
        11,
        {"term": 31, "ppt": 31, "age": 18},
    ),
    ("Premium Payment Term (Years) must equal the term", 5, {"ppt": 8}),
    ("Sum Assured must be at least the variant's min_sum_assured", 2, {"sum_assured": 90000.0}),
    ("Annualised Premium must be at least the variant's minimum", 12, {"premium": 20000.0}),
    ("a paid-up policy (Policy Status 1) must have paid", 6, {"paid_up_after": 1}),
)


def invalid_book() -> pl.DataFrame:
    """One record per eligibility rule: archetypes mutated to break exactly that rule, plus
    the shape of the source workbook's failing record (entry age 58, term 20)."""
    archetypes = _archetype_part()
    rows = []
    for _, index, overrides in INVALID:
        row = archetypes.slice(index, 1)
        rows.append(
            row.with_columns(pl.lit(v).cast(row.schema[k]).alias(k) for k, v in overrides.items())
        )
    book = _columns(_history(_with_start(pl.concat(rows))), "BAD")
    workbook_shape = archetypes.slice(0, 1).with_columns(
        pl.lit(1, dtype=pl.Int64).alias("variant"),
        pl.lit(58, dtype=pl.Int64).alias("age"),
        pl.lit(12, dtype=pl.Int64).alias("duration"),
    )
    tail = _columns(_history(_with_start(workbook_shape)), "AGE")
    mismatch = _columns(_history(_with_start(archetypes.slice(12, 1))), "PRM").with_columns(
        (pl.col("Premiums Paid To Date") - 100.0).alias("Premiums Paid To Date")
    )
    return pl.concat([book, tail, mismatch])


INVALID_RULES = (
    *(fragment for fragment, _, _ in INVALID),
    "Age at Policy Start must lie within the variant's entry ages",
    "Premiums Paid To Date must equal Instalments Paid x instalment",
)


def _write_action_examples(folder: Path, config: dict[str, Any], valuation: Path) -> None:
    sources = config["Inputs"]["Replace"]
    library = generate_par_scenarios(valuation, folder / "par_scenarios.parquet")
    scenarios = {
        "Source": "parquet",
        "Path": str(library),
        "Settings": {"Measure": "deterministic"},
    }
    overlay = folder / "basis_par_dynamic"
    overlay.mkdir(exist_ok=True)
    bonus = overlay / f"{BONUS_RATES_TABLE}.csv"
    pl.read_csv(sources[BONUS_RATES_TABLE]["Path"]).with_columns(
        pl.when(pl.col("field").is_in(("dynamic_bonus", "dynamic_lapses")))
        .then(1.0)
        .otherwise(pl.col("value"))
        .alias("value")
    ).write_csv(bonus)
    for name, replacements in (
        ("participating_static_paths", sources),
        ("participating_dynamic", {**sources, BONUS_RATES_TABLE: {"Path": str(bonus)}}),
    ):
        example = {
            **config,
            "Output_path": str(folder / "output" / name),
            "Inputs": {"Replace": replacements, "Scenarios": scenarios},
        }
        (folder / f"{name}.json").write_text(json.dumps(example, indent=2) + "\n")


def generate_par(
    folder: Path, count: int, seed: int, locations: dict[str, dict[str, str]], horizon: int
) -> Path:
    """Write the book, the invalid records and complete participating run configurations."""
    par_book(count, seed).write_csv(folder / "policies.csv")
    invalid_book().write_csv(folder / "invalid_policies.csv")
    config = {
        "Valuation_Date": VALUATION.isoformat(),
        "fiscal_start_month": 1,
        "Projection_Term": horizon,
        "Run_Type": "Valuation",
        "Products_to_run": [CODE],
        "Output_path": str(folder / "output/valuation"),
        "Output_seriatim_cf_flag": 0,
        "Batch_Size": 8192,
        "Inputs": {"Replace": {**locations, POLICY_TABLE: {"Path": str(folder / "policies.csv")}}},
    }
    result = folder / "valuation.json"
    result.write_text(json.dumps(config, indent=2) + "\n")
    _write_action_examples(folder, config, result)
    stress = stress_set(PARAMETERS)
    stress_path = folder / "basis/PARTICIPATING"
    stress_path.mkdir(exist_ok=True)
    correlation = stress.pop("Correlation")
    pl.DataFrame([{"risk": name, **row} for name, row in correlation.items()]).write_csv(
        stress_path / "par_correlations.csv"
    )
    stress["Correlation"] = "basis/PARTICIPATING/par_correlations.csv"
    (stress_path / "stress-source.json").write_text(json.dumps(stress, indent=2) + "\n")
    for name, run_type, settings in (
        ("capital", "StressCapital", {"Stress_Set": "basis/PARTICIPATING/stress-source.json"}),
        ("measurement", "IFRS17", {"IFRS17": IFRS17_SETTINGS}),
    ):
        mode = {
            **config,
            "Run_Type": run_type,
            "Output_path": str(folder / "output" / name),
            **settings,
        }
        (folder / f"{name}.json").write_text(json.dumps(mode, indent=2) + "\n")
    return result
