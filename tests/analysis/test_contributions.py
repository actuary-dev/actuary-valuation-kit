"""Policy contributions: hand-worked amounts, and proof that the policies make up the
figures a run publishes, bit for bit."""

import json
import math
from pathlib import Path

import numba
import numpy as np
import polars as pl
import pyarrow.parquet as pq
import pytest

from avk.analysis import contributions as module
from avk.analysis.contributions import OrderedSum, column_total
from avk.api import ConfigError, InputError, largest_contributions, policy_contributions, run
from avk.demo.generate import generate

from .conftest import CASE, POLICIES, settings

PREMIUM = "CASHFLOWS_BE_PREMIUMS_BE"
BEL = "MCEV_BEL_BE"
RESERVE_PP = "CASHFLOWS_GROSS_RESERVE_PP_RESERVING"


def test_two_policies_worked_by_hand(tmp_path):
    """Step 1 is January 2026 and every policy in force has one opening life.

    P1 pays 1,200 a year in monthly instalments: 1,200 / 12 = 100 falls due every month.
    P2 pays 900 yearly and started in January 2025, so its second premium is due: 900.
    P3 pays 700 yearly and started in July 2024: nothing is due in January.
    """
    book = generate(tmp_path, "TERM", 3, 209)
    policies = tmp_path / "policies.csv"
    pl.read_csv(policies).with_columns(
        pl.Series("Policy Number", ["P1", "P2", "P3"]),
        pl.Series("Policy Start Date", ["2025-02-01", "2025-01-01", "2024-07-01"]),
        pl.Series("Premium Amount", [1200.0, 900.0, 700.0]),
        pl.Series("Premium Frequency", [12, 1, 1]),
        pl.lit(20).alias("Policy Term (Years)"),
        pl.lit(20).alias("Premium Payment Term"),
    ).write_csv(policies)
    factors = tmp_path / "basis" / "premium_frequency_factors.csv"
    pl.read_csv(factors).with_columns((1 / pl.col("frequency")).alias("value")).write_csv(factors)
    result = policy_contributions(book, measures=[PREMIUM], output=tmp_path / "out")
    rows = pl.read_parquet(result.files[0])
    assert rows.columns == ["Policy_Number", "Projection_Step", PREMIUM]
    assert rows["Policy_Number"].to_list() == ["P1", "P2", "P3"]
    assert rows["Projection_Step"].to_list() == [1, 1, 1]
    assert rows[PREMIUM].to_list() == pytest.approx([100.0, 900.0, 0.0], rel=1e-12)
    (line,) = result.reconciliation.iter_rows(named=True)
    assert line["Headline"] == pytest.approx(1000.0, rel=1e-12)
    assert line["Exact"] and line["Policies"] == 3 and line["Undefined_Policies"] == 0
    assert result.reconciled


@pytest.fixture(scope="module")
def traced(term_book, tmp_path_factory):
    """Contributions of the base and the mortality case, checked against the finished run."""
    return policy_contributions(
        term_book,
        case=CASE,
        output=tmp_path_factory.mktemp("traced"),
        published=term_book.parent / "output" / "cases",
    )


def test_the_policies_reproduce_every_published_headline(traced, term_book):
    table = traced.reconciliation
    assert traced.reconciled and traced.failures().is_empty()
    assert table.height == 2 * 9  # nine headline measures, base and case
    assert table["Exact"].all() and table["Matches_Published"].all()
    assert set(table["Kind"]) == {"sum", "ratio"}
    # Read the published files again without the analysis.
    folder = term_book.parent / "output" / "cases"
    for scenario, path in (
        ("Base", folder / "TERM_Base_aggregate_output.csv"),
        (CASE, folder / CASE / f"TERM_{CASE}_aggregate_output.csv"),
    ):
        published = pl.read_csv(path).row(1, named=True)
        assert published["Projection_Step"] == 1
        for line in table.filter(pl.col("Scenario") == scenario).iter_rows(named=True):
            assert line["Headline"] == line["From_Policies"] == published[line["Measure"]]
            assert abs(line["Residual"]) <= 1e-12 * abs(line["Headline"])


def test_rows_keep_the_book_order_and_the_text_of_policy_numbers(traced):
    rows = pl.read_parquet(traced.files[0])
    assert rows["Policy_Number"].to_list() == [f"{i:06d}" for i in range(POLICIES)]


