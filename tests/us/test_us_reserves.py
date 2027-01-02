"""The deterministic, stochastic and minimum reserves against the second calculation."""

import csv
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import pytest

from avk.api import InputError, check, resolve_scope, run
from avk.runs import us_reserve_math
from tests.us import second_calculation, second_vm20
from tests.us.engine import CLASS, Tables, months_in_force, projected, value
from tests.us.test_us_life import LIFE_CASES, TERM_CASES, Book, life_row, term_row

TERM, COUPON = 10, "US Treasury {} Year Yield - Coupon"
START = ("commissions", "initial_expense", "renewal_expenses")
BENEFITS = ("death_benefits", "surrender_benefits", "maturity_benefits")
CLOSE = {"rel": 1e-6, "abs": 1e-5}


def scenarios(path: Path) -> dict[int, tuple[list[float], list[float]]]:
    """The 1-year and 10-year yields of each scenario, from month 0."""
    found: dict[int, tuple[list[float], list[float]]] = {}
    with path.open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            short, long = found.setdefault(int(row["Scen"]), ([], []))
            short.append(float(row[COUPON.format(1)]))
            long.append(float(row[COUPON.format(TERM)]))
    return found


class Expected:
    """The same group valued by the second calculation, from the files of the run folder."""

    def __init__(self, book: Book, code: str, rows: list[dict[str, Any]], settings: Any) -> None:
        self.tables, self.code, self.rows, self.settings = Tables(book.folder), code, rows, settings
        projections = [projected(self.tables, row, "reserving") for row in rows]
        months = max(len(p.premiums) for p in projections)

        def total(names: tuple[str, ...]) -> list[float]:
            return [
                math.fsum(
                    getattr(p, name)[month]
                    for p in projections
                    for name in names
                    if month < len(p.premiums)
                )
                for month in range(months)
            ]

        paid, received = total(START), total(("premiums",))
        benefits, claims = total(BENEFITS), total(("claim_expenses",))
        start = [a - b for a, b in zip(paid, received, strict=True)]
        end = [a + b for a, b in zip(benefits, claims, strict=True)]
        # The group owes nothing after its last cashflow: every policy may have lapsed by then.
        last = max(month for month in range(months) if start[month] or end[month])
        self.months = 12 * (last // 12 + 1)
        start, end, benefits = (
            [*part, *[0.0] * 11][: self.months] for part in (start, end, benefits)
        )
        self.flows = second_vm20.Cashflows(start, end, benefits)
        self.maintenance = settings.get("Interest_Maintenance_Reserve", {}).get(code, 0.0)
        self.tested = scenarios(book.folder / settings["Exclusion_Scenario_File"])
        npr = [value(self.tables, row, months_in_force(row["Policy Start Date"])) for row in rows]
        self.net_premium = math.fsum(result.npr for result in npr)

    def rates(self, long: list[float], spread: float) -> list[float]:
        return second_vm20.earned_rates(
            long, self.settings["Starting_Yield"], TERM, spread, self.months
        )

    def path(self, scenario: int, spread: float) -> float:
        rates = self.rates(self.tested[scenario][1], spread)
        return second_vm20.path_value(self.flows, rates) - self.maintenance

    def exclusion(self) -> tuple[float, float, float | None]:
        spread = self.settings["Reinvestment_Spread"]
        values = {scenario: self.path(scenario, spread) for scenario in self.tested}
        benefits = second_vm20.benefit_value(self.flows, self.rates(self.tested[9][1], spread))
        return values[9], benefits, second_vm20.exclusion_ratio(values, benefits)

    def deterministic(self) -> float:
        spreads = (self.settings["Reinvestment_Spread"], self.settings.get("Alternative_Spread"))
        return max(self.path(12, spread) for spread in spreads if spread is not None)

    def stochastic(self, book: Book, spread: float) -> tuple[float, float, list[float]]:
        """The reserve, the starting assets and the reserve on each scenario."""
        paths = [
            (self.rates(long, spread), short)
            for short, long in scenarios(book.folder / self.settings["Scenario_File"]).values()
        ]

        def each(assets: float) -> list[float]:
            return [
                second_vm20.scenario_reserve(self.flows, rates, short, assets)
                for rates, short in paths
            ]

        assets = self.settings.get("Starting_Assets", {}).get(self.code)
        if assets is None:
            assets = second_vm20.solved_assets(lambda a: second_vm20.worst_average(each(a)), 1e6)
        more = self.settings.get("Additional_Amount", {}).get(self.code, 0.0)
        reserves = each(assets)
        return second_vm20.worst_average(reserves) + more - self.maintenance, assets, reserves

    def net_premium_test(self) -> second_vm20.NetPremiumTest:
        margin = 1 + self.tables.parameter(self.code, "prudent_margin_mortality")
        items = []
        for row in self.rows:
            column = CLASS[row["Gender"], row["Smoking Status"]]
            own = self.tables.by_age("us_mortality", column)
            year, years = int(row["Policy Start Date"][:4]), row["Policy Term (Years)"]
            policy = second_calculation.Policy(
                product="whole_life",
                issue_age=row["Age at Policy Start"],
                sum_assured=row["Sum Assured"],
                annual_premium=row["Premium Amount"],
                instalments_per_year=row["Premium Frequency"],
                completed_months=months_in_force(row["Policy Start Date"]),
                rating=row.get("Mortality Rating", 1.0),
                premium_years=row["Premium Payment Term"],
            )
            items.append(
                second_vm20.NetPremiumPolicy(
                    policy,
                    self.tables.statutory(year, years),
                    self.tables.by_age("invented_us_valuation_mortality", column),
                    lambda age, own=own: margin * own(age),
                )
            )
        return second_vm20.net_premium_test(items)


def lower_yields(path: Path, keep: int, down: float) -> None:
    """Keep the first scenarios and lower every yield."""
    # Release the file before rewriting it on Windows.
    frame = pl.read_csv(path.read_bytes()).filter(pl.col("Scen") <= keep)
    frame.with_columns(pl.selectors.starts_with("US Treasury") - down).write_csv(path)


def set_settings(book: Book, settings: dict[str, Any]) -> tuple[Path, dict[str, Any]]:
    """Change the reserve settings of the demo run; None removes one."""
    file = book.folder / "reserves.json"
    config = json.loads(file.read_text())
    changed = {k: v for k, v in (config["US_Reserves"] | settings).items() if v is not None}
    file.write_text(json.dumps(config | {"US_Reserves": changed}))
    return file, changed


def reserves(book: Book, **settings: Any) -> tuple[dict[str, float | None], dict[str, Any], Path]:
    """The reserve table by item, the settings and the output folder of a run."""
    file, changed = set_settings(book, settings)
    output = book.folder / "reserve-results"
    run(file, output=output)
    table = pl.read_csv(output / "us_reserves.csv")
    return dict(table.select("Item", "Amount").iter_rows()), changed, output


OPTIONS: dict[str, dict[str, Any]] = {
    "demo": {},
    "alternative": {"Alternative_Spread": 0.012, "Interest_Maintenance_Reserve": 5000.0},
    "own assets": {
        "Starting_Assets": 400000.0,
        "Additional_Amount": 1500.0,
        "Alternative_Spread": None,
    },
}
BY_PRODUCT = ("Starting_Assets", "Interest_Maintenance_Reserve", "Additional_Amount")


@pytest.mark.parametrize("options", OPTIONS)
@pytest.mark.parametrize("premium", [1.0, 0.1], ids=["profit", "loss"])
@pytest.mark.parametrize(
    ("code", "row", "cases"),
    [("US_TERM", term_row, TERM_CASES), ("US_WHOLE_LIFE", life_row, LIFE_CASES)],
)
def test_reserves_match_the_second_calculation(
    tmp_path: Path, code: str, row: Any, cases: Any, premium: float, options: str
):
    """Every figure of the reserve table, with a tenth of the premium so that the modelled
    reserves decide."""
    rows = [row(number, **changes) for number, changes in enumerate(cases)]
    for policy in rows:
        policy["Premium Amount"] = round(premium * policy["Premium Amount"], 2)
    book = Book(tmp_path / code, code).set(rows)
    lower_yields(book.folder / "us_scenarios.csv", 7, 0.01)  # 30% of 7 is not a whole number
    chosen = {k: {code: v} if k in BY_PRODUCT else v for k, v in OPTIONS[options].items()}
    found, settings, output = reserves(book, **chosen)
    expected = Expected(book, code, rows, settings)

    assert found["NET_PREMIUM_RESERVE"] == pytest.approx(expected.net_premium, **CLOSE)
    assert found["DETERMINISTIC_RESERVE"] == pytest.approx(expected.deterministic(), **CLOSE)
    baseline, benefits, ratio = expected.exclusion()
    assert found["EXCLUSION_BASELINE"] == pytest.approx(baseline, **CLOSE)
    assert found["EXCLUSION_BENEFITS"] == pytest.approx(benefits, **CLOSE)
    assert found["EXCLUSION_RATIO"] == pytest.approx(ratio, rel=1e-6, abs=1e-9)

    spreads = (settings["Reinvestment_Spread"], settings.get("Alternative_Spread"))
    candidates = [expected.stochastic(book, spread) for spread in spreads if spread is not None]
    stochastic, assets, by_scenario = max(candidates, key=lambda candidate: candidate[0])
    assert found["STOCHASTIC_RESERVE"] == pytest.approx(stochastic, **CLOSE)
    assert found["STARTING_ASSETS"] == pytest.approx(assets, **CLOSE)
    listed = pl.read_csv(output / "us_scenario_reserves.csv")["Scenario_Reserve"].to_list()
    assert listed == pytest.approx(by_scenario, **CLOSE)

    deferred = found["DEFERRED_PREMIUM"]
    assert deferred is not None
    minimum = second_vm20.minimum_reserve(
        expected.net_premium, deferred, expected.deterministic(), stochastic, False
    )
    assert found["MINIMUM_RESERVE"] == pytest.approx(minimum, **CLOSE)
    if premium < 1:
        assert minimum > 1.01 * expected.net_premium
    shares = pl.read_csv(output / f"{code}_reserve_by_policy.csv")["Minimum_Reserve"]
    assert shares.sum() == pytest.approx(minimum, **CLOSE)

    if code == "US_WHOLE_LIFE":
        test = expected.net_premium_test()
        assert found["TEST_NET_PREMIUMS"] == pytest.approx(test.net_premiums, **CLOSE)
        assert found["TEST_GROSS_PREMIUMS"] == pytest.approx(test.gross_premiums, **CLOSE)


REFUSED_FILES: dict[str, tuple[Any, str]] = {
    "15 scenarios": (lambda frame: frame.filter(pl.col("Scen") < 16), "16"),
    "a month missing": (lambda frame: frame.filter(pl.col("TIME") != 7), "month"),
    "no yield column": (lambda frame: frame.drop(COUPON.format(10)), "10 Year"),
    "text in a yield": (
        lambda frame: frame.with_columns(pl.lit("n/a").alias(COUPON.format(10))),
        "a text where a number belongs",
    ),
}


@pytest.mark.parametrize("case", REFUSED_FILES)
def test_a_wrong_scenario_file_is_refused(tmp_path: Path, case: str):
    change, message = REFUSED_FILES[case]
    book = Book(tmp_path / "book", "US_TERM")
    path = book.folder / "us_exclusion_scenarios.csv"
    change(pl.read_csv(path)).write_csv(path)
    with pytest.raises(InputError, match=message):
        check(book.folder / "reserves.json")


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"Exclusion_Scenario_File": "absent.csv"}, "absent"),
        ({"Starting_Assets": {"OTHER": 1.0}}, "OTHER"),
        ({"Asset_Term_Years": 0}, "Asset_Term_Years"),
    ],
)
def test_wrong_settings_are_refused(tmp_path: Path, settings: dict[str, Any], message: str):
    book = Book(tmp_path / "book", "US_TERM")
    file, _ = set_settings(book, settings)
    with pytest.raises(Exception, match=message):
        check(file)