def test_changes_add_to_the_change_in_the_headline(traced):
    rows = pl.read_parquet(traced.files[0])
    sums = traced.reconciliation.filter(pl.col("Kind") == "sum")
    assert sums.height == 2 * 7
    for measure in sums["Measure"].unique():
        base, case = sums.filter(pl.col("Measure") == measure)["Headline"].to_list()
        values = rows[f"{measure}__base"], rows[f"{measure}__case"]
        assert rows[f"{measure}__change"].to_list() == (values[1] - values[0]).to_list()
        # One rounding per subtraction, and at most one per policy in each headline.
        size = math.fsum(values[0].abs()) + math.fsum(values[1].abs())
        bound = (POLICIES + 2) * np.finfo(float).eps * size
        assert abs(math.fsum(rows[f"{measure}__change"]) - (case - base)) <= bound
    assert (rows[f"{BEL}__change"] != 0).sum() > 1000  # the case reaches the book


def test_batch_size_threads_and_parquet_change_nothing(term_book, traced, tmp_path):
    folder = term_book.parent
    expected_rows = pl.read_parquet(traced.files[0])
    expected = traced.files[1].read_text()
    parquet = folder / "policies.parquet"
    pl.read_csv(folder / "policies.csv", infer_schema=False).with_columns(
        pl.exclude("Policy Number", "Policy Start Date", "Gender", "Smoking Status")
        .exclude("IFRS_Profitability")
        .cast(pl.Float64)
    ).write_parquet(parquet)
    inputs = json.loads(term_book.read_text())["Inputs"]
    as_parquet = {
        **inputs,
        "Replace": {
            **inputs["Replace"],
            "policies_term": {"Path": str(parquet), "Source": "parquet"},
        },
    }
    threads = numba.get_num_threads()
    variants = [({"Batch_Size": 1024}, 1), ({"Batch_Size": 2048, "Inputs": as_parquet}, threads)]
    try:
        for number, (changes, count) in enumerate(variants):
            numba.set_num_threads(count)
            found = policy_contributions(
                settings(term_book, f"variant{number}.json", **changes),
                case=CASE,
                output=tmp_path / str(number),
                published=folder / "output" / "cases",
            )
            assert pl.read_parquet(found.files[0]).equals(expected_rows)
            assert found.files[1].read_text() == expected
    finally:
        numba.set_num_threads(threads)


def test_no_projection_covers_more_than_one_range_or_keeps_grids(term_book, tmp_path, monkeypatch):
    seen = []
    original = module.ProductCase.project

    def counted(self, start, stop, request, **options):
        seen.append((start, stop))
        assert request.grids == () and not request.diagnostics
        return original(self, start, stop, request, **options)

    monkeypatch.setattr(module.ProductCase, "project", counted)
    small = settings(term_book, "small.json", Batch_Size=1024)
    policy_contributions(small, measures=[BEL], output=tmp_path)
    assert seen == [(0, 1024), (1024, POLICIES)]


def test_the_ordered_sum_repeats_the_projection_order():
    # 1e16 + 1 rounds back to 1e16, so the order of addition decides the answer.
    values = np.array([1e16, 1.0, -1e16, 1.0, math.nan, 2.0])
    total = OrderedSum()
    total.add(values)
    assert total.value() == 3.0  # ((1e16 + 1) - 1e16) + 1 + 2; the exact sum is 4
    assert math.fsum(values[~np.isnan(values)]) == 4.0
    # Blocks of 1,024 are added apart, however the values arrive.
    rng = np.random.default_rng(5)
    many = rng.normal(scale=1e9, size=2500)
    expected = 0.0
    for start in range(0, 2500, 1024):
        block = 0.0
        for value in many[start : start + 1024]:
            block += value
        expected += block
    for pieces in (1, 7, 2500):
        split = OrderedSum()
        for part in np.array_split(many, pieces):
            split.add(part)
        assert split.value() == expected


def test_one_changed_policy_is_caught(traced, tmp_path):
    table = pq.read_table(traced.files[0])
    column = table.schema.get_field_index(f"{BEL}__base")
    values = table.column(column).to_numpy().copy()
    values[700] = np.nextafter(values[700] * 1.001, np.inf)
    changed = table.set_column(column, table.schema.field(column), [values])
    path = tmp_path / "changed.parquet"
    pq.write_table(changed, path)
    before = column_total(Path(traced.files[0]), f"{BEL}__base")
    assert column_total(path, f"{BEL}__base").ordered != before.ordered


def test_a_different_published_figure_fails_and_is_shown(term_book, tmp_path):
    folder = tmp_path / "published"
    folder.mkdir()
    source = term_book.parent / "output" / "cases" / "TERM_Base_aggregate_output.csv"
    pl.read_csv(source).with_columns(pl.col(BEL) + 100.0).write_csv(folder / source.name)
    result = policy_contributions(
        term_book, measures=[BEL, PREMIUM], output=tmp_path / "out", published=folder
    )
    assert not result.reconciled
    assert result.failures()["Measure"].to_list() == [BEL]
    line = result.failures().row(0, named=True)
    assert line["Exact"] and not line["Matches_Published"]  # the policies agree with the engine
    assert line["Published"] - line["Headline"] == pytest.approx(100.0)