def test_an_approved_run_covers_the_scenarios(tmp_path: Path):
    """The run is what was approved, and other scenarios need a new approval."""
    book = Book(tmp_path / "book", "US_TERM")
    file = book.folder / "reserves.json"
    approved = resolve_scope(file).digest
    run(file, output=book.folder / "approved", expected_scope=approved)
    lower_yields(book.folder / "us_scenarios.csv", 20, 0.1)
    assert resolve_scope(file).digest != approved


def test_a_group_that_fails_the_test_needs_scenarios(tmp_path: Path):
    """Without a scenario file the run gives no minimum reserve."""
    book = Book(tmp_path / "book", "US_WHOLE_LIFE")
    found, _, output = reserves(book, Scenario_File=None)
    ratio = found["EXCLUSION_RATIO"]
    assert ratio is not None and ratio > 0.06
    assert found["MINIMUM_RESERVE"] is None
    assert not (output / "US_WHOLE_LIFE_reserve_by_policy.csv").exists()


@pytest.mark.parametrize("start", ["2026-01-01", "2020-01-01"])
def test_a_policy_that_is_not_in_force_is_refused(tmp_path: Path, start: str):
    """One starts after the valuation date, the other ended before it."""
    book = Book(tmp_path / "book", "US_TERM")
    change = {"Policy Start Date": start, "Level Period (Years)": 6}
    if start < "2025":
        change |= {"Policy Term (Years)": 6, "Premium Payment Term": 6}
    lapses = book.folder / "basis"
    for name in ("level_end_lapses_us_term", "level_end_mortality_us_term"):
        table = pl.read_csv(lapses / f"{name}.csv")
        extra = table.filter(pl.col("key") == 10).with_columns(pl.lit(6, pl.Int64).alias("key"))
        pl.concat([table, extra]).write_csv(lapses / f"{name}.csv")
    path = lapses / "invented_us_valuation_rates.csv"
    rates = pl.read_csv(path)
    later = rates.filter(pl.col("year") == 2025).with_columns(pl.lit(2026, pl.Int64).alias("year"))
    pl.concat([rates, later]).write_csv(path)
    book.set([term_row(0), term_row(1, **change)])
    with pytest.raises(InputError, match="1 policies are not in force .* data row 2"):
        check(book.folder / "reserves.json")