def test_largest_policies_and_the_rest_add_to_the_change(traced):
    rows = pl.read_parquet(traced.files[0])
    table = largest_contributions(traced.files[0], BEL, 5)
    change = rows[f"{BEL}__change"]
    expected = sorted(zip(change.abs(), rows["Policy_Number"], strict=True), key=lambda p: -p[0])
    assert table["Policy_Number"].to_list()[:5] == [number for _, number in expected[:5]]
    assert table["Policy_Number"][5] is None and table["Policies"][5] == POLICIES - 5
    assert math.fsum(table["Contribution"]) == pytest.approx(math.fsum(change), rel=1e-12)
    assert math.fsum(table["Share"]) == pytest.approx(1.0, rel=1e-12)
    whole = largest_contributions(traced.files[0], BEL, 2 * POLICIES)
    assert whole.height == POLICIES and whole["Rank"].null_count() == 0


def test_parts_of_a_book_ratio_add_to_its_change(traced):
    table = largest_contributions(traced.files[0], RESERVE_PP, 3)
    base, case = traced.reconciliation.filter(pl.col("Measure") == RESERVE_PP)["Headline"]
    assert case != base
    assert math.fsum(table["Contribution"]) == pytest.approx(case - base, rel=1e-9)


def test_ties_go_to_the_lower_policy_number(tmp_path):
    path = tmp_path / "ties.parquet"
    pl.DataFrame(
        {"Policy_Number": ["b", "c", "a", "d"], "m": [2.0, -2.0, 2.0, math.nan]}
    ).write_parquet(path)
    table = largest_contributions(path, "m", 2)
    assert table["Policy_Number"].to_list() == ["a", "b", None]
    assert table["Contribution"].to_list() == [2.0, 2.0, -2.0]
    assert table["Policies"].to_list() == [1, 1, 1]  # the undefined policy has no part
    with pytest.raises(ConfigError, match="no measure x"):
        largest_contributions(path, "x")


@pytest.mark.parametrize("product", ["CREDIT_LIFE", "DISABILITY_RIDER"])
def test_other_products_reconcile_too(product, tmp_path):
    book = generate(tmp_path, product, 40, 209)
    cases = book.with_name("cases.json")
    run(cases)
    published = tmp_path / "output" / "cases"
    found = policy_contributions(cases, case=CASE, output=tmp_path / "c", published=published)
    assert found.reconciled and found.reconciliation.height >= 10


def test_requests_that_cannot_be_answered_are_refused(term_book, tmp_path):
    def refuse(match, run_file=term_book, error=ConfigError, **options):
        with pytest.raises(error, match=match):
            policy_contributions(run_file, output=tmp_path / "none", **options)
        assert not list((tmp_path / "none").glob("**/*"))  # no file that looks finished

    refuse("no case 'up' in the run file; it has", case="up")
    refuse("did you mean", measures=["MCEV_BEL_B"])
    refuse("outside 0 to 371", step=372)
    refuse("cannot read the published results", error=InputError, published=tmp_path / "absent")
    refuse("needs a Valuation", run_file=term_book.with_name("capital.json"))


def test_a_run_with_many_paths_is_refused(tmp_path):
    book = generate(tmp_path, "UNIVERSAL_LIFE", 2, 209)
    inputs = json.loads(book.read_text())["Inputs"]
    inputs["Scenarios"] = {
        "Source": "generator",
        "Generator": "HullWhiteRatesESG",
        "Settings": {
            "Scenarios": 2,
            "Seed": 1,
            "Measure": "risk_neutral",
            "Mean_Reversion": 0.05,
            "Volatility": 0.01,
        },
    }
    with pytest.raises(ConfigError, match="single economic path"):
        policy_contributions(settings(book, "paths.json", Inputs=inputs), output=tmp_path / "o")


@pytest.mark.parametrize("spelled", [BEL, "MCEV_bel_BE"])
def test_the_command_prints_the_proof_and_the_largest_policies(
    term_book, tmp_path, capsys, spelled
):
    """The measure may be given in capitals, or as earlier versions wrote it."""
    from avk.cli import main

    arguments = ["contributions", str(term_book), "--case", CASE, "--measure", spelled]
    arguments += ["--top", "2"]
    published = str(term_book.parent / "output" / "cases")
    output = ["--output", str(tmp_path / "cli"), "--published", published]
    assert main([*arguments, *output]) == 0
    printed = capsys.readouterr().out
    assert f"TERM {CASE} Best estimate liability, {BEL}, at step 1" in printed
    assert "equal bit for bit" in printed and "equals the published figure" in printed
    assert "1,098 other policies" in printed