def test_policy_numbers_stay_text(tmp_path: Path):
    book = Book(tmp_path / "book", "US_WHOLE_LIFE")
    book.set([life_row(0, **{"Policy Number": "0001"}), life_row(1, **{"Policy Number": "1"})])
    run(book.folder / "reserves.json")
    shares = pl.read_csv(
        book.folder / "output" / "reserves" / "US_WHOLE_LIFE_reserve_by_policy.csv",
        infer_schema=False,
    )
    assert shares["Policy_Number"].to_list() == ["0001", "1"]


def test_growth_when_the_assets_last_longer_than_the_cashflows():
    """Three-year assets and two years of cashflows: the parts bought at 4% leave one by one."""
    grown = us_reserve_math.growth(np.zeros((1, 24)), 0.04, 3, 0.0)
    assert grown.shape == (1, 24)
    assert grown[0, -1] ** 12 - 1 == pytest.approx(13 / 36 * 0.04, rel=1e-12)


def test_assets_that_lose_their_whole_value_are_refused():
    with pytest.raises(InputError, match="lose their whole value"):
        us_reserve_math.growth(np.full((1, 24), -0.64), 0.0, 1, -0.4)


def test_nothing_to_share_by(tmp_path: Path):
    """Without prescribed deaths every net premium reserve is zero. The group keeps its minimum
    reserve, and the run says why there is none by policy."""
    book = Book(tmp_path / "book", "US_TERM")
    book.set([term_row(0)])
    path = book.folder / "basis" / "invented_us_valuation_mortality.csv"
    pl.read_csv(path).with_columns(pl.lit(0.0).alias("value")).write_csv(path)
    result = run(book.folder / "reserves.json")
    assert any("no reserve by policy" in note for note in result.notes)
    assert not [file for file in result.files if "by_policy" in file.name]


def test_own_mortality_that_leaves_nobody_is_refused(tmp_path: Path):
    """The exclusion test turns to your own mortality when it gives the higher claims."""
    book = Book(tmp_path / "book", "US_WHOLE_LIFE")
    book.set([life_row(0)])
    path = book.folder / "basis" / "us_mortality.csv"
    pl.read_csv(path).with_columns(pl.lit(1.0).alias("value")).write_csv(path)
    with pytest.raises(InputError, match="nobody is left to pay"):
        run(book.folder / "reserves.json")
